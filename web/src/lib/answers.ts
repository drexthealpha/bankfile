// What the server answers, by the page that asks. The server makes them in ../../../server/bankfile/api. A signature never depends on these types:
// what a person signs is checked again in ../../../pages/check.js.

export type About = {
  company: string
  id: string
  currency: string
  practice: boolean
  explorer: string
  open: boolean
  contract: string
  demo: boolean
}
export type Person = { name: string; role: string; address: string; page: string }
export type Me = Person & { known: boolean; page_words: string }

export type Order = {
  id: number
  supplier: string
  contact: string
  cents: number
  signature: string
  at: string
  account: string | null
  late: string[]
  known: string[]
  asked: boolean
}
/** What a colleague signs of an order, and what a link needs. */
export type SignedOrder = Pick<Order, "id" | "supplier" | "contact" | "signature">
export type NewOrder = { supplier: string; contact: string; amount?: string; account?: string | null }
export type UnknownBill = { id: string; name: string; reference: string; cents: number }
export type Orders = { mine: Order[]; bills: UnknownBill[]; waiting: number }

export type Batch = {
  id: number
  file_id: number
  total: number
  count: number
  state: string
  problem: string | null
  approvals_needed: number
}
export type Approval = { address: string; who: string; link: string }
export type LaterBill = { reference: string; cents: number; date: string; days: number; locked: number }
export type Limit = {
  id: string
  name: string
  now: number
  most: number
  asked: { cents: number; who: string } | null
  bills: LaterBill[]
}
export type FileRow = {
  id: number
  filename: string
  state: string
  uploaded_at: string
  uploaded_by: string
  paid: number
  held: number
  refused: number
  doubts: number
  open: number
  cents: number
}
export type Home = {
  me: Me
  open: boolean
  people: Person[] // before the account is open
  ready: boolean
  balance: number // from here on: once it is
  paused: boolean
  aside: { now: number; suppliers: Limit[] }
  left: number
  fees: { low?: boolean }
  waiting: Batch[]
  unknown: number
  files: FileRow[]
}

export type PassedOn = { to: string; cents: number; tx: string; locked?: boolean }
export type Line = {
  id: number
  batch_id: number | null
  name: string
  account: string
  reference: string
  amount_text: string
  cents: number
  date: string | null
  state: string
  hold: string | null
  reason: string
  numbers: string[]
  parts: PassedOn[]
  link: string
}
export type FileAnswer = {
  file: {
    id: number
    filename: string
    msg_id: string
    version: string
    state: string
    reason: string | null
    uploaded_at: string
    uploaded_by: string
    notes: string[]
    table: boolean
  }
  lines: Line[]
  batches: (Batch & { approvals: Approval[]; linkers: string[] })[]
}
export type Question = { about: string; text: string; choices: string[] }
export type Columns = {
  look?: {
    header_row: number | null
    headers: [at: number, letter: string, text: string, below: string[]][]
    questions: Question[]
    notes: string[]
  }
  chosen: Record<string, number>
  answers: Record<string, string>
}

export type Suppliers = {
  rows: {
    id: string
    name: string
    state: string
    address: string | null
    accounts: string[]
    order: { who: string; cents: number } | null
    change: { new: string; ready_at: number } | null
  }[]
}
export type People = {
  users: Person[]
  counted: { address: string; page: string }[]
  changes: { remove: string; add: string; page: string; by: string; ready_at: number }[]
}
export type LogAnswer = { rows: { at: string; who: string; what: string }[] }
export type Statements = {
  moves: { kind: string; cents: number; at: string; name: string; reference: string; memo: string; link: string }[]
  rows: { id: number; opening: number; closing: number; made_at: string }[]
  pay: string
}
export type PayAnswer = { address?: string; asset: string; reference: string; amount: string; sure: boolean }

/** A service that pays coins out to a bank. */
export type Bank = { name: string; coin: string; issuer: string }
export type WaitingBill = { id: number; reference: string; cents: number; date: string; key: string; parts: PassedOn[] }
export type PaidBill = { reference: string; cents: number; at: string; number: string; link: string; key: string; parts: PassedOn[] }
/** The supplier's page before its link was used, and after. */
export type NewSupplier = { bills?: undefined; supplier: string; company: string; address: string; payee: string; paid_at: string }
export type KnownSupplier = {
  company: string
  address: string
  bills: PaidBill[]
  waiting: WaitingBill[]
  room: number
  free: number
  bank: Bank | null
}
export type PartAnswer = {
  company: string
  address: string
  paid: (PassedOn & { link: string })[]
  date: string
  least: number
  aside: Record<string, number>
  locked: boolean
  contract: string
  bank: Bank | null
}
/** The approved bills of a company that is paid with a part, as they go along in its customer's payment. */
export type ToFollow = { batch: string; lines: string; due: number; cents: number }
export type WalletAnswer = { address: string; said: string; key: string; company: string; contract: string }

/** Something to sign. In practice the payload is plain text. */
export type Request = { id: string; address: string; payload: string; transaction: string; practice: boolean }
/** The same for a person of the company, with what the page checks before it is signed. */
export type SignRequest = Request & { page_payload: string; notice: string }
/** One line of a list to approve, as this browser worked it out. */
export type CheckedLine = {
  name: string
  account: string
  address: string
  cents: number
  seq: number
  due?: number
  invoices: string[]
  order: { who: string; supplier: string; cents: number; contact: string } | null
  looks?: string // another spelling of its number that the contract has paid
}
export type Refusal = { code?: string; name?: string; text: string }
/** Something was done: the transaction, when there is one. */
export type Done = { tx: string }
