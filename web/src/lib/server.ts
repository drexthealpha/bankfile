// Asks the company's server. These pages come from another address than that server, so it cannot change them.
export type Json = any // eslint-disable-line -- what the server says is checked where it matters: pages/check.js

type Answer = { ok: boolean; status: number; json: () => Promise<Json>; blob: () => Promise<Blob> }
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

// A link names the server once. On one computer it is at the next port.
const local = ["localhost", "127.0.0.1"].includes(location.hostname)
const named = place().query.get("server")
if (named) remember("bankfile-server", new URL(named).origin)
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
  refusal: Json
  constructor(answer: Json) {
    super(answer?.problem ?? "The server gave no clear answer. Load the page again and look before you repeat it.")
    this.refusal = answer?.refusal
  }
}

async function ask(path: string, body?: Json | FormData): Promise<Answer> {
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
  if (!answer.ok) throw new Refused(await answer.json().catch(() => null))
  return answer
}

/** Asks, or with `body` tells. */
export const api = async (path: string, body?: Json | FormData): Promise<Json> => (await ask(path, body)).json()

/** For a button: tells the server, then looks again. */
export const post =
  (path: string, done: () => Promise<unknown>, body: Json = {}) =>
  () =>
    api(path, body).then(done)

/** Hands a file of the server to the person. */
export async function save(path: string, name: string) {
  const link = document.createElement("a")
  link.href = URL.createObjectURL(await (await ask(path)).blob())
  link.download = name
  link.click()
}
