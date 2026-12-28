// The supplier's passkey wallet, without any page around it. Used by the wallet page (app.js) and by the guided demo.
// Every method that needs the person's finger, face or screen lock asks for it exactly once.
import { IndexedDBStorage, SmartAccountKit, createDefaultContext, createDelegatedSigner, createEd25519Signer } from "smart-account-kit"
import { Account, Address, Keypair, MuxedAccount, Operation, StrKey, contract, nativeToScVal, rpc, xdr } from "@stellar/stellar-sdk"
import { send } from "./shared.js"

/** Tries a dry run again when the public Stellar server is busy. Only for work that asks nobody for a signature. */
async function patient(work) {
  for (const wait of [1, 3, 6]) {
    try {
      return await work()
    } catch (error) {
      if (!/retry later|queue full|429|503/i.test(error.message)) throw error
      await new Promise((next) => setTimeout(next, wait * 1000))
    }
  }
  return work()
}

export class SupplierWallet {
  /** `server`: the company's. `info`: what it says about the company. `token`: of the private link, "" without one. */
  constructor(server, info, token = "") {
    this.server = server
    this.info = info
    this.token = token
    this.kit = new SmartAccountKit({
      rpcUrl: info.rpc,
      networkPassphrase: info.passphrase,
      accountWasmHash: info.wallet_code,
      webauthnVerifierAddress: info.verifier,
      relayerUrl: `${server}/api/wallet${token ? `/invite/${token}` : ""}/relay`,
      indexerUrl: `${server}/api/wallet/index`,
      storage: new IndexedDBStorage(),
    })
  }

  /** Opens the wallet with the passkey, unless it is open already. Returns its address. */
  async open(expected) {
    if (!this.kit.contractId) await this.kit.connectWallet({ prompt: true })
    if (expected && this.kit.contractId !== expected) throw new Error("This passkey belongs to a different wallet.")
    return this.kit.contractId
  }

  /** The passkey's id as the server keeps it. */
  passkey() {
    const text = atob(this.kit.credentialId.replace(/-/g, "+").replace(/_/g, "/"))
    return Array.from(text, (c) => c.charCodeAt(0).toString(16).padStart(2, "0")).join("")
  }

  async create() {
    const made = await this.kit.createWallet(this.info.company, this.info.supplier, {
      autoSubmit: true,
      authenticatorSelection: { residentKey: "required" }, // lets the phone find the passkey again without stored data
    })
    if (!made.submitResult?.success) throw new Error(made.submitResult?.error?.message ?? "The wallet was not created.")
    return made.contractId
  }

  /** A new recovery key. It stays in the page that asked for it: it is not sent and not stored. */
  newKey() {
    return Keypair.random()
  }

  backUpWithKey(key) {
    return this.#addBackup(createEd25519Signer(this.info.key_verifier, key.rawPublicKey()))
  }

  async backUpWithAddress(address) {
    if (!StrKey.isValidEd25519PublicKey(address)) throw new Error("That is not a Stellar address.")
    await new rpc.Server(this.info.rpc).getAccount(address).catch(() => {
      throw new Error("That address is not in use on this network.")
    })
    return this.#addBackup(createDelegatedSigner(address))
  }

  /** Adds one signer that may act alone, on its own rule. */
  async #addBackup(signer) {
    const change = await patient(() => this.kit.rules.add(createDefaultContext(), "backup", [signer], new Map()))
    const done = await this.kit.signAndSubmitAdmin(change)
    if (!done.success) throw new Error(done.error.message)
  }

  /** Signs "pay me at this wallet" for the company's contract. `code`: the same words signed with the code in the link. */
  async link(code) {
    const wallet = this.kit.contractId,
      path = `supplier/${this.token}`
    const request = await send(this.server, `${path}/next`, { address: wallet, code, lost: true })
    this.#checkLink(request.entry, wallet)
    const signed = await this.kit.signAuthEntry(request.entry, { contextRuleIds: [0], expiration: request.until })
    return send(this.server, `${path}/signed`, { id: request.id, address: wallet, signature: btoa(signed) })
  }

  /** Refuses to sign anything but "link this wallet" on the company's contract. */
  #checkLink(entry, wallet) {
    const root = xdr.SorobanAuthorizationEntry.fromXdr(entry, "base64").rootInvocation,
      fn = root.function.contractFn
    if (
      !fn ||
      root.subInvocations.length ||
      Address.fromScAddress(fn.contractAddress).toString() !== this.info.contract ||
      fn.functionName.toString() !== "link_payee" ||
      Address.fromScVal(fn.args[1]).toString() !== wallet
    ) {
      throw new Error("The request does not match. Nothing was signed.")
    }
  }

  /** Also to an address that carries a number (M...), which the library's own transfer does not take. */
  async spend(to, amount) {
    const { rpcUrl, networkPassphrase } = this.kit,
      token = this.info.token,
      units = BigInt(Math.round(Number(amount) * 100)) * 100_000n
    const call = Operation.invokeContractFunction({
      contract: token,
      function: "transfer",
      args: [Address.fromString(this.kit.contractId).toScVal(), Address.fromString(to).toScVal(), nativeToScVal(units, { type: "i128" })],
    })
    const options = { contractId: token, networkPassphrase, rpcUrl, method: "transfer", parseResultXdr: (value) => value }
    const done = await this.kit.signAndSubmit(await patient(() => contract.AssembledTransaction.buildWithOp(call, options)))
    if (!done.success) throw new Error(done.error.message)
    return done.hash
  }
}

// ---- From the wallet to the supplier's bank account ----
// A service takes the coins and pays bank money. It speaks Stellar's own standards (SEP-1, SEP-45, SEP-24), so any service
// that does can stand here. The bank details are typed on the service's page: they never reach this page or the company.

async function ask(url, options) {
  const reply = await fetch(url, options),
    data = await reply.json().catch(() => ({}))
  if (!reply.ok) throw new Error(data.error ?? "The bank service gave no clear answer. Try again.")
  return data
}

const post = (body, token) => ({
  method: "POST",
  headers: { "Content-Type": "application/json", ...(token && { Authorization: `Bearer ${token}` }) },
  body: JSON.stringify(body),
})

// The service sends a plain list of entries. The library reads such a list only inside a call, so an empty call goes before it.
const CALL = "\0\0\0\x02\0\0\0\0"
const read = (list) => [...xdr.InvokeHostFunctionOp.fromXdr(btoa(CALL + atob(list)), "base64").auth]
const write = (list) => btoa(String.fromCharCode(0, 0, 0, list.length) + list.map(atob).join(""))

/** Refuses to sign anything but "this wallet logs in at this service". */
function onlyLogin(entry, wallet, service) {
  const root = entry.rootInvocation,
    call = root.function.contractFn
  const said = call && Object.fromEntries(call.args[0].map.map(({ key, val }) => [key.sym.toString(), val.str.toString()]))
  if (
    !call ||
    root.subInvocations.length ||
    Address.fromScAddress(call.contractAddress).toString() !== service.contract ||
    call.functionName.toString() !== "web_auth_verify" ||
    said.account !== wallet ||
    said.home_domain !== service.name ||
    said.web_auth_domain_account !== service.key
  )
    throw new Error("The bank service asked for something else than a login. Nothing was signed.")
}

export class BankPayout {
  /** `wallet`: an open SupplierWallet. `name`: the service's domain. */
  constructor(wallet, name) {
    this.wallet = wallet
    this.name = name
  }

  /** What the service says about itself in its public file. */
  async #service() {
    const text = await (await fetch(`https://${this.name}/.well-known/stellar.toml`)).text()
    const line = (key) => text.match(new RegExp(`^${key}\\s*=\\s*"([^"]+)"`, "m"))?.[1]
    const service = {
      name: this.name,
      login: line("WEB_AUTH_FOR_CONTRACTS_ENDPOINT"),
      contract: line("WEB_AUTH_CONTRACT_ID"),
      key: line("SIGNING_KEY"),
      pay: line("TRANSFER_SERVER_SEP0024"),
    }
    if (Object.values(service).some((one) => !one)) throw new Error(`${this.name} does not pay out from this kind of wallet.`)
    return service
  }

  /** Logs in with one fingerprint and asks for a payout. Returns the service's page for the bank details. */
  async begin(amount, coin) {
    const service = await this.#service(),
      address = this.wallet.kit.contractId
    const asked = await ask(`${service.login}?account=${address}&home_domain=${this.name}`)
    const entries = read(asked.authorization_entries)
    for (const entry of entries) onlyLogin(entry, address, service)
    const until = Math.max(...entries.map((entry) => entry.credentials.address.signatureExpirationLedger))
    const signed = []
    for (const entry of entries) {
      const mine = Address.fromScAddress(entry.credentials.address.address).toString() === address,
        text = entry.toXdr("base64")
      signed.push(mine ? await this.wallet.kit.signAuthEntry(text, { contextRuleIds: [0], expiration: until }) : text)
    }
    this.token = (await ask(service.login, post({ authorization_entries: write(signed) }))).token
    this.pay = service.pay
    const body = { asset_code: coin, account: address, amount, lang: "en" }
    const page = await ask(`${this.pay}/transactions/withdraw/interactive`, post(body, this.token))
    this.id = page.id
    return page.url
  }

  /** Waits until the payout has one of these states. */
  async #until(...states) {
    for (;;) {
      const { transaction: now } = await ask(`${this.pay}/transaction?id=${this.id}`, {
        headers: { Authorization: `Bearer ${this.token}` },
      })
      if (states.includes(now.status)) return now
      if (/^(error|expired|refunded|no_market|too_)/.test(now.status))
        throw new Error(`The bank service stopped: ${now.message ?? now.status}.`)
      await new Promise((next) => setTimeout(next, 3000))
    }
  }

  /** Waits for the bank details. Returns what the service takes, what arrives and what it costs. */
  details() {
    return this.#until("pending_user_transfer_start")
  }

  /** Sends the money with one fingerprint. The number that the service gave travels inside the address. */
  confirm(payout) {
    if (payout.withdraw_memo_type !== "id") throw new Error("This service needs a note that this wallet cannot send. Nothing was sent.")
    const to = new MuxedAccount(new Account(payout.withdraw_anchor_account, "0"), payout.withdraw_memo).accountId()
    return this.wallet.spend(to, payout.amount_in)
  }

  arrived() {
    return this.#until("completed", "pending_external")
  }
}
