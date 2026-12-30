// The supplier's own pages, behind a private link: say where to be paid, then the wallet. Nothing to install.
import {
  ArrowRightIcon,
  CheckCircle2Icon,
  DownloadIcon,
  FingerprintIcon,
  ForwardIcon,
  HandCoinsIcon,
  LandmarkIcon,
  KeyRoundIcon,
  LifeBuoyIcon,
  PrinterIcon,
  ReceiptTextIcon,
  SendIcon,
  WalletIcon,
} from "lucide-react"
import { useEffect, useRef, useState, type ReactNode } from "react"
import { Address, Ask, day, dayOnly, Do, Facts, Ledger, money, Notice, Rows, Task, Title, Waiting } from "@/components/parts"
import { Button } from "@/components/ui/button"
import {
  callIn,
  canTouch,
  keep,
  kept,
  NETWORK,
  newSecret,
  publicOf,
  signBytes,
  signCode,
  walletAddress,
  walletSigns,
  walletSignsTransaction,
} from "@/lib/keys"
import { api, server, type Json } from "@/lib/server"

declare const StellarSdk: Json
const library = async (info: Json, token = "") => new (await import("@/wallet/wallet.js")).SupplierWallet(server, info, token)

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
  what: { cents: number; to?: string },
  secret = kept(`link ${token}`).own,
  wallet?: Json,
) {
  const request = await api(`supplier/${token}/bill`, { line, ...what }),
    { address } = request
  if (!request.practice) {
    const call = callIn(request).function.contract_fn,
      wanted = [...(what.to ? ["assign", what.to] : ["offer"]), `${what.cents}00000`],
      asked = call && [call.function_name, ...call.args.slice(1 - wanted.length).map((a: Json) => `${Object.values(a)[0]}`)]
    if (call?.contract_address !== info.address || `${asked}` !== `${wanted}`)
      throw new Error("The request does not match. Nothing was signed.")
  }
  let signature
  if (address.startsWith("C")) {
    wallet ??= await library(await api("wallet/settings"))
    await wallet!.open(address)
    signature = await wallet!.sign(request)
  } else signature = secret ? await signBytes(secret, request.payload) : await walletSigns(request.payload, address)
  return (await api(`supplier/${token}/bill-signed`, { id: request.id, address, signature })).tx as string
}

function Backup({ wallet, info, done }: { wallet: Json; info: Json; done: () => Promise<unknown> }) {
  const [key, make] = useState<Json>()
  const recover = async () => {
    const page = await (await fetch("./recover.html")).text(),
      link = document.createElement("a")
    link.href = URL.createObjectURL(
      new Blob([page.replace("{/*settings*/}", () => JSON.stringify({ ...info, server }).replaceAll("<", "\\u003c"))], {
        type: "text/html",
      }),
    )
    link.download = "recover.html"
    link.click()
  }
  if (!key)
    return (
      <Task
        icon={LifeBuoyIcon}
        title="Turn on a backup"
        text={`If this phone is lost, nobody can open the wallet without one. Until then ${info.company} lets at most ${info.limit} be in it.`}
        action={
          <Button onClick={() => make(wallet.newKey())}>
            <KeyRoundIcon />
            Make a recovery key
          </Button>
        }
      />
    )
  return (
    <KeepKey
      secret={key.secret()}
      also={[
        ["Wallet", <Address>{info.wallet}</Address>],
        ["Token", <Address>{info.token}</Address>],
      ]}
      more={
        <Do variant="outline" icon={DownloadIcon} act={recover}>
          Save the page that uses it
        </Do>
      }
      label="I kept it. Turn it on"
      then={async () => {
        await wallet.open(info.wallet)
        await wallet.backUpWithKey(key)
        await done()
      }}
    />
  )
}

/** Shows a key once, and goes on when its last letters show that it was kept. */
function KeepKey(of: { secret: string; also?: [string, ReactNode][]; more?: ReactNode; label: string; then: () => Promise<unknown> }) {
  return (
    <Task icon={KeyRoundIcon} title="Keep this on paper" text="It is shown once. Who has this key can take the money.">
      <Facts of={[["Recovery key", <Address>{of.secret}</Address>], ...(of.also ?? [])]} />
      <div className="flex flex-wrap gap-2" data-no-print>
        <Button variant="outline" onClick={() => print()}>
          <PrinterIcon />
          Print it
        </Button>
        {of.more}
      </div>
      <Ask
        label={of.label}
        icon={LifeBuoyIcon}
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
function ToBank({ wallet, info, done }: { wallet: Json; info: Json; done: () => Promise<unknown> }) {
  const [step, go] = useState<Json>({})
  const begin = async ({ amount }: Json) => {
    const tab = window.open("about:blank") // now, because a browser opens a page only right after a press
    try {
      await wallet.open(info.wallet)
      const { BankPayout } = await import("@/wallet/wallet.js")
      const payout = new BankPayout(wallet, info.bank),
        page = await payout.begin(amount, info.coin)
      if (tab) {
        tab.opener = null
        tab.location.href = page
      }
      go({ page, payout })
      payout.details().then(
        (offer: Json) => go({ payout, offer }),
        (error: Error) => go({ failed: error.message }),
      )
    } catch (error) {
      tab?.close()
      throw error
    }
  }
  const confirm = async () => {
    await step.payout.confirm(step.offer)
    const end = await step.payout.arrived()
    go({ end })
    await done()
  }
  if (step.end)
    return (
      <Notice kind="good" title={`${Number(step.end.amount_out).toFixed(2)} is paid out to your bank account`}>
        {info.bank} says so. Its number for it: <Address>{step.end.id}</Address>
      </Notice>
    )
  if (step.offer)
    return (
      <Task
        icon={LandmarkIcon}
        title={`${Number(step.offer.amount_out).toFixed(2)} arrives at your bank`}
        action={
          <Do icon={FingerprintIcon} act={confirm} busy="Sending">
            Yes, send it
          </Do>
        }
      >
        <Facts
          of={[
            ["Leaves this wallet", Number(step.offer.amount_in).toFixed(2)],
            ["The service keeps", Number(step.offer.fee_details?.total ?? step.offer.amount_fee ?? 0).toFixed(2)],
            ["Service", info.bank],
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
    <Task icon={LandmarkIcon} title="Send it to my bank" text={`${info.bank} takes the coins and pays money to your bank account.`}>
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

/** The wallet of a supplier who uses a fingerprint, face or screen lock. */
function Wallet({ wallet, info, currency, done }: { wallet: Json; info: Json; currency: string; done: () => Promise<unknown> }) {
  const [sent, say] = useState("")
  return (
    <>
      <Title icon={WalletIcon}>
        {currency} {info.balance}
      </Title>
      <Facts
        of={[
          ["Your wallet", <Address>{info.wallet}</Address>],
          ["Paid by", info.company],
        ]}
      />
      {!info.backup && <Backup wallet={wallet} info={info} done={done} />}
      {sent && (
        <Notice kind="good" title="Sent">
          <Address>{sent}</Address>
        </Notice>
      )}
      {info.bank && <ToBank wallet={wallet} info={info} done={done} />}
      <Task icon={SendIcon} title="Send it to an address on Stellar">
        <Ask
          icon={SendIcon}
          label="Send"
          fields={[
            { name: "to", label: "To which address", hint: "It starts with G or C." },
            { name: "amount", label: "Amount", mode: "decimal" },
          ]}
          send={async ({ to, amount }) => {
            await wallet.open(info.wallet)
            say(await wallet.spend(to.trim(), amount))
            await done()
          }}
        />
      </Task>
      <p className="text-sm text-muted-foreground">
        Open this wallet again at{" "}
        <a className="underline" href="#/supplier">
          {location.href.split("#")[0]}#/supplier
        </a>
        , with the same fingerprint, face or screen lock.
      </p>
    </>
  )
}

const left = (bill: Json) => bill.parts.reduce((rest: number, part: Json) => rest - part.cents, bill.cents)

/** Whom a supplier paid with a bill. */
export const Parts = ({ of }: { of: Json[] }) =>
  of.map((part, i) => (
    <p key={i} className="text-muted-foreground">
      {money(part.cents)} for <Address short>{part.to}</Address>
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
            ? `${left(b) ? `${money(left(b))} of it is still yours.` : "You used all of it."} ${info.company} pays each part where you said.`
            : b.offer
              ? `You offered to take ${money(b.offer)} now. ${info.company} pays it when an approver agrees.`
              : `${info.company} approved it. Until then you can ask for it now, or pay your own supplier with it.`
        }
      >
        <Parts of={b.parts} />
        {left(b) > 0 && b.parts.length < 10 && (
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
                  value: money(left(b)),
                  hint: `It counts in full, and you cannot take it back. You can pay others with what is left. Until ${info.company} pays, you still owe your supplier.`,
                },
              ]}
              send={async (said) => {
                await aboutBill(token, info, b.id, { to: said[`to${b.id}`].trim(), cents: Math.round(Number(said[`part${b.id}`]) * 100) })
                await again()
              }}
            />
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
          <Parts of={b.parts} />
        </>,
        <b className="font-medium">
          {money(b.cents)} {currency}
        </b>,
        day(b.at),
        <span className="font-mono text-sm break-all">{b.number}</span>,
        <Ledger href={b.link}>Ledger</Ledger>,
      ])}
    />
    <p className="text-sm text-muted-foreground">
      <a className="underline" href="#/supplier">
        Open your fingerprint wallet
      </a>
    </p>
  </>
)

export default function Supplier({ link, about }: { link: string; about: Json }) {
  const [token, code] = link.split("."),
    wallet = useRef<Json>(null)
  const [info, set] = useState<Json>(),
    [open, setOpen] = useState<Json>(),
    [plain, makePlain] = useState(""), // the key of a wallet that needs no fingerprint
    [done, finish] = useState(false)
  const passkeys = info?.passkeys && canTouch()
  const look = async () => {
    const found = await api(`supplier/${token}`)
    if (found.bills) set(found)
    return found
  }
  useEffect(() => {
    const start = async () => {
      if (!token) {
        const settings = await api("wallet/settings")
        wallet.current = await library(settings)
        return set({ passkeys: true })
      }
      const found = await look()
      if (found.bills || !found.passkeys || !canTouch()) return set(found)
      const mine = await api(`wallet/invite/${token}`)
      wallet.current = await library(mine, token)
      set({ ...found, step: mine.step, wallet: mine.wallet })
    }
    start().catch((error: Error) => set({ failed: error.message }))
  }, [token]) // eslint-disable-line
  const show = async () => setOpen(await api(`wallet/passkey/${wallet.current.passkey()}`))
  useEffect(() => {
    ;(window as Json).supplierWallet = wallet.current
  }, [info]) // for the tests
  if (!info || info.failed) return <Waiting data={info} />
  if (info.bills) return <Bills token={token} info={info} currency={about.currency} again={look} />
  if (open) return <Wallet wallet={wallet.current} info={open} currency={about.currency} done={show} />
  if (!token)
    return (
      <Task
        icon={FingerprintIcon}
        title="Your wallet"
        text="Use the fingerprint, face or screen lock that you made it with."
        action={
          <Do
            icon={FingerprintIcon}
            act={async () => {
              await wallet.current.open()
              await show()
            }}
          >
            Open my wallet
          </Do>
        }
      >
        <p className="text-sm">
          <a className="underline" href={`./recover.html?server=${server}`}>
            Lost your phone, or made a new passkey with your backup?
          </a>
        </p>
      </Task>
    )
  if (done)
    return (
      <Notice kind="good" title="Done. You are paid at your own wallet">
        Keep your link. It shows your bills, and you can ask there for money before its day.
      </Notice>
    )
  if (plain)
    return (
      <KeepKey
        secret={plain}
        label="I kept it. Pay me here"
        then={async () => {
          await sayWhere(token, info, code, publicOf(plain), plain)
          finish(true)
        }}
      />
    )
  const ways = info.step === "link" || info.step === "making"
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
      {passkeys &&
        (ways ? (
          <Task
            icon={CheckCircle2Icon}
            title="Your wallet is made"
            text="Say that you want to be paid there."
            action={
              <Do
                icon={ArrowRightIcon}
                busy="Signing"
                act={async () => {
                  await wallet.current.open(info.wallet)
                  await wallet.current.link(signCode(code, info.address, info.payee, info.wallet))
                  await show()
                }}
              >
                Pay me here
              </Do>
            }
          />
        ) : (
          <Task
            icon={FingerprintIcon}
            title="Get paid with your fingerprint or face"
            text="Your phone or computer keeps the key. Nothing to install, and the company pays the network fees."
            action={
              <Do
                icon={FingerprintIcon}
                busy="Making your wallet"
                act={async () => set({ ...info, wallet: await wallet.current.create(), step: "link" })}
              >
                Make my wallet
              </Do>
            }
          />
        ))}
      {!ways && !about.practice && (
        <Task
          icon={KeyRoundIcon}
          title={passkeys ? "No fingerprint or face on this device?" : "Get paid without a wallet app"}
          text="This page makes a wallet with a key that you write down. It works in every browser, with nothing to install. The key also opens your money in any Stellar wallet app."
          action={
            <Button variant={passkeys ? "outline" : "default"} onClick={() => makePlain(newSecret())}>
              <KeyRoundIcon />
              Make a wallet with a key
            </Button>
          }
        />
      )}
      {!ways && (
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
      )}
    </>
  )
}
