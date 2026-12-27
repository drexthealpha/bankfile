// Signs in the browser with a demo key that never leaves it. Only addresses and signatures are sent to the server.
"use strict";
(() => {
  const { Keypair } = StellarSdk;
  const page = document.body.dataset;
  const by = (id) => document.getElementById(id);

  // ---- the demo key, kept in this browser only ----
  // Approvers have one key each. A supplier link has a key for the current address and one for a new address.
  // `company` is what this browser remembers of the company from earlier signatures. It never holds the secret itself.
  const stored = (name) => { try { return JSON.parse(localStorage.getItem(name)); } catch { return null; } };
  const keysOf = (slot) => ({
    all: () => stored(slot) || [],
    find(address) {
      const secret = this.all().find((s) => Keypair.fromSecret(s).publicKey() === address);
      return secret && Keypair.fromSecret(secret);
    },
    add(key) { localStorage.setItem(slot, JSON.stringify([...new Set([...this.all(), key.secret()])])); return key; },
    company: () => stored(`${slot}-company`) || {},
    remember: (known) => localStorage.setItem(`${slot}-company`, JSON.stringify(known)),
    forgetCompany: () => localStorage.removeItem(`${slot}-company`),
  });
  const approverKeys = (name) => keysOf(`bankfile-approver-key-${name}`);
  const mine = document.getElementById("enrol") ? keysOf("bankfile-supplier-key") : approverKeys(page.user);

  // ---- small helpers ----
  const base64 = (bytes) => btoa(String.fromCharCode(...bytes));
  const bytes = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
  const digest = async (data) => new Uint8Array(await crypto.subtle.digest("SHA-256", data));
  const send = async (url, body, headers = {}) => {
    const answer = await fetch(url, { method: "POST", body: JSON.stringify(body),
      headers: { "Content-Type": "application/json", "X-Csrf": page.csrf, ...headers } });
    const result = await answer.json().catch(() => ({ problem: "The server gave no clear answer. Load the page again." }));
    if (!answer.ok) throw Object.assign(new Error(result.problem || "This was not accepted."), { refusal: result.refusal });
    return result;
  };
  const signPayload = async (key, payload) => base64(key.sign(await digest(bytes(payload))));

  // ---- showing what is signed ----
  const titles = {
    approve: "Approve these payments", repeat: "Allow paying this invoice again", cancel: "Cancel this batch",
    pause: "Stop all payments", resume: "Agree to start payments again", link: "Link this supplier to this address",
    request_change: "Change this supplier's address", cancel_change: "Stop this address change",
    approver_request: "Agree to change who may approve", approver_cancel: "Stop this change of approvers", approver_apply: "Become an approver",
  };

  const element = (tag, text, className) => {
    const made = document.createElement(tag);
    if (text !== undefined) made.textContent = text;
    if (className) made.className = className;
    return made;
  };
  const cents = (value) => `${Math.floor(value / 100)}.${String(value % 100).padStart(2, "0")}`;
  const lineTable = (lines) => {
    const table = element("table"), head = element("tr");
    head.append(...["Supplier", "Invoice"].map((t) => element("th", t)), element("th", "Amount", "number"), element("th", "Paid at address"));
    table.append(head, ...lines.map((line) => {
      const row = element("tr"), who = element("td", line.name), invoice = element("td", line.invoices.join(" and "));
      who.append(element("br"), element("span", line.account, "quiet"));
      if (line.seq > 1) invoice.append(element("br"), element("span", `payment ${line.seq} of this invoice`, "error"));
      row.append(who, invoice, element("td", cents(line.cents), "number"), element("td", line.address || "no address", "address"));
      return row;
    }));
    return table;
  };
  /** Shows the dialog. Resolves to true when the person presses Sign. */
  const confirmed = ({ title = "Check what you sign", note = "This was read from the request itself, in your browser.", lines = [], facts }) =>
    new Promise((resolve) => {
      const dialog = by("sign"), yes = by("sign-yes"), no = by("sign-no");
      dialog.querySelector("h2").textContent = title;
      dialog.querySelector(".note").textContent = note;
      dialog.querySelector(".error").textContent = "";
      dialog.querySelector(".scroll").replaceChildren(...(lines.length ? [lineTable(lines)] : []));
      dialog.querySelector("dl").replaceChildren(...facts.flatMap(([label, value]) => [element("dt", label), element("dd", value)]));
      yes.hidden = false;
      no.textContent = "Do not sign";
      const close = (answer) => { dialog.close(); resolve(answer); };
      yes.onclick = () => close(true);
      no.onclick = dialog.oncancel = () => close(false);
      dialog.showModal();
      dialog.scrollTop = 0;
    });
  const checkedNote = (result) => {
    if (!result.onNetwork) return "Your browser worked out the codes itself. Practice mode has no network, so the addresses were not checked.";
    return result.lines.length ? "Your browser worked out the batch code from this list and asked the contract for every address. Everything matches."
      : "Your browser worked out the codes itself and checked them with the contract.";
  };

  /** An approver signs. Nothing the server says is believed: see check.js. Resolves to the transaction, or "" if refused. */
  const approverSigns = async ({ keys, address, purpose, subject = "", headers }) => {
    const key = keys.find(address); // a demo key; without one the person's own wallet signs
    if (!key && page.practice) throw new Error("Your approval key is not in this browser. Use your backup file on the Payments page.");
    const request = await send("/sign/begin", { purpose, subject: String(subject) }, headers);
    const result = await BankfileCheck.check({ request, purpose, me: address, known: keys.company() });
    if (!await confirmed({ title: titles[purpose], note: `${request.notice} ${checkedNote(result)}`.trim(), ...result })) return "";
    keys.remember(result.known);
    return (await send("/sign/finish", { id: request.id, signature: await (key ? signPayload(key, request.payload) : BankfileWallet.sign(request.payload, address)) }, headers)).tx;
  };
  const registerKey = async (keys, headers) => {
    const key = keys.add(keys.all().length ? Keypair.fromSecret(keys.all()[0]) : Keypair.random());
    keys.forgetCompany();
    const text = new TextEncoder().encode(`bankfile approval key ${key.publicKey()} ${page.csrf}`);
    await send("/me/key", { address: key.publicKey(), signature: base64(key.sign(await digest(text))) }, headers);
    return key.publicKey();
  };
  const fail = (error) => {
    const dialog = by("sign");
    dialog.querySelector("h2").textContent = "Not signed";
    dialog.querySelector(".note").textContent = "";
    dialog.querySelector(".scroll").replaceChildren();
    dialog.querySelector("dl").replaceChildren();
    dialog.querySelector(".error").textContent = error.message;
    by("sign-yes").hidden = true;
    by("sign-no").textContent = "Close";
    by("sign-no").onclick = () => location.reload();
    if (!dialog.open) dialog.showModal();
  };
  const click = (button, action) => button && button.addEventListener("click", async () => {
    const text = button.textContent;
    button.disabled = true;
    button.textContent = "Please wait...";
    try { await action(); } catch (error) { fail(error); }
    button.disabled = false;
    button.textContent = text;
  });

  window.Bankfile = { send, bytes, approverKeys, approverSigns, registerKey, signPayload, confirmed, click, mine, Keypair };

  // ---- approvers ----
  document.querySelectorAll("[data-sign]").forEach((button) => click(button, async () => {
    const { sign: purpose, subject } = button.dataset;
    if (await approverSigns({ keys: mine, address: page.address, purpose, subject })) location.reload();
  }));
  click(by("make-key"), async () => { await registerKey(mine); location.reload(); });
  click(by("use-wallet"), async () => { await send("/me/key", await BankfileWallet.prove(by("use-wallet").dataset.words)); location.reload(); });
  if (by("save-key")) by("save-key").onclick = () => {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([JSON.stringify({ warning: "Demo keys for testnet only", keys: mine.all(), company: mine.company() })]));
    link.download = "demo-key-backup.json";
    link.click();
  };
  if (by("load-key")) by("load-key").onchange = async (event) => {
    try {
      const backup = JSON.parse(await event.target.files[0].text());
      backup.keys.forEach((s) => mine.add(Keypair.fromSecret(s)));
      if (backup.company) mine.remember(backup.company);
      location.reload();
    }
    catch { fail(new Error("This is not a backup file from this page.")); }
  };
})();
