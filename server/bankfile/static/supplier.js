// The page behind a supplier's private link: a fingerprint wallet, or a Stellar wallet the supplier already has.
"use strict";
(() => {
  const { send, bytes, signPayload, confirmed, click, mine, Keypair } = Bankfile;
  const { xdr, StrKey } = StellarSdk;
  const enrol = document.getElementById("enrol");
  const by = (id) => document.getElementById(id);

  // ---- what the supplier signs ----
  // A supplier signs for itself: what it signs is read from the bytes and shown.
  const describe = (request) => {
    const stop = () => { throw new Error("This request is not what it says it is. Do not sign it."); };
    if (request.practice) {
      const p = JSON.parse(new TextDecoder().decode(bytes(request.payload)));
      return [["Practice request", p.action], ...Object.entries(p.args)];
    }
    if (request.purpose === "accept_token") {
      const body = plain(xdr.TransactionSignaturePayload.fromXDR(request.payload, "base64"));
      const operations = body.tagged_transaction.tx.operations, token = operations[0].body.change_trust?.line.credit_alphanum4;
      if (body.network_id !== BankfileCheck.NETWORK_ID || operations.length !== 1 || !token) stop();
      return [["Request", "Accept a test token in your wallet"], ["Token", token.asset_code], ["Made by", token.issuer]];
    }
    const image = Object.values(plain(xdr.HashIdPreimage.fromXDR(request.payload, "base64")))[0];
    const call = image.invocation.function.contract_fn;
    const [title, labels] = supplierCalls[call?.function_name] || [];
    if (image.network_id !== BankfileCheck.NETWORK_ID || !title || image.invocation.sub_invocations.length) stop();
    return [["Request", title], ...call.args.map((a, i) => [labels[i], String(Object.values(a)[0])]), ["Contract", call.contract_address]];
  };
  const plain = (value) => JSON.parse(JSON.stringify(value));
  const supplierCalls = {
    link_payee: ["Receive this company's payments", ["Supplier code", "Paid at address", "Approver"]],
    request_change: ["Change where you are paid", ["Supplier code", "New address", "Asked by"]],
  };

  // ---- the two ways ----
  by("own-wallet").onclick = () => { by("own").hidden = false; by("own").scrollIntoView(); };
  const link = by("fingerprint");
  if (link && !(window.isSecureContext && window.PublicKeyCredential)) {
    link.hidden = true;
    by("no-fingerprint").hidden = false;
  }

  const url = `/supplier/${enrol.dataset.token}/`;
  let address = "", request;
  const say = (text) => { by("progress").textContent = text; };
  const choose = (value) => { address = value; by("address").textContent = value; by("supplier-sign").disabled = false; };
  const finished = () => {
    by("supplier-sign").disabled = true;
    say("Done. You signed. The company now checks your address, usually by calling you. You can close this page.");
  };
  const steps = async () => {
    for (;;) {
      request = await send(`${url}next`, { address });
      if (request.change && by("lost-section")) by("lost-section").hidden = false;
      if (request.address.startsWith("C")) {
        by("outside").hidden = false;
        by("entry").value = request.entry;
        return say("Waiting for the signed request from your contract wallet.");
      }
      const key = mine.find(request.address);
      if (!key) return say("The old wallet is not in this browser, so it cannot sign here.");
      if (!await confirmed({ facts: describe(request) })) return say("Not signed. Nothing was changed.");
      say("Sending...");
      const signature = await signPayload(key, request.payload);
      const answer = await send(`${url}signed`, { id: request.id, address: request.address, signature });
      if (answer.result === "done") return finished();
      say("Your wallet now accepts the token. One more signature shows that the address is yours.");
    }
  };
  click(by("demo-wallet"), async () => { choose(mine.add(Keypair.random()).publicKey()); by("save-key").hidden = false; });
  click(by("use-contract"), async () => {
    const value = by("contract-address").value.trim();
    if (!StrKey.isValidContract(value)) throw new Error("This is not a contract address. Never paste a secret key.");
    choose(value);
  });
  click(by("supplier-sign"), steps);
  click(by("send-entry"), async () => {
    await send(`${url}signed`, { id: request.id, address: request.address, signature: btoa(by("signed-entry").value.trim()) });
    by("outside").hidden = true;
    finished();
  });
  click(by("lost"), async () => { await send(`${url}lost`, {}); finished(); });
})();
