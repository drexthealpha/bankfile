// The approver's page: who gets how much, and one button. This browser worked the list out.
import { CheckCheckIcon, CoffeeIcon, FileTextIcon, HandCoinsIcon, XIcon } from "lucide-react"
import { useEffect, useState } from "react"
import { checkedBy, dayOnly, Do, List, money, Notice, Rows, Sign, Task, Title, useServer, Waiting } from "@/components/parts"
import { Button } from "@/components/ui/button"
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { prepare, type Checked, type Me } from "@/lib/keys"
import type { Json } from "@/lib/server"
import { MyKeys, type Props } from "@/pages/home"

type Work = { batch: Json; me: Me; currency: string; done: () => Promise<void>; say: (title: string) => void }
function Batch({ batch, me, currency, done, say }: Work) {
  const [file, again] = useServer(`files/${batch.file_id}`)
  const [checked, set] = useState<Checked | { failed: string }>()
  const mine = file?.batches.find((b: Json) => b.id === batch.id)
  const given = mine?.approvals.some((a: Json) => a.address === me.address)
  useEffect(() => {
    if (!mine || given) return
    const check = () => prepare(me, "approve", batch.id).then(set, (e: Error) => set({ failed: e.message }))
    check()
    const timer = setInterval(check, 10 * 60_000) // what is asked to sign is good for 15 minutes
    return () => clearInterval(timer)
  }, [!!mine, given]) // eslint-disable-line
  if (!file || (!given && !checked)) return <Waiting data={null} />
  const who = mine.approvals.map((a: Json) => a.who).join(" and ")
  const title = `${currency} ${money(batch.total)} for ${batch.count} ${batch.count === 1 ? "payment" : "payments"}`
  const more = (
    <Button asChild variant="ghost">
      <a href={`#/file/${batch.file_id}`}>
        <FileTextIcon />
        The file
      </a>
    </Button>
  )
  if (given)
    return (
      <Task
        icon={CheckCheckIcon}
        title={title}
        text="You approved this. Another approver must approve it too."
        action={
          <>
            {more}
            <Sign
              me={me}
              purpose="cancel"
              subject={batch.id}
              variant="outline"
              icon={XIcon}
              title="Cancel these payments?"
              label="Cancel"
              done={async () => {
                await Promise.all([again(), done()])
              }}
            />
          </>
        }
      >
        <Rows
          heads={["Supplier", "Invoice", "Amount"]}
          rows={file.lines.filter((l: Json) => l.batch_id === batch.id).map((l: Json) => [l.name, l.reference, money(l.cents)])}
        />
      </Task>
    )
  if (!checked || "failed" in checked)
    return (
      <Notice kind="bad" title={title}>
        {checked?.failed}
      </Notice>
    )
  return (
    <Task
      icon={CheckCheckIcon}
      title={title}
      text={`${who ? `${who} approved it already.` : mine.approvals_needed > 1 ? "Two approvers are needed." : ""} ${checked.notice}`}
      action={
        <>
          <Do
            icon={CheckCheckIcon}
            busy="Look at your wallet"
            act={async () => {
              await checked.send()
              say(title)
              await Promise.all([again(), done()])
            }}
          >
            Approve
          </Do>
          {more}
        </>
      }
    >
      <List lines={checked.lines} currency={currency} />
      <p className="text-sm text-muted-foreground">{checkedBy(checked)}</p>
    </Task>
  )
}

export function Approve(props: Props) {
  const { home, about, reload } = props,
    [last, say] = useState(""),
    doubts = home.files.filter((f: Json) => f.doubts)
  return (
    <>
      <Title icon={CheckCheckIcon}>Approve</Title>
      <MyKeys {...props} />
      {last && <Notice kind="good" title={`You approved ${last}`} />}
      {home.me.known &&
        home.waiting.map((batch: Json) => (
          <Batch key={batch.id} batch={batch} me={home.me} currency={about.currency} done={reload} say={say} />
        ))}
      {home.me.known &&
        home.offers.map((bill: Json) => (
          <Task
            key={bill.id}
            icon={HandCoinsIcon}
            title={`${bill.name} takes ${money(bill.offer)} now for ${bill.reference}`}
            text={`It is ${money(bill.cents)} on ${dayOnly(bill.date)}. You save ${money(bill.cents - bill.offer)}.`}
            action={
              <Sign
                me={home.me}
                purpose="early"
                subject={bill.id}
                icon={HandCoinsIcon}
                title="Pay this bill now?"
                label={`Pay ${money(bill.offer)} now`}
                done={reload}
              />
            }
          />
        ))}
      {doubts.map((f: Json) => (
        <Notice key={f.id} kind="todo" title={`${f.doubts} on hold in ${f.filename}`}>
          Perhaps paid before. Only an approver can release {f.doubts === 1 ? "it" : "them"}.{" "}
          <a className="underline" href={`#/file/${f.id}`}>
            Open file
          </a>
        </Notice>
      ))}
      {!home.waiting.length && !home.offers.length && !doubts.length && (
        <Empty>
          <EmptyHeader>
            <EmptyMedia>
              <CoffeeIcon />
            </EmptyMedia>
            <EmptyTitle>Nothing to approve</EmptyTitle>
            <EmptyDescription>What needs you shows here by itself.</EmptyDescription>
          </EmptyHeader>
        </Empty>
      )}
    </>
  )
}
