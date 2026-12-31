// The one check for an account that nobody here has paid before: who ordered says so, and the link goes to the order's contact.
import { CircleHelpIcon, CopyIcon, LinkIcon, ListPlusIcon, MailIcon, NotebookPenIcon, SendIcon, TruckIcon } from "lucide-react"
import { useEffect, useState } from "react"
import { Ask, day, Do, money, Notice, plainAmount, Rows, Task, Title, upTo, useServer, Waiting } from "@/components/parts"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { firstSeen, isMyOrder, keep, kept, newCode, orderText, prepare, signOrder } from "@/lib/keys"
import type { Me, NewOrder, Order, Orders as Answer, SignedOrder, UnknownBill } from "@/lib/answers"
import { api, post, server } from "@/lib/server"
import { MyKeys, type Props } from "@/pages/home"

const plain = (text = "") => text.trim().split(/\s+/).join(" ")

/** Signs that this bill is for this order, and makes the supplier's private link. */
export async function makeLink(me: Me, order: { id: number }, account: string, as = "") {
  const code = newCode(),
    signed = await prepare(me, "vouch", `${order.id}|${account}|${code.open}`, code.open, as)
  await signed.send()
  return { code: code.secret, account }
}
export const linkFor = (token: string, code: string) =>
  `${location.href.split("#")[0]}#/supplier/${token}.${code}${window.bankfileAsk ? "" : `?server=${server}`}`

const words = (name = "") => plain(name).toLowerCase()
/** Rows of name, contact and amount, or by heading. */
const readRows = (text: string) => {
  const rows = text
      .split("\n")
      .filter((row) => row.trim())
      .map((row) => {
        const by = ["\t", ";"].find((c) => row.includes(c)) ?? ","
        return [...(by + row).matchAll(RegExp(`${by}\\s*(?:"([^"]*)"|([^${by}]*))`, "g"))].map((m) => plain(m[1] ?? m[2]))
      }),
    at = [/supplier|vendor|name/i, /mail|phone/i, /amount|total/i].map((head) => rows[0].findIndex((c) => head.test(c))),
    bank = rows[0].findIndex((c) => /iban|banks?.?acc(?!.*name)/i.test(c)),
    named = at[0] >= 0 && at[1] >= 0 && !rows[0].join().includes("@")
  return rows.slice(+named).map((all) => {
    const cells = named ? at.map((i) => all[i]) : all.filter(Boolean),
      contact = cells.find((c) => c?.includes("@")) ?? cells.find((c) => /^[+0-9 ()/-]{7,}$/.test(c)),
      sum = cells.find((c) => c !== contact && /^[\d.,' ]+$/.test(c)) ?? "",
      amount = plainAmount(sum),
      supplier = cells.find((c) => c !== contact && c !== sum)
    if (!supplier || !contact || (cells[2] && !/^\d+(\.\d\d?)?$/.test(amount)))
      throw new Error(`This row needs a name, a contact, and a plain amount or none: ${all.join(" ")}`)
    return { supplier, contact, amount, account: named ? (all[bank] ?? "") : "" }
  })
}

function Several({ mine, write, done }: Write & { mine: Order[] }) {
  const [text, set] = useState("")
  return (
    <Task
      icon={ListPlusIcon}
      title="Bring in the suppliers you have"
      text="Choose the supplier list or the open orders from your accounting program (CSV), or paste rows: name, contact, amount"
      action={
        <Do
          icon={ListPlusIcon}
          busy="Writing them down"
          disabled={!text.trim()}
          act={async () => {
            for (const row of readRows(text))
              if (!mine.some((o) => o.supplier === row.supplier && o.contact === row.contact && o.cents === Math.round(+row.amount * 100)))
                await write(row)
            await done()
            set("")
          }}
        >
          Save all orders
        </Do>
      }
    >
      <Input
        id="orders"
        type="file"
        accept=".csv,.txt"
        aria-label="Open orders"
        onChange={async (e) => set((await e.target.files?.[0]?.text()) ?? "")}
      />
      <textarea
        id="several"
        aria-label="One supplier on each row"
        rows={4}
        value={text}
        onChange={(e) => set(e.target.value)}
        placeholder={"Steel Ltd\toffice@steel.example\t5000.00"}
        className="w-full rounded-md border bg-transparent px-3 py-2 font-mono text-sm focus-visible:outline-2"
      />
    </Task>
  )
}

function Send({ order, link = "", again }: { order: Order; link?: string; again: () => Promise<unknown> }) {
  const [copied, copy] = useState(false),
    mail = order.contact.includes("@")
  const text = `Open this link to say where we pay you: ${link}`
  return (
    <Task
      icon={SendIcon}
      title={`Send this to ${order.contact}`}
      text="This is the contact on your order. Never send it to an address from the bill or from a new e-mail."
      action={
        <>
          {link && (
            <>
              <Button asChild>
                <a
                  href={
                    mail
                      ? `mailto:${order.contact}?subject=${encodeURIComponent("Where do we pay you?")}&body=${encodeURIComponent(text)}`
                      : `sms:${order.contact.replace(/[^+\d]/g, "")}?body=${encodeURIComponent(text)}`
                  }
                >
                  <MailIcon />
                  {mail ? "Write the mail" : "Write the message"}
                </a>
              </Button>
              <Button
                variant="outline"
                onClick={async () => {
                  await navigator.clipboard.writeText(link)
                  copy(true)
                }}
              >
                <CopyIcon />
                {copied ? "Copied" : "Copy the link"}
              </Button>
            </>
          )}
          <Do variant="ghost" icon={LinkIcon} busy="Telling the contract" act={again}>
            Make a new link
          </Do>
        </>
      }
    >
      <p id="link" className="font-mono text-xs [overflow-wrap:anywhere]">
        {link || "The link is in the browser that made it."}
      </p>
    </Task>
  )
}

type Work = {
  data: Answer
  currency: string
  early: (order: NewOrder, account: string) => boolean
  send: (order: SignedOrder, account: string, known?: boolean) => Promise<void>
  done: () => Promise<unknown>
}

/** Orders this bill may be for. */
const fitting = (data: Answer, bill: UnknownBill): Order[] =>
  data.mine.filter((o) => o.known.includes(bill.id) || ((!o.account || o.account === bill.id) && !o.late.includes(bill.id)))
/** [order, account] for each bill with the name of exactly one free order. */
function sure(data: Answer): [Order, string][] {
  const free = data.mine.filter((o) => !o.account)
  const named = data.bills.flatMap((bill): [Order, string][] => {
    const fits = free.filter((o) => words(o.supplier) === words(bill.name) && !o.late.includes(bill.id) && !o.known.includes(bill.id))
    return fits.length === 1 ? [[fits[0], bill.id]] : []
  })
  return named.filter(([one]) => named.filter(([other]) => one === other).length === 1)
}

function ManyLinks({ data, send, done }: Work) {
  const pairs = sure(data)
  if (pairs.length < 2) return null
  return (
    <Task
      icon={LinkIcon}
      title={`${pairs.length} of these bills carry the name of one of your orders`}
      text="Each link goes to the contact of your order."
      action={
        <Do
          icon={LinkIcon}
          busy="Telling the contract"
          act={async () => {
            try {
              for (const [order, account] of pairs) await send(order, account)
            } finally {
              await done()
            }
          }}
        >
          Make {pairs.length} links
        </Do>
      }
    />
  )
}

function Bill({ bill, data, currency, early, send, done }: Work & { bill: UnknownBill }) {
  const orders = fitting(data, bill)
  const choose = (order: Order) =>
    order.known.includes(bill.id) ? (
      <Do size="sm" icon={LinkIcon} act={post(`orders/${order.id}/same`, done, { account: bill.id })}>
        Yes, and pay the same wallet as before
      </Do>
    ) : (
      <Do
        size="sm"
        icon={SendIcon}
        busy="Telling the contract"
        act={async () => {
          await send(order, bill.id, true)
          await done()
        }}
      >
        {early(order, bill.id) ? "Yes, and we paid an earlier bill of theirs at our bank" : "Yes, this order"}
      </Do>
    )
  return (
    <Task
      icon={CircleHelpIcon}
      title="Which of your orders is this bill for?"
      text={
        <>
          {bill.name || "Somebody"} asks for {currency} {money(bill.cents)} at account {bill.id}, invoice{" "}
          {bill.reference || "without a number"}. We have never paid that account.
        </>
      }
    >
      {orders.length > 0 && (
        <Rows heads={["You ordered from", "Amount", "Contact", ""]} rows={orders.map((o) => [o.supplier, upTo(o), o.contact, choose(o)])} />
      )}
      <p className="text-sm text-muted-foreground">
        {orders.length ? "None of them? Then" : "You wrote none down before this bill came, so"} BankFile does not pay it. Call the
        supplier, on a number that you had before, and pay it at your bank.
      </p>
    </Task>
  )
}

function LinksToSend({ links, data, send, done }: Work & { links: Record<string, string> }) {
  const open = data.mine.filter((o) => o.asked)
  const table = () => open.map((o) => [o.supplier, o.contact, links[o.id] ?? ""].join("\t")).join("\n")
  return (
    <>
      {open.filter((o) => links[o.id]).length > 1 && (
        <Task
          icon={MailIcon}
          title={`${open.length} links to send`}
          text="As a table for a mail merge: name, contact, link."
          action={
            <Do icon={CopyIcon} variant="outline" act={() => navigator.clipboard.writeText(table())}>
              Copy the table
            </Do>
          }
        />
      )}
      {open.map((o) => (
        <Send
          key={o.id}
          order={o}
          link={links[o.id]}
          again={async () => {
            await send(o, o.account!)
            await done()
          }}
        />
      ))}
    </>
  )
}

type Write = { write: (order: NewOrder) => Promise<unknown>; done: () => Promise<unknown> }

function WriteDown({ currency, write, done }: Write & { currency: string }) {
  return (
    <Task
      icon={NotebookPenIcon}
      title="Add an order"
      text="Do this before the first bill. Then nobody can send you a false one in that supplier's name."
    >
      <Ask
        icon={NotebookPenIcon}
        label="Save the order"
        fields={[
          { name: "supplier", label: "Supplier" },
          { name: "amount", label: `Highest amount, in ${currency}`, mode: "decimal" },
          { name: "contact", label: "Their e-mail address or telephone number", hint: "The one you used when you ordered." },
          {
            name: "account",
            label: "Their bank account, if you know it",
            hint: "Then their private link is ready at once.",
          },
        ]}
        send={async (said) => {
          await write(said as NewOrder)
          await done()
        }}
      />
    </Task>
  )
}

const Written = ({ orders }: { orders: Order[] }) => (
  <Task icon={TruckIcon} title="Your orders">
    <Rows
      heads={["From", "Amount", "Contact", "Added on"]}
      rows={orders.map((o) => [
        o.supplier,
        upTo(o),
        o.contact,
        <>
          {day(o.at)} {o.account && <Badge variant="secondary">Link made</Badge>}
        </>,
      ])}
    />
  </Task>
)

export function Orders(props: Props) {
  const { home, about, reload } = props,
    me: Me = home.me,
    currency = about.currency
  const [data, again] = useServer<Answer>("orders", 20),
    [links, set] = useState(kept(me.name).codes ?? {})
  useEffect(() => data?.bills?.forEach((bill) => firstSeen(me.name, bill.id)), [data, me.name])
  const done = () => Promise.all([again(), reload()])
  const early = (order: NewOrder, account: string) => firstSeen(me.name, orderText(order)) > firstSeen(me.name, account)
  const send = async (order: SignedOrder, account: string, known = false) => {
    if (!(await isMyOrder(me.name, order)))
      throw new Error(`This is not what you wrote down in this browser. Do not use ${order.contact}. Write the order down again.`)
    if (!known && early(order, account))
      throw new Error("This page showed you the bill before you wrote this order down, so it does not count.")
    const { code } = await makeLink(me, order, account)
    const { token } = await api<{ token: string }>(`orders/${order.id}/link`, { account }),
      codes = { ...kept(me.name).codes, [order.id]: linkFor(token, code) }
    keep(me.name, { codes })
    set(codes)
  }
  const write = async (said: NewOrder) => {
    const order = { ...said, supplier: plain(said.supplier), contact: plain(said.contact) }
    const signature = await signOrder(me.name, order),
      { id, account } = await api<{ id: number; account: string }>("orders", { ...order, signature })
    if (account) await send({ ...order, id, signature }, account)
  }
  const work = { data: data!, currency, early, send, done }
  return (
    <>
      <Title icon={NotebookPenIcon}>Orders</Title>
      <MyKeys {...props} />
      <Waiting data={data}>
        {data?.mine && (
          <>
            <ManyLinks {...work} />
            {data.bills.map((bill) => (
              <Bill key={bill.id} bill={bill} {...work} />
            ))}
            {data.waiting > 0 && !data.bills.length && (
              <Notice
                kind="todo"
                title={`${data.waiting} ${data.waiting === 1 ? "bill waits" : "bills wait"} for the colleague who ordered`}
              >
                Who wrote the order down before the bill came sees the bill here. If nobody did, BankFile does not pay it.
              </Notice>
            )}
            <LinksToSend links={links} {...work} />
            <WriteDown currency={currency} write={write} done={done} />
            <Several mine={data.mine} write={write} done={done} />
            {data.mine.length > 0 && <Written orders={data.mine} />}
          </>
        )}
      </Waiting>
    </>
  )
}
