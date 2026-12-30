// What the one sees whom a supplier paid with a bill: how much is kept for it, and when it comes.
import { CopyIcon, HandCoinsIcon } from "lucide-react"
import { useState } from "react"
import { Address, dayOnly, Facts, Ledger, money, Notice, Task, useServer, Waiting } from "@/components/parts"
import { Button } from "@/components/ui/button"
import type { Json } from "@/lib/server"

export default function Part({ bill, to, about }: { bill: string; to: string; about: Json }) {
  const [found] = useServer(`part/${bill}`, 20),
    [copied, copy] = useState(false)
  if (!found || found.failed) return <Waiting data={found} />
  const cents = found.parts.filter((part: Json) => part.to === to).reduce((sum: number, part: Json) => sum + part.cents, 0)
  if (!cents) return <Notice title="Nothing of this bill is for that address">Ask who sent you the link.</Notice>
  const sum = `${money(cents)} ${about.currency}`
  return (
    <Task
      icon={HandCoinsIcon}
      title={found.paid ? `${sum} was paid to you` : found.aside ? `${sum} is set aside for you` : `${sum} is not set aside`}
      text={
        found.paid
          ? ""
          : found.aside
            ? `It comes on ${dayOnly(found.date)}. The account of ${found.company} holds it for you: no other payment can use it, and a cancel does not stop it. It comes later if ${found.company} pauses its account or lacks the rest of the bill. It also waits if another one with a part closes its wallet to this money.`
            : "The contract does not confirm it. Do not send your goods for it."
      }
      action={
        <Button
          variant="outline"
          onClick={async () => {
            await navigator.clipboard.writeText(location.href)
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
      <Ledger href={found.tx || found.contract}>{found.paid ? "The payment" : "The contract that holds it"}</Ledger>
    </Task>
  )
}
