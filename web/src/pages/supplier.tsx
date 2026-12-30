// The supplier's own pages, behind a private link: say where to be paid, then the wallet. Nothing to install.
import { ForwardIcon, HandCoinsIcon, LandmarkIcon, KeyRoundIcon, PrinterIcon, ReceiptTextIcon, WalletIcon } from "lucide-react"
import { useEffect, useState } from "react"
import { Address, Ask, day, dayOnly, Do, Facts, Ledger, money, Notice, Rows, Task, Title, Waiting } from "@/components/parts"
import { Button } from "@/components/ui/button"
import {
  keep,
  kept,
  NETWORK,
  newSecret,
  publicOf,
  signBytes,
  signCode,
  sureOf,
  walletAddress,
  walletSigns,
  walletSignsTransaction,
} from "@/lib/keys"
import { toBank, type Service } from "@/lib/bank"
import { api, type Json } from "@/lib/server"

declare const StellarSdk: Json
/** Signs in a Stellar wallet that the supplier has, or with a test key: first the token, then where to be paid. */
export async function sayWhere(token: string, info: Json, code: string, address: string, secret = "") {
  if (secret) keep(`link ${token}`, { own: secret }) // the page may ask it for another signature later
  const said = { address, code: signCode(code, info.address, info.payee, address), lost: true }
  for (;;) {
    const request = await api(`supplier/${token}/next`, said)
    let signature
    if (secret) signature = await signBytes(secret, request.payload)
    else if (request.transaction) {
      const signed = StellarSdk.TransactionBuilder.fromXDR(await walletSignsTransaction(request.transaction, address), NETWORK)
      signature = btoa(String.fromCharCode(...signed.signatures.at(-1).signature.value))
    } else signature = await walletSigns(request.payload, address)
    const answer = await api(`supplier/${token}/signed`, { id: request.id, address, signature })
    if (answer.result === "done") return answer.tx as string
  }
}

/** What the supplier does with a bill before its day: take less now, or pay its own supplier with it. It signs after a look that the request
 *  says just that. */
export async function aboutBill(
  token: string,
  info: Json,
  line: number,
  what: { cents: number; to?: string; waits?: boolean },
  secret = kept(`link ${token}`).own,
) {
  const request = await api(`supplier/${token}/bill`, { line, ...what }),
    { address } = request
  sureOf(request, info.address, what.waits ? "assign_waiting" : what.to ? "assign" : "offer", [
    ...(what.to ? [what.to] : []),
    `${what.cents}00000`,
  ])
  const signature = secret ? await signBytes(secret, request.payload) : await walletSigns(request.payload, address)
  return (await api(`supplier/${token}/bill-signed`, { id: request.id, address, signature })).tx as string
}

/** Shows a key once, and goes on when its last letters show that it was kept. */
function KeepKey(of: { secret: string; label: string; then: () => Promise<unknown> }) {
  return (
    <Task icon={KeyRoundIcon} title="Keep this on paper" text="It is shown once. Who has this key can take the money.">
      <Facts of={[["Your key", <Address>{of.secret}</Address>]]} />
      <Button variant="outline" onClick={() => print()} data-no-print>
        <PrinterIcon />
        Print it
      </Button>
      <Ask
        label={of.label}
        icon={KeyRoundIcon}
        fields={[{ name: "end", label: "The last 6 letters of the key, to show that you kept it" }]}
        send={async ({ end }) => {
          if (end.trim().toUpperCase() !== of.secret.slice(-6)) throw new Error("Those are not the last 6 letters of the key.")
          await of.then()
        }}
      />
    </Task>
  )
}

/** Coins become money at the supplier's own bank. */
function ToBank({ token, service }: { token: string; service: Service }) {
  const [step, go] = useState<Json>({})
  const begin = async ({ amount }: Json) => {
    const tab = window.open("about:blank") // now, because a browser opens a page only right after a press
    try {
      const own = kept(`link ${token}`).own,
        address = own ? publicOf(own) : await walletAddress()
      const payout = await toBank(service, address, amount, async (xdr) => {
        if (!own) return walletSignsTransaction(xdr, address)
        const envelope = StellarSdk.TransactionBuilder.fromXDR(xdr, NETWORK)
        envelope.sign(StellarSdk.Keypair.fromSecret(own))
        return envelope.toXDR()
      })
      if (tab) {
        tab.opener = null
        tab.location.href = payout.page
      }
      go({ page: payout.page })
      payout.details().then(
        (offer: Json) => go({ payout, offer }),
        (error: Error) => go({ failed: error.message }),
      )
    } catch (error) {
      tab?.close()
      throw error
    }
  }
  if (step.end)
    return (
      <Notice kind="good" title={`${Number(step.end.amount_out).toFixed(2)} is paid out to your bank account`}>
        {service.name} says so. Its number for it: <Address>{step.end.id}</Address>
      </Notice>
    )
  if (step.offer)
    return (
      <Task
        icon={LandmarkIcon}
        title={`${Number(step.offer.amount_out).toFixed(2)} arrives at your bank`}
        action={
          <Do icon={LandmarkIcon} act={async () => go({ end: await step.payout.confirm(step.offer) })} busy="Sending">
            Yes, send it
          </Do>
        }
      >
        <Facts
          of={[
            ["Leaves this wallet", Number(step.offer.amount_in).toFixed(2)],
            ["The service keeps", Number(step.offer.fee_details?.total ?? step.offer.amount_fee ?? 0).toFixed(2)],
            ["Service", service.name],
          ]}
        />
      </Task>
    )
  if (step.page)
    return (
      <Task
        icon={LandmarkIcon}
        title="Say where your bank account is"
        text="Type it on the page of the service. This page goes on by itself."
      >
        <a className="underline" href={step.page} target="_blank" rel="noreferrer">
          Open that page
        </a>
      </Task>
    )
  return (
    <Task icon={LandmarkIcon} title="Send it to my bank" text={`${service.name} takes the coins and pays money to your bank account.`}>
      {step.failed && <Notice kind="bad" title={step.failed} />}
      <Ask
        icon={LandmarkIcon}
        label="Send to my bank"
        fields={[{ name: "amount", label: "How much", mode: "decimal", hint: "This is a test service: 1 to 10, and no real money moves." }]}
        send={begin}
      />
    </Task>
  )
}

/** Whether these parts of a bill would wait: the company does not hold money for all of them now. */
const mustWait = (bill: Json, cents: number, free: number) =>
  bill.parts.reduce((all: number, part: Json) => all + (part.tx || part.locked ? 0 : part.cents), cents) > free

const left = (bill: Json) => bill.parts.reduce((rest: number, part: Json) => rest - part.cents, bill.cents)

/** Whom a supplier paid with a bill. */
export const Parts = ({ of, bill }: { of: Json[]; bill?: string }) =>
  of.map((part, i) => (
    <p key={i} className="text-muted-foreground">
      {money(part.cents)} {part.tx || part.locked ? "for" : "waits for the money, for"} <Address short>{part.to}</Address>
      {bill && (
        <>
          {". "}
          <a className="underline" href={`#/part/${bill}/${part.to}`}>
            What it sees
          </a>
        </>
      )}
    </p>
  ))

/** What the link shows once it was used. */
const Bills = ({ token, info, currency, again }: { token: string; info: Json; currency: string; again: () => Promise<unknown> }) => (
  <>
    {info.waiting.map((b: Json) => (
      <Task
        key={b.id}
        icon={HandCoinsIcon}
        title={`${money(b.cents)} ${currency} for ${b.reference} comes on ${dayOnly(b.date)}`}
        text={
          b.parts.length
            ? `${left(b) ? `${money(left(b))} of it is still yours.` : "You used all of it."} ${
                b.parts.some((part: Json) => !part.tx && !part.locked)
                  ? `The parts wait until a customer pays ${info.company}. Until then it can still cancel.`
                  : `${info.company} pays each part where you said.`
              }`
            : b.offer
              ? `You offered to take ${money(b.offer)} now. ${info.company} pays it when an approver agrees.`
              : `${info.company} approved it. Until then you can ask for it now${info.room > 0 ? ", or pay your own supplier with it" : ""}.`
        }
      >
        <Parts of={b.parts} bill={b.key} />
        {left(b) > 0 && left(b) * 20 >= b.cents && (
          <div className="grid gap-8 md:grid-cols-2">
            {!b.parts.length && (
              <Ask
                icon={HandCoinsIcon}
                label="Get paid now"
                fields={[
                  {
                    name: `take${b.id}`,
                    label: "Pay me now, for",
                    mode: "decimal",
                    value: money(b.offer || b.cents),
                    hint: "You decide, and only now: a lower price for early payment is not agreed when you sell. Nobody else gets a part.",
                  },
                ]}
                send={async (said) => {
                  await aboutBill(token, info, b.id, { cents: Math.round(Number(said[`take${b.id}`]) * 100) })
                  await again()
                }}
              />
            )}
            {info.room > 0 && (
              <Ask
                icon={ForwardIcon}
                label="Pay my own supplier with this bill"
                fields={[
                  {
                    name: `to${b.id}`,
                    label: "My supplier's address on Stellar",
                  },
                  {
                    name: `part${b.id}`,
                    label: "How much you owe it",
                    mode: "decimal",
                    value: money(Math.min(left(b), info.room)),
                    hint: `${info.company} holds ${money(info.free)} for this now. A part that needs more waits for its next customer. At least ${money(Math.ceil(b.cents / 20))}. It counts in full, and you cannot take it back. It can pay others with it too. Until ${info.company} pays, you still owe your supplier.`,
                  },
                ]}
                send={async (said) => {
                  const cents = Math.round(Number(said[`part${b.id}`]) * 100)
                  await aboutBill(token, info, b.id, { to: said[`to${b.id}`].trim(), cents, waits: mustWait(b, cents, info.free) })
                  await again()
                }}
              />
            )}
          </div>
        )}
      </Task>
    ))}
    <Title icon={ReceiptTextIcon}>What {info.company} paid you</Title>
    {!info.bills.length && <Notice title="Nothing yet">Come back to this link when a bill is paid.</Notice>}
    <Rows
      heads={["Bill", "Amount", "When", "Number in your wallet", ""]}
      rows={info.bills.map((b: Json) => [
        <>
          {b.reference}
          <Parts of={b.parts} bill={b.key} />
        </>,
        <b className="font-medium">
          {money(b.cents)} {currency}
        </b>,
        day(b.at),
        <span className="font-mono text-sm break-all">{b.number}</span>,
        <Ledger href={b.link}>Ledger</Ledger>,
      ])}
    />
    {info.bank && info.bills.length > 0 && <ToBank token={token} service={info.bank} />}
  </>
)

export default function Supplier({ link, about }: { link: string; about: Json }) {
  const [token, code] = link.split(".")
  const [info, set] = useState<Json>(),
    [made, make] = useState(""), // the key of a new wallet
    [done, finish] = useState(false)
  const look = async () => set(await api(`supplier/${token}`))
  useEffect(() => {
    look().catch((error: Error) => set({ failed: error.message }))
  }, [token]) // eslint-disable-line
  if (!info || info.failed) return <Waiting data={info} />
  if (info.bills) return <Bills token={token} info={info} currency={about.currency} again={look} />
  if (done)
    return (
      <Notice kind="good" title="Done. You are paid at your own wallet">
        Keep your link. It shows your bills, and you can ask there for money before its day.
      </Notice>
    )
  if (made)
    return (
      <KeepKey
        secret={made}
        label="I kept it. Pay me here"
        then={async () => {
          await sayWhere(token, info, code, publicOf(made), made)
          finish(true)
        }}
      />
    )
  return (
    <>
      <Title icon={WalletIcon}>
        {info.company} wants to pay {info.supplier || "you"}
      </Title>
      {info.paid_at && (
        <Notice title="You have a wallet with this company already">
          <Address>{info.paid_at}</Address> A new one counts after a waiting time, so that a wrong change can be stopped.
        </Notice>
      )}
      {!about.practice && (
        <Task
          icon={KeyRoundIcon}
          title="Get paid without a wallet app"
          text="This page makes a wallet with a key that you write down. It works in every browser, with nothing to install. The key also opens your money in any Stellar wallet app."
          action={
            <Button onClick={() => make(newSecret())}>
              <KeyRoundIcon />
              Make a wallet with a key
            </Button>
          }
        />
      )}
      <Task
        icon={WalletIcon}
        title="Get paid in a Stellar wallet you have"
        text="Varial, which was called Freighter. It asks you twice: to accept the money, and to say that the address is yours. Never type a secret key or recovery words here."
        action={
          about.practice ? (
            <Do
              icon={KeyRoundIcon}
              act={async () => {
                const secret = newSecret()
                await sayWhere(token, info, code, publicOf(secret), secret)
                finish(true)
              }}
            >
              Use a practice wallet
            </Do>
          ) : (
            <Do
              variant="outline"
              icon={WalletIcon}
              busy="Look at your wallet"
              act={async () => {
                await sayWhere(token, info, code, await walletAddress())
                finish(true)
              }}
            >
              Use my wallet
            </Do>
          )
        }
      />
    </>
  )
}
