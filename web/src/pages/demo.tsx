// The guided demo: one person plays everybody. Each step is the server's normal work, signed and checked as on the other pages.
import {
  BanknoteIcon,
  Building2Icon,
  CheckCheckIcon,
  CheckIcon,
  CopyIcon,
  EyeIcon,
  FileUpIcon,
  FishIcon,
  HandCoinsIcon,
  LinkIcon,
  NotebookPenIcon,
  PlayIcon,
  ReceiptTextIcon,
  ShieldXIcon,
  SquareIcon,
  SquarePenIcon,
  StampIcon,
  UsersIcon,
  WalletIcon,
  type LucideIcon,
} from "lucide-react"
import { useEffect, useRef, useState, type ReactNode } from "react"
import { Do, Ledger, money, Notice, Rows, Sign, State, Task, Title, Waiting } from "@/components/parts"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { acceptAt, askWallet } from "@/components/wallet"
import { isMyOrder, keep, kept, newSecret, prepare, publicOf, signBytes, signOrder, takeThisPage } from "@/lib/keys"
import type { About, KnownSupplier, Me, NewSupplier, Order, PartAnswer, PassedOn, Refusal, SignRequest, WalletAnswer } from "@/lib/answers"
import { api, go, play, save, setToken, signedIn } from "@/lib/server"
import { makeLink } from "@/pages/orders"
import { passOn } from "@/pages/part"
import { aboutBill, sayWhere } from "@/pages/supplier"

const STEEL = "6200000000000000123"
const ORDER = { supplier: "Steel Ltd", amount: "2000.00", contact: "office@steel.example" }
/** One uploaded file of the demo company. */
type DemoFile = {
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
type DemoState = { open: boolean; begun: boolean; progress: string; contract: string; files: DemoFile[]; failed?: string }
type Tried = { refusal?: Refusal; tx?: string; sign?: Record<string, string> }
type Done = { text: string; links?: [string, string][] }
type Memory = {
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
const SLOT = "bankfile-demo"

const load = (company: string): Memory => {
  try {
    const old = JSON.parse(localStorage.getItem(SLOT) ?? "null")
    if (old?.company === company) return old
    for (const name of Object.keys(localStorage)) if (name.startsWith("bankfile:")) localStorage.removeItem(name) // of the last company
  } catch {
    /* nothing is remembered */
  }
  return { company, done: [], tries: {}, me: {} }
}
const act = <T = object,>(step: string, body: object = {}) => api<T>(`demo/do/${step}`, body)
const as = async <T,>(name: string, path: string, body?: object) => {
  play(name)
  try {
    return await api<T>(path, body)
  } finally {
    play("")
  }
}

/** A company further down the chain has no wallet: who pays it sends it a link, and it makes one there. */
async function makesWallet(path: string, about: object) {
  const { token, code } = await askWallet(path, about),
    { contract } = await api<WalletAnswer>(`wallet/${token}`),
    own = newSecret(),
    address = publicOf(own)
  await acceptAt(token, code, contract, address, own)
  keep(`wallet ${address}`, { own }) // so that its page can sign
  return address
}

export default function Demo({ about }: { about: About }) {
  const [memory, set] = useState(() => load(about.id)),
    [state, look] = useState<DemoState>(),
    [alone, playAlone] = useState(false)
  const now = useRef<HTMLDivElement>(null)
  const change = (more: Partial<Memory>) =>
    set((old) => {
      const next = { ...old, ...more }
      try {
        localStorage.setItem(SLOT, JSON.stringify(next))
      } catch {
        /* it goes on without */
      }
      return next
    })
  const refresh = async () => {
    const next = await api<DemoState>("demo/state")
    look(next)
    return next
  }
  useEffect(() => {
    const start = async () => {
      if (!signedIn()) setToken((await api<{ token: string }>("demo/start", {})).token)
      await refresh()
    }
    start().catch((error: Error) => look({ failed: error.message } as DemoState))
  }, [])
  const startAgain = async () => {
    await api("demo/again", {})
    for (;;) {
      await new Promise((next) => setTimeout(next, 500))
      const now = await api<About>("about").catch(() => about)
      if (now.id !== about.id) return location.reload()
    }
  }
  const at = memory.done.length
  useEffect(() => {
    if (at) now.current?.scrollIntoView({ block: "center", behavior: "smooth" })
  }, [at])
  // Only watch: stops at the cheats, or when something did not work.
  useEffect(() => {
    if (!alone) return
    const timer = setInterval(() => {
      const place = document.querySelector("[role=dialog]") ?? now.current,
        button = place?.querySelector<HTMLButtonElement>("[data-slot=button]")
      if (at > 12 || place?.querySelector("[role=alert]")) playAlone(false)
      else if (!button?.disabled) button?.click()
    }, 2500)
    return () => clearInterval(timer)
  }, [alone, at])
  const done = async (text: string, links: [string, string][] = [], more: Partial<Memory> = {}) => {
    await refresh()
    set((old) => old) // keeps the order of the two changes
    change({ ...more, done: [...memory.done, { text, links }] })
  }
  if (!state || state.failed) return <Waiting data={state} />
  if (state.begun && !kept("ben").own)
    return (
      <Task
        icon={Building2Icon}
        title="This demo company was made in another browser"
        text="Its keys are there. Here you can play with a new company."
        action={
          <Do icon={Building2Icon} busy="Starting a new company" act={startAgain}>
            Start a new company
          </Do>
        }
      />
    )
  const site = about.explorer,
    tx = (hash: string) => (site && hash ? `${site}/tx/${hash}` : "")

  const open = async () => {
    const me: Record<string, Me> = {}
    for (const [name, approves] of [
      ["ben", true],
      ["carla", true],
      ["ana", false],
      ["dora", false],
    ] as const) {
      keep(name, { known: undefined })
      play(name)
      try {
        await takeThisPage((await api<{ me: Me }>("home")).me, approves ? { secret: newSecret() } : {})
        me[name] = (await api<{ me: Me }>("home")).me
      } finally {
        play("")
      }
    }
    const { id } = memory.order ?? (await as<Pick<Order, "id">>("dora", "orders", { ...ORDER, signature: await signOrder("dora", ORDER) }))
    if (!(await api<DemoState>("demo/state")).open) await act("open")
    const { contract } = await refresh()
    await done(
      "A new contract holds 2000.00 test dollars, worth nothing. Ben and Carla are its approvers, and above 1000.00 a day both must agree.",
      contract ? [["The contract", `${site}/contract/${contract}`]] : [],
      { me, order: { ...ORDER, id } },
    )
  }
  const ask = async () => {
    const order = (await as<{ mine: Order[] }>("dora", "orders")).mine[0]
    if (!(await isMyOrder("dora", order))) throw new Error("This is not what Dora wrote down.")
    const { code } = await makeLink(memory.me.dora, order, STEEL, "dora"),
      { token } = await as<{ token: string }>("dora", `orders/${order.id}/link`, { account: STEEL })
    await done(
      `Dora sent a private link to ${ORDER.contact}, the contact of her order. The third bill, from "Steel Limited" with another account, is not for her order. It may be a thief's, so it stays on hold.`,
      [],
      { token, code },
    )
  }
  const answer = async () => {
    const info = await api<NewSupplier>(`supplier/${memory.token}`),
      secret = newSecret()
    const hash = await sayWhere(memory.token!, info, memory.code!, publicOf(secret), secret)
    await done(
      "Steel Ltd opened its link and signed. Nobody else can say where it is paid, not even this server.",
      [["The transaction", hash]],
      { steel: secret },
    )
  }
  const approved = async (hash: string, name: string) => {
    for (let tries = 0; ; tries++) {
      const { lines, batch } = (await refresh()).files[0]
      if (name === "ben") return done("Ben approved. It is above 1000.00, so nothing is paid yet.", [["Ben's approval", tx(hash)]])
      if (lines[0].state === "paid")
        return done(
          "Steel Ltd is paid: 1730.00 for three invoices. The money left as soon as Carla approved. Two more, of 600.00 and 800.00, wait for their day.",
          [
            ["The payment", lines[0].tx],
            ["What Steel Ltd sees", `#/supplier/${memory.token}`],
          ],
        )
      if (tries > 90) throw new Error(batch?.problem || "The payment is not confirmed yet.")
      await new Promise((next) => setTimeout(next, 1000))
    }
  }
  const batch = state.files[0]?.batch,
    second = state.files.find((file) => file.name === "bank-file-2.xml")?.batch
  const simple = (label: string, icon: LucideIcon, busy: string, work: () => Promise<void>) => (
    <Do icon={icon} busy={busy} act={work}>
      {label}
    </Do>
  )
  const approve = (name: string, label: string) => (
    <Sign
      me={memory.me[name]}
      as={name}
      purpose="approve"
      subject={batch?.id}
      icon={CheckCheckIcon}
      title={`${label}: approve these payments?`}
      label={`${label} checks and approves`}
      done={(hash) => approved(hash, name)}
    />
  )
  const steps: { who: string; title: string; icon: LucideIcon; text?: string; button: () => ReactNode }[] = [
    {
      who: "Ben",
      title: "An importer opens its account",
      icon: Building2Icon,
      button: () => simple("Make the company", Building2Icon, state.progress || "Making it on Stellar's test network", open),
    },
    {
      who: "Ana, clerk",
      title: "The accounting system's bank file is uploaded",
      icon: FileUpIcon,
      button: () =>
        simple("Ana uploads the file", FileUpIcon, "Checking every line", async () => {
          await act("upload", { file: 1 })
          await done(
            "Four bills are from Steel Ltd in Singapore, with a plain account number. All are on hold: we have never paid these accounts.",
            [["The file", "demo/files/bank-file-1.xml"]],
          )
        }),
    },
    {
      who: "Dora, colleague",
      title: "The colleague who ordered confirms it",
      icon: NotebookPenIcon,
      text: `Dora wrote this down when she ordered: Steel Ltd, up to 2000.00, ${ORDER.contact}.`,
      button: () => simple("Dora says: that bill is for my order", NotebookPenIcon, "Telling the contract", ask),
    },
    {
      who: "Steel Ltd, supplier in Singapore",
      title: "The supplier says where to be paid",
      icon: WalletIcon,
      button: () => simple("Steel Ltd signs with a test wallet", WalletIcon, "Signing", answer),
    },
    { who: "Ben, approver", title: "First approval", icon: CheckCheckIcon, button: () => approve("ben", "Ben") },
    { who: "Carla, approver", title: "Second approval, and payment", icon: BanknoteIcon, button: () => approve("carla", "Carla") },
    {
      who: "Steel Ltd, supplier",
      title: "One bill pays three companies in a row, before the money is there",
      icon: LinkIcon,
      text: "The bill of 800.00 is approved for a day in two months. Steel Ltd owes Ore Ltd 500.00 and Truck Co 200.00 today. Ore Ltd owes Mine Co 300.00. All pay with this one bill, and nobody lends them money. None of the three has a wallet, so each makes one behind a link from who pays it. The importer holds only 270.00 now, so the parts wait for its next customer.",
      button: () => {
        const bill = state.files[0].lines[4],
          wallets = memory.wallets ?? []
        const pays = async (to: string, cents: number) =>
          (await aboutBill(
            memory.token!,
            await api<KnownSupplier>(`supplier/${memory.token}`),
            bill.id,
            { cents, to, waits: true },
            memory.steel,
          )) || "done"
        if (!memory.allowed)
          return simple("Ben and Carla let Steel Ltd use up to 1000.00", CheckCheckIcon, "Signing twice", async () => {
            for (const name of ["ben", "carla"]) await (await prepare(memory.me[name], "allow", `${bill.account}|100000`, "", name)).send()
            change({ allowed: true })
          })
        if (!memory.ore)
          return simple("Steel Ltd pays Ore Ltd 500.00 with the bill", LinkIcon, "Signing", async () => {
            const ore = await makesWallet(`supplier/${memory.token}/wallet`, { line: bill.id })
            change({ wallets: [ore], ore: await pays(ore, 50000) })
          })
        if (!memory.truck)
          return simple("Steel Ltd pays Truck Co 200.00 with it", LinkIcon, "Signing", async () => {
            const truck = await makesWallet(`supplier/${memory.token}/wallet`, { line: bill.id })
            change({ wallets: [wallets[0], truck], truck: await pays(truck, 20000) })
          })
        return simple("Ore Ltd pays Mine Co 300.00 with its part", LinkIcon, "Signing", async () => {
          const { address } = await api<PartAnswer>(`part/${bill.key}`),
            mine = await makesWallet(`part/${bill.key}/wallet`, { address: wallets[0] }),
            paid = await passOn(bill.key, address, wallets[0], mine, 30000)
          await done(
            "200.00 waits for Ore Ltd, 300.00 for Mine Co and 200.00 for Truck Co. None of the importer's money is locked yet, and it can still cancel.",
            [
              ["What Ore Ltd sees", `#/part/${bill.key}/${wallets[0]}`],
              ["What Mine Co sees", `#/part/${bill.key}/${mine}`],
              ["Ore Ltd's part", site && memory.ore!],
              ["Truck Co's part", site && memory.truck!],
              ["Mine Co's part", paid],
            ],
            { wallets: [...wallets, mine] },
          )
        })
      },
    },
    {
      who: "Mill BV, customer",
      title: "One customer payment locks the money for the whole chain",
      icon: HandCoinsIcon,
      button: () =>
        simple("Mill BV pays invoice 2026-0042", BanknoteIcon, "The customer's wallet pays", async () => {
          const paid = await act<{ tx: string; locked: string[]; page: string }>("customer-pays")
          await done(
            `Mill BV paid 1480.00 to an address that exists for this invoice alone. The contract then locked 700.00 at once for Ore Ltd, Mine Co and Truck Co. The importer cannot use that money for anything else, and a cancel no longer stops it.`,
            [
              ["The payment page", paid.page],
              ["The payment", paid.tx],
              ["The lock", paid.locked[0]],
              ["What Mine Co sees now", `#/part/${state.files[0].lines[4].key}/${memory.wallets?.[2]}`],
            ],
          )
        }),
    },
    {
      who: "Ben, Steel Ltd and Ore Ltd",
      title: "A small bill, due in one minute, pays the same three companies",
      icon: LinkIcon,
      text: "Two months are too long to wait here. So Ana uploads a bill of 90.00 that is due in one minute. Ben approves it. Steel Ltd pays Ore Ltd 60.00 with it, and Ore Ltd pays Mine Co 40.00.",
      button: () =>
        simple("Ben approves, and both pay with it", LinkIcon, "Three signatures, before its day", async () => {
          await act("small-bill")
          const file = (await refresh()).files.at(-1)!,
            [bill] = file.lines,
            [ore, , mine] = memory.wallets!,
            info = () => api<KnownSupplier>(`supplier/${memory.token}`)
          await (await prepare(memory.me.ben, "approve", file.batch!.id, "", "ben")).send()
          await aboutBill(memory.token!, await info(), bill.id, { cents: 6000, to: ore }, memory.steel)
          await passOn(bill.key, (await info()).address, ore, mine, 4000)
          await done("The contract holds 20.00 for Ore Ltd and 40.00 for Mine Co. The last step shows what happens when the day comes.")
        }),
    },
    {
      who: "Steel Ltd, supplier",
      title: "The supplier wants a later bill paid now",
      icon: HandCoinsIcon,
      text: "Its bill of 600.00 is approved for a day in two months. Steel Ltd offers to take 588.00 today, and Ben agrees. Nobody else gets a part.",
      button: () =>
        simple("Steel Ltd offers, Ben pays", HandCoinsIcon, "Signing twice", async () => {
          const { id } = state.files[0].lines[3],
            info = await api<KnownSupplier>(`supplier/${memory.token}`)
          const offered = await aboutBill(memory.token!, info, id, { cents: 58800 }, memory.steel),
            paid = await (await prepare(memory.me.ben, "early", id, "", "ben")).send()
          await done("Steel Ltd has its money two months before the day, and the company keeps 12.00.", [
            ["The offer", offered],
            ["The payment", tx(paid)],
          ])
        }),
    },
    {
      who: "Ana, clerk",
      title: "Next week's file asks for a paid invoice again",
      icon: ShieldXIcon,
      button: () =>
        simple("Ana uploads the next file", FileUpIcon, "Checking every line", async () => {
          await act("upload", { file: 2 })
          await done("Two bills are stopped, because both were paid last week. One has its number written in another way this time.", [
            ["The file", "demo/files/bank-file-2.xml"],
          ])
        }),
    },
    {
      who: "Ana, clerk",
      title: "The bank statement goes back",
      icon: ReceiptTextIcon,
      button: () =>
        simple("Ana makes the statement", ReceiptTextIcon, "Comparing with the contract", async () => {
          const made = await act<{ opening: number; closing: number; file: string }>("statement")
          await done(
            `It opens with ${money(made.opening)} and closes with ${money(made.closing)}. The accounting system reads it and marks the bills as paid.`,
            [["The statement (camt.053)", made.file]],
          )
        }),
    },
    {
      who: "Mine Co, at the end of the chain",
      title: "The day of the small bill comes, and Mine Co is paid",
      icon: BanknoteIcon,
      button: () =>
        simple("See what Mine Co got", BanknoteIcon, "Waiting for the hour of the bill", async () => {
          for (let tries = 0; ; tries++) {
            const now = await act<{ paid: boolean; key: string; parts: PassedOn[] }>("small-bill-paid"),
              mine = now.parts.find((part) => part.to === memory.wallets![2])!
            if (now.paid)
              return done(
                "One payment gave Mine Co 40.00, Ore Ltd 20.00 and Steel Ltd 30.00, each in its own wallet. Mine Co made that wallet in its browser. In Circle's digital dollars or euros, its page also sends the money to its bank.",
                [
                  ["The payment", mine.tx],
                  ["What Mine Co sees", `#/part/${now.key}/${mine.to}`],
                ],
              )
            if (tries > 90) throw new Error("The payment is not confirmed yet. Press again in a minute.")
            await new Promise((next) => setTimeout(next, 2000))
          }
        }),
    },
  ]
  const cheats: [string, string, string, LucideIcon][] = [
    [
      "other-page",
      "Sign on a thief's page",
      "Carla gets a false link. Her own wallet signs the 1320.00 there, on a page that looks like the company's.",
      FishIcon,
    ],
    ["pay-again", "Pay an invoice again", "The server sends the paid bill of 1250.00 once more.", CopyIcon],
    ["change-amount", "Change an amount", "Two people approved 1250.00. The server asks to pay 12500.00.", SquarePenIcon],
    ["let-in", "Let a thief in", "The server says that Steel Ltd is now paid at the server's own account.", ShieldXIcon],
    memory.steel
      ? [
          "pass-on-twice",
          "Pay with one bill twice",
          "Ben approves 100.00. Steel Ltd pays its own supplier with all of that bill, and then another one.",
          HandCoinsIcon,
        ]
      : ["pass-on", "Pay with a paid bill", "Steel Ltd pays its own supplier with a bill that was paid already.", HandCoinsIcon],
    ["approve-twice", "Approve twice", "1320.00 needs two people. Ben approves it, and then once more in Carla's place.", StampIcon],
  ]
  // What a thief's page gets: the real request, signed by Carla's wallet and by a key that the thief made.
  const phished = async () => {
    const asked = await as<SignRequest>("carla", "sign/begin", { purpose: "approve", subject: String(second?.id) }),
      thief = newSecret()
    return {
      id: asked.id,
      signature: await signBytes(kept("carla").own!, asked.payload),
      page_signature: await signBytes(thief, asked.page_payload),
      key: publicOf(thief),
    }
  }
  const cheat = async (id: string) => {
    let said = await act<Tried>(
      id,
      id === "other-page" ? await phished() : id === "pass-on-twice" ? { to: memory.wallets![1] } : { batch: second?.id },
    )
    while (said.sign) {
      const signed: Record<string, string> = {}
      for (const key of [kept("ben").page!, kept("ben").own!, memory.steel!])
        if (said.sign[publicOf(key)]) signed[publicOf(key)] = await signBytes(key, said.sign[publicOf(key)])
      said = await act<Tried>(id, { signed, to: memory.wallets![1] })
    }
    await refresh()
    change({ tries: { ...memory.tries, [id]: said } })
  }
  const press = (id: string, label: string, Icon: LucideIcon) =>
    id !== "approve-twice" || second?.approved_by.includes("ben") ? (
      <Do size="sm" variant="outline" icon={Icon} busy="Asking the contract" act={() => cheat(id)}>
        {label}
      </Do>
    ) : (
      <Sign
        me={memory.me.ben}
        as="ben"
        size="sm"
        variant="outline"
        purpose="approve"
        subject={second?.id}
        icon={Icon}
        title="Ben: approve this payment?"
        label={label}
        done={() => cheat(id)}
      />
    )

  const file = state.files.at(-1)
  return (
    <>
      <div className="space-y-3 py-6">
        <h1 className="max-w-3xl text-3xl font-semibold tracking-tight md:text-5xl">
          Approve one bill, and it pays a whole chain of companies
        </h1>
        <p className="text-lg text-muted-foreground">
          Play an importer that pays a supplier in Singapore in digital dollars, in thirteen steps
          {about.practice ? "" : " on Stellar's test network"}. One bill is from a thief, and two were already paid. See which ones get
          money, and then try to cheat.
        </p>
        {at < steps.length && (
          <Button variant="outline" onClick={() => playAlone(!alone)}>
            {alone ? <SquareIcon /> : <PlayIcon />}
            {alone ? "Stop" : "Only watch: it plays by itself"}
          </Button>
        )}
      </div>
      <ol>
        {steps.map((step, i) => {
          const was = memory.done[i],
            Icon = was ? CheckIcon : step.icon
          return (
            <li key={step.title} className="relative flex gap-4 pb-6 last:pb-0" aria-current={i === at ? "step" : undefined}>
              {i < steps.length - 1 && <span className={`absolute top-10 bottom-0 left-5 w-px ${was ? "bg-primary" : "bg-border"}`} />}
              <span
                className={`flex size-10 shrink-0 items-center justify-center rounded-full border ${was ? "border-primary text-primary" : i === at ? "border-primary bg-primary text-primary-foreground" : "text-muted-foreground"}`}
              >
                <Icon className="size-5" aria-label={was ? "Done" : undefined} />
              </span>
              {was ? (
                <p className="min-w-0 pt-2">
                  <b className="font-medium">{step.title}.</b> <span className="text-muted-foreground">{was.text}</span>{" "}
                  {was.links
                    ?.filter(([, to]) => to)
                    .map(([label, to]) => (
                      <span key={label} className="mr-3">
                        {to.includes("#/") ? ( // our own page, in this tab: without an install the server lives in it
                          <a className="underline underline-offset-4" href={to.slice(to.indexOf("#"))}>
                            {label}
                          </a>
                        ) : to.startsWith("http") ? (
                          <Ledger href={to}>{label}</Ledger>
                        ) : (
                          <button
                            className="cursor-pointer underline underline-offset-4"
                            onClick={() => save(to.replace("/api/", ""), to.split("/").at(-1)!)}
                          >
                            {label}
                          </button>
                        )}
                      </span>
                    ))}
                </p>
              ) : i === at ? (
                <div ref={now} className="min-w-0 flex-1">
                  <Task
                    icon={step.icon}
                    title={
                      <>
                        {step.title}
                        <Badge variant="secondary" className="ml-auto">
                          {step.who}
                        </Badge>
                      </>
                    }
                    text={step.text}
                    action={step.button()}
                  >
                    {file && at > 1 && (
                      <Rows
                        heads={["Supplier", "Invoice", "Amount", "State"]}
                        rows={file.lines.map((l) => [
                          <>
                            {l.name}
                            <br />
                            <span className="text-muted-foreground">{l.account}</span>
                          </>,
                          l.reference,
                          money(l.cents),
                          <div className="space-y-1">
                            <State of={l.state === "batched" && file.batch?.state === "approved" ? "early" : l.state} />
                            {l.state === "held" && <p className="text-sm">{l.reason}</p>}
                          </div>,
                        ])}
                      />
                    )}
                  </Task>
                </div>
              ) : (
                <p className="flex min-w-0 flex-1 flex-wrap items-center gap-x-4 pt-2 text-muted-foreground">
                  {step.title}
                  <span className="text-sm">{step.who}</span>
                </p>
              )}
            </li>
          )
        })}
      </ol>
      {at >= steps.length && (
        <div ref={now} className="space-y-4">
          <Title icon={ShieldXIcon}>Now cheat, as if this server were hacked</Title>
          <div className="grid gap-4 md:grid-cols-2">
            {cheats.map(([id, title, text, icon]) => {
              const said = memory.tries[id]
              return (
                <Task key={id} icon={icon} title={title} text={text} action={press(id, title, icon)}>
                  {said?.refusal && (
                    <Notice kind="good" title="Refused: no money moved">
                      {said.refusal.text[0].toUpperCase() + said.refusal.text.slice(1).replace(/\.$/, "")}.{" "}
                      {said.tx ? <Ledger href={said.tx}>The refused transaction</Ledger> : null}
                    </Notice>
                  )}
                </Task>
              )
            })}
          </div>
          <Title icon={EyeIcon}>Look at the normal pages</Title>
          <div className="flex flex-wrap gap-2">
            {["ana", "ben", "carla", "dora"].map((name) => (
              <Do
                key={name}
                variant="outline"
                icon={UsersIcon}
                act={async () => {
                  await api(`demo/as/${name}`, {})
                  go("/start")
                }}
              >
                As {name[0].toUpperCase() + name.slice(1)}
              </Do>
            ))}
          </div>
        </div>
      )}
    </>
  )
}
