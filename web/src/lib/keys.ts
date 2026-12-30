// What a person signs with: the wallet that he has, and the key of this page.
//
// The page's key is made here and stays here. The contract wants it next to the wallet. So a signature that a wallet
// gives on any other page is worth nothing.
import network from "../../../server/bankfile/ledger/network.json"
import { api, play, server, type Json } from "./server"

declare const StellarSdk: Json, BankfileCheck: Json, freighterApi: Json
const { Keypair } = StellarSdk
export const NETWORK = network.passphrase
type Kept = { page?: string; own?: string; finger?: Json; known?: Json; codes?: Record<string, string>; seen?: Record<string, number> }
export type Me = { name: string; role: string; address: string; page: string; known: boolean; page_words: string }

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
async function heard(asked: Promise<Json>) {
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

// ---- a fingerprint, face or screen lock as an approver's wallet ----

export const canTouch = () => window.isSecureContext && !!window.PublicKeyCredential && !window.bankfileAsk
const fingerWallet = async (info: Json) => new (await import("@/wallet/wallet.js")).SupplierWallet(server, info)

/** Makes the wallet, which is a small contract. The key never leaves the device, and works on this address only. */
export async function makeFinger(me: Me): Promise<string> {
  const info = await api("key/wallet", {}),
    wallet = await fingerWallet(info),
    address = await wallet.create()
  keep(me.name, { finger: { info, address, id: wallet.kit.credentialId } })
  return address
}
const plain = (made: Json) => JSON.parse(JSON.stringify(made))
/** The contract call that a request asks to sign. A request to a fingerprint wallet holds it twice, and must say the same. */
export function callIn({ entry, payload }: Json): Json {
  const wanted = Object.values<Json>(plain(StellarSdk.xdr.HashIdPreimage.fromXDR(payload, "base64")))[0].invocation
  if (
    entry &&
    JSON.stringify(plain(StellarSdk.xdr.SorobanAuthorizationEntry.fromXDR(entry, "base64")).root_invocation) !== JSON.stringify(wanted)
  )
    throw new Error(`The two requests to sign are not the same. ${NOTHING}`)
  return wanted
}
async function fingerSigns(name: string, request: Json, address: string) {
  const { finger } = kept(name)
  callIn(request)
  if (finger?.address !== address) throw new Error(`Your fingerprint wallet is in another browser. ${NOTHING}`)
  const wallet = await fingerWallet(finger.info)
  await wallet.kit.connectWallet({ contractId: address, credentialId: finger.id })
  return wallet.sign(request) as Promise<string>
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

export type Checked = { facts: [string, string][]; lines: Json[]; onNetwork: boolean; notice: string; send: () => Promise<string> }

/** Prepares something to sign and checks it without believing the server (pages/check.js). Nothing is signed yet:
 *  `send` does that, and gives the transaction. In the demo `as` is the person that is played. */
export async function prepare(me: Me, purpose: string, subject: string | number = "", code = "", as = ""): Promise<Checked> {
  const asPerson = async (path: string, body: Json) => {
    play(as)
    try {
      return await api(path, body)
    } finally {
      play("")
    }
  }
  const { page, own, known } = kept(me.name),
    address = me.address || me.page
  if (!page) throw new Error("This browser has no key for this page. Open the first page.")
  const request = await asPerson("sign/begin", { purpose, subject: String(subject) })
  const result = await BankfileCheck.check({ request, purpose, me: address, page: publicOf(page), code, known })
  const send = async () => {
    const page_signature = await signBytes(page, request.page_payload)
    const mine = !me.address
      ? page_signature
      : own
        ? await signBytes(own, request.payload)
        : address.startsWith("C")
          ? await fingerSigns(me.name, request, address)
          : await walletSigns(request.payload, address)
    const { tx } = await asPerson("sign/finish", { id: request.id, signature: mine, page_signature })
    keep(me.name, { known: result.known })
    return tx as string
  }
  return { ...result, notice: request.notice, send }
}

// ---- the code in a private link ----

/** A new code for a supplier: `secret` goes into the link, `open` to the contract. */
export function newCode() {
  const pair = Keypair.random()
  return {
    secret: pair.secret() as string,
    open: Array.from(pair.rawPublicKey() as Uint8Array, (b) => b.toString(16).padStart(2, "0")).join(""),
  }
}
/** What the holder of the link signs with the code: pay this supplier of this company at this address. */
export function signCode(secret: string, contract: string, payee: string, address: string) {
  const plain = (a: string) => new Uint8Array(new StellarSdk.Address(a).toScVal().toXDR())
  const parts = [plain(contract), Uint8Array.from(payee.match(/../g) ?? [], (p) => parseInt(p, 16)), plain(address)]
  const all = new Uint8Array(parts.reduce((n, p) => n + p.length, 0))
  parts.reduce((at, p) => (all.set(p, at), at + p.length), 0)
  return base64(Keypair.fromSecret(secret).sign(all))
}
/** An order in one text, signed by this page, so that the server cannot change the contact later. */
export const orderText = (o: Json) => JSON.stringify([o.supplier, o.contact])
export const signOrder = (name: string, order: Json) => {
  firstSeen(name, orderText(order))
  return signature(kept(name).page!, new TextEncoder().encode(orderText(order)))
}
/** When this page first knew an order or a bill. Kept here, so a hacked server cannot change it. */
export function firstSeen(name: string, what: string) {
  const seen = { [what]: Date.now(), ...kept(name).seen }
  keep(name, { seen })
  return seen[what]
}
export async function isMyOrder(name: string, order: Json) {
  const { page } = kept(name)
  try {
    return !!page && Keypair.fromSecret(page).verify(await digest(new TextEncoder().encode(orderText(order))), bytes(order.signature))
  } catch {
    return false
  }
}
