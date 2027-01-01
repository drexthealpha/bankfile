// The bank statement, and the public page where customers pay.
import { ArrowDownLeftIcon, ArrowUpRightIcon, CopyIcon, DownloadIcon, FileTextIcon, ReceiptTextIcon, WalletIcon } from "lucide-react"
import { useEffect, useState } from "react"
import { Address, Ask, day, Do, Facts, Ledger, money, Notice, Rows, Task, Title, useServer, Waiting } from "@/components/parts"
import type { About, PayAnswer, Statements as Answer } from "@/lib/answers"
import { payNow } from "@/lib/pay"
import { api, save } from "@/lib/server"
import type { Props } from "@/pages/home"

export function Statements({ about }: Props) {
  const [data, again] = useServer<Answer>("statements", 20)
  return (
    <>
      <Title icon={FileTextIcon}>Statements</Title>
      <Waiting data={data}>
        {data?.rows && (
          <>
            <Task
              icon={ReceiptTextIcon}
              title={data.moves.length ? `${data.moves.length} moved since the last statement` : "Nothing moved since the last statement"}
              text="Your accounting system reads the statement and closes the invoices. Import each one once."
              action={
                data.moves.length > 0 && (
                  <Do
                    icon={FileTextIcon}
                    act={async () => {
                      const { id } = await api<{ id: number }>("statements", {})
                      await get(id)
                      await again()
                    }}
                  >
                    Make the statement
                  </Do>
                )
              }
            >
              {data.moves.length > 0 && (
                <Rows
                  heads={["What", "Amount", "When", ""]}
                  rows={data.moves.map((m) => [
                    <>
                      {m.kind === "payment" ? (
                        <ArrowUpRightIcon className="mr-1 inline size-4" aria-label="Paid" />
                      ) : (
                        <ArrowDownLeftIcon className="mr-1 inline size-4" aria-label="Received" />
                      )}
                      {m.kind === "payment" ? `${m.name}, ${m.reference}` : m.memo || "No reference"}
                    </>,
                    <b className="font-medium">
                      {m.kind === "payment" ? "-" : "+"}
                      {money(m.cents)}
                    </b>,
                    day(m.at),
                    <Ledger href={m.link}>Ledger</Ledger>,
                  ])}
                />
              )}
            </Task>
            {data.rows.length > 0 && (
              <Task icon={DownloadIcon} title="Made earlier">
                <Rows
                  heads={["Statement", "Opening balance", "Closing balance", ""]}
                  rows={data.rows.map((s) => [
                    `${s.id}, ${day(s.made_at)}`,
                    money(s.opening),
                    money(s.closing),
                    <Do size="sm" variant="outline" icon={DownloadIcon} act={() => get(s.id)}>
                      Download
                    </Do>,
                  ])}
                />
              </Task>
            )}
            <Notice title="Customers can pay you too">
              Print this address and the payment reference on your invoices:{" "}
              <a className="underline" href={data.pay}>
                {data.pay}
              </a>
              . Each invoice has its own address there. They pay in {about.currency} from a Stellar wallet that knows W addresses, such as
              Varial.
            </Notice>
          </>
        )}
      </Waiting>
    </>
  )
}

const get = (id: number) => save(`statements/${id}.xml`, `statement-${id}.camt.053.xml`)

export function Pay({ about, query }: { about: About; query: URLSearchParams }) {
  const [asked, set] = useState<PayAnswer>(),
    [paid, pay] = useState<Awaited<ReturnType<typeof payNow>>>(),
    given = { reference: query.get("reference") ?? "", amount: query.get("amount") ?? "" }
  const ask = async (said: Record<string, string>) => {
    pay(undefined)
    set(await api<PayAnswer>(`pay?${new URLSearchParams(said)}`))
  }
  useEffect(() => {
    if (given.reference) ask(given).catch(() => {})
  }, []) // eslint-disable-line
  return (
    <div className="mx-auto max-w-xl space-y-6">
      <Title icon={WalletIcon}>Pay {about.company}</Title>
      <Task icon={ReceiptTextIcon} title="What does the invoice say?">
        <Ask
          icon={WalletIcon}
          label="Show the address"
          send={ask}
          fields={[
            { name: "reference", label: "Payment reference", value: given.reference },
            { name: "amount", label: `Amount in ${about.currency}`, mode: "decimal", value: given.amount },
          ]}
        />
      </Task>
      {asked && !asked.address && <Notice kind="bad" title="This company cannot be paid here yet" />}
      {paid && (
        <Notice kind="good" title={`You paid ${asked!.amount}`}>
          {paid.bills > 0 &&
            `The same payment also paid ${paid.bills === 1 ? "one bill" : `${paid.bills} bills`} that ${about.company} owes. `}
          <Ledger href={`${about.explorer}/tx/${paid.tx}`}>See it</Ledger>
        </Notice>
      )}
      {asked?.address && !paid && (
        <Task
          icon={WalletIcon}
          title={`Send ${asked.amount} ${asked.asset.split(":")[0]} to this address`}
          text="It is made for this invoice only, so you need no memo. Pay here, and the same payment also pays what the company owes others for its work."
          action={
            <>
              {!about.practice && (
                <Do icon={WalletIcon} act={async () => pay(await payNow(asked))} busy="Your wallet asks you">
                  Pay with my wallet
                </Do>
              )}
              <Do variant="outline" icon={CopyIcon} act={() => navigator.clipboard.writeText(asked.address!)}>
                Copy the address
              </Do>
            </>
          }
        >
          <p className="font-mono text-sm break-all">{asked.address}</p>
          <Facts
            of={[
              ["Invoice", asked.reference],
              ["Made by", <Address>{asked.asset.split(":")[1]}</Address>],
            ]}
          />
          {!asked.sure && <Notice title="This reference has no check digits">Compare it with the invoice once more.</Notice>}
        </Task>
      )}
    </div>
  )
}
