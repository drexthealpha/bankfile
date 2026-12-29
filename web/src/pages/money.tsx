// The bank statement, and the public page where customers pay.
import {
  ArrowDownLeftIcon,
  ArrowUpRightIcon,
  CopyIcon,
  DownloadIcon,
  FileTextIcon,
  QrCodeIcon,
  ReceiptTextIcon,
  WalletIcon,
} from "lucide-react"
import { useEffect, useState } from "react"
import { Address, Ask, day, Do, Facts, Ledger, money, Notice, Rows, Task, Title, useServer, Waiting } from "@/components/parts"
import { api, save, type Json } from "@/lib/server"
import type { Props } from "@/pages/home"

export function Statements({ about }: Props) {
  const [data, again] = useServer("statements", 20)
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
                      const { id } = await api("statements", {})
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
                  rows={data.moves.map((m: Json) => [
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
                  rows={data.rows.map((s: Json) => [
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

/** The squares of a payment code, dark on light in both colour schemes. */
function Code({ rows }: { rows: string[] }) {
  const size = rows.length + 8
  return (
    <svg
      viewBox={`0 0 ${size} ${size}`}
      className="w-full max-w-64 rounded-md bg-white"
      role="img"
      aria-label="The address as a code to scan"
    >
      <path
        fill="#000"
        d={rows.flatMap((row, y) => [...row].map((dark, x) => (dark === "1" ? `M${x + 4} ${y + 4}h1v1h-1z` : ""))).join("")}
      />
    </svg>
  )
}

export function Pay({ about, query }: { about: Json; query: URLSearchParams }) {
  const [asked, set] = useState<Json>(),
    given = { reference: query.get("reference") ?? "", amount: query.get("amount") ?? "" }
  const ask = async (said: Record<string, string>) => set(await api(`pay?${new URLSearchParams(said)}`))
  useEffect(() => {
    if (given.reference) ask(given).catch(() => {})
  }, []) // eslint-disable-line
  return (
    <div className="mx-auto max-w-xl space-y-6">
      <Title icon={WalletIcon}>Pay {about.company}</Title>
      <Task icon={ReceiptTextIcon} title="What does the invoice say?">
        <Ask
          icon={QrCodeIcon}
          label="Show the address"
          send={ask}
          fields={[
            { name: "reference", label: "Payment reference", value: given.reference },
            { name: "amount", label: `Amount in ${about.currency}`, mode: "decimal", value: given.amount },
          ]}
        />
      </Task>
      {asked && !asked.address && <Notice kind="bad" title="This company cannot be paid here yet" />}
      {asked?.address && (
        <Task
          icon={QrCodeIcon}
          title={`Send ${asked.amount} ${asked.asset.split(":")[0]} to this address`}
          text="It is made for this invoice only, so you need no memo. What you send goes straight into the company's account."
          action={
            <Do icon={CopyIcon} act={() => navigator.clipboard.writeText(asked.address)}>
              Copy the address
            </Do>
          }
        >
          <p className="font-mono text-sm break-all">{asked.address}</p>
          <Code rows={asked.code} />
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
