// What a person signs is checked here, in that person's browser, without believing the server.
//
// This works out every code from the list on the screen (formulas: contract/INTERFACE.md) and asks the contract where
// each supplier is paid. If anything differs it throws.
"use strict";
(function (root, make) {
  if (typeof module === "object") module.exports = make(require("./stellar-sdk-17.5.0.min.js"));
  else root.BankfileCheck = make(root.StellarSdk);
})(typeof self === "undefined" ? this : self, (sdk) => {
  const { Address, Contract, Account, TransactionBuilder, StrKey, nativeToScVal, scValToNative, xdr, rpc } = sdk;
  const PASSPHRASE = "Test SDF Network ; September 2015";
  const NETWORK_ID = "cee0302d59844d32bdca915c8203dd44b33fbb7edc19051ea37abedf28ecd472"; // sha256 of the passphrase
  const RPC = "https://soroban-testnet.stellar.org"; // fixed here, so the server cannot choose who answers
  const PRACTICE_TOKEN = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
  const UNITS_PER_CENT = 100000n;
  const RELAY = "CCYNGJFNHY2U6O23AZNCIMFFGMCYZC46RO77V3W53NB3YRPAKRIXDR22"; // contract/relay
  const EMPTY = ["", "NOTPROVIDED", "NOTSPECIFIED", "NONE", "NA", "NULL", "UNKNOWN"];

  // Words that some leave out.
  const IN_FRONT = "^(?:INVOICE|INV|BILL|RECHNUNG|RG|FACTURE|FACTURA|FATTURA|FATURA|FACTUUR|FAKTUUR|FAKTURA|NUMBER|NUMMER|NUM|NO|NR|REF)+";
  const BEFORE_NUMBER = new RegExp(IN_FRONT + "(?=[0-9])"), BEFORE_LETTERS = new RegExp(IN_FRONT);

  const text = (s) => new TextEncoder().encode(s);
  const hex = (bytes) => Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  const unhex = (s) => Uint8Array.from(s.match(/../g) || [], (p) => parseInt(p, 16));
  const join = (...parts) => {
    const all = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
    parts.reduce((at, p) => { all.set(p, at); return at + p.length; }, 0);
    return all;
  };
  const number = (value, size) => {
    const bytes = new Uint8Array(size);
    for (let i = size - 1, v = BigInt(value); i >= 0; i--, v >>= 8n) bytes[i] = Number(v & 255n);
    return bytes;
  };
  const sha256 = async (bytes) => new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));

  // ---- formulas ----
  const keyedHash = async (salt, ...fields) => {
    const key = await crypto.subtle.importKey("raw", unhex(salt), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    const body = fields.map(text).flatMap((raw) => [number(raw.length, 4), raw]);
    return new Uint8Array(await crypto.subtle.sign("HMAC", key, join(...body)));
  };
  const payeeHash = (company, account) => keyedHash(company.salt, "payee", company.id, account);
  /** What stays the same however an invoice number is written: INV-2026/0417 and 2026/0417 are one invoice. */
  const sameNumber = (plain) => plain.replace(BEFORE_NUMBER, "").replace(/O/g, "0").replace(/[IL]/g, "1").replace(/^0+(?=.)/, "");
  const bare = (invoice) => invoice.toUpperCase().replace(/[^A-Z0-9]/g, "");
  /** How somebody else may have written this number: the year, its century, zeros and letters may differ. */
  const spellings = (invoice) => {
    const found = (invoice.match(/(?<![0-9])20[0-9]{2}(?=[0-9]{2})|[0-9]+/g) || []).map((n) => n.replace(/^0+(?=.)/, ""));
    const letters = invoice.toUpperCase().replace(/[^A-Z]/g, "").replace(BEFORE_LETTERS, ""), now = new Date().getFullYear();
    let years = found.filter((n) => /^20[0-9]{2}$/.test(n)), rest = found.filter((n) => !years.includes(n));
    if (rest.length === 2 && !years.length) { // 26/417 or 417/26
      const short = rest.find((n) => [now, now - 1].includes(+n + 2000));
      if (short) [years, rest] = [[String(+short + 2000)], rest.filter((n) => n !== short)];
    }
    const first = invoice.replace(/([0-9])[-/ ][0-9]$/, "$1"); // 0417-2
    if (rest.length !== 1) return first === invoice ? [] : [sameNumber(bare(first)), ...spellings(first)];
    const [n] = rest, all = new Set();
    for (let size = n.length; size <= Math.max(6, n.length); size++) for (const year of years.length ? years : [String(now), String(now - 1)])
      for (const front of new Set(["", letters, "SINV", "PINV", "SI", "FV", "FA", "RE"]))
        for (const [a, b] of [["", ""], [year, ""], ["", year], [year.slice(2), ""], ["", year.slice(2)], [year, "A"], ["", "A"]])
        all.add(sameNumber(front + a + n.padStart(size, "0") + b));
    all.delete(sameNumber(bare(invoice)));
    return [...all];
  };
  const invoiceKey = (company, account, invoice) => {
    const plain = bare(invoice);
    if (EMPTY.includes(plain)) stop("A line has no invoice number.");
    return keyedHash(company.salt, "key", company.id, account, sameNumber(plain));
  };
  const addressBytes = (address) => new Uint8Array(new Address(address).toScVal().toXDR());
  const leaf = async (company, line, token) => {
    const keys = await Promise.all(line.invoices.map((i) => invoiceKey(company, line.account, i)));
    return sha256(join(number(0, 1), number(keys.length, 4), ...keys, number(line.seq, 4), await payeeHash(company, line.account),
      number(BigInt(line.cents) * UNITS_PER_CENT, 16), number(line.due || 0, 8), addressBytes(line.address), addressBytes(token)));
  };
  const batchCode = async (company, lines, token) => {
    let row = [];
    for (const line of lines) row.push(await leaf(company, line, token));
    while (row.length > 1) {
      const next = [];
      for (let i = 0; i < row.length; i += 2) {
        const [a, b] = [row[i], row[i + 1]];
        next.push(!b ? a : await sha256(hex(a) < hex(b) ? join(number(1, 1), a, b) : join(number(1, 1), b, a)));
      }
      row = next;
    }
    return hex(row[0]);
  };

  // ---- the request ----
  const stop = (why) => { throw new Error(`${why} Nothing was signed.`); };
  const FUNCTIONS = {
    approve: ["approve", "root", "total", "count", "expires", "by"], cancel: ["cancel", "root", "by"],
    early: ["pay_early", "key", "amount", "by"],
    repeat: ["approve_repeat", "key", "seq", "amount", "payee", "by"], pause: ["pause", "by"], resume: ["resume", "by"],
    allow: ["allow_set_aside", "payee", "amount", "by"], vouch: ["vouch", "payee", "code", "by"],
    cancel_change: ["cancel_change", "payee", "by"], approver_request: ["request_approver_change", "remove", "add", "by"],
    approver_cancel: ["cancel_approver_change", "remove", "add", "by"], approver_apply: ["apply_approver_change", "remove", "add"],
  };
  /** The contract call inside the bytes to sign, as {contract, practice, root, total, ...}. All values are text.
   *  `me`: who the call is for. `signer`: whose signature is asked, the person's or that of this page. */
  const read = (payload, purpose, me, signer) => {
    const bytes = Uint8Array.from(atob(payload), (c) => c.charCodeAt(0));
    const [name, ...labels] = FUNCTIONS[purpose] || stop("This is an unknown request.");
    if (bytes[0] === 123) { // "{": a practice request. The real contract cannot accept a signature for it.
      const p = JSON.parse(new TextDecoder().decode(bytes)), a = p.args;
      if (!p.practice || p.action !== purpose || p.signer !== signer) stop("This request is not what it says it is.");
      const units = (cents) => cents === undefined ? undefined : String(BigInt(cents) * UNITS_PER_CENT);
      const values = Object.fromEntries(Object.entries(a).map(([label, value]) => [label, String(value)]));
      return { ...values, total: units(a.total), amount: units(a.cents), by: me, contract: "practice", practice: true };
    }
    const image = Object.values(JSON.parse(JSON.stringify(xdr.HashIdPreimage.fromXDR(payload, "base64"))))[0];
    const call = image.invocation.function.contract_fn;
    if (image.network_id !== NETWORK_ID || call?.function_name !== name || call.args.length !== labels.length
        || image.invocation.sub_invocations.length) stop("This request is not what it says it is.");
    const found = { contract: call.contract_address, practice: false };
    call.args.forEach((arg, i) => {
      if (arg.map) for (const { key, val } of arg.map) found[key.symbol === "page" ? "page" : labels[i]] = val.address;
      else found[labels[i]] = arg === "void" ? "" : String(Object.values(arg)[0]);
    });
    if ((purpose === "approver_apply" ? found.add : found.by) !== me) stop("This request is made out to another person.");
    return found;
  };

  // ---- the network ----
  const patient = async (ask, times = 3) => {
    try { return await ask(); } catch (error) {
      if (times === 1) stop("This browser cannot reach the network, so it cannot check the list.");
      await new Promise((next) => setTimeout(next, 1000 * (4 - times)));
      return patient(ask, times - 1);
    }
  };
  const network = (contract) => {
    const server = new rpc.Server(RPC), source = StrKey.encodeEd25519PublicKey(new Uint8Array(32));
    const record = (key) => xdr.LedgerKey.contractData(new xdr.LedgerKeyContractData({
      contract: new Address(contract).toScAddress(), durability: xdr.ContractDataDurability.persistent,
      key: xdr.ScVal.scvVec([nativeToScVal("Paid", { type: "symbol" }), nativeToScVal(key, { type: "bytes" })]),
    }));
    const ask = async (name, ...args) => {
      const transaction = new TransactionBuilder(new Account(source, "0"), { fee: "100", networkPassphrase: PASSPHRASE })
        .addOperation(new Contract(contract).call(name, ...args)).setTimeout(60).build();
      const answer = await patient(() => server.simulateTransaction(transaction));
      if (answer.error) stop("The contract did not answer this check.");
      return scValToNative(answer.result.retval);
    };
    /** Which of these keys (at most 200) the contract has a payment for. */
    ask.paid = async (keys) => {
      const { entries } = await patient(() => server.getLedgerEntries(...keys.map(record)));
      const there = JSON.stringify(entries.map((e) => e.key));
      return keys.filter((key) => there.includes(hex(key)));
    };
    return ask;
  };
  const forEach = async (items, action) => { // six at a time
    const queue = [...items];
    await Promise.all(Array.from({ length: 6 }, async () => { while (queue.length) await action(queue.shift()); }));
  };

  // ---- the check ----
  const money = (units) => `${BigInt(units) / 10000000n}.${String(BigInt(units) % 10000000n).padStart(7, "0").replace(/0{1,5}$/, "")}`;
  const sameSupplier = (known, supplier) => {
    const before = known.names?.[supplier.account];
    if (before !== undefined && before !== supplier.name)
      stop(`Account ${supplier.account} was called ${before} when you signed before, and is now called ${supplier.name}.`);
  };
  /** {account and number of a line: another spelling of it that the contract has paid}. The server is not asked. */
  const paidBefore = async (company, lines, ask) => {
    const asked = new Map(), found = {}; // a key goes out once: the network refuses a question that names one twice
    for (const line of lines) for (const invoice of line.invoices) for (const other of spellings(invoice)) {
      const key = await invoiceKey(company, line.account, other);
      asked.set(hex(key), { key, other, of: [...(asked.get(hex(key))?.of || []), lines.indexOf(line)] });
    }
    const keys = [...asked.values()].map((a) => a.key), parts = [];
    while (keys.length) parts.push(keys.splice(0, 200));
    await forEach(parts, async (part) => {
      for (const key of await ask.paid(part)) for (const i of asked.get(hex(key)).of) found[i] = asked.get(hex(key)).other;
    });
    return found;
  };
  /**
   * request: the server's answer to "I want to sign". purpose: the button the person pressed. me: the person's address.
   * page: the key of this page. code: for "vouch", the code that this page made for the supplier.
   * known: what this browser remembers of the company. ask: replaces the network in tests.
   * Returns {facts, lines, known} to show and to remember, or throws.
   */
  const check = async ({ request, purpose, me, page, code: made, known = {}, ask }) => {
    const call = read(request.payload, purpose, me, me), { company, lines = [], supplier } = request.check;
    if (JSON.stringify(read(request.page_payload, purpose, me, page)) !== JSON.stringify(call)) stop("The two requests to sign are not the same.");
    ask = ask || (call.practice ? null : network(call.contract));
    const secret = hex(await sha256(unhex(company.salt)));
    if (known.contract && (known.contract !== call.contract || known.secret !== secret || known.company !== company.id))
      stop("This is not the company account you signed for before.");
    const config = ask && await ask("config");
    if (config && purpose !== "approver_apply" && config.people.find((p) => p.address === me)?.page !== page)
      stop("The contract does not know you in this browser. On the page People, two approvers can let this browser in.");
    if (purpose === "approver_apply" && call.page !== page) stop("This is for another browser than this one.");
    if (purpose === "vouch" && call.code !== made) stop("This is not the code that this page made for the supplier.");
    const token = config ? config.token : PRACTICE_TOKEN;

    for (const line of lines) {
      if (!Number.isSafeInteger(line.cents) || line.cents <= 0 || !line.invoices.length || !Number.isInteger(line.seq) || line.seq < 1)
        stop("The list holds a line that cannot be paid.");
      sameSupplier(known, line);
    }
    if (supplier) sameSupplier(known, supplier);
    if (/\p{C}/u.test(JSON.stringify([lines, supplier || ""]))) stop("The list holds hidden characters, so it may not mean what it shows.");
    const sum = lines.reduce((n, l) => n + BigInt(l.cents) * UNITS_PER_CENT, 0n);
    if (purpose === "approve" || purpose === "cancel") {
      const code = lines.length ? await batchCode(company, lines, token) : "";
      if (code !== call.root) stop(`The list on your screen is not the list you would sign. Its code starts with ${code.slice(0, 12) || "nothing"}, but the request asks for ${call.root.slice(0, 12)}.`);
    }
    if (purpose === "approve" && (String(sum) !== call.total || String(lines.length) !== call.count))
      stop(`The list adds up to ${money(sum)} in ${lines.length} lines, but the request says ${money(call.total)} in ${call.count}.`);
    if (purpose === "repeat") {
      const [line] = lines;
      if (lines.length !== 1 || line.invoices.length !== 1 || hex(await invoiceKey(company, line.account, line.invoices[0])) !== call.key
          || hex(await payeeHash(company, line.account)) !== call.payee || String(line.seq) !== call.seq || String(sum) !== call.amount)
        stop("The payment on your screen is not the one you would allow.");
    }
    if (purpose === "early") {
      const [line] = lines, first = line && hex(await invoiceKey(company, line.account, line.invoices[0]));
      if (lines.length !== 1 || first !== call.key || BigInt(call.amount) > sum) stop("The bill on your screen is not the one you would pay.");
    }
    if (supplier && hex(await payeeHash(company, supplier.account)) !== call.payee)
      stop("The supplier on your screen is not the one in the request.");

    const paidAt = {}; // account: address, as the contract says it
    if (ask && purpose !== "cancel") {
      const accounts = new Set([...lines, ...(supplier ? [supplier] : [])].map((l) => l.account));
      await forEach(accounts, async (account) => {
        paidAt[account] = await ask("payee", nativeToScVal(await payeeHash(company, account), { type: "bytes" })) || "";
      });
      for (const line of lines) if (paidAt[line.account] !== line.address)
        stop(`The contract pays ${line.name} at ${paidAt[line.account] || "no address"}, but the list says ${line.address}. Take this batch back and make a new one.`);
    }

    const facts = [];
    if (supplier) facts.push(["Supplier", supplier.name], ["Bank account", supplier.account]);
    if (purpose === "early") facts.push(["Paid now", money(call.amount)], ["In place of", money(sum)]);
    if (purpose === "allow") facts.push(["May lock at most", money(call.amount)]);
    if (call.total) facts.push(["Total", money(call.total)], ["Lines", call.count]);
    if (purpose === "cancel_change") facts.push(["Paid now at", paidAt[supplier.account] || "not checked"]);
    if (purpose.startsWith("approver_")) for (const [label, address] of [["Leaves", call.remove], ["Joins", call.add]])
      facts.push([label, address ? `${address} (${request.check.people?.[address] || "no name"}, says the server)` : "nobody"]);
    if (call.page) facts.push(["Key of the page", call.page]);
    if (call.expires) facts.push(["Ends", new Date(Number(call.expires) * 1000).toLocaleString()]);
    if (call.root) facts.push(["Batch code", call.root]);
    facts.push(["Contract", call.contract]);
    const names = { ...known.names }, paid = purpose === "approve" && ask?.paid ? await paidBefore(company, lines, ask) : {};
    for (const s of [...lines, ...(supplier ? [supplier] : [])]) names[s.account] = s.name;
    return { facts, lines: lines.map((l, i) => ({ ...l, looks: paid[i] })), onNetwork: !!ask, known: { contract: call.contract, company: company.id, secret, names } };
  };
  const paidSpellings = (contract, company, lines) => paidBefore(company, lines, network(contract));

  // ---- a customer's payment ----
  /** The server wrote the transaction `written`. Throws unless it takes `amount` from `wallet` for `address`, once, and
   *  nothing else. Which bills the company pays with it is up to the company: its contract checks its approvals. */
  const pays = (written, wallet, { address, asset, amount }) => {
    const transaction = TransactionBuilder.fromXDR(written, PASSPHRASE);
    const token = new sdk.Asset(...asset.split(":")).contractId(PASSPHRASE), units = BigInt(amount.replace(".", "")) * UNITS_PER_CENT;
    const transfer = `${token} transfer ${wallet} ${address} ${units}`, together = `${RELAY} collect ${wallet} ${token} ${address} ${units} bills`;
    const words = (call) => call && [call.contract_address, call.function_name, ...call.args.map((a) => a.vec ? "bills" : Object.values(a)[0])].join(" ");
    const [{ func, auth }, ...others] = JSON.parse(JSON.stringify(transaction.operations));
    const asked = words(func?.invoke_contract), [signed, ...more] = auth || [], { function: call, sub_invocations: inner = [] } = signed?.root_invocation || {};
    const right = asked === transfer ? !inner.length
      : asked === together && inner.length === 1 && words(inner[0].function.contract_fn) === transfer && !inner[0].sub_invocations.length;
    if (!right || others.length || more.length || transaction.source !== wallet || signed.credentials !== "source_account" || words(call.contract_fn) !== asked)
      stop("The company's server asked for something else than this payment.");
  };
  return { check, pays, batchCode, paidSpellings, invoiceKey, payeeHash, hex, NETWORK_ID };
});
