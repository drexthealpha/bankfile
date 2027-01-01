// What the one sees who gets a part of a bill: how much is kept for it, and when it comes. It can pay on with that part.
import { CopyIcon, ForwardIcon, HandCoinsIcon, LinkIcon } from "lucide-react"
import { useState, type ReactNode } from "react"
import { Address, dayOnly, Do, Facts, Ledger, money, Notice, Task, useServer, Waiting } from "@/components/parts"
import { Button } from "@/components/ui/button"
import { PayOwn, ToBank } from "@/components/wallet"
import { kept, signRequest, sureOf } from "@/lib/keys"
import type { About, Done, PartAnswer, Request } from "@/lib/answers"
import { api, linkTo, place } from "@/lib/server"

/** The company that has a part of a bill pays `to` with some of it. It signs after a look that the request says just that. */
export async function passOn(
  bill: string,
  contract: string,
  owner: string,
  to: string,
  cents: number,
  secret = kept(`wallet ${owner}`).own,
) {
  const request = await api<Request>(`part/${bill}/pass`, { address: owner, to, cents })
  sureOf(request, contract, "pass_on", [owner, to, `${cents}00000`])
  const signature = await signRequest(request, owner, secret)
  return (await api<Done>(`part/${bill}/signed`, { id: request.id, address: owner, signature })).tx
}

/** A company with a contract of its own came here from its BankFile, with the approved bills that go along (see file.tsx). */
function PayAlong({ bill, to, found, currency }: { bill: string; to: string; found: PartAnswer; currency: string }) {
  const said = place().query,
    [done, say] = useState(false),
    [batch, lines] = [said.get("batch"), said.get("lines")]
  if (!batch || !lines)
    return to.startsWith("C") ? (
      <Notice title="Your supplier can be paid in the same payment">
        Copy this link. In your own BankFile, open the file with your approved bill and paste it there.
      </Notice>
    ) : null
  const cents = Number(said.get("cents")),
    due = Number(said.get("due")),
    day = Date.parse(found.date.includes("T") ? `${found.date}Z` : found.date) / 1000,
    sum = `${money(cents)} ${currency}`
  if (due > day)
    return (
      <Notice kind="bad" title="Your bill is due later than this money comes">
        Your bill is due on {dayOnly(due)}, and this payment comes on {dayOnly(found.date)}. So your bill is paid by itself, on its own day.
      </Notice>
    )
  if (done)
    return (
      <Notice kind="good" title={`Your supplier is paid in the same payment, on ${dayOnly(found.date)}`}>
        That one payment brings your money to your contract, and {sum} from there to your supplier. If your contract refuses it on that day,
        you still get your money, and your own BankFile pays your supplier. You have nothing more to do.
      </Notice>
    )
  return (
    <Task
      icon={LinkIcon}
      title={`Pay your supplier ${sum} in the same payment?`}
      text={`When ${found.company} pays this bill, your contract gets its part and pays your approved bill in the same moment.${
        cents > (found.aside[to] ?? 0) ? " Your bill is higher than your part, so your contract must hold the rest by then." : ""
      }`}
      action={
        <Do
          icon={LinkIcon}
          act={async () => {
            await api(`part/${bill}/next`, { address: to, batch, lines })
            say(true)
          }}
        >
          Pay it in the same payment
        </Do>
      }
    />
  )
}

export default function Part({ bill, to, about, none }: { bill: string; to: string; about: About; none?: ReactNode }) {
  const [found, again] = useServer<PartAnswer>(`part/${bill}`, 20),
    [copied, copy] = useState(false),
    [passed, say] = useState<{ to: string; cents: number; tx: string }>()
  if (!found || found.failed) return <Waiting data={found} />
  const cents = found.aside[to] ?? 0,
    paid = found.paid.filter((part) => part.to === to),
    got = paid.reduce((sum, part) => sum + part.cents, 0),
    sum = `${money(cents || got)} ${about.currency}`
  const told = passed && (
    <Notice kind="good" title={`You paid with ${money(passed.cents)} ${about.currency} of it`}>
      Send this link to the company that you paid. It shows what is there for it:{" "}
      <a className="underline" href={linkTo(`part/${bill}/${passed.to}`)}>
        what it sees
      </a>
      . <Ledger href={passed.tx}>The transaction</Ledger>
    </Notice>
  )
  if (!cents && !got)
    return (
      told || none || <Notice title="Nothing of this bill is for that address now">Either it paid on with it, or the link is wrong.</Notice>
    )
  return (
    <>
      {told}
      {cents > 0 && <PayAlong bill={bill} to={to} found={found} currency={about.currency} />}
      <Task
        icon={HandCoinsIcon}
        title={!cents ? `${sum} was paid to you` : found.locked ? `${sum} is set aside for you` : `${sum} waits for the money`}
        text={
          cents && !found.locked
            ? `${found.company} approved this bill for ${dayOnly(found.date)}, but does not hold the money yet. When a customer pays it enough, its contract sets the money aside for you. Until then ${found.company} can still cancel, so do not count on it.`
            : cents
              ? `It comes on ${dayOnly(found.date)}. The contract of ${found.company} holds it for you: no other payment can use it, and a cancel does not stop it. It is paid to you alone, also when ${found.company} lacks money for the rest of the bill. If ${found.company} stops its account, it comes 7 days after that day at the latest.`
              : ""
        }
        action={
          <Button
            variant="outline"
            onClick={async () => {
              await navigator.clipboard.writeText(linkTo(`part/${bill}/${to}`))
              copy(true)
            }}
          >
            <CopyIcon />
            {copied ? "Copied" : "Copy this link"}
          </Button>
        }
      >
        <Facts
          of={[
            ["Your address", <Address>{to}</Address>],
            ["Paid by", found.company],
          ]}
        />
        <Ledger href={cents ? found.contract : paid[0].link}>
          {!cents ? "The payment" : found.locked ? "The contract that holds it" : "The contract"}
        </Ledger>
      </Task>
      {cents > 0 && (
        <Task icon={ForwardIcon} title="Pay your own supplier with it, today" text="It counts in full, and nobody lends you money.">
          <PayOwn
            icon={ForwardIcon}
            label="Pay with this bill"
            name=""
            path={`part/${bill}/wallet`}
            about={{ address: to }}
            contract={found.address}
            amount={{
              label: "How much you owe it",
              value: money(cents),
              hint: `All of it, or a part so that both parts are at least ${money(found.least)}. You cannot take it back. Until the money comes, you still owe your supplier.`,
            }}
            send={async (own, sum) => {
              say({ to: own, cents: sum, tx: await passOn(bill, found.address, to, own, sum) })
              await again()
            }}
          />
        </Task>
      )}
      {found.bank && got > 0 && <ToBank keyOf={`wallet ${to}`} service={found.bank} />}
    </>
  )
}
