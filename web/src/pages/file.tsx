// One file: what became of each line, and what the clerk or an approver can do about a line that is held.
import {
  Columns3Icon,
  DownloadIcon,
  FileTextIcon,
  NotebookPenIcon,
  RotateCcwIcon,
  SaveIcon,
  SendIcon,
  SplitIcon,
  Trash2Icon,
  UnlockIcon,
} from "lucide-react"
import { useEffect, useState } from "react"
import { day, Do, Ledger, money, Notice, plainAmount, Rows, Sign, State, Task, Title, useServer, Waiting } from "@/components/parts"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import type { Me } from "@/lib/keys"
import { api, save, type Json } from "@/lib/server"
import type { Props } from "@/pages/home"

/** The clerk says which invoices a line pays. With more than one the parts must add up. */
function Name({ line, done }: { line: Json; done: () => Promise<void> }) {
  const [parts, set] = useState<{ reference: string; amount: string }[]>([{ reference: line.numbers[0] ?? "", amount: "" }])
  const change = (i: number, more: object) => set(parts.map((p, n) => (n === i ? { ...p, ...more } : p)))
  return (
    <div className="space-y-2">
      {parts.map((part, i) => (
        <div key={i} className="flex flex-wrap gap-2">
          <Input
            className="w-44"
            aria-label={`Invoice number ${i + 1}`}
            placeholder="Invoice number"
            value={part.reference}
            onChange={(e) => change(i, { reference: e.target.value })}
          />
          {parts.length > 1 && (
            <Input
              className="w-28"
              inputMode="decimal"
              aria-label={`Amount ${i + 1}`}
              placeholder="Amount"
              value={part.amount}
              onChange={(e) => change(i, { amount: e.target.value })}
            />
          )}
        </div>
      ))}
      <div className="flex flex-wrap gap-2">
        <Do
          size="sm"
          icon={SaveIcon}
          act={async () => {
            await api(`lines/${line.id}/reference`, { parts: parts.map((p) => ({ ...p, amount: plainAmount(p.amount) })) })
            await done()
          }}
        >
          This is the invoice
        </Do>
        <Button size="sm" variant="ghost" onClick={() => set([...parts, { reference: line.numbers[parts.length] ?? "", amount: "" }])}>
          <SplitIcon />
          Several invoices
        </Button>
      </div>
    </div>
  )
}

function Doubt({ line, done }: { line: Json; done: () => Promise<void> }) {
  const [reason, say] = useState(""),
    [expected, expect] = useState(false)
  return (
    <div className="space-y-2">
      <Input
        aria-label="Why it is another payment"
        placeholder="Why it is another payment"
        value={reason}
        onChange={(e) => say(e.target.value)}
      />
      {line.reason.startsWith("Possible repeat") && (
        <label className="flex items-center gap-2 text-sm">
          <Checkbox checked={expected} onCheckedChange={(on) => expect(on === true)} />
          Equal amounts are normal here, such as rent
        </label>
      )}
      <Do
        size="sm"
        icon={UnlockIcon}
        act={async () => {
          await api(`lines/${line.id}/clear`, { reason, expected })
          await done()
        }}
      >
        Release it
      </Do>
    </div>
  )
}

function Held({ line, me, done }: { line: Json; me: Me; done: () => Promise<void> }) {
  const clerk = me.role === "preparer",
    approver = me.role === "approver",
    tell = (what: string) => async () => {
      await api(`lines/${line.id}/${what}`, {})
      await done()
    }
  return (
    <div className="max-w-md space-y-3">
      <p className="text-sm">{line.reason}</p>
      {clerk && ["reference", "many", "unclear"].includes(line.hold) && <Name line={line} done={done} />}
      {approver && line.hold === "doubt" && <Doubt line={line} done={done} />}
      {approver && me.known && line.hold === "repeat" && (
        <Sign
          size="sm"
          me={me}
          purpose="repeat"
          subject={line.id}
          icon={UnlockIcon}
          title="Pay this invoice once more?"
          label="Let it through"
          done={done}
        />
      )}
      {line.hold === "supplier" && (
        <Button asChild size="sm" variant="outline">
          <a href="#/orders">
            <NotebookPenIcon />
            Orders
          </a>
        </Button>
      )}
      {clerk && line.hold === "ledger" && (
        <Do size="sm" variant="outline" icon={RotateCcwIcon} act={tell("again")}>
          Try again
        </Do>
      )}
      {clerk && (
        <Do size="sm" variant="ghost" icon={Trash2Icon} act={tell("reject")}>
          Do not pay it
        </Do>
      )}
    </div>
  )
}

const FIELDS: Record<string, string> = {
  supplier: "Bank account or number of the supplier",
  name: "Name of the supplier",
  reference: "Invoice number",
  amount: "Amount",
  currency: "Currency",
  date: "Payment date",
}
const WORDS: Record<string, string> = { ",": "Comma", ".": "Point", ";": "Semicolon", "\t": "Tab", dmy: "The day", mdy: "The month" }

function Columns({ file, currency, done }: { file: Json; currency: string; done: () => Promise<void> }) {
  const [page, set] = useState<Json>(),
    [chosen, choose] = useState<Record<string, number>>({}),
    [answers, answer] = useState<Record<string, string>>({})
  const show = (next: Json) => {
    // Only what a person must decide stays empty.
    const sure = next.look.questions.filter((q: Json) => q.choices.length === 1 || q.about === "encoding")
    set(next)
    choose(next.chosen)
    answer({ ...Object.fromEntries(sure.map((q: Json) => [q.about, q.choices[0]])), ...next.answers })
  }
  const tell = (chosen: object, answers: object) => api(`files/${file.id}/columns`, { chosen, answers, header_row: page?.look.header_row })
  useEffect(() => {
    api(`files/${file.id}/columns`).then(show, (e: Error) => set({ failed: e.message }))
  }, [file.id])
  if (!page?.look) return <Waiting data={page} />
  const { look } = page,
    options = look.headers as [number, string, string, string[]][]
  return (
    <Task
      icon={Columns3Icon}
      title="Which column is which?"
      text="Asked once for this kind of file."
      action={
        <Do
          icon={SaveIcon}
          act={async () => {
            const next = await tell(chosen, { ...answers, currency: "currency" in chosen ? "" : currency })
            if (next.look) show(next)
            else await done()
          }}
        >
          That is right
        </Do>
      }
    >
      {look.notes.map((note: string) => (
        <Notice key={note} title={note} />
      ))}
      <div className="grid gap-4 sm:grid-cols-2">
        {Object.entries(FIELDS).map(([field, label]) => (
          <Field key={field}>
            <FieldLabel htmlFor={field}>{label}</FieldLabel>
            <Select
              value={field in chosen ? String(chosen[field]) : "none"}
              onValueChange={(at) => {
                const { [field]: _, ...rest } = chosen
                choose(at === "none" ? rest : { ...rest, [field]: Number(at) })
              }}
            >
              <SelectTrigger id={field} className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="none">{field === "currency" ? `${currency} on every line` : "Not in this file"}</SelectItem>
                {options.map(([at, letter, text, below]) => (
                  <SelectItem key={at} value={String(at)}>
                    {letter}: {text || below[0]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            {["supplier", "amount"].includes(field) && !(field in chosen) && <FieldDescription>Choose this one.</FieldDescription>}
          </Field>
        ))}
        {look.questions
          .filter((q: Json) => !(q.about in FIELDS))
          .map((q: Json) => (
            <Field key={q.about}>
              <FieldLabel htmlFor={`q-${q.about}`}>{q.text}</FieldLabel>
              <Select
                value={answers[q.about] ?? ""}
                onValueChange={async (said) => {
                  const next = { ...answers, [q.about]: said }
                  answer(next)
                  if (["sheet", "encoding", "delimiter"].includes(q.about)) show(await tell({}, next)) // other columns
                }}
              >
                <SelectTrigger id={`q-${q.about}`} className="w-full">
                  <SelectValue placeholder="Choose" />
                </SelectTrigger>
                <SelectContent>
                  {q.choices.map((o: string) => (
                    <SelectItem key={o} value={o}>
                      {WORDS[o] ?? o}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
          ))}
      </div>
    </Task>
  )
}

export function File({ home, about, at, reload }: Props) {
  const [data, again] = useServer(`files/${at[1]}`, 5)
  const me: Me = home.me,
    done = async () => {
      await Promise.all([again(), reload()])
    }
  return (
    <Waiting data={data}>
      {data?.file &&
        (() => {
          const { file, lines, batches } = data,
            clerk = me.role === "preparer"
          const ready = lines.filter((l: Json) => l.state === "ready"),
            waits = batches.find((b: Json) => b.state === "waiting")
          return (
            <>
              <Title icon={FileTextIcon} back="#/home">
                {file.filename}
              </Title>
              <p className="text-muted-foreground">
                {day(file.uploaded_at)}, {file.uploaded_by}. {file.msg_id && `Number ${file.msg_id}.`}
              </p>
              {file.state === "refused" && (
                <Notice kind="bad" title="The whole file is refused">
                  {file.reason}
                </Notice>
              )}
              {file.notes.map((note: string) => (
                <Notice key={note} title={note} />
              ))}
              {batches
                .filter((b: Json) => b.problem)
                .map((b: Json) => (
                  <Notice key={b.id} kind="bad" title="Not paid yet">
                    {b.problem}
                  </Notice>
                ))}
              {file.state === "columns" ? (
                clerk ? (
                  <Columns file={file} currency={about.currency} done={done} />
                ) : (
                  <Notice title="The clerk must first say which column is which" />
                )
              ) : null}
              {clerk && ready.length > 0 && (
                <Task
                  icon={SendIcon}
                  title={`${ready.length} ready, ${about.currency} ${money(ready.reduce((n: number, l: Json) => n + l.cents, 0))}`}
                  text="They go to the approvers by themselves once you have named the invoices below. You can also send them now."
                  action={
                    <Do
                      variant="outline"
                      icon={SendIcon}
                      act={async () => {
                        await api(`files/${file.id}/batch`, {})
                        await done()
                      }}
                    >
                      Send them now
                    </Do>
                  }
                />
              )}
              {waits && (
                <Notice
                  kind="todo"
                  title={`${about.currency} ${money(waits.total)} waits for ${waits.approvals_needed > 1 ? "two approvers" : "an approver"}`}
                >
                  {waits.approvals.length
                    ? `Approved by ${waits.approvals.map((a: Json) => a.who).join(" and ")}.`
                    : clerk && (
                        <Do
                          size="sm"
                          variant="outline"
                          icon={RotateCcwIcon}
                          act={async () => {
                            await api(`batches/${waits.id}/withdraw`, {})
                            await done()
                          }}
                        >
                          Take it back
                        </Do>
                      )}
                </Notice>
              )}
              {lines.length > 0 && (
                <Task
                  icon={FileTextIcon}
                  title={`${lines.length} ${lines.length === 1 ? "payment" : "payments"}`}
                  action={
                    <>
                      {file.version.startsWith("pain") && (
                        <Do
                          size="sm"
                          variant="ghost"
                          icon={DownloadIcon}
                          act={() => save(`files/${file.id}/status.xml`, `status-file-${file.id}.pain.002.xml`)}
                        >
                          Report for the accounting system
                        </Do>
                      )}
                      {file.table && (
                        <>
                          <Do
                            size="sm"
                            variant="ghost"
                            icon={DownloadIcon}
                            act={() => save(`files/${file.id}/results`, `paid-${file.filename}`)}
                          >
                            The same list with results
                          </Do>
                          {clerk && (
                            <Do
                              size="sm"
                              variant="ghost"
                              icon={Columns3Icon}
                              act={async () => {
                                await api(`files/${file.id}/columns/again`, {})
                                await done()
                              }}
                            >
                              Choose the columns again
                            </Do>
                          )}
                        </>
                      )}
                    </>
                  }
                >
                  <Rows
                    heads={["Supplier", "Invoice", "Amount", "State"]}
                    rows={lines.map((l: Json) => [
                      <>
                        <b className="font-medium">{l.name}</b>
                        <br />
                        <span className="text-muted-foreground">{l.account}</span>
                      </>,
                      l.reference || "none",
                      <b className="font-medium">{l.cents ? money(l.cents) : l.amount_text}</b>,
                      <div className="space-y-2">
                        <State of={l.state} />
                        {l.state === "held" ? <Held line={l} me={me} done={done} /> : l.reason && <p className="text-sm">{l.reason}</p>}
                        {l.link && (
                          <p className="text-sm">
                            <Ledger href={l.link} />
                          </p>
                        )}
                      </div>,
                    ])}
                  />
                </Task>
              )}
            </>
          )
        })()}
    </Waiting>
  )
}
