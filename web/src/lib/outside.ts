// The programs that the page loads beside its own: Stellar's library, the page library of the wallet, and our check (../../../pages).
// Only what is used here has a type.
import type { CheckedLine, PayAnswer, SignRequest } from "./answers"

type Signed = { signature: { value(): Uint8Array } }
export type Envelope = { sign(key: Pair): void; toXDR(): string; signatures: Signed[] }
export type Pair = {
  secret(): string
  publicKey(): string
  rawPublicKey(): Uint8Array
  sign(data: Uint8Array): Uint8Array
  verify(data: Uint8Array, signature: Uint8Array): boolean
}
interface Builder {
  addOperation(operation: object): Builder
  addMemo(memo: object): Builder
  setTimeout(seconds: number): Builder
  build(): Envelope
}
interface Network {
  getAccount(address: string): Promise<object>
  sendTransaction(tx: Envelope): Promise<{ hash: string }>
  pollTransaction(hash: string, options: { attempts: number }): Promise<{ status: string }>
}
/** The plain text form of a signed call: names, and values that stand under the name of their kind. */
export type Call = { function: { contract_fn?: { contract_address: string; function_name: string; args: Record<string, unknown>[] } } }
type Stellar = {
  Keypair: { random(): Pair; fromSecret(secret: string): Pair; fromPublicKey(address: string): Pair }
  TransactionBuilder: {
    new (account: object, options: { fee: string; networkPassphrase: string }): Builder
    fromXDR(xdr: string, network: string): Envelope
  }
  Address: new (address: string) => { toScVal(): { toXDR(): Uint8Array } }
  Asset: new (code: string, issuer: string) => object
  Memo: { hash(value: Uint8Array): object; text(value: string): object; id(value: string): object }
  Operation: { payment(what: { destination: string; asset: object; amount: string }): object }
  WebAuth: {
    readChallengeTx(xdr: string, server: string, network: string, home: string, login: string): { clientAccountID: string }
  }
  rpc: { Server: new (url: string) => Network }
  xdr: { HashIdPreimage: { fromXDR(xdr: string, format: "base64"): object } }
}
type Said<T> = Promise<T & { error?: { code?: number; message?: string } }>
type Wallet = {
  isConnected(): Said<{ isConnected: boolean }>
  requestAccess(): Said<{ address: string }>
  getNetwork(): Said<{ networkPassphrase: string }>
  signAuthEntry(payload: string, how: object): Said<{ signedAuthEntry: string | ArrayLike<number> | null }>
  signTransaction(xdr: string, how: object): Said<{ signedTxXdr: string }>
}
/** What this browser remembers of a company, so that a later change is seen. */
export type Known = { contract: string; company: string; secret: string; names: Record<string, string> }
type Check = {
  pays(written: string, wallet: string, asked: PayAnswer): void
  check(what: { request: SignRequest; purpose: string; me: string; page: string; code: string; known?: Known }): Promise<{
    facts: [string, string][]
    lines: CheckedLine[]
    onNetwork: boolean
    known: Known
  }>
}

const page = window as unknown as { StellarSdk: Stellar; freighterApi: Wallet; BankfileCheck: Check }
export const { StellarSdk, freighterApi, BankfileCheck } = page
