// The supplier's passkey wallet, without any page around it. Used by the wallet page (app.js) and by the guided demo.
// Every method that needs the person's finger, face or screen lock asks for it exactly once.
import { IndexedDBStorage, SmartAccountKit, createDefaultContext, createDelegatedSigner, createEd25519Signer } from "smart-account-kit"
import { Address, Keypair, StrKey, rpc, xdr } from "@stellar/stellar-sdk"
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

  async spend(to, amount) {
    const done = await this.kit.transfer(this.info.token, to, Number(amount))
    if (!done.success) throw new Error(done.error.message)
    return done.hash
  }
}
