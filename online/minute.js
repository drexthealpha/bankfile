// The first minute: one payment of a customer pays you and five companies below you, on Stellar's test network.
// It needs no server. Only you have a contract (contract/INTERFACE.md), and the others have a wallet. All keys are made
// here and forgotten.
"use strict";
(() => {
  const { Account, Address, Asset, Keypair, Networks, Operation, StrKey, TransactionBuilder, authorizeEntry, nativeToScVal, rpc, scValToNative } = StellarSdk;
  const NET = Networks.TESTNET, EXPLORER = "https://stellar.expert/explorer/testnet/tx/", LUMEN = 10000000n;
  const MOST = 5000; // test lumens. The customer gets 10000 from the test network
  const CODE = "da832a32d345d4f58f41cd740481b899aa53dbdd1e2a7bf4e1a550e204ea6fc4"; // contract/wasm/bankfile.wasm
  const RELAY = "CCYNGJFNHY2U6O23AZNCIMFFGMCYZC46RO77V3W53NB3YRPAKRIXDR22"; // server/bankfile/ledger/network.json
  const INVOICE = 42; // its number is a part of the address that your customer pays to
  const COIN = Asset.native().contractId(NET), server = new rpc.Server("https://soroban-testnet.stellar.org");

  // ---- values as the contract wants them ----
  const bytes = (value) => nativeToScVal(value, { type: "bytes" }), address = (value) => new Address(value).toScVal();
  const whole = (value, type = "i128") => nativeToScVal(value, { type });
  const fields = (value, types) => nativeToScVal(value, { type: Object.fromEntries(Object.entries(types).map(([name, type]) => [name, ["symbol", type]])) });
  const person = ({ wallet, page }) => fields({ address: wallet.publicKey(), page: page.publicKey() }, { address: "address", page: "address" });
  const lineOf = ({ amount, key, payee }) => fields({ amount, due: 0, keys: [key], payee_hash: payee, proof: [], seq: 1 },
    { amount: "i128", due: "u64", keys: "bytes", payee_hash: "bytes", proof: "bytes", seq: "u32" });
  const unhex = (text) => Uint8Array.from(text.match(/../g), (two) => parseInt(two, 16));
  const chance = () => crypto.getRandomValues(new Uint8Array(32));
  const join = (...parts) => Uint8Array.from(parts.flatMap((part) => [...part]));
  const number = (value, size) => Uint8Array.from({ length: size }, (_, i) => Number((BigInt(value) >> BigInt(8 * (size - 1 - i))) & 255n));
  /** The code of a list of one bill, which an approver signs: INTERFACE.md, "Batch root". */
  const codeOf = async ({ amount, key, payee, supplier }) => new Uint8Array(await crypto.subtle.digest("SHA-256", join([0], number(1, 4), key,
    number(1, 4), payee, number(amount, 16), number(0, 8), address(supplier.publicKey()).toXDR(), address(COIN).toXDR())));

  // ---- the network ----
  /** The public server of the test network is sometimes too busy for a moment. */
  const patient = async (ask, times = 8) => {
    try { return await ask(); } catch (error) {
      if (times === 1) throw new Error("The test network is too busy now.", { cause: error });
      await new Promise((next) => setTimeout(next, 600 + 900 * Math.random()));
      return patient(ask, times - 1);
    }
  };
  const call = (contract, name, ...args) => (auth) => [Operation.invokeContractFunction({ contract, function: name, args, auth })];
  const simulate = async (transaction) => {
    const answer = await patient(() => server.simulateTransaction(transaction));
    if (answer.error) throw new Error(answer.error.split("\n")[0]);
    return answer;
  };
  const draft = (who, sequence, operations) => operations.reduce((all, one) => all.addOperation(one),
    new TransactionBuilder(new Account(who, sequence), { fee: "10000", networkPassphrase: NET })).setTimeout(60).build();
  /** Sends the operations that `make` gives, from the account of `from`. `page`: a second key that must agree. */
  const send = async (from, make, { page, simple } = {}) => {
    const sequence = (await patient(() => server.getAccount(from.publicKey()))).sequenceNumber();
    let transaction = draft(from.publicKey(), sequence, make());
    if (!simple) {
      let answer = await simulate(transaction);
      if (page) { // the page signs its own entry, and the contract is asked again with that signature
        const sign = (entry) => JSON.stringify(entry.credentials).includes(page.publicKey()) ? authorizeEntry(entry, page, answer.latestLedger + 60, NET) : entry;
        transaction = draft(from.publicKey(), sequence, make(await Promise.all(answer.result.auth.map(sign))));
        answer = await simulate(transaction);
      }
      transaction = rpc.assembleTransaction(transaction, answer).build();
    }
    transaction.sign(from);
    const { hash, status } = await patient(async () => {
      const sent = await server.sendTransaction(transaction); // the same transaction again is harmless: it counts once
      if (sent.status === "TRY_AGAIN_LATER") throw new Error("busy");
      return sent;
    });
    for (let i = 0; status !== "ERROR" && i < 90; i++) {
      await new Promise((next) => setTimeout(next, 500));
      const end = await patient(() => server.getTransaction(hash));
      if (end.status === "SUCCESS") return { hash, value: end.returnValue };
      if (end.status === "FAILED") break;
    }
    throw new Error("The test network did not take a payment.");
  };
  const view = async (contract, name, ...args) =>
    scValToNative((await simulate(draft(Keypair.random().publicKey(), "0", call(contract, name, ...args)()))).result.retval);
  const held = (who) => view(COIN, "balance", address(who));

  // ---- the companies ----
  /** You, with a contract, and Steel Ltd, which is let in. The four companies below it have a wallet and nothing else. */
  const prepare = async () => {
    const people = () => ({ wallet: Keypair.random(), page: Keypair.random() });
    const bank = Keypair.random(), you = { ana: people(), ben: people(), supplier: Keypair.random(), payee: chance(), key: chance() };
    const below = Array.from({ length: 4 }, () => Keypair.random());
    await Promise.all([bank, you.ana.wallet].map((who) => patient(() => server.fundAddress(who.publicKey()))));
    const settings = [nativeToScVal([person(you.ana), person(you.ben)]), address(COIN), whole(BigInt(MOST) * LUMEN), whole(60, "u64"), whole(86400, "u64")];
    const [made] = await Promise.all([
      send(you.ana.wallet, (auth) => [Operation.createCustomContract({
        address: new Address(you.ana.wallet.publicKey()), wasmHash: unhex(CODE), salt: chance(), constructorArgs: settings, auth,
      })]),
      send(bank, () => [you.ana.page, you.ben.wallet, you.ben.page, you.supplier, ...below].map((who) =>
        Operation.createAccount({ destination: who.publicKey(), startingBalance: "20" })), { simple: true }),
    ]);
    you.contract = scValToNative(made.value);
    const allow = (who) => send(who.wallet, call(you.contract, "allow_set_aside", bytes(you.payee), whole(BigInt(MOST) * LUMEN), address(who.wallet.publicKey())), { page: who.page });
    const code = Keypair.random(), to = address(you.supplier.publicKey());
    await Promise.all([allow(you.ana),
      send(you.ben.wallet, call(you.contract, "vouch", bytes(you.payee), bytes(code.rawPublicKey()), address(you.ben.wallet.publicKey())), { page: you.ben.page })]);
    const said = code.sign(join(address(you.contract).toXDR(), you.payee, to.toXDR()));
    await Promise.all([allow(you.ben), send(you.supplier, call(you.contract, "link_payee", bytes(you.payee), to, bytes(said)))]);
    return { bank, you, below };
  };

  // ---- the page ----
  const at = (id) => document.getElementById(id), show = (amount) => String(Number(amount) / Number(LUMEN));
  const say = (text, hash) => {
    const line = at("minute-steps").appendChild(document.createElement("li"));
    line.textContent = `${text} `;
    if (hash) line.appendChild(Object.assign(document.createElement("a"), { href: EXPLORER + hash, textContent: "See it", target: "_blank", rel: "noreferrer" }));
  };
  /** What you keep and what each of the five gets, in test lumens. All of it together is your customer's invoice. */
  const sharesOf = (bill) => {
    const parts = [bill * 5n / 8n, bill / 2n, bill * 5n / 16n, bill / 4n]; // what each company below Steel Ltd gets passed on
    return { parts, gets: [bill / 4n, ...[bill, ...parts].map((part, i) => part - (parts[i] ?? 0n))] };
  };
  /** One approver signs the bill. It is paid within a day or not at all. */
  const approve = ({ ana, contract, root, amount }) => send(ana.wallet, call(contract, "approve", bytes(root), whole(amount), whole(1, "u32"),
    whole(Math.floor(Date.now() / 1000) + 86400, "u64"), address(ana.wallet.publicKey()), nativeToScVal([])), { page: ana.page });
  /** A part of the bill is for `to`, and waits for the customer's money. */
  const give = (you, to, amount) => send(you.supplier, call(you.contract, "assign_waiting", bytes(you.root), lineOf(you), address(to), whole(amount)));
  /** The customer pays the invoice, and the contract pays the whole bill from it, in one transaction. */
  const collect = (customer, you, invoice) => {
    const list = nativeToScVal([fields({ batch: you.root, company: you.contract, lines: [lineOf(you)] }, { batch: "bytes", company: "address", lines: null })]);
    const to = StrKey.encodeMuxedContract(join(StrKey.decodeContract(you.contract), number(INVOICE, 8))); // the address of this one invoice
    return send(customer, call(RELAY, "collect", address(customer.publicKey()), address(COIN), address(to), whole(invoice), list));
  };
  const play = async (ready) => {
    const bill = BigInt(at("minute-amount").value) * LUMEN, { parts, gets } = sharesOf(bill), { bank, you, below } = await ready;
    you.amount = bill;
    you.root = await codeOf(you);
    const approved = await approve(you);
    say(`You approved a bill of ${show(bill)} from Steel Ltd. You do not have the money yet.`, approved.hash);
    const [ore, mine, power, cable] = below, keys = nativeToScVal([you.key], { type: "bytes" });
    const first = await give(you, ore.publicKey(), parts[0]);
    say(`Steel Ltd paid Ore Ltd with ${show(parts[0])} of your bill. That part waits for your customer.`, first.hash);
    const names = ["Ore Ltd", "Mine Co", "Power Co", "Cable Ltd"];
    for (const [i, [from, to]] of [[ore, mine], [mine, power], [power, cable]].entries()) {
      const passed = await send(from, call(you.contract, "pass_on", keys, address(from.publicKey()), address(to.publicKey()), whole(parts[i + 1])));
      say(`${names[i]} paid ${names[i + 1]} with ${show(parts[i + 1])} of its part.`, passed.hash);
    }
    const everybody = [you.contract, ...[you.supplier, ...below].map((who) => who.publicKey())];
    const invoice = bill + gets[0], before = await Promise.all(everybody.map(held));
    const done = await collect(bank, you, invoice);
    const got = (await Promise.all(everybody.map(held))).map((now, i) => now - before[i]);
    got.forEach((amount, i) => { at("minute-paid").children[i].querySelector("output").textContent = `+${show(amount)}`; });
    if (got.some((amount, i) => amount !== gets[i])) throw new Error("The ledger shows other amounts than the bill.");
    say(`Your customer paid its invoice of ${show(invoice)}. That one payment paid you and all five companies below you. Only you have a contract.`, done.hash);
    at("minute-again").hidden = false;
    at("minute-again").onclick = async () => {
      at("minute-again").hidden = true;
      const again = await view(you.contract, "pay", bytes(you.root), nativeToScVal([lineOf(you)])).then(() => "", (error) => error.message);
      say(again.includes("#21") ? "Refused. The contract answered AlreadyPaid (error 21): a bill is paid once." : `The contract answered: ${again || "yes"}.`);
    };
  };
  /** Money that is locked right now, in a company that was made before: it shows the lock also when no new one can be made. */
  const LOCK = {
    contract: "CB62ONZ2IQ6ITAIR2YO57M23LNLPP4KQJP2CEKT7F4HPFLG5NPDU446K",
    bill: "ae13b91e11e401b08388938e36c04224864c209a0cd460a73b2a2593fb3e682d",
    root: "b25f992f99532e1883925abc661cb4bd442f18ff5ac0f838a7771f3844813567", // of a payment of 1100 that two approvers signed
    out: { amount: 1100n * LUMEN, key: unhex("f98d7c3286fbb2b4390d3a75112b833124f6f80f49fca5bde951b45093c65d43"), payee: unhex("8bb57a51cd6c6c6629ed2da939cd6c5ee0d1b1ca194a05637aa60915b5a8709b") },
  };
  const standing = async () => {
    const bill = await view(LOCK.contract, "set_aside", bytes(unhex(LOCK.bill)));
    if (!bill?.locked) return;
    const sum = bill.parts.reduce((all, { amount }) => all + amount, 0n);
    const day = new Date(Number(bill.due) * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
    at("lock-says").textContent = `The contract of another test company holds ${show(sum)} for ${bill.parts.length} companies until ${day}. Two of its approvers signed a payment that needs this money.`;
    at("lock").hidden = false;
    at("lock-take").onclick = async () => {
      at("lock-answer").textContent = "Asking the contract.";
      const said = await view(LOCK.contract, "pay", bytes(unhex(LOCK.root)), nativeToScVal([lineOf(LOCK.out)])).then(() => "yes", (error) => error.message);
      at("lock-answer").textContent = said.includes("#36") ? "Refused. The contract answered NotCovered (error 36): that money is for the three companies, and their buyer cannot take it back." : `The contract answered: ${said}.`;
    };
  };

  // ---- your own team: a link that your client opens on any device ----
  const hex = (value) => [...value].map((one) => one.toString(16).padStart(2, "0")).join("");
  /** What is wrong with the list, in words, or nothing. */
  const wrong = (people, bill, keep) => {
    if (!people.length || keep < 1) return "Give at least one person and yourself an amount.";
    if (people.some(({ to }) => to && !StrKey.isValidEd25519PublicKey(to))) return "An address is not a Stellar address. It starts with G.";
    if (new Set(people.map(({ to }, i) => to || i)).size < people.length) return "Two people have the same address.";
    return people.some(({ amount }) => amount * 20n < bill) ? "Nobody can get less than a twentieth of the whole." : "";
  };
  const ownList = () => {
    const people = [...at("own-people").children].map((row) => [...row.querySelectorAll("input")].map(({ value }) => value.trim()))
      .map(([name, amount, to]) => ({ name, to, amount: BigInt(amount || 0) * LUMEN })).filter(({ amount }) => amount > 0n);
    const bill = people.reduce((all, { amount }) => all + amount, 0n), keep = Number(at("own-keep").value);
    return { people, bill, keep, no: wrong(people, bill, keep) };
  };
  const makeLink = async (ready, { people, bill, keep }) => {
    const { you, below } = await ready;
    await Promise.all(people.filter(({ to }) => to).map(({ to }) => held(to).catch(() => patient(() => server.fundAddress(to))))); // an address that is new gets an account
    you.amount = bill;
    you.root = await codeOf(you);
    await approve(you);
    for (const [i, one] of people.entries()) {
      one.to ||= below[i].publicKey();
      at("own-state").textContent = `The contract writes down ${one.name}, ${i + 1} of ${people.length}.`;
      await give(you, one.to, one.amount);
    }
    const data = { contract: you.contract, root: hex(you.root), key: hex(you.key), payee: hex(you.payee), keep, names: Object.fromEntries(people.map(({ to, name }) => [to, name])) };
    return `${location.href.split("#")[0]}#pay=${encodeURIComponent(JSON.stringify(data))}`;
  };
  /** The client's side. Who gets how much comes from the contract. Only the names and what the sender keeps come from the link. */
  const openInvoice = async () => {
    at("loading").classList.add("paying");
    at("pay").hidden = false;
    const { contract, keep, names, ...codes } = JSON.parse(decodeURIComponent(location.hash.slice(5)));
    const [root, key, payee] = [codes.root, codes.key, codes.payee].map(unhex);
    const parts = (await view(contract, "set_aside", bytes(key)))?.parts ?? [];
    if (!parts.length) { at("pay-state").textContent = "This invoice is paid already. Nobody can pay it twice."; return; }
    const bill = parts.reduce((all, { amount }) => all + amount, 0n), invoice = bill + BigInt(keep) * LUMEN;
    const rows = [...parts.map(({ to, amount }) => ({ to, amount, name: names[to] ?? to })), { to: contract, amount: invoice - bill, name: "Who sent you this link" }];
    at("pay-sum").textContent = `Invoice of ${show(invoice)} test lumens`;
    at("pay-people").replaceChildren(...rows.map(({ name, amount }) => Object.assign(document.createElement("li"), { textContent: `${name}: ${show(amount)}` })));
    at("pay-state").textContent = "You pay with a test wallet that this page makes for you.";
    at("pay-go").disabled = false;
    at("pay-go").onclick = async () => {
      at("pay-go").disabled = true;
      at("pay-state").textContent = "Paying.";
      try {
        const customer = Keypair.random(), before = await Promise.all(rows.map(({ to }) => held(to)));
        await patient(() => server.fundAddress(customer.publicKey()));
        const { hash } = await collect(customer, { contract, root, key, payee, amount: bill }, invoice);
        const now = await Promise.all(rows.map(({ to }) => held(to)));
        if (rows.some(({ amount }, i) => now[i] - before[i] !== amount)) throw new Error("The ledger shows other amounts than the invoice.");
        at("pay-state").textContent = `Paid. All ${rows.length} got their money in this one payment.`;
        Object.assign(at("pay-proof"), { href: EXPLORER + hash, hidden: false });
      } catch (error) {
        at("pay-state").textContent = `It stopped: ${error.message}`;
        at("pay-go").disabled = false;
      }
    };
  };
  addEventListener("hashchange", () => { if (location.hash.startsWith("#pay=")) location.reload(); });
  if (location.hash.startsWith("#pay=")) {
    openInvoice().catch((error) => { at("pay-state").textContent = `This link cannot be read: ${error.message}`; });
    return;
  }
  standing().catch(() => {}); // the box stays away when the test network does not answer
  const button = at("minute-go");
  let ready = prepare();
  ready.catch(() => {}); // said when the button is pressed
  at("own-go").onclick = async () => {
    if (![...document.querySelectorAll("#own-people input, #own-keep")].every((one) => one.reportValidity())) return;
    const list = ownList();
    at("own-state").textContent = list.no;
    if (list.no) return;
    at("own-go").disabled = button.disabled = true;
    at("own-link").hidden = at("own-copy").hidden = true;
    at("own-state").textContent = "Asking the contract.";
    try {
      at("own-link").href = await makeLink(ready, list);
      at("own-link").hidden = at("own-copy").hidden = false;
      at("own-state").textContent = "Your link is ready. It works for 24 hours, on any device.";
    } catch (error) { at("own-state").textContent = `It stopped: ${error.message} Press again for a new try.`; }
    ready = prepare(); // a new company, because a bill is paid once
    ready.catch(() => {});
    at("own-go").disabled = button.disabled = false;
  };
  at("own-copy").onclick = () => navigator.clipboard.writeText(at("own-link").href).then(
    () => { at("own-state").textContent = "Copied. Send it to your client."; }, () => { at("own-state").textContent = "Hold the link to copy it."; });
  button.onclick = async () => {
    if (!at("minute-amount").reportValidity()) return;
    const from = Date.now(), timer = setInterval(() => { button.textContent = `Working on Stellar's test network, ${Math.round((Date.now() - from) / 1000)} s`; }, 250);
    button.disabled = true;
    at("minute-steps").replaceChildren();
    at("minute-again").hidden = true;
    for (const one of at("minute-paid").querySelectorAll("output")) one.textContent = "";
    try {
      await play(ready);
      at("minute-state").textContent = `Done in ${Math.round((Date.now() - from) / 1000)} seconds.`;
    } catch (error) {
      at("minute-state").textContent = `It stopped: ${error.message} Press again for a new try.`;
    }
    clearInterval(timer);
    button.disabled = false;
    button.textContent = "Play it again";
    ready = prepare(); // a new company, because a bill is paid once
    ready.catch(() => {});
  };
  button.disabled = false;
  at("minute-amount").min = 1;
  at("minute-amount").max = MOST;
})();
