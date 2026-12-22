// Supplier page: make a passkey wallet, back it up, agree to be paid at it,
// spend from it. The private link is https://<host>/#<invite>. The part after
// # is not sent when the page itself is requested.
import {
  IndexedDBStorage, SmartAccountKit, createDefaultContext, createDelegatedSigner, createEd25519Signer,
} from "smart-account-kit";
import { Address, Keypair, StrKey, rpc, xdr } from "@stellar/stellar-sdk";
import { $, api, whileBusy } from "./shared.js";

const STEPS = ["open", "create", "making", "backup", "link", "change", "wait", "ready"];
const invite = location.hash.slice(1);
let scope = invite ? `/invite/${invite}` : null;
let info = await api(scope ?? "/settings");
let recovery = null; // the recovery key, only while the sheet is on screen

const kit = new SmartAccountKit({
  rpcUrl: info.rpc,
  networkPassphrase: info.passphrase,
  accountWasmHash: info.wallet_code,
  webauthnVerifierAddress: info.verifier,
  relayerUrl: `${location.origin}/api${scope ?? ""}/relay`,
  indexerUrl: `${location.origin}/api/index`,
  storage: new IndexedDBStorage(),
});

/** Refuses to sign anything but "link this wallet" on the company's contract. */
function checkLinkRequest(entryXdr, wallet) {
  const root = xdr.SorobanAuthorizationEntry.fromXdr(entryXdr, "base64").rootInvocation;
  const fn = root.function.contractFn;
  const ok = fn
    && root.subInvocations.length === 0
    && Address.fromScAddress(fn.contractAddress).toString() === info.contract
    && fn.functionName.toString() === "link_payee"
    && Address.fromScVal(fn.args[1]).toString() === wallet;
  if (!ok) throw new Error("The request does not match. Nothing was signed.");
}

function show(step = info.step ?? "open") {
  if (info.supplier) {
    $("title").textContent = `${info.company} wants to pay you`;
    document.querySelector(".supplier").textContent = info.supplier;
  }
  document.querySelectorAll(".company").forEach((e) => (e.textContent = info.company));
  $("limit").textContent = info.limit;
  $("wallet").textContent = info.wallet ?? "none yet";
  $("balance").textContent = info.balance ?? "0";
  $("no-backup").hidden = info.backup !== false;
  for (const name of STEPS) $(`step-${name}`).hidden = name !== step;
}

async function refresh() {
  if (scope) info = await api(scope);
  show();
}

const passkeyHex = () => Array.from(
  atob(kit.credentialId.replace(/-/g, "+").replace(/_/g, "/")),
  (c) => c.charCodeAt(0).toString(16).padStart(2, "0"),
).join("");

async function connected() {
  if (!kit.contractId) await kit.connectWallet({ prompt: true });
  if (info.wallet && kit.contractId !== info.wallet) {
    throw new Error("This passkey belongs to a different wallet.");
  }
  return kit.contractId;
}

/** From here on the private link is spent; the wallet speaks for itself. */
function leaveInvite() {
  scope = `/wallet/${passkeyHex()}`;
  history.replaceState(null, "", "/");
}

/** Adds one signer that may act alone, on its own rule. */
async function addBackup(signer) {
  await connected();
  const change = await kit.rules.add(createDefaultContext(), "backup", [signer], new Map());
  const done = await kit.signAndSubmitAdmin(change);
  if (!done.success) throw new Error(done.error.message);
}

const on = (id, work) => { $(id).onclick = whileBusy(work, refresh); };

on("open", async () => {
  await connected();
  scope = `/wallet/${passkeyHex()}`;
});

on("create", async () => {
  const made = await kit.createWallet(info.company, info.supplier, {
    autoSubmit: true,
    // Lets the phone find the passkey again without any stored data.
    authenticatorSelection: { residentKey: "required" },
  });
  if (!made.submitResult?.success) {
    throw new Error(made.submitResult?.error?.message ?? "The wallet was not created.");
  }
});

// The recovery key stays in this page. It is not sent and not stored.
$("make-key").onclick = () => {
  recovery = Keypair.random();
  $("key").textContent = recovery.secret();
  $("sheet-wallet").textContent = info.wallet;
  $("sheet-token").textContent = info.token;
  $("sheet").hidden = false;
  for (const id of ["key-choice", "address-choice", "skip-choice"]) $(id).hidden = true;
};
$("print").onclick = () => print();
on("save-key", async () => {
  if ($("key-end").value.trim().toUpperCase() !== recovery.secret().slice(-6)) {
    throw new Error("Those are not the last 6 letters of the key.");
  }
  await addBackup(createEd25519Signer(info.key_verifier, recovery.rawPublicKey()));
  recovery = null;
  $("key").textContent = $("key-end").value = "";
  $("sheet").hidden = true;
  return "Backup is on.";
});

on("save-address", async () => {
  const address = $("backup-address").value.trim();
  if (!StrKey.isValidEd25519PublicKey(address)) throw new Error("That is not a Stellar address.");
  await new rpc.Server(info.rpc).getAccount(address).catch(() => {
    throw new Error("That address is not in use on this network.");
  });
  await addBackup(createDelegatedSigner(address));
  return "Backup is on.";
});

on("skip", async () => { await api(`${scope}/skip-backup`, {}); });
$("add-backup").onclick = () => show("backup");

on("link", async () => {
  const wallet = await connected();
  // The signature stays valid until `expiration`, so a person at the company
  // has about a day to answer.
  const { entry, expiration } = await api(`${scope}/link`);
  checkLinkRequest(entry, wallet);
  const signed = await kit.signAuthEntry(entry, { contextRuleIds: [0], expiration });
  await api(`${scope}/link`, { entry: signed });
  leaveInvite();
});

on("change", async () => {
  await connected();
  await api(`${scope}/change`, {});
  leaveInvite();
});

on("send", async () => {
  await connected();
  const done = await kit.transfer(info.token, $("to").value.trim(), Number($("amount").value));
  if (!done.success) throw new Error(done.error.message);
  return `Sent. Receipt: ${done.hash}`;
});

show();
kit.connectWallet().catch(() => {}); // quiet restore, no prompt
document.body.dataset.ready = "yes";
window.supplierWallet = { kit };
