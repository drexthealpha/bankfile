// The one check for an account that nobody here has paid before. Who ordered says so first, from what he wrote down when
// he ordered, and the supplier's private link goes to the contact of that order.
import { CircleHelpIcon, CopyIcon, LinkIcon, ListPlusIcon, MailIcon, NotebookPenIcon, SendIcon, TruckIcon } from "lucide-react"
import { useEffect, useState } from "react"
import { Ask, day, Do, money, Notice, plainAmount, Rows, Task, Title, useServer, Waiting } from "@/components/parts"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { firstSeen, isMyOrder, keep, kept, newCode, orderText, prepare, signOrder, type Me } from "@/lib/keys"
import { api, server, type Json } from "@/lib/server"
import { MyKeys, type Props } from "@/pages/home"

const plain = (text = "") => text.trim().split(/\s+/).join(" ")

/** Signs that this bill is for this order, and makes the supplier's private link. The code in it is made here. */
export async function makeLink(me: Me, order: Json, account: string, as = "") {
  const code = newCode(),
    signed = await prepare(me, "vouch", `${order.id}|${account}|${code.open}`, code.open, as)
  await signed.send()
  return { code: code.secret, account }
}
export const linkFor = (token: string, code: string) =>
  `${location.href.split("#")[0]}#/supplier/${token}.${code}${window.bankfileAsk ? "" : `?server=${server}`}`

const words = (name = "") => plain(name).toLowerCase()
/** Rows with a name, a contact and an amount, in any order. */
const readRows = (text: string) =>
  text
    .split("\n")
    .filter((row) => row.trim())
    .map((row) => {
      const cells = row.split(/\t|;/).map(plain).filter(Boolean),
        contact = cells.find((c) => c.includes("@")) ?? cells.find((c) => /^[+0-9 ()/-]{7,}$/.test(c)),
        sum = cells.find((c) => c !== contact && /^[\d.,' ]+$/.test(c)) ?? "",
        amount = plainAmount(sum),
        supplier = cells.find((c) => c !== contact && c !== sum)
      if (!supplier || !contact || !/^\d+(\.\d\d?)?$/.test(amount))
        throw new Error(`This row needs a name, a contact and an amount: ${plain(row)}`)
      return { supplier, contact, amount }
    })

function Several({ mine, write, done }: { mine: Json[]; write: (order: Json) => Promise<unknown>; done: () => Promise<unknown> }) {
  const [text, set] = useState("")
  return (
    <Task
      icon={ListPlusIcon}
      title="Bring in the suppliers you have"
      text="Copy three columns from your own list: the name, the e-mail address or telephone number that you use, and the most you order there."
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
          Write them all down
        </Do>
      }
    >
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

function Send({ order, link = "", again }: { order: Json; link?: string; again: () => Promise<unknown> }) {
  const [copied, copy] = useState(false),
    mail = order.contact.includes("@")
  const text = `You sent us a bill. Open this link to say where we pay you: ${link}`
  return (
    <Task
      icon={SendIcon}
      title={`Send this to ${order.contact}`}
      text="That is the contact of your order. Send it nowhere else, also when the bill or a new mail names another one."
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

export function Orders(props: Props) {
  const { home, about, reload } = props,
    me: Me = home.me
  const [data, again] = useServer("orders", 20),
    [links, set] = useState(kept(me.name).codes ?? {})
  useEffect(() => data?.bills?.forEach((bill: Json) => firstSeen(me.name, bill.id)), [data, me.name])
  const done = async () => {
    await Promise.all([again(), reload()])
  }
  const send = async (order: Json, account: string) => {
    if (!(await isMyOrder(me.name, order)))
      throw new Error(`This is not what you wrote down in this browser. Do not use ${order.contact}. Write the order down again.`)
    if (firstSeen(me.name, orderText(order)) > firstSeen(me.name, account))
      throw new Error("This page showed you the bill before you wrote this order down, so it does not count.")
    const { code } = await makeLink(me, order, account)
    const { token } = await api(`orders/${order.id}/link`, { account }),
      codes = { ...kept(me.name).codes, [order.id]: linkFor(token, code) }
    keep(me.name, { codes })
    set(codes)
  }
  const write = async (said: Json) => {
    const order = { ...said, supplier: plain(said.supplier), contact: plain(said.contact) }
    await api("orders", { ...order, signature: await signOrder(me.name, order) })
  }
  return (
    <>
      <Title icon={NotebookPenIcon}>Orders</Title>
      <MyKeys {...props} />
      <Waiting data={data}>
        {data?.mine &&
          (() => {
            const free = data.mine.filter((o: Json) => !o.account),
              open = data.mine.filter((o: Json) => o.asked)
            const named = data.bills.flatMap((bill: Json) => {
              const fits = free.filter(
                (o: Json) => words(o.supplier) === words(bill.name) && !o.late.includes(bill.id) && !o.known.includes(bill.id),
              )
              return fits.length === 1 ? [[fits[0], bill.id]] : []
            })
            const sure = named.filter(([one]: Json[]) => named.filter(([other]: Json[]) => one === other).length === 1)
            const fitting = (bill: Json) =>
              data.mine.filter(
                (o: Json) => o.known.includes(bill.id) || ((!o.account || o.account === bill.id) && !o.late.includes(bill.id)),
              )
            return (
              <>
                {sure.length > 1 && (
                  <Task
                    icon={LinkIcon}
                    title={`${sure.length} of these bills carry the name of one of your orders`}
                    text="Make their private links in one go. Each link goes to the contact of your order."
                    action={
                      <Do
                        icon={LinkIcon}
                        busy="Telling the contract"
                        act={async () => {
                          try {
                            for (const [order, account] of sure) await send(order, account)
                          } finally {
                            await done()
                          }
                        }}
                      >
                        Make {sure.length} links
                      </Do>
                    }
                  />
                )}
                {data.bills.map((bill: Json) => (
                  <Task
                    key={bill.id}
                    icon={CircleHelpIcon}
                    title={`Which of your orders is this bill for?`}
                    text={
                      <>
                        {bill.name || "Somebody"} asks for {about.currency} {money(bill.cents)} at account {bill.id}, invoice{" "}
                        {bill.reference || "without a number"}. Nobody here has paid that account before.
                      </>
                    }
                  >
                    {fitting(bill).length > 0 && (
                      <Rows
                        heads={["You ordered from", "Up to", "Contact", ""]}
                        rows={fitting(bill).map((o: Json) => [
                          o.supplier,
                          money(o.cents),
                          o.contact,
                          o.known.includes(bill.id) ? (
                            <Do
                              size="sm"
                              icon={LinkIcon}
                              act={async () => {
                                await api(`orders/${o.id}/same`, { account: bill.id })
                                await done()
                              }}
                            >
                              You pay them already. Pay it there
                            </Do>
                          ) : (
                            <Do
                              size="sm"
                              icon={SendIcon}
                              busy="Telling the contract"
                              act={async () => {
                                await send(o, bill.id)
                                await done()
                              }}
                            >
                              This one
                            </Do>
                          ),
                        ])}
                      />
                    )}
                    <p className="text-sm text-muted-foreground">
                      {fitting(bill).length ? "None of them? Then" : "You wrote none down before this bill came, so"} BankFile does not pay
                      it. Call the supplier, on a number that you had before, and pay it at your bank.
                    </p>
                  </Task>
                ))}
                {data.waiting > 0 && !data.bills.length && (
                  <Notice kind="todo" title={`${data.waiting} ${data.waiting === 1 ? "bill waits" : "bills wait"} for who ordered`}>
                    Who wrote the order down before the bill came sees the bill here. If nobody did, BankFile does not pay it.
                  </Notice>
                )}
                {open.filter((o: Json) => links[o.id]).length > 1 && (
                  <Task
                    icon={MailIcon}
                    title={`${open.length} links to send`}
                    text="Copy them as a table for the mail merge of your mail program: name, contact, link."
                    action={
                      <Do
                        icon={CopyIcon}
                        variant="outline"
                        act={() =>
                          navigator.clipboard.writeText(
                            open.map((o: Json) => [o.supplier, o.contact, links[o.id] ?? ""].join("\t")).join("\n"),
                          )
                        }
                      >
                        Copy the table
                      </Do>
                    }
                  />
                )}
                {open.map((o: Json) => (
                  <Send
                    key={o.id}
                    order={o}
                    link={links[o.id]}
                    again={async () => {
                      await send(o, o.account)
                      await done()
                    }}
                  />
                ))}
                <Task
                  icon={NotebookPenIcon}
                  title="Write an order down"
                  text="When you order somewhere for the first time, and before the bill comes. It takes a moment, and later nobody can pass off a bill or a new account as your supplier's."
                >
                  <Ask
                    icon={NotebookPenIcon}
                    label="Write it down"
                    fields={[
                      { name: "supplier", label: "From whom" },
                      { name: "amount", label: `For how much at most, in ${about.currency}`, mode: "decimal" },
                      { name: "contact", label: "Their e-mail address or telephone number", hint: "The one that you ordered with." },
                    ]}
                    send={async (said) => {
                      await write(said)
                      await done()
                    }}
                  />
                </Task>
                <Several mine={data.mine} write={write} done={done} />
                {data.mine.length > 0 && (
                  <Task icon={TruckIcon} title="Your orders">
                    <Rows
                      heads={["From", "Up to", "Contact", "Written down"]}
                      rows={data.mine.map((o: Json) => [
                        o.supplier,
                        money(o.cents),
                        o.contact,
                        <>
                          {day(o.at)} {o.account && <Badge variant="secondary">Used</Badge>}
                        </>,
                      ])}
                    />
                  </Task>
                )}
              </>
            )
          })()}
      </Waiting>
    </>
  )
}
