// Wallets of suppliers, on every page that needs one: keep the key, send the money to a bank, and get a wallet for a company that has none.
import { CopyIcon, KeyRoundIcon, LandmarkIcon, PrinterIcon, WalletIcon, type LucideIcon } from "lucide-react"
import { useEffect, useState } from "react"
import { Address, Ask, Do, Facts, Notice, Task } from "@/components/parts"
import { Button } from "@/components/ui/button"
import type { Bank, Done, Request, WalletAnswer } from "@/lib/answers"
import { toBank, type Payout } from "@/lib/bank"
import { keep, kept, NETWORK, newCode, publicOf, signedWithCode, signRequest, walletAddress, walletSignsTransaction } from "@/lib/keys"
import { StellarSdk } from "@/lib/outside"
import { api, server } from "@/lib/server"

/** Shows a key once, and goes on when its last letters show that it was kept. */
export function KeepKey(of: { secret: string; label: string; then: () => Promise<unknown> }) {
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

type Step = { page?: string; payout?: Awaited<ReturnType<typeof toBank>>; offer?: Payout; end?: Payout; failed?: string }
/** Coins become money at the owner's own bank. `keyOf`: where this browser keeps its key, when it made the wallet. */
export function ToBank({ keyOf, service }: { keyOf: string; service: Bank }) {
  const [step, go] = useState<Step>({})
  const begin = async ({ amount }: Record<string, string>) => {
    const tab = window.open("about:blank") // now, because a browser opens a page only right after a press
    try {
      const own = kept(keyOf).own,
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
        (offer) => go({ payout, offer }),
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
          <Do icon={LandmarkIcon} act={async () => go({ end: await step.payout!.confirm(step.offer!) })} busy="Sending">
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

/** Asks the server for a link behind which a company without a wallet makes one. `path`: who asks, `said`: for which bill. */
export async function askWallet(path: string, said: object) {
  const { secret, open } = newCode(),
    { token } = await api<{ token: string }>(path, { ...said, code: open })
  return { token, code: secret }
}

/** The company behind such a link accepts the money at `address`, and signs that address with the code in the link. */
export async function acceptAt(token: string, code: string, contract: string, address: string, secret = "") {
  const request = await api<Request & { done?: boolean }>(`wallet/${token}/next`, {
    address,
    said: signedWithCode(code, contract, "", address),
  })
  if (request.done) return ""
  const signature = await signRequest(request, address, secret)
  return (await api<Done>(`wallet/${token}/signed`, { id: request.id, address, signature })).tx
}

/** Pay your own supplier with a bill. When it has no wallet, a link makes one, and the address comes back into this form. */
export function PayOwn(of: {
  label: string
  icon: LucideIcon
  name: string
  amount: { label: string; value: string; hint: string }
  path: string // where to ask for a link
  about: object
  contract: string
  send: (to: string, cents: number) => Promise<unknown>
}) {
  const slot = `asked ${of.path} ${of.name}`,
    [link, set] = useState(() => kept(slot).link),
    [address, arrived] = useState(""),
    [copied, copy] = useState(false)
  useEffect(() => {
    if (!link || address) return
    const look = () =>
      api<WalletAnswer>(`wallet/${link.token}`).then(
        (found) => {
          // The server only hands it on: the code, which it never saw, must have signed this address.
          if (found.address && found.said === signedWithCode(link.code, of.contract, "", found.address)) arrived(found.address)
        },
        () => {},
      )
    look()
    const timer = setInterval(look, 4000)
    return () => clearInterval(timer)
  }, [link, address, of.contract])
  const remember = (link?: { token: string; code: string }) => {
    keep(slot, { link })
    set(link)
  }
  const url = link
    ? `${location.href.split("#")[0]}#/wallet/${link.token}.${link.code}${window.bankfileAsk ? "" : `?server=${server}`}`
    : ""
  return (
    <div className="space-y-4">
      {address && (
        <Notice kind="good" title="Your supplier made a wallet">
          Its address is filled in. It is signed with the code of your link.
        </Notice>
      )}
      <Ask
        key={address}
        icon={of.icon}
        label={of.label}
        fields={[
          { name: `to${of.name}`, label: "Your supplier's address on Stellar", value: address },
          { name: `part${of.name}`, mode: "decimal", ...of.amount },
        ]}
        send={async (said) => {
          await of.send(said[`to${of.name}`].trim(), Math.round(Number(said[`part${of.name}`]) * 100))
          arrived("")
          remember()
        }}
      />
      {!link && (
        <Do variant="outline" icon={WalletIcon} act={async () => remember(await askWallet(of.path, of.about))}>
          My supplier has no wallet
        </Do>
      )}
      {link && !address && (
        <Notice title="Send this link to your supplier">
          <p>It makes a wallet in its browser, with nothing to install. Then its address comes here by itself.</p>
          <p data-wallet-link className="font-mono text-xs break-all">
            {url}
          </p>
          <Button
            size="sm"
            variant="outline"
            onClick={async () => {
              await navigator.clipboard.writeText(url)
              copy(true)
            }}
          >
            <CopyIcon />
            {copied ? "Copied" : "Copy the link"}
          </Button>
        </Notice>
      )}
    </div>
  )
}
