// The guided demo. It plays the five people one after another through the server's normal requests.
// Signatures are made here, with keys kept in this browser, by the same code as on the normal pages (sign.js, check.js).
"use strict";
(async () => {
  const { send, approverKeys, approverSigns, registerKey, signPayload, Keypair } = Bankfile;
  const by = (id) => document.getElementById(id);
  const as = (name) => ({ "X-Demo-Person": name });
  const act = (step, body = {}) => send(`/demo/do/${step}`, body);
  const state = async () => (await fetch("/demo/state")).json();
  const money = (cents) => `${Math.floor(cents / 100)}.${String(cents % 100).padStart(2, "0")}`;
  const wait = (ms) => new Promise((next) => setTimeout(next, ms));

  // What happened so far, so that loading the page again continues. A new company starts empty.
  const company = by("demo").dataset.company, SLOT = "bankfile-demo";
  let memory = { company, done: [], tries: {} };
  try {
    const old = JSON.parse(localStorage.getItem(SLOT));
    if (old?.company === company) memory = old;
    else for (const name of ["ben", "carla"]) for (const end of ["", "-company"]) localStorage.removeItem(`bankfile-approver-key-${name}${end}`);
  } catch { /* nothing remembered */ }
  const save = () => { try { localStorage.setItem(SLOT, JSON.stringify(memory)); } catch { /* the demo goes on without it */ } };

  const site = by("demo").dataset.explorer; // empty in practice mode, which has no transactions to look at
  const explorer = (tx) => site && tx ? `${site}/tx/${tx}` : "";
  const approve = (name, purpose, subject) => approverSigns({ keys: approverKeys(name), address: memory[name], purpose, subject, headers: as(name) });

  // The supplier uses a fingerprint, face or screen lock where this browser offers it, else a test wallet in this page.
  const canTouch = () => touch && !memory.noTouch;
  const touch = !!site && window.isSecureContext
    && await (window.PublicKeyCredential?.isUserVerifyingPlatformAuthenticatorAvailable?.() ?? Promise.resolve(false)).catch(() => false);
  const walletCode = touch && import("/wallet/wallet.js");
  const supplierTouches = async (progress, tap) => {
    try {
      const { SupplierWallet, api } = await walletCode, { token } = await act("invite");
      const wallet = new SupplierWallet(await api(`/invite/${token}`), token);
      const address = await wallet.create();
      await tap("Steel Ltd turns on a backup", "Use your fingerprint, face or screen lock. Turning it on");
      await wallet.backUpWithKey(wallet.newKey());
      await tap("Steel Ltd agrees to be paid there", "Use your fingerprint, face or screen lock. Signing");
      await wallet.link();
      return ["Steel Ltd made a wallet with a fingerprint, face or screen lock, and signed. It installed nothing and the company paid the fees. A supplier prints the recovery key of the backup; this demo forgot it.",
        [["See the wallet", `${site}/contract/${address}`]]];
    } catch (error) {
      memory.noTouch = true; // the next press uses the test wallet, so nobody gets stuck here
      save();
      throw new Error(`${error.message} The next press uses a test wallet instead.`);
    }
  };
  const supplierSigns = async () => {
    const { token } = await act("invite"), key = Keypair.random();
    let tx = "";
    for (;;) {
      const request = await send(`/supplier/${token}/next`, { address: key.publicKey() });
      const answer = await send(`/supplier/${token}/signed`, { id: request.id, address: key.publicKey(), signature: await signPayload(key, request.payload) });
      tx = tx || answer.tx;
      if (answer.result === "done") return tx;
    }
  };

  // who, title, button, action. An action returns [what happened, [[link text, address], ...]], or null when the person said no.
  const steps = [
    { who: "ben", title: "Make a company with its own contract", button: "Make the company", slow: "Making it on Stellar testnet. About 30 seconds",
      async run(progress) {
        for (const name of ["ben", "carla"]) { memory[name] = memory[name] || await registerKey(approverKeys(name), as(name)); save(); }
        const watch = setInterval(async () => progress((await state()).progress || "Making it on Stellar testnet"), 2000);
        try { if (!(await state()).open) await act("open"); } finally { clearInterval(watch); }
        const { contract, progress: did } = await state();
        return [`${did} A new contract holds 10000.00 test euro. Ben and Carla are its approvers. Above 1000.00 a day both must agree.`.trim(),
          contract ? [["See the contract", `${site}/contract/${contract}`]] : []];
      } },
    { who: "ana", title: "Upload the bank file from the accounting system", button: "Ana uploads the file", slow: "Checking every line",
      async run() {
        memory.first = (await act("upload", { file: 1 })).file;
        return ["Three lines were read. All are held, because no supplier has given an address yet.", [["Look at the file", "/demo/files/bank-file-1.xml"]]];
      } },
    { who: "steel", title: "The supplier says where to pay",
      get button() { return canTouch() ? "Steel Ltd makes a wallet with a fingerprint or face" : "Steel Ltd signs with a test wallet"; },
      get slow() { return canTouch() ? "Use your fingerprint, face or screen lock. Making the wallet" : "The wallet accepts the token"; },
      get note() {
        return canTouch() ? "This browser offers a fingerprint, face or screen lock, so the demo uses it, three times. No app is needed."
          : "The demo uses a test wallet kept in this page, because no fingerprint, face or screen lock is in use here.";
      },
      get other() { return canTouch() && "Use a test wallet instead"; },
      async run(progress, tap) {
        if (canTouch()) return supplierTouches(progress, tap);
        return ["Steel Ltd opened its private link and signed. It has no account with us and needs none.", [["See the transaction", explorer(await supplierSigns())]]];
      } },
    { who: "ben", title: "An approver confirms the supplier", button: "Ben confirms Steel Ltd", slow: "Ben's browser is checking",
      async run() {
        const tx = await approve("ben", "link", "DE89370400440532013000");
        return tx && ["Two lines are ready, one of them for two invoices joined together. Unknown Srl stays held: nobody confirmed it.", [["See the transaction", explorer(tx)]]];
      } },
    { who: "ana", title: "Send the ready lines for approval", button: "Ana sends them for approval", slow: "Making the batch",
      async run() {
        memory.batch = (await act("batch", { file: memory.first })).batch;
        return ["1730.00 waits for two approvals. Ana cannot approve it.", []];
      } },
    { who: "ben", title: "First approval", button: "Ben checks and approves", slow: "Ben's browser asks the contract for every address",
      async run() {
        const tx = await approve("ben", "approve", memory.batch);
        return tx && ["Ben signed. It is above 1000.00, so nothing is paid yet.", [["See the transaction", explorer(tx)]]];
      } },
    { who: "carla", title: "Second approval, and payment", button: "Carla checks and approves", slow: "Carla's browser asks the contract for every address",
      async run(progress) {
        const tx = (await state()).files[0].batch.approved_by.includes("carla") ? "" : await approve("carla", "approve", memory.batch);
        if (tx === "" && !(await state()).files[0].batch.approved_by.includes("carla")) return null;
        progress("Approved. The server is paying");
        for (let tries = 0; tries < 90; tries++) {
          const { lines, batch } = (await state()).files[0];
          if (lines[0].state === "paid") return ["Steel Ltd is paid: 1730.00 for three invoices.", [["See the payment", lines[0].tx], ["Carla's approval", explorer(tx)]]];
          if (batch.problem && tries > 30) throw new Error(batch.problem);
          await wait(1000);
        }
        throw new Error("The payment is not confirmed yet. Press the button again in a minute.");
      } },
    { who: "ana", title: "Next week's file asks for a paid invoice again", button: "Ana uploads the next file", slow: "Checking every line",
      async run() {
        memory.second = (await act("upload", { file: 2 })).file;
        return ["Two lines are stopped. INV-2026-0417 was paid before, although it is written differently. INV-0422 was paid inside the joined line.",
          [["Look at the file", "/demo/files/bank-file-2.xml"]]];
      } },
    { who: "customer", title: "A customer pays the company's invoice", button: "Mill BV pays invoice 2026-0042", slow: "The customer's wallet is paying",
      async run() {
        const { tx, page } = await act("customer-pays");
        return ["Mill BV paid 480.00 and its wallet sent the invoice's payment reference along.", [["See the payment page", page], ["See the payment", tx]]];
      } },
    { who: "ana", title: "The bank statement goes back to the accounting system", button: "Ana makes the statement", slow: "Comparing with the contract's balance",
      async run() {
        const made = await act("statement");
        return [`The statement opens with ${money(made.opening)} and closes with ${money(made.closing)}, the same as the company holds. It names the paid suppliers, and the customer's 480.00 with its reference, so the accounting system can close both kinds of invoice.`, [["Download it (camt.053)", made.file]]];
      } },
  ];

  const refused = ({ refusal, tx }) => ({ ...refusal, tx });
  const tries = [
    { id: "pay-again", title: "Pay the same invoice again", what: "The server sends the paid line of 1250.00 a second time.", run: async () => refused(await act("pay-again")) },
    { id: "change-amount", title: "Change an amount after approval", what: "Two people approved 1250.00. The server asks to pay 12500.00.", run: async () => refused(await act("change-amount")) },
    { id: "swap-address", title: "Swap the supplier's address", what: "The server asks to pay Steel Ltd's money to itself, signed with the only key it has.", run: async () => refused(await act("swap-address")) },
    { id: "approve-twice", title: "Approve twice as one person", what: "1320.00 needs two people. Ben approves it, then approves it again in place of Carla.",
      async run() {
        const { batch } = (await state()).files[1];
        const id = batch?.state === "waiting" ? batch.id : (await act("batch", { file: memory.second })).batch;
        if (!batch?.approved_by.includes("ben") && !await approve("ben", "approve", id)) return null;
        return refused(await act("approve-twice", { batch: id }));
      } },
  ];

  // ---- drawing ----
  const make = (tag, text, className) => {
    const made = document.createElement(tag);
    if (text !== undefined) made.textContent = text;
    if (className) made.className = className;
    return made;
  };
  const outcome = ([text, links]) => {
    const line = make("p", text);
    for (const [label, address] of links.filter(([, address]) => address)) {
      const link = make("a", label);
      Object.assign(link, { href: address, target: "_blank", rel: "noopener" });
      line.append(" ", link);
    }
    return line;
  };
  const sentence = (text) => `${text[0].toUpperCase()}${text.slice(1).replace(/\.$/, "")}.`;
  const words = { ready: "Ready", held: "Held", refused: "Refused", batched: "Waiting for approval", sending: "Being paid", paid: "Paid" };
  const fileTable = ({ lines }) => {
    const box = make("div", undefined, "scroll"), table = make("table"), head = make("tr");
    head.append(make("th", "Supplier"), make("th", "Invoice"), make("th", "Amount", "number"), make("th", "State"));
    table.append(head, ...lines.map((line) => {
      const row = make("tr", undefined, line.state), what = make("td");
      what.append(make("span", words[line.state], "state"));
      if (line.state === "held") what.append(make("small", line.reason));
      row.append(make("td", line.name), make("td", line.reference), make("td", money(line.cents), "number"), what);
      return row;
    }));
    box.append(table);
    return box;
  };
  let running = false;
  /** Runs an action behind a button and shows how long it takes. */
  const press = (button, slow, action, done) => button.addEventListener("click", async () => {
    if (running) return; // this click answers `tap` below
    const label = button.textContent;
    let doing = slow, started = Date.now();
    running = true;
    const tick = () => { button.textContent = `${doing} (${Math.round((Date.now() - started) / 1000)} s)`; };
    let timer = setInterval(tick, 1000);
    /** Waits for one more press of the same button. Browsers ask for a fingerprint only right after a press. */
    const tap = (next, then) => new Promise((resolve) => {
      clearInterval(timer);
      button.textContent = next;
      button.disabled = false;
      button.addEventListener("click", () => {
        [doing, started, button.disabled] = [then, Date.now(), true];
        tick();
        timer = setInterval(tick, 1000);
        resolve();
      }, { once: true });
    });
    button.parentElement.querySelector(".error")?.remove();
    document.querySelectorAll("#demo button").forEach((b) => { b.disabled = true; });
    tick();
    try {
      const result = await action((text) => { doing = text; tick(); }, tap);
      if (result) { done(result); save(); await draw(true); return; }
      button.textContent = label;
    } catch (error) {
      button.textContent = label;
      const why = make("p", `${error.message} You can press the button again.`, "error");
      why.setAttribute("role", "alert");
      button.after(why);
    } finally {
      running = false;
      clearInterval(timer);
      document.querySelectorAll("#demo button").forEach((b) => { b.disabled = false; });
    }
  });
  const draw = async (moved) => {
    const now = memory.done.length, { files } = await state();
    const shown = now > steps.findIndex((s) => s.title.startsWith("Next week")) ? files[1] : files[0];
    by("steps").replaceChildren(...steps.map((step, i) => {
      const item = make("li", undefined, i < now ? "done" : i === now ? "now" : "");
      item.dataset.who = step.who;
      item.append(make("h2", step.title));
      if (i < now) item.append(outcome(memory.done[i]));
      if (i === now - 1 && shown && i > 0 && now < steps.length) item.append(fileTable(shown));
      if (i === now) {
        const button = make("button", step.button);
        press(button, step.slow, (progress, tap) => step.run(progress, tap), (result) => { memory.done.push(result); });
        if (step.note) item.append(make("p", step.note, "quiet"));
        item.append(button);
        if (step.other) {
          const other = make("button", step.other, "small");
          other.onclick = () => { memory.noTouch = true; save(); draw(); };
          item.append(" ", other);
        }
      }
      return item;
    }));
    document.querySelectorAll("#people li").forEach((li) => li.classList.toggle("now", li.dataset.who === steps[now]?.who));
    by("cheats").hidden = by("screens").hidden = now < steps.length;
    by("tries").replaceChildren(...tries.map((t) => {
      const box = make("div"), button = make("button", t.title), answer = memory.tries[t.id];
      box.append(make("p", t.what), button);
      if (answer) {
        const said = make("div", undefined, "refusal");
        said.append(make("strong", `Refused by the ${site ? "contract" : "practice ledger"}. ${answer.code ? `Error ${answer.code}, ` : ""}${answer.name}`),
          outcome([answer.tx ? `${sentence(answer.text)}` : `${sentence(answer.text)} It was refused in the check before sending, so there is no transaction.`,
            [["See the refused transaction", answer.tx]]]));
        box.append(said);
      }
      press(button, "Asking the contract", t.run, (result) => { memory.tries[t.id] = result; });
      return box;
    }));
    if (moved) (now < steps.length ? document.querySelector("#steps li.now") : Object.keys(memory.tries).length ? null : by("cheats"))
      ?.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  };
  draw(false);
})();
