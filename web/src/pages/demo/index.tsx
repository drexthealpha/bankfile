// The guided demo: one person plays everybody. Each step is the server's normal work, signed and checked as on the other pages.
import { Building2Icon, CheckIcon, EyeIcon, LinkIcon, PlayIcon, SquareIcon, UsersIcon } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { Cheats } from "@/components/cheats"
import { Do, Ledger, money, Rows, State, Task, Title, Waiting } from "@/components/parts"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { load, SLOT, type DemoState, type Memory } from "@/lib/demo"
import { kept } from "@/lib/keys"
import type { About } from "@/lib/answers"
import { api, go, save, setToken, signedIn } from "@/lib/server"
import { after } from "@/pages/demo/after"
import { chain } from "@/pages/demo/chain"
import { setup } from "@/pages/demo/setup"

const CHAIN = 6 // steps before one bill pays a chain
// Two finished payments for who has no time: server/testnet.json, chain.paid and by_server.tx
const PAID = "02c0ebcae40595948bc6ba7c8407051b61cfaaf415bf71f4b9d9b2e6d2e4b819",
  THROUGH = "f51ec8e5704073c02fc74402772057833a37209258a30d6814625db8d63e83e3"
export default function Demo({ about }: { about: About }) {
  const [memory, set] = useState(() => load(about.id)),
    [state, look] = useState<DemoState>(),
    [until, playUntil] = useState(0)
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
  // Plays by itself until that many steps are done, or something did not work.
  useEffect(() => {
    if (!until) return
    const timer = setInterval(
      () => {
        const place = document.querySelector("[role=dialog]") ?? now.current,
          button = place?.querySelector<HTMLButtonElement>("[data-slot=button]")
        if (at >= until || place?.querySelector("[role=alert]")) playUntil(0)
        else if (!button?.disabled) button?.click()
      },
      until === CHAIN ? 500 : 2500,
    )
    return () => clearInterval(timer)
  }, [until, at])
  const done = async (text: string, links: [string, string][] = [], more: Partial<Memory> = {}) => {
    await refresh()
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

  const second = state.files.find((file) => file.name === "bank-file-2.xml")?.batch
  const play = { state, memory, site, practice: about.practice, tx, change, refresh, done },
    steps = [...setup(play), ...chain(play), ...after(play)]
  const file = state.files.at(-1)
  return (
    <>
      <div className="space-y-3 py-6">
        <h1 className="max-w-3xl text-3xl font-semibold tracking-tight md:text-5xl">
          Approve one bill, and it pays a whole chain of companies
        </h1>
        <p className="text-lg text-muted-foreground">
          Play an importer that pays a supplier in Singapore in digital dollars, in twelve steps
          {about.practice ? "" : " on Stellar's test network"}. The chain starts at step 7. One bill is from a thief: see that it gets no
          money, and then try to cheat.
        </p>
        {at < steps.length && (
          <div className="flex flex-wrap gap-2">
            {until ? (
              <Button variant="outline" onClick={() => playUntil(0)}>
                <SquareIcon />
                Stop
              </Button>
            ) : (
              <>
                {at < CHAIN && (
                  <Button onClick={() => playUntil(CHAIN)}>
                    <LinkIcon />
                    {`Set it up for me, and stop at the chain${about.practice ? "" : ", in about 2½ minutes"}`}
                  </Button>
                )}
                <Button variant="outline" onClick={() => playUntil(steps.length)}>
                  <PlayIcon />
                  {`Only watch: it plays by itself${about.practice ? "" : " in about 6 minutes"}`}
                </Button>
              </>
            )}
          </div>
        )}
        {!about.practice && !at && (
          <p className="text-muted-foreground">
            No time? Two finished payments on the test network:{" "}
            <Ledger href={`${site}/tx/${PAID}`}>one bill of 800.00 that paid four companies</Ledger> and{" "}
            <Ledger href={`${site}/tx/${THROUGH}`}>one payment through two companies' contracts</Ledger>.
          </p>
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
          <Cheats memory={memory} change={change} refresh={refresh} second={second} />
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
