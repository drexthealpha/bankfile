// Asks the company's server. It cannot change these pages: they come from another address.
import type { Refusal } from "./answers"

type Answer = { ok: boolean; status: number; json: () => Promise<unknown>; blob: () => Promise<Blob> }
type Problem = { problem?: string; refusal?: Refusal | null } | null
declare global {
  interface Window {
    /** The page that runs everything in the browser puts its own way of asking here (../../online). */
    bankfileAsk?: (method: string, path: string, headers: Record<string, string>, body?: BodyInit) => Promise<Answer>
  }
}

const remembered = (name: string) => {
  try {
    return localStorage.getItem(name) ?? ""
  } catch {
    return ""
  }
}
const remember = (name: string, value: string) => {
  try {
    localStorage.setItem(name, value)
  } catch {
    /* then it is asked again next time */
  }
}

/** The part of the address after the #: "/file/3?x=1" gives ["file", "3"] and {x: "1"}. */
export function place() {
  const [path, query] = location.hash.slice(1).split("?")
  return { path: path.split("/").filter(Boolean), query: new URLSearchParams(query) }
}
export const go = (path: string) => {
  location.hash = path
}

/** A link to a page of this server, for somebody on another computer. */
export const linkTo = (path: string) =>
  `${location.href.split("#")[0]}#/${path}${window.bankfileAsk || !server ? "" : `?server=${server}`}`

// A link names the server once. On one computer it is at the next port.
const local = ["localhost", "127.0.0.1"].includes(location.hostname)
const named = place().query.get("server")
if (named && remembered("bankfile-server") !== new URL(named).origin) {
  remember("bankfile-server", new URL(named).origin)
  try {
    sessionStorage.removeItem("bankfile-token") // it is for the other server
  } catch {
    /* nothing was kept */
  }
}
export const server = named
  ? new URL(named).origin
  : local
    ? `http://localhost:${Number(location.port) + 1}`
    : remembered("bankfile-server")

let token = ""
try {
  token = sessionStorage.getItem("bankfile-token") ?? ""
} catch {
  /* signed in for this page only */
}
export const signedIn = () => !!token
export function setToken(value: string) {
  token = value
  try {
    sessionStorage.setItem("bankfile-token", value)
  } catch {
    /* as above */
  }
}

/** The person that the guided demo plays now, "" everywhere else. */
let person = ""
export const play = (name: string) => {
  person = name
}

export class Refused extends Error {
  refusal?: Refusal | null
  constructor(answer: Problem) {
    super(answer?.problem ?? "The server gave no clear answer. Load the page again and look before you repeat it.")
    this.refusal = answer?.refusal
  }
}

async function ask(path: string, body?: object): Promise<Answer> {
  if (!server && !window.bankfileAsk) throw new Error("Open the link that your company gave you. It names the company's server.")
  const headers: Record<string, string> = {}
  if (token) headers.Authorization = `Bearer ${token}`
  if (person) headers["X-Demo-Person"] = person
  const form = body instanceof FormData
  if (body && !form) headers["Content-Type"] = "application/json"
  const method = body ? "POST" : "GET",
    content = form ? body : body && JSON.stringify(body)
  const answer = await (
    window.bankfileAsk
      ? window.bankfileAsk(method, `/api/${path}`, headers, content)
      : fetch(`${server}/api/${path}`, { method, headers, body: content })
  ).catch(() => {
    throw new Error("The company's server does not answer. Try again in a minute.")
  })
  if (answer.status === 401 && token) {
    setToken("")
    location.reload()
  }
  if (!answer.ok) throw new Refused((await answer.json().catch(() => null)) as Problem)
  return answer
}

/** Asks, or with `body` tells. `T`: what the server answers there, from ./answers. */
export const api = async <T = object>(path: string, body?: object): Promise<T> => (await ask(path, body)).json() as Promise<T>

/** For a button: tells the server, then looks again. */
export const post =
  (path: string, done: () => Promise<unknown>, body: object = {}) =>
  () =>
    api(path, body).then(done)

/** Hands a file of the server to the person. */
export async function save(path: string, name: string) {
  const link = document.createElement("a")
  link.href = URL.createObjectURL(await (await ask(path)).blob())
  link.download = name
  link.click()
}
