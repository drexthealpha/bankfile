// What the guided demo remembers in this browser, and how it acts as each of its people.
import { acceptAt, askWallet } from "@/components/wallet"
import type { Me, Order, Refusal, WalletAnswer } from "@/lib/answers"
import { keep, newSecret, publicOf } from "@/lib/keys"
import { api, play } from "@/lib/server"

/** One uploaded file of the demo company. */
export type DemoFile = {
  id: number
  name: string
  lines: {
    id: number
    name: string
    account: string
    reference: string
    cents: number
    state: string
    reason: string
    key: string
    tx: string
  }[]
  batch: { id: number; state: string; problem: string | null; approved_by: string[] } | null
}
export type DemoState = { open: boolean; begun: boolean; progress: string; contract: string; files: DemoFile[]; failed?: string }
export type Tried = { refusal?: Refusal; tx?: string; sign?: Record<string, string> }
export type Done = { text: string; links?: [string, string][] }
export type Memory = {
  company: string
  done: Done[]
  tries: Record<string, Tried>
  me: Record<string, Me>
  order?: Pick<Order, "id">
  token?: string
  code?: string
  steel?: string
  allowed?: boolean
  wallets?: string[] // of Ore Ltd, Truck Co and Mine Co, each made behind a link from who pays it
  ore?: string
  truck?: string
}
export const SLOT = "bankfile-demo"

export const load = (company: string): Memory => {
  try {
    const old = JSON.parse(localStorage.getItem(SLOT) ?? "null")
    if (old?.company === company) return old
    for (const name of Object.keys(localStorage)) if (name.startsWith("bankfile:")) localStorage.removeItem(name) // of the last company
  } catch {
    /* nothing is remembered */
  }
  return { company, done: [], tries: {}, me: {} }
}
export const act = <T = object,>(step: string, body: object = {}) => api<T>(`demo/do/${step}`, body)
export const as = async <T,>(name: string, path: string, body?: object) => {
  play(name)
  try {
    return await api<T>(path, body)
  } finally {
    play("")
  }
}

/** A company further down the chain has no wallet: who pays it sends it a link, and it makes one there. */
export async function makesWallet(path: string, about: object) {
  const { token, code } = await askWallet(path, about),
    { contract } = await api<WalletAnswer>(`wallet/${token}`),
    own = newSecret(),
    address = publicOf(own)
  await acceptAt(token, code, contract, address, own)
  keep(`wallet ${address}`, { own }) // so that its page can sign
  return address
}
