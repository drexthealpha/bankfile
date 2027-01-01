// What a person signs with: the wallet that he has, and the key of this page.
//
// The page's key is made here and stays here. The contract wants it next to the wallet. So a signature that a wallet
// gives on any other page is worth nothing.
import network from "../../../server/bankfile/ledger/network.json"
import type { CheckedLine, Done, Me, NewOrder, Request, SignedOrder, SignRequest } from "./answers"
import { BankfileCheck, freighterApi, StellarSdk, type Call, type Known } from "./outside"
import { api, play, server } from "./server"

const { Keypair } = StellarSdk
export const NETWORK = network.passphrase
type Kept = {
  page?: string
  own?: string
  known?: Known
  link?: { token: string; code: string }
  codes?: Record<string, string>
  seen?: Record<string, number>
}

const slot = (name: string) => `bankfile:${server}:${name}`
export const kept = (name: string): Kept => {
  try {
    return JSON.parse(localStorage.getItem(slot(name)) ?? "{}")
  } catch {
    return {}
  }
}
export const keep = (name: string, more: Kept) => localStorage.setItem(slot(name), JSON.stringify({ ...kept(name), ...more }))

const bytes = (text: string) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0))
const base64 = (data: Uint8Array) => btoa(String.fromCharCode(...data))
const digest = async (data: Uint8Array) => new Uint8Array(await crypto.subtle.digest("SHA-256", data as BufferSource))
const signature = async (secret: string, data: Uint8Array) => base64(Keypair.fromSecret(secret).sign(await digest(data)))
export const signBytes = (secret: string, payload: string) => signature(secret, bytes(payload))
export const newSecret = (): string => Keypair.random().secret()
export const publicOf = (secret: string): string => Keypair.fromSecret(secret).publicKey()

// ---- the wallet: Varial, through its maker's own page library (SEP-43) ----

const NOTHING = "Nothing was signed."
async function heard<T extends { error?: { code?: number; message?: string } }>(asked: Promise<T>) {
  const said = await asked
  if (said.error?.code === -4) throw new Error(`You said no in the wallet. ${NOTHING}`)
  if (said.error) throw new Error(`The wallet says: ${said.error.message ?? said.error}. ${NOTHING}`)
  return said
}
/** The wallet's address on the test network. `wanted`: the address that this person signs with. */
export async function walletAddress(wanted = ""): Promise<string> {
  if (!(await heard(freighterApi.isConnected())).isConnected)
    throw new Error("No Stellar wallet was found in this browser. Install Varial, which was called Freighter, then load this page again.")
  const { address } = await heard(freighterApi.requestAccess())
  if (!address) throw new Error(`The wallet gave no address. ${NOTHING}`)
  if ((await heard(freighterApi.getNetwork())).networkPassphrase !== NETWORK)
    throw new Error(`Set your wallet to the test network, then try again. ${NOTHING}`)
  if (wanted && address !== wanted)
    throw new Error(`Your wallet shows ${address}, but you sign with ${wanted}. Choose that account in the wallet. ${NOTHING}`)
  return address
}
export async function walletSigns(payload: string, address: string) {
  await walletAddress(address)
  const { signedAuthEntry } = await heard(freighterApi.signAuthEntry(payload, { networkPassphrase: NETWORK, address }))
  const raw = typeof signedAuthEntry === "string" ? bytes(signedAuthEntry) : Uint8Array.from(signedAuthEntry ?? [])
  if (raw.length !== 64 || !Keypair.fromPublicKey(address).verify(await digest(bytes(payload)), raw))
    throw new Error("The wallet's signature does not fit this request. Nothing was sent.")
  return base64(raw)
}
/** The wallet signs a whole transaction. Suppliers need it once, to accept the token. */
export async function walletSignsTransaction(xdr: string, address: string): Promise<string> {
  await walletAddress(address)
  return (await heard(freighterApi.signTransaction(xdr, { networkPassphrase: NETWORK, address }))).signedTxXdr
}

/** Signs what the server asked of a supplier: with a key of this page, or in the wallet. */
export async function signRequest(request: Request, address: string, secret = ""): Promise<string> {
  if (secret) return signBytes(secret, request.payload)
  if (!request.transaction) return walletSigns(request.payload, address)
  const signed = StellarSdk.TransactionBuilder.fromXDR(await walletSignsTransaction(request.transaction, address), NETWORK)
  return base64(signed.signatures.at(-1)!.signature.value())
}

/** The contract call that a request asks to sign. */
export function callIn({ payload }: Request) {
  const plain: Record<string, { invocation: Call }> = JSON.parse(JSON.stringify(StellarSdk.xdr.HashIdPreimage.fromXDR(payload, "base64")))
  return Object.values(plain)[0].invocation
}

/** Stops when a request is not for this call of this contract. `last`: its last words, as text.
 *  `after`: how many more words come after those. */
export function sureOf(request: Request, contract: string, name: string, last: string[], after = 0) {
  if (request.practice) return
  const call = callIn(request).function.contract_fn,
    asked = call && [
      call.function_name,
      ...call.args.slice(call.args.length - after - last.length, call.args.length - after).map((a) => `${Object.values(a)[0]}`),
    ]
  if (call?.contract_address !== contract || `${asked}` !== `${[name, ...last]}`)
    throw new Error("The request does not match. Nothing was signed.")
}

// ---- the keys of a person of the company ----

/** Makes this page's key if there is none, and tells the server. `own`: a wallet's address or, in practice and in the
 *  demo, the key that is played with. */
export async function takeThisPage(me: Me, own: { address?: string; secret?: string } = {}) {
  const page = kept(me.name).page ?? newSecret()
  keep(me.name, own.secret ? { page, own: own.secret } : { page })
  await api("key", {
    page: publicOf(page),
    page_signature: await signature(page, new TextEncoder().encode(me.page_words)),
    address: own.secret ? publicOf(own.secret) : (own.address ?? ""),
  })
}
export const isThisPage = (me: Me) => {
  const { page } = kept(me.name)
  return !!page && publicOf(page) === me.page
}

export type Checked = { facts: [string, string][]; lines: CheckedLine[]; onNetwork: boolean; notice: string; send: () => Promise<string> }

/** Prepares something to sign and checks it without believing the server (pages/check.js). Nothing is signed yet:
 *  `send` does that, and gives the transaction. In the demo `as` is the person that is played. */
export async function prepare(me: Me, purpose: string, subject: string | number = "", code = "", as = ""): Promise<Checked> {
  const asPerson = async <T>(path: string, body: object) => {
    play(as)
    try {
      return await api<T>(path, body)
    } finally {
      play("")
    }
  }
  const { page, own, known } = kept(me.name),
    address = me.address || me.page
  if (!page) throw new Error("This browser has no key for this page. Open the first page.")
  const request = await asPerson<SignRequest>("sign/begin", { purpose, subject: String(subject) })
  const result = await BankfileCheck.check({ request, purpose, me: address, page: publicOf(page), code, known })
  const send = async () => {
    const page_signature = await signBytes(page, request.page_payload)
    const mine = !me.address ? page_signature : own ? await signBytes(own, request.payload) : await walletSigns(request.payload, address)
    const { tx } = await asPerson<Done>("sign/finish", { id: request.id, signature: mine, page_signature })
    keep(me.name, { known: result.known })
    return tx
  }
  return { ...result, notice: request.notice, send }
}

// ---- the code in a private link ----

/** A new code for a supplier: `secret` goes into the link, `open` to the contract. */
export function newCode() {
  const pair = Keypair.random()
  return {
    secret: pair.secret(),
    open: Array.from(pair.rawPublicKey(), (b) => b.toString(16).padStart(2, "0")).join(""),
  }
}
/** What the holder of a link signs with its code: pay this supplier of this company at this address. `payee` is empty for a company
 *  further down the chain, which has no bank account there. The same words always give the same signature. */
export function signedWithCode(secret: string, contract: string, payee: string, address: string) {
  const plain = (a: string) => new Uint8Array(new StellarSdk.Address(a).toScVal().toXDR())
  const parts = [plain(contract), Uint8Array.from(payee.match(/../g) ?? [], (p) => parseInt(p, 16)), plain(address)]
  const all = new Uint8Array(parts.reduce((n, p) => n + p.length, 0))
  parts.reduce((at, p) => (all.set(p, at), at + p.length), 0)
  return base64(Keypair.fromSecret(secret).sign(all))
}
/** An order in one text, signed by this page, so that the server cannot change the contact later. */
export const orderText = (o: NewOrder) => JSON.stringify([o.supplier, o.contact])
export const signOrder = (name: string, order: NewOrder) => {
  firstSeen(name, orderText(order))
  return signature(kept(name).page!, new TextEncoder().encode(orderText(order)))
}
/** When this page first knew an order or a bill. Kept here, so a hacked server cannot change it. */
export function firstSeen(name: string, what: string) {
  const seen = { [what]: Date.now(), ...kept(name).seen }
  keep(name, { seen })
  return seen[what]
}
export async function isMyOrder(name: string, order: SignedOrder) {
  const { page } = kept(name)
  try {
    return !!page && Keypair.fromSecret(page).verify(await digest(new TextEncoder().encode(orderText(order))), bytes(order.signature))
  } catch {
    return false
  }
}
