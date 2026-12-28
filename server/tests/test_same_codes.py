"""The codes that people sign are worked out in three places on purpose: by the server, by the browser that does not trust
the server, and by the client for other developers. Here all three get the same lines and must say the same."""

import json
import random
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from stellar_sdk import Keypair, StrKey, scval

from bankfile import rules
from bankfile.ledger import merkle

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "contract/testnet"))
import bankfile_client  # noqa: E402

BROWSER = """
const c = require(process.argv[1]), cases = JSON.parse(require("fs").readFileSync(0, "utf8"));
(async () => {
  const out = [];
  for (const { company, lines, token } of cases) out.push({
    root: await c.batchCode(company, lines, token),
    payees: await Promise.all(lines.map(async (l) => c.hex(await c.payeeHash(company, l.account)))),
    keys: await Promise.all(lines.map((l) => Promise.all(l.invoices.map(async (i) => c.hex(await c.invoiceKey(company, l.account, i)))))),
  });
  console.log(JSON.stringify(out));
})();
"""


def test_server_and_browser_agree_which_numbers_may_be_one():
    dice = random.Random(7)
    parts = [
        "INV",
        "RG",
        "BILL",
        "SINV",
        "FV",
        "A",
        "-",
        "/",
        " ",
        "2026",
        "26",
        "2025",
        "0417",
        "417",
        "1",
        "01",
        "20260417",
    ]
    pairs = [["".join(dice.choices(parts, k=dice.randint(1, 5))) for _ in "ab"] for _ in range(20_000)]
    pairs += [["INV-2026/0417", "RG-2026/417"], ["INV-2026/0417", "INV 417/26"], ["INV-2025/417", "INV-2026/417"]]
    asks = 'const c = require(process.argv[1]); console.log(JSON.stringify(JSON.parse(require("fs").readFileSync(0)).map((p) => c.nearly(...p))))'
    done = subprocess.run(
        ["node", "-e", asks, str(ROOT / "pages/check.js")],
        input=json.dumps(pairs),
        capture_output=True,
        text=True,
        timeout=60,
    )
    said, ours = json.loads(done.stdout), [rules.nearly(*pair) for pair in pairs]
    assert (
        [p for p, a, b in zip(pairs, said, ours) if a != b] == []
        and ours[-3:] == [True, True, False]
        and sum(ours) > 50
    )


def address(dice):
    raw = dice.randbytes(32)
    return StrKey.encode_contract(raw) if dice.random() < 0.3 else Keypair.from_raw_ed25519_seed(raw).public_key


def a_list(dice):
    def number():
        return "".join(dice.choices("ABCxyz0123456789-/. #\u00e4\u00df", k=dice.randint(1, 20))) + str(
            dice.randint(1, 999)
        )

    lines = [
        {
            "account": f"NL{dice.randint(10, 99)}BANK{dice.randint(0, 10**10 - 1):010}",
            "invoices": [number() for _ in range(dice.choice((1, 1, 1, 2, 5)))],
            "seq": dice.randint(1, 3),
            "cents": dice.choice((1, 99, dice.randint(1, 10**6), dice.randint(1, 10**13))),
            "address": address(dice),
        }
        for _ in range(dice.choice((1, 2, 3, 4, 5, 7, 8, 9, 50)))
    ]
    return {
        "company": {"id": dice.randbytes(8).hex(), "salt": dice.randbytes(32).hex()},
        "lines": lines,
        "token": address(dice),
    }


def by_the_server(case):
    salt, company = bytes.fromhex(case["company"]["salt"]), case["company"]["id"]
    payees = [rules.payee_hash(salt, company, line["account"]) for line in case["lines"]]
    keys = [[rules.payment_key(salt, company, x["account"], i) for i in x["invoices"]] for x in case["lines"]]
    token = scval.to_address(case["token"]).to_xdr_bytes()
    leaves = [
        merkle.leaf(
            k, x["seq"], p, x["cents"] * merkle.UNITS_PER_CENT, scval.to_address(x["address"]).to_xdr_bytes(), token
        )
        for x, k, p in zip(case["lines"], keys, payees)
    ]
    return {
        "root": merkle.root(leaves).hex(),
        "payees": [p.hex() for p in payees],
        "keys": [[k.hex() for k in ks] for ks in keys],
    }


def by_the_client(case):
    salt, company = bytes.fromhex(case["company"]["salt"]), case["company"]["id"]
    payees = [bankfile_client.payee_hash(salt, company, line["account"]) for line in case["lines"]]
    keys = [[bankfile_client.payment_key(salt, company, x["account"], i) for i in x["invoices"]] for x in case["lines"]]
    lines = [
        {"keys": k, "seq": x["seq"], "payee_hash": p, "amount": x["cents"] * merkle.UNITS_PER_CENT}
        for x, k, p in zip(case["lines"], keys, payees)
    ]
    root, _ = bankfile_client.seal(lines, {p: x["address"] for x, p in zip(case["lines"], payees)}, case["token"])
    return {"root": root.hex(), "payees": [p.hex() for p in payees], "keys": [[k.hex() for k in ks] for ks in keys]}


@pytest.fixture(scope="module")
def cases():
    dice = random.Random(28)
    return [a_list(dice) for _ in range(60)]


def test_the_client_makes_the_same_codes_as_the_server(cases):
    assert [by_the_client(case) for case in cases] == [by_the_server(case) for case in cases]


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_the_browser_makes_the_same_codes_as_the_server(cases):
    run = ["node", "-e", BROWSER, str(ROOT / "pages/check.js")]
    done = subprocess.run(run, input=json.dumps(cases), text=True, capture_output=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [by_the_server(case) for case in cases]
