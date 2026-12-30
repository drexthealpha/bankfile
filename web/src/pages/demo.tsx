// The guided demo: one person plays everybody. Each step is the server's normal work, signed and checked as on the other pages.
import {
  BanknoteIcon,
  Building2Icon,
  CheckCheckIcon,
  CheckIcon,
  CopyIcon,
  EyeIcon,
  FileUpIcon,
  FingerprintIcon,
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
import { isMyOrder, keep, kept, newSecret, prepare, publicOf, signBytes, signCode, signOrder, takeThisPage, type Me } from "@/lib/keys"
import { api, go, play, save, server, setToken, signedIn, type Json } from "@/lib/server"
import { makeLink } from "@/pages/orders"
import { aboutBill, sayWhere } from "@/pages/supplier"

const STEEL = "DE89370400440532013000"
const ORDER = { supplier: "Steel Ltd", amount: "2000.00", contact: "office@steel.example" }
type Done = { text: string; links?: [string, string][] }
type Memory = {
  company: string
  done: Done[]
  tries: Record<string, Json>
  me: Record<string, Me>
  order?: Json
  token?: string
  code?: string
  steel?: string
  wallets?: string[] // of the two that Steel Ltd pays with a bill
  ore?: string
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
const act = (step: string, body: Json = {}) => api(`demo/do/${step}`, body)
const as = async (name: string, path: string, body?: Json) => {
  play(name)
  try {
    return await api(path, body)
  } finally {
    play("")
  }
}

export default function Demo({ about }: { about: Json }) {
  const [memory, set] = useState(() => load(about.id)),
    [state, look] = useState<Json>(),
    [touch, offer] = useState(false),
    [alone, playAlone] = useState(false)
  const now = useRef<HTMLDivElement>(null),
    wallet = useRef<Json>(null)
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
    const next = await api("demo/state")
    look(next)
    return next
  }
  useEffect(() => {
    const start = async () => {
      if (!signedIn()) setToken((await api("demo/start", {})).token)
      await refresh()
      const can =
        !about.practice &&
        !window.bankfileAsk &&
        window.isSecureContext &&
        (await window.PublicKeyCredential?.isUserVerifyingPlatformAuthenticatorAvailable?.())
      offer(!!can)
    }
    start().catch((error: Error) => look({ failed: error.message }))
  }, []) // eslint-disable-line
  const startAgain = async () => {
    await api("demo/again", {})
    for (;;) {
      await new Promise((next) => setTimeout(next, 500))
      const now = await api("about").catch(() => about)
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
    offer(false)
    const timer = setInterval(() => {
      const place = document.querySelector("[role=dialog]") ?? now.current,
        button = place?.querySelector<HTMLButtonElement>("[data-slot=button]")
      if (at > 10 || place?.querySelector("[role=alert]")) playAlone(false)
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
        await takeThisPage((await api("home")).me, approves ? { secret: newSecret() } : {})
        me[name] = (await api("home")).me
      } finally {
        play("")
      }
    }
    const { id } = memory.order ?? (await as("dora", "orders", { ...ORDER, signature: await signOrder("dora", ORDER) }))
    if (!(await api("demo/state")).open) await act("open")
    const { contract } = await refresh()
    await done(
      "A new contract holds 10000.00 test euro. Ben and Carla are its approvers, and above 1000.00 a day both must agree.",
      contract ? [["The contract", `${site}/contract/${contract}`]] : [],
      { me, order: { ...ORDER, id } },
    )
  }
  const ask = async () => {
    const order = (await as("dora", "orders")).mine[0]
    if (!(await isMyOrder("dora", order))) throw new Error("This is not what Dora wrote down.")
    const { code } = await makeLink(memory.me.dora, order, STEEL, "dora"),
      { token } = await as("dora", `orders/${order.id}/link`, { account: STEEL })
    await done(
      `Dora sent a private link to ${ORDER.contact}, the contact of her order. The third bill, from "Steel Limited" with another account, is not for her order. It may be a thief's, so it stays on hold.`,
      [],
      { token, code },
    )
  }
  const answer = async () => {
    const info = await api(`supplier/${memory.token}`),
      secret = newSecret()
    const hash = await sayWhere(memory.token!, info, memory.code!, publicOf(secret), secret)
    await done(
      "Steel Ltd opened its link and signed. Nobody else can say where it is paid, not even this server.",
      [["The transaction", hash]],
      { steel: secret },
    )
  }
  // A browser asks for a finger only right after a press, so making the wallet and signing are two.
  const touched = async () => {
    if (!wallet.current) {
      const { SupplierWallet } = await import("@/wallet/wallet.js")
      const made = new SupplierWallet(server, await api(`wallet/invite/${memory.token}`), memory.token)
      await made.create()
      wallet.current = made
      return look({ ...state })
    }
    const info = await api(`supplier/${memory.token}`),
      address = wallet.current.kit.contractId
    await wallet.current.link(signCode(memory.code!, info.address, info.payee, address))
    await wallet.current.backUpWithKey(wallet.current.newKey())
    await done(
      "Steel Ltd made a wallet with a fingerprint, face or screen lock, and signed. It installed nothing, and the company paid the fees.",
      [["The wallet", `${site}/contract/${address}`]],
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
      if (tries > 90) throw new Error(batch.problem || "The payment is not confirmed yet.")
      await new Promise((next) => setTimeout(next, 1000))
    }
  }
  const batch = state.files[0]?.batch,
    second = state.files[1]?.batch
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
      title: "A company opens its account",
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
          await done("All bills are on hold: we have never paid these accounts.", [["The file", "demo/files/bank-file-1.xml"]])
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
      who: "Steel Ltd, supplier",
      title: "The supplier says where to be paid",
      icon: WalletIcon,
      text: touch
        ? "This browser offers a fingerprint, face or screen lock, so the demo uses it."
        : "This browser offers no fingerprint, face or screen lock, so the demo uses a test wallet.",
      button: () =>
        touch ? (
          <>
            {simple(
              wallet.current ? "Steel Ltd says: pay me here" : "Steel Ltd makes a wallet",
              FingerprintIcon,
              "Use your fingerprint, face or screen lock",
              touched,
            )}
            <Button variant="ghost" onClick={() => offer(false)}>
              <WalletIcon />
              Use a test wallet
            </Button>
          </>
        ) : (
          simple("Steel Ltd signs with a test wallet", WalletIcon, "Signing", answer)
        ),
    },
    { who: "Ben, approver", title: "First approval", icon: CheckCheckIcon, button: () => approve("ben", "Ben") },
    { who: "Carla, approver", title: "Second approval, and payment", icon: BanknoteIcon, button: () => approve("carla", "Carla") },
    {
      who: "Steel Ltd, supplier",
      title: "The supplier pays two others with one of your bills",
      icon: LinkIcon,
      text: "Its bill of 800.00 is approved for a day in two months. Steel Ltd owes Ore Ltd 500.00 and Truck BV 200.00 today. Nobody lends it money.",
      button: () => {
        const [name, cents] = memory.ore ? ["Truck BV", 20000] : ["Ore Ltd", 50000]
        return simple(`Steel Ltd pays ${name} ${money(cents)} with the bill`, LinkIcon, "Signing", async () => {
          const wallets = memory.wallets ?? (await act("wallets")).wallets,
            what = { cents, to: wallets[memory.ore ? 1 : 0] },
            info = await api(`supplier/${memory.token}`)
          const paid = await aboutBill(memory.token!, info, state.files[0].lines[4].id, what, memory.steel, wallet.current ?? undefined)
          if (!memory.ore) return change({ wallets, ore: paid || "done" })
          await done(
            "On its day the company sends 500.00 to Ore Ltd, 200.00 to Truck BV and 100.00 to Steel Ltd. The contract holds it to that, also if the approval is cancelled.",
            site
              ? [
                  ["Ore Ltd's part", memory.ore],
                  ["Truck BV's part", paid],
                ]
              : [],
          )
        })
      },
    },
    {
      who: "Steel Ltd, supplier",
      title: "The supplier wants a later bill paid now",
      icon: HandCoinsIcon,
      text: "Its bill of 600.00 is approved for a day in two months. Steel Ltd offers to take 588.00 today, and Ben agrees. Nobody else gets a part.",
      button: () =>
        simple("Steel Ltd offers, Ben pays", HandCoinsIcon, "Signing twice", async () => {
          const { id } = state.files[0].lines[3],
            info = await api(`supplier/${memory.token}`)
          const offered = await aboutBill(memory.token!, info, id, { cents: 58800 }, memory.steel, wallet.current ?? undefined),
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
      who: "Mill BV, customer",
      title: "A customer pays the company",
      icon: HandCoinsIcon,
      button: () =>
        simple("Mill BV pays invoice 2026-0042", BanknoteIcon, "The customer's wallet pays", async () => {
          const paid = await act("customer-pays")
          await done(
            `Mill BV paid 480.00 to ${paid.address.slice(0, 5)}...${paid.address.slice(-5)}, an address that exists for this invoice alone. So the money says which invoice it pays.`,
            [
              ["The payment page", paid.page],
              ["The payment", paid.tx],
            ],
          )
        }),
    },
    {
      who: "Ana, clerk",
      title: "The bank statement goes back",
      icon: ReceiptTextIcon,
      button: () =>
        simple("Ana makes the statement", ReceiptTextIcon, "Comparing with the contract", async () => {
          const made = await act("statement")
          await done(
            `It opens with ${money(made.opening)} and closes with ${money(made.closing)}. The accounting system reads it and marks the bills as paid.`,
            [["The statement (camt.053)", made.file]],
          )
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
    const asked = await as("carla", "sign/begin", { purpose: "approve", subject: String(second?.id) }),
      thief = newSecret()
    return {
      id: asked.id,
      signature: await signBytes(kept("carla").own!, asked.payload),
      page_signature: await signBytes(thief, asked.page_payload),
      key: publicOf(thief),
    }
  }
  const cheat = async (id: string) => {
    let said = await act(id, id === "other-page" ? await phished() : id === "pass-on-twice" ? {} : { batch: second?.id })
    while (said.sign) {
      const signed: Json = {}
      for (const key of [kept("ben").page!, kept("ben").own!, memory.steel!])
        if (said.sign[publicOf(key)]) signed[publicOf(key)] = await signBytes(key, said.sign[publicOf(key)])
      said = await act(id, { signed })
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
          Play a company that pays its suppliers, in eleven steps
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
                        rows={file.lines.map((l: Json) => [
                          <>
                            {l.name}
                            <br />
                            <span className="text-muted-foreground">{l.account}</span>
                          </>,
                          l.reference,
                          money(l.cents),
                          <div className="space-y-1">
                            <State of={l.state} />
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
                  {said && (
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
