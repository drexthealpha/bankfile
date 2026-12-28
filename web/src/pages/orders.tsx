// The one check for an account that nobody here has paid before. Who ordered says so first, from what he wrote down when
// he ordered, and the supplier's private link goes to the contact of that order.
import { CircleHelpIcon, CopyIcon, MailIcon, NotebookPenIcon, SendIcon, TruckIcon } from "lucide-react"
import { useState } from "react"
import { Ask, day, Do, money, Notice, Rows, Task, Title, useServer, Waiting } from "@/components/parts"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { isMyOrder, keep, kept, newCode, prepare, signOrder, type Me } from "@/lib/keys"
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

function Send({ order, link }: { order: Json; link: string }) {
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
      }
    >
      <p id="link" className="font-mono text-xs [overflow-wrap:anywhere]">
        {link}
      </p>
    </Task>
  )
}

export function Orders(props: Props) {
  const { home, about, reload } = props,
    me: Me = home.me
  const [data, again] = useServer("orders"),
    [links, set] = useState(kept(me.name).codes ?? {})
  const done = async () => {
    await Promise.all([again(), reload()])
  }
  const send = async (order: Json, account: string) => {
    if (!(await isMyOrder(me.name, order)))
      throw new Error(`This is not what you wrote down in this browser. Do not use ${order.contact}. Write the order down again.`)
    const { code } = await makeLink(me, order, account)
    const { token } = await api(`orders/${order.id}/link`, { account }),
      codes = { ...links, [order.id]: linkFor(token, code) }
    keep(me.name, { codes })
    set(codes)
    await done()
  }
  return (
    <>
      <Title icon={NotebookPenIcon}>Orders</Title>
      <MyKeys {...props} />
      <Waiting data={data}>
        {data?.mine &&
          (() => {
            const free = data.mine.filter((o: Json) => !o.account),
              open = data.mine.filter((o: Json) => o.account && links[o.id])
            return (
              <>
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
                    <Rows
                      heads={["You ordered from", "Up to", "Contact", ""]}
                      rows={free.map((o: Json) => [
                        o.supplier,
                        money(o.cents),
                        o.contact,
                        o.late.includes(bill.id) ? (
                          <span className="text-sm">Written down after the bill came, so it does not count.</span>
                        ) : (
                          <Do size="sm" icon={SendIcon} busy="Telling the contract" act={() => send(o, bill.id)}>
                            This one
                          </Do>
                        ),
                      ])}
                    />
                    <p className="text-sm text-muted-foreground">
                      None of them? Then leave it. BankFile pays no new account when nobody wrote the order down before the bill came.
                    </p>
                  </Task>
                ))}
                {data.waiting > 0 && !data.bills.length && !free.length && (
                  <Notice kind="todo" title={`${data.waiting} ${data.waiting === 1 ? "bill waits" : "bills wait"} for who ordered`}>
                    Who wrote the order down before the bill came sees the bill here. If nobody did, BankFile does not pay it.
                  </Notice>
                )}
                {open.map((o: Json) => (
                  <Send key={o.id} order={o} link={links[o.id]} />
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
                      const order = { ...said, supplier: plain(said.supplier), contact: plain(said.contact) }
                      await api("orders", { ...order, signature: await signOrder(me.name, order) })
                      await done()
                    }}
                  />
                </Task>
                {data.mine.length > 0 && (
                  <Task icon={TruckIcon} title="Your orders">
                    <Rows
                      heads={["From", "Up to", "Contact", "Written down"]}
                      rows={data.mine.map((o: Json) => [
                        o.supplier,
                        money(o.cents),
                        o.contact,
                        <>
                          {day(o.at)} {o.account && <Badge variant="secondary">Link made</Badge>}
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
