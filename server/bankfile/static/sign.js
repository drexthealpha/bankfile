// Signs in the browser with a demo key that never leaves it. Only addresses and signatures are sent to the server.
"use strict";
(() => {
  const { Keypair, xdr, StrKey } = StellarSdk;
  const page = document.body.dataset;
  const enrol = document.getElementById("enrol");
  const by = (id) => document.getElementById(id);

  // ---- the demo key, kept in this browser only ----
  // Approvers have one key each. A supplier link has a key for the current address and one for a new address.
  const slot = enrol ? "bankfile-supplier-key" : `bankfile-approver-key-${page.user}`;
  const readKeys = () => { try { return JSON.parse(localStorage.getItem(slot)) || []; } catch { return []; } };
  const keyFor = (address) => {
    const secret = readKeys().find((s) => Keypair.fromSecret(s).publicKey() === address);
    return secret && Keypair.fromSecret(secret);
  };
  const addKey = (key) => { localStorage.setItem(slot, JSON.stringify([...new Set([...readKeys(), key.secret()])])); return key; };

  // ---- small helpers ----
  const base64 = (bytes) => btoa(String.fromCharCode(...bytes));
  const bytes = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
  const digest = async (data) => new Uint8Array(await crypto.subtle.digest("SHA-256", data));
  const send = async (url, body) => {
    const answer = await fetch(url, { method: "POST", body: JSON.stringify(body),
      headers: { "Content-Type": "application/json", "X-Csrf": page.csrf } });
    const result = await answer.json().catch(() => ({ problem: "The server gave no clear answer. Load the page again." }));
    if (!answer.ok) throw new Error(result.problem || "This was not accepted.");
    return result;
  };
  const signPayload = async (key, payload) => base64(key.sign(await digest(bytes(payload))));

  // ---- showing what is signed, read from the bytes themselves ----
  const names = {
    approve: ["Approve a batch of payments", ["Batch code", "Total", "Lines", "Ends", "Your address"]],
    approve_repeat: ["Allow paying an invoice again", ["Invoice code", "Payment number", "Amount", "Supplier code", "Your address"]],
    cancel: ["Cancel a batch", ["Batch code", "Your address"]],
    pause: ["Stop all payments", ["Your address"]],
    resume: ["Agree to start payments again", ["Your address"]],
    link_payee: ["Link a supplier to an address", ["Supplier code", "Paid at address", "Approver"]],
    request_change: ["Change a supplier's address", ["Supplier code", "New address", "Asked by"]],
    cancel_change: ["Stop an address change", ["Supplier code", "Your address"]],
  };
  const TESTNET = "cee0302d59844d32bdca915c8203dd44b33fbb7edc19051ea37abedf28ecd472";
  const plain = (value) => JSON.parse(JSON.stringify(value));
  const show = (label, value) => {
    const text = String(Object.values(value)[0]);
    if (label === "Total" || label === "Amount") {
      const units = text.padStart(8, "0");
      return `${units.slice(0, -7)}.${units.slice(-7).replace(/0{1,5}$/, "")}`;
    }
    return label === "Ends" ? new Date(Number(text) * 1000).toLocaleString() : text;
  };
  const describe = (request) => {
    if (request.practice) {
      const p = JSON.parse(new TextDecoder().decode(bytes(request.payload)));
      return [["Practice request", p.action], ...Object.entries(p.args).map(([k, v]) => [k, k === "total" || k === "cents" ? (v / 100).toFixed(2) : v])];
    }
    const stop = () => { throw new Error("This request is not what it says it is. Do not sign it."); };
    if (request.purpose === "accept_token") {
      const body = plain(xdr.TransactionSignaturePayload.fromXDR(request.payload, "base64"));
      const operations = body.tagged_transaction.tx.operations, token = operations[0].body.change_trust?.line.credit_alphanum4;
      if (body.network_id !== TESTNET || operations.length !== 1 || !token) stop();
      return [["Request", "Accept a test token in your wallet"], ["Token", token.asset_code], ["Made by", token.issuer]];
    }
    const image = Object.values(plain(xdr.HashIdPreimage.fromXDR(request.payload, "base64")))[0];
    const call = image.invocation.function.contract_fn;
    const [title, labels] = names[call?.function_name] || [];
    if (image.network_id !== TESTNET || !title || image.invocation.sub_invocations.length) stop();
    return [["Request", title], ...call.args.map((a, i) => [labels[i], show(labels[i], a)]), ["Contract", call.contract_address]];
  };
  const confirmed = (request) => new Promise((resolve) => {
    const dialog = by("sign"), list = dialog.querySelector("dl");
    dialog.querySelector(".error").textContent = "";
    list.replaceChildren(...describe(request).flatMap(([label, value]) => {
      const dt = document.createElement("dt"), dd = document.createElement("dd");
      dt.textContent = label; dd.textContent = value;
      return [dt, dd];
    }));
    const close = (answer) => { dialog.close(); resolve(answer); };
    by("sign-yes").onclick = () => close(true);
    by("sign-no").onclick = dialog.oncancel = () => close(false);
    dialog.showModal();
  });
  const fail = (error) => {
    const dialog = by("sign");
    dialog.querySelector("dl").replaceChildren();
    dialog.querySelector(".error").textContent = error.message;
    by("sign-yes").hidden = true;
    by("sign-no").textContent = "Close";
    by("sign-no").onclick = () => location.reload();
    if (!dialog.open) dialog.showModal();
  };
  const click = (element, action) => element && element.addEventListener("click", async () => {
    const text = element.textContent;
    element.disabled = true;
    element.textContent = "Please wait...";
    try { await action(element); } catch (error) { fail(error); }
    element.disabled = false;
    element.textContent = text;
  });

  // ---- approvers ----
  document.querySelectorAll("[data-sign]").forEach((button) => click(button, async () => {
    const key = keyFor(page.address);
    if (!key) throw new Error("Your approval key is not in this browser. Use your backup file on the Payments page.");
    const request = await send("/sign/begin", { purpose: button.dataset.sign, subject: button.dataset.subject || "" });
    if (!await confirmed(request)) return;
    await send("/sign/finish", { id: request.id, signature: await signPayload(key, request.payload) });
    location.reload();
  }));
  click(by("make-key"), async () => {
    const key = addKey(readKeys().length ? Keypair.fromSecret(readKeys()[0]) : Keypair.random());
    const text = new TextEncoder().encode(`bankfile approval key ${key.publicKey()} ${page.csrf}`);
    await send("/me/key", { address: key.publicKey(), signature: base64(key.sign(await digest(text))) });
    location.reload();
  });
  if (by("save-key")) by("save-key").onclick = () => {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([JSON.stringify({ warning: "Demo keys for testnet only", keys: readKeys() })]));
    link.download = "demo-key-backup.json";
    link.click();
  };
  if (by("load-key")) by("load-key").onchange = async (event) => {
    try { JSON.parse(await event.target.files[0].text()).keys.forEach((s) => addKey(Keypair.fromSecret(s))); location.reload(); }
    catch { fail(new Error("This is not a backup file from this page.")); }
  };

  // ---- suppliers ----
  if (!enrol) return;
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
      const key = keyFor(request.address);
      if (!key) return say("The old wallet is not in this browser, so it cannot sign here.");
      if (!await confirmed(request)) return say("Not signed. Nothing was changed.");
      say("Sending...");
      const signature = await signPayload(key, request.payload);
      const answer = await send(`${url}signed`, { id: request.id, address: request.address, signature });
      if (answer.result === "done") return finished();
      say("Your wallet now accepts the token. One more signature shows that the address is yours.");
    }
  };
  click(by("demo-wallet"), async () => { choose(addKey(Keypair.random()).publicKey()); by("save-key").hidden = false; });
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
