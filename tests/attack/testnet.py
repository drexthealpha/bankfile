"""The same server on Stellar testnet, with the real contract. What is paid is read from the network, never from the server.

Where the practice ledger is changed from outside, here a stranger sends the wrong call straight to the contract."""

import json
import os
import re
import socket
import threading
import time
from decimal import Decimal
from urllib.parse import urlsplit

import requests
from practice import Practice
from stellar_sdk import Keypair, Network, SorobanServer, scval, soroban_rpc
from stellar_sdk import xdr as X
from stellar_sdk.contract import ContractClient
from target import Entry, Reply

RPC = "https://soroban-testnet.stellar.org"
UNITS_PER_CENT = 10**5


class Relay:
    """A proxy between the server and the internet. Closing it is a network failure for the server alone."""

    def __init__(self, upstream):
        self.upstream, self.open, self.live = upstream, True, set()
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            a, _ = self.sock.accept()
            if self.open:
                threading.Thread(target=self.join, args=(a,), daemon=True).start()
            else:
                a.close()

    def join(self, a):
        try:
            b = self.connect(a)
        except OSError:
            return a.close()
        self.live |= {a, b}
        threading.Thread(target=self.pipe, args=(a, b), daemon=True).start()
        self.pipe(b, a)

    def connect(self, a):
        if self.upstream:  # this computer already uses a proxy: pass everything on to it
            return socket.create_connection((self.upstream.hostname, self.upstream.port), timeout=60)
        asked = b""
        while b"\r\n\r\n" not in asked:
            asked += a.recv(4096) or b"\r\n\r\n"
        found = re.match(rb"CONNECT ([^ :]+):(\d+) ", asked)
        if not found:
            raise OSError("only https goes through here")
        b = socket.create_connection((found[1].decode(), int(found[2])), timeout=60)
        a.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
        return b

    def pipe(self, x, y):
        try:
            while data := x.recv(65536):
                y.sendall(data)
        except OSError:
            pass
        for s in (x, y):
            self.live.discard(s)
            s.close()

    def cut(self):
        self.open = False
        for s in list(self.live):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class Testnet(Practice):
    kind, wait = "testnet", 90
    look_again, settling = 2, 6

    def __init__(self):
        super().__init__()
        proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
        self.relay, self.stranger = Relay(proxy and urlsplit(proxy)), None

    def settings(self):
        proxy = f"http://127.0.0.1:{self.relay.port}"
        return {"HTTPS_PROXY": proxy, "https_proxy": proxy}

    def open_account(self):
        for _ in range(4):  # testnet can be slow; a repeated try continues where the last one stopped
            r = self.people["A"].ask("POST", "open", json={})
            if r.ok or "already open" in r.text:
                return
            time.sleep(10)
        raise AssertionError(r.text)

    # ---- straight to the contract, without the server ----
    def state(self):
        return json.loads((self.dir / "stellar.json").read_text())

    def direct(self, function, who, *args):
        if not self.stranger:
            self.stranger = Keypair.random()
            requests.get(
                "https://friendbot.stellar.org", params={"addr": self.stranger.public_key}, timeout=90
            ).raise_for_status()
        client = ContractClient(self.state()["contract"], RPC, Network.TESTNET_NETWORK_PASSPHRASE)
        try:
            how = {"signer": self.stranger, "base_fee": 10_000, "submit_timeout": 100}  # a busy test network is slow
            tx = client.invoke(function, list(args), source=self.stranger.public_key, **how)
            for key in self.keys[who] if who else ():
                tx.sign_auth_entries(key)
            tx.sign_and_submit()
            return Reply(True, "")
        except Exception as e:
            code = re.search(r"Error\(Contract, #\d+\)", str(e))
            print(f"         contract refused {function}: {code[0] if code else type(e).__name__ + ' ' + str(e)[:120]}")
            return Reply(False, str(e))

    def direct_approve(self, batch, who, expires=None):
        root, total, count, until = self.row("SELECT root, total, count, expires FROM batches WHERE id=?", batch)
        r = self.direct(
            "approve",
            who,
            scval.to_bytes(bytes.fromhex(root)),
            scval.to_int128(total * UNITS_PER_CENT),
            scval.to_uint32(count),
            scval.to_uint64(expires or until),
            scval.to_address(self.keys[who][0].public_key),
            scval.to_vec([]),
        )
        assert r.ok or who == "X", "the approval did not arrive, so nothing was tested: " + r.text[:200]
        return r

    def approve(self, batch, who, seconds=None):
        if batch and seconds:
            return self.direct_approve(batch, who, int(time.time()) + seconds)
        if batch and who == "X":
            self.direct_approve(batch, "X")
        return super().approve(batch, who)

    def pay_altered(self, batch, amount=None, iban=None):
        """A stranger sends the changed line to the contract, after two real approvals of the honest one."""
        keys, seq, payee, cents, _, day = self.altered(batch, amount, iban)
        root = scval.to_bytes(bytes.fromhex(self.row("SELECT root FROM batches WHERE id=?", batch)[0]))
        self.halt()  # so that only the changed line is sent
        try:
            self.direct_approve(batch, "B")
            line = scval.to_struct(
                {
                    "keys": scval.to_vec([scval.to_bytes(bytes.fromhex(k)) for k in keys]),
                    "seq": scval.to_uint32(seq),
                    "payee_hash": scval.to_bytes(bytes.fromhex(payee)),
                    "amount": scval.to_int128(cents * UNITS_PER_CENT),
                    "due": scval.to_uint64(day),
                    "proof": scval.to_vec([]),
                }
            )
            r = self.direct("pay", None, root, scval.to_vec([line]))
            assert r.ok or "Error(Contract" in r.text, "the changed line never reached the contract: " + r.text[:200]
            return r
        finally:
            self.run()
            time.sleep(15)  # the server now pays the approved line itself; let that finish
            self.pay(batch)

    # ---- the ledger ----
    def ledger(self):
        state, rpc, found, cursor = self.state(), SorobanServer(RPC), [], None
        start = state["start_ledger"]
        transfers = [
            soroban_rpc.EventFilter(
                event_type=soroban_rpc.EventFilterType.CONTRACT,
                contract_ids=[state["token"]],
                topics=[[scval.to_symbol("transfer").to_xdr(), scval.to_address(state["contract"]).to_xdr(), "*", "*"]],
            )
        ]
        while True:
            page = patiently(rpc.get_events, start_ledger=start, cursor=cursor, filters=transfers, limit=1000)
            found += page.events
            start, cursor = None, page.cursor
            if len(page.events) < 1000 and int(cursor.split("-")[0]) >> 32 >= page.latest_ledger - 1:
                return [self.entry(e) for e in found]

    def entry(self, event):
        to = scval.to_native(X.SCVal.from_xdr(event.topic[2])).address
        value = scval.to_native(X.SCVal.from_xdr(event.value))
        units = value["amount"] if isinstance(value, dict) else value
        return Entry(event.id, to, self.owner.get(to, "?"), Decimal(units) / 10**7)

    def cut_network(self):
        self.relay.cut()

    def restore_network(self):
        self.relay.open = True


def patiently(ask, **what):
    """The public servers sometimes do not answer."""
    for wait in (1, 3, 9, 27):
        try:
            return ask(**what)
        except Exception:
            time.sleep(wait)
    return ask(**what)
