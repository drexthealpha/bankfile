// The supplier's wallet page: make a wallet, back it up, agree to be paid at it, spend from it.
// The private link is https://<host>/wallet/#<code>. The part after # is not sent when the page itself is requested.
import { SupplierWallet, api } from "./wallet.js";
import { $, whileBusy } from "./shared.js";

const STEPS = ["open", "create", "making", "backup", "link", "change", "wait", "ready"];
const token = location.hash.slice(1);
let info, wallet;
let scope = token ? `/invite/${token}` : null;
let recovery = null; // the recovery key, only while the sheet is on screen

function show(step = info.step ?? "open") {
  if (info.supplier) {
    $("title").textContent = `${info.company} wants to pay you`;
    document.querySelector(".supplier").textContent = info.supplier;
  }
  document.querySelectorAll(".company").forEach((e) => (e.textContent = info.company));
  $("limit").textContent = info.limit;
  $("wallet").textContent = info.wallet ?? "none yet";
  $("balance").textContent = info.balance ?? "0.00";
  $("no-backup").hidden = info.backup !== false;
  for (const name of STEPS) $(`step-${name}`).hidden = name !== step;
}

async function refresh() {
  if (scope) info = await api(scope);
  show();
}

/** From here on the private link is spent; the wallet speaks for itself. */
function leaveLink() {
  scope = `/wallet/${wallet.passkey()}`;
  history.replaceState(null, "", "/wallet/");
}

const on = (id, work) => { $(id).onclick = whileBusy(work, refresh); };

on("open", async () => {
  await wallet.open();
  scope = `/wallet/${wallet.passkey()}`;
});
on("create", async () => { await wallet.create(); });

$("make-key").onclick = () => {
  recovery = wallet.newKey();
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
  await wallet.open(info.wallet);
  await wallet.backUpWithKey(recovery);
  recovery = null;
  $("key").textContent = $("key-end").value = "";
  $("sheet").hidden = true;
  return "Backup is on.";
});
on("save-address", async () => {
  await wallet.open(info.wallet);
  await wallet.backUpWithAddress($("backup-address").value.trim());
  return "Backup is on.";
});
on("skip", async () => { await api(`${scope}/skip-backup`, {}); });
$("add-backup").onclick = () => { $("skip-choice").hidden = true; show("backup"); };

on("link", async () => {
  await wallet.open(info.wallet);
  await wallet.link();
  leaveLink();
});
on("change", async () => {
  await wallet.open(info.wallet);
  await api(`${scope}/change`, {});
  leaveLink();
});
on("send", async () => {
  await wallet.open(info.wallet);
  return `Sent. Receipt: ${await wallet.spend($("to").value.trim(), $("amount").value)}`;
});

try {
  info = await api(scope ?? "/settings");
  wallet = new SupplierWallet(info, token);
  show();
  wallet.kit.connectWallet().catch(() => {}); // quiet restore, no prompt
} catch (error) {
  $("status").textContent = error.message;
}
document.body.dataset.ready = "yes";
window.supplierWallet = wallet; // for the tests
