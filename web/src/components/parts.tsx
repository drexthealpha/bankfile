// The few parts that every page is made of, on top of shadcn/ui.
import {
  AlertTriangleIcon,
  ArrowLeftIcon,
  CheckCircle2Icon,
  ClockIcon,
  ExternalLinkIcon,
  HandIcon,
  InfoIcon,
  LoaderIcon,
  XCircleIcon,
  type LucideIcon,
} from "lucide-react"
import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { Spinner } from "@/components/ui/spinner"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { prepare, type Checked } from "@/lib/keys"
import type { CheckedLine, Me } from "@/lib/answers"
import { api } from "@/lib/server"

export const money = (cents: number) => `${Math.floor(cents / 100)}.${String(cents % 100).padStart(2, "0")}`
/** "1.250,00" and "1,250.00" both give "1250.00". */
export const upTo = (order: { cents: number }) => (order.cents ? `up to ${money(order.cents)}` : "no highest amount")
export const plainAmount = (sum: string) =>
  (/,\d\d?$/.test(sum.trim()) ? sum.replace(/[.' ]/g, "").replace(",", ".") : sum.replace(/[,' ]/g, "")).replace(/\.$/, "")
/** The same, and stops at what can be read in two ways, such as "1.250". */
const sureAmount = (sum: string) => {
  const plain = plainAmount(sum)
  if (!/^\d+(\.\d\d?)?$/.test(plain)) throw new Error("Type the amount like this: 1250.00")
  return plain
}
/** The day that a bill is due on, with its hour when it has one. */
export const dayOnly = (at: string | number) => {
  const due = new Date(typeof at === "number" ? at * 1000 : at.includes("T") ? `${at}Z` : at),
    day = due.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" })
  return due.getTime() % 86_400_000 ? `${day}, ${due.toISOString().slice(11, 16)} UTC` : day
}
export const day = (at: string | number) =>
  new Date(typeof at === "number" ? at * 1000 : `${at}Z`).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })

/** What the server says, asked again after `reload` and every `seconds`. */
export type Asked<T> = (T & { failed?: string }) | null
export function useServer<T>(path: string, seconds = 0): [Asked<T>, () => Promise<void>] {
  const [data, set] = useState<Asked<T>>(null)
  const reload = useCallback(() => api<Asked<T>>(path).then(set, (error: Error) => set({ failed: error.message } as Asked<T>)), [path])
  useEffect(() => {
    set(null)
    reload()
    const timer = seconds && setInterval(reload, seconds * 1000)
    return () => clearInterval(timer)
  }, [reload, seconds])
  return [data, reload]
}

export function Title({ icon: Icon, children, back }: { icon: LucideIcon; children: ReactNode; back?: string }) {
  return (
    <div className="flex items-center gap-3">
      {back && (
        <Button asChild variant="ghost" size="icon" aria-label="Back">
          <a href={back}>
            <ArrowLeftIcon />
          </a>
        </Button>
      )}
      <Icon className="size-6 shrink-0 text-muted-foreground" aria-hidden />
      <h1 className="text-2xl font-semibold tracking-tight">{children}</h1>
    </div>
  )
}

export function Waiting({ data, children }: { data?: { failed?: string } | null; children?: ReactNode }) {
  if (data?.failed)
    return (
      <Notice kind="bad" title="This did not load">
        {data.failed}
      </Notice>
    )
  if (data) return children
  return (
    <div className="space-y-3" aria-busy>
      <Skeleton className="h-8 w-48" />
      <Skeleton className="h-40 w-full" />
    </div>
  )
}

const looks = { info: InfoIcon, todo: HandIcon, good: CheckCircle2Icon, bad: AlertTriangleIcon }
export function Notice({ kind = "info", title, children }: { kind?: keyof typeof looks; title: ReactNode; children?: ReactNode }) {
  const Icon = looks[kind]
  return (
    <Alert variant={kind === "bad" ? "destructive" : "default"}>
      <Icon className={kind === "good" ? "text-primary!" : ""} />
      <AlertTitle className="line-clamp-none">{title}</AlertTitle>
      {children && <AlertDescription className="block space-y-2">{children}</AlertDescription>}
    </Alert>
  )
}

/** One thing to do: what it is, and its button. */
export function Task({
  icon: Icon,
  title,
  text,
  children,
  action,
}: {
  icon: LucideIcon
  title: ReactNode
  text?: ReactNode
  children?: ReactNode
  action?: ReactNode
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-lg leading-snug">
          <Icon className="size-5 shrink-0" aria-hidden />
          {title}
        </CardTitle>
        {text && <CardDescription className="text-base">{text}</CardDescription>}
      </CardHeader>
      {children && <CardContent className="space-y-4">{children}</CardContent>}
      {action && <CardFooter className="flex-wrap gap-2">{action}</CardFooter>}
    </Card>
  )
}

/** A button that shows that it works, and says under itself why something did not work. */
export function Do({
  act,
  icon: Icon,
  children,
  busy = "Please wait",
  ...more
}: { act: () => Promise<unknown>; icon?: LucideIcon; busy?: string } & Omit<React.ComponentProps<typeof Button>, "onClick">) {
  const [state, set] = useState<{ since?: number; error?: string }>({}),
    [, tick] = useState(0)
  useEffect(() => {
    const timer = state.since && setInterval(() => tick((n) => n + 1), 1000)
    return () => clearInterval(timer)
  }, [state.since])
  const press = async () => {
    set({ since: Date.now() })
    try {
      await act()
      set({})
    } catch (error) {
      set({ error: (error as Error).message })
    }
  }
  return (
    <span className="inline-flex max-w-full flex-col items-start gap-2">
      <Button {...more} className="h-auto min-h-9 max-w-full whitespace-normal" disabled={more.disabled || !!state.since} onClick={press}>
        {state.since ? <Spinner /> : Icon && <Icon />}
        {state.since ? `${busy} (${Math.round((Date.now() - state.since) / 1000)} s)` : children}
      </Button>
      {state.error && (
        <span role="alert" className="text-sm text-destructive">
          {state.error}
        </span>
      )}
    </span>
  )
}

/** A short form: its fields, and one button. `send` gets the texts. */
export function Ask({
  fields,
  label,
  icon,
  send,
}: {
  fields: { name: string; label: string; hint?: string; type?: string; value?: string; mode?: "decimal"; more?: string }[]
  label: string
  icon?: LucideIcon
  send: (said: Record<string, string>) => Promise<unknown>
}) {
  const [said, set] = useState<Record<string, string>>(Object.fromEntries(fields.map((f) => [f.name, f.value ?? ""])))
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    event.currentTarget.querySelector<HTMLButtonElement>("[data-slot=button]")?.click()
  }
  return (
    <form className="space-y-4" onSubmit={submit}>
      {fields.map((f) => (
        <Field key={f.name}>
          <FieldLabel htmlFor={f.name}>{f.label}</FieldLabel>
          <Input
            id={f.name}
            name={f.name}
            type={f.type ?? "text"}
            inputMode={f.mode}
            autoComplete={f.more ?? "off"}
            value={said[f.name]}
            onChange={(e) => set({ ...said, [f.name]: e.target.value })}
          />
          {f.hint && <FieldDescription>{f.hint}</FieldDescription>}
        </Field>
      ))}
      <Do
        type="button"
        icon={icon}
        act={async () =>
          send({ ...said, ...Object.fromEntries(fields.flatMap((f) => (f.mode ? [[f.name, sureAmount(said[f.name])]] : []))) })
        }
      >
        {label}
      </Do>
      <input type="submit" hidden />
    </form>
  )
}

const amber = "border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300"
const states: Record<string, [string, LucideIcon, React.ComponentProps<typeof Badge>["variant"], string?]> = {
  ready: ["Ready", CheckCircle2Icon, "secondary"],
  held: ["On hold", HandIcon, "outline", amber],
  refused: ["Refused", XCircleIcon, "outline", "text-destructive"],
  batched: ["Waits for approval", ClockIcon, "secondary"],
  early: ["Approved, waits for its day", ClockIcon, "secondary"],
  sending: ["Being paid", LoaderIcon, "secondary"],
  paid: ["Paid", CheckCircle2Icon, "default"],
}
export function State({ of }: { of: string }) {
  const [words, Icon, variant, color] = states[of]
  return (
    <Badge variant={variant} className={color}>
      <Icon aria-hidden />
      {words}
    </Badge>
  )
}

export const Ledger = ({ href, children = "See it on the ledger" }: { href: string; children?: ReactNode }) =>
  href ? (
    <a className="inline-flex items-center gap-1 underline underline-offset-4" href={href} target="_blank" rel="noopener">
      {children}
      <ExternalLinkIcon className="size-3.5" aria-hidden />
    </a>
  ) : null

/** A table that becomes a list of cards on a phone: every value then stands under the name of its column. */
export function Rows({ heads, rows }: { heads: string[]; rows: ReactNode[][] }) {
  return (
    <Table className="max-md:block">
      <TableHeader className="max-md:sr-only">
        <TableRow>
          {heads.map((h) => (
            <TableHead key={h}>{h}</TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody className="max-md:block">
        {rows.map((row, i) => (
          <TableRow key={i} className="max-md:grid max-md:grid-cols-2 max-md:gap-x-3 max-md:py-2">
            {row.map((cell, n) => (
              <TableCell
                key={n}
                className={`align-top break-words whitespace-normal max-md:p-1 ${typeof cell === "string" && cell.length > 18 ? "max-md:col-span-2" : ""}`}
              >
                <span className="block text-xs text-muted-foreground md:hidden">{heads[n]}</span>
                {cell}
              </TableCell>
            ))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

export const Address = ({ children, short }: { children: string; short?: boolean }) => (
  <span className="font-mono text-xs [overflow-wrap:anywhere]" title={children}>
    {short ? children.replace(/^(.{4}).*(.{4})$/, "$1...$2") : children}
  </span>
)

/** Who gets how much, as this browser worked it out. */
export function List({ lines, currency = "" }: { lines: CheckedLine[]; currency?: string }) {
  return (
    <Rows
      heads={["Supplier", "Invoice", `Amount ${currency}`, "Wallet to pay"]}
      rows={lines.map((l) => [
        <>
          <b className="font-medium">{l.name}</b>
          <br />
          <span className="text-muted-foreground">{l.account}</span>
          {l.order && (
            <>
              <br />
              <span className={l.order.cents && l.cents > l.order.cents ? "font-medium text-destructive" : "text-muted-foreground"}>
                {l.order.who} ordered, {upTo(l.order)}
                {!!l.order.cents && l.cents > l.order.cents && ". This is more"}
              </span>
            </>
          )}
        </>,
        <>
          {l.invoices.join(" and ")}
          {(l.due ?? 0) > Date.now() / 1000 && (
            <>
              <br />
              <span className="text-muted-foreground">Paid on {dayOnly(l.due!)}</span>
            </>
          )}
          {l.seq > 1 && (
            <>
              <br />
              <b className="text-destructive">Payment {l.seq} of this invoice</b>
            </>
          )}
          {l.looks && (
            <>
              <br />
              <b className="text-destructive">Number {l.looks} of this supplier was paid already. Is it the same invoice?</b>
            </>
          )}
        </>,
        <b className="font-medium">{money(l.cents)}</b>,
        <Address>{l.address || "no address"}</Address>,
      ])}
    />
  )
}

export function Facts({ of }: { of: [string, ReactNode][] }) {
  return (
    <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
      {of.map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-muted-foreground">{label}</dt>
          <dd className="[overflow-wrap:anywhere] max-sm:mb-2">{value}</dd>
        </div>
      ))}
    </dl>
  )
}

export const checkedBy = (c: Checked) =>
  !c.onNetwork
    ? "Your browser checked this list itself. Practice has no network, so the addresses were not checked."
    : c.lines.length
      ? "Your browser worked this list out itself and asked the contract for every address."
      : "Your browser read this out of the request itself."

/** A button for something that is signed: it shows what, as this browser reads it, and then the wallet asks. */
export function Sign({
  me,
  purpose,
  subject = "",
  as = "",
  title,
  label,
  icon,
  done,
  busy = "Checking",
  ...more
}: {
  me: Me
  purpose: string
  subject?: string | number
  as?: string
  title: string
  label: ReactNode
  icon?: LucideIcon
  done: (tx: string) => unknown
  busy?: string
} & Pick<React.ComponentProps<typeof Button>, "variant" | "size">) {
  const [checked, set] = useState<Checked>()
  return (
    <>
      <Do {...more} icon={icon} busy={busy} act={async () => set(await prepare(me, purpose, subject, "", as))}>
        {label}
      </Do>
      <Dialog
        open={!!checked}
        onOpenChange={(open) => {
          if (!open) set(undefined)
        }}
      >
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            <DialogDescription>{checked && `${checked.notice} ${checkedBy(checked)}`}</DialogDescription>
          </DialogHeader>
          {checked && !!checked.lines.length && <List lines={checked.lines} />}
          {checked && <Facts of={checked.facts} />}
          <DialogFooter className="sm:justify-start">
            <Do
              busy="Signing and sending"
              act={async () => {
                const tx = await checked!.send()
                set(undefined)
                await done(tx)
              }}
            >
              Sign
            </Do>
            <Button variant="outline" onClick={() => set(undefined)}>
              Do not sign
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
