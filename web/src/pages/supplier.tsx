// The supplier's own pages, behind a private link: say where to be paid, then the wallet. Nothing to install.
import {
  ArrowRightIcon,
  CheckCircle2Icon,
  DownloadIcon,
  FingerprintIcon,
  KeyRoundIcon,
  LifeBuoyIcon,
  PrinterIcon,
  SendIcon,
  WalletIcon,
} from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { Address, Ask, Do, Facts, Notice, Task, Title, Waiting } from "@/components/parts"
import { Button } from "@/components/ui/button"
import { NETWORK, newSecret, publicOf, signBytes, signCode, walletAddress, walletSigns, walletSignsTransaction } from "@/lib/keys"
import { api, server, type Json } from "@/lib/server"

declare const StellarSdk: Json
const canTouch = () => window.isSecureContext && !!window.PublicKeyCredential && !window.bankfileAsk
const library = async (info: Json, token = "") => new (await import("@/wallet/wallet.js")).SupplierWallet(server, info, token)

/** Signs in a Stellar wallet that the supplier has, or with a test key: first the token, then where to be paid. */
export async function sayWhere(token: string, info: Json, code: string, address: string, secret = "") {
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
      >
        <details>
          <summary className="cursor-pointer text-sm">Or use a Stellar wallet you have as the backup</summary>
          <div className="mt-3">
            <Ask
              label="Use it as my backup"
              icon={WalletIcon}
              fields={[{ name: "backup", label: "Its address", hint: "One whose key only you hold, not an account at an exchange." }]}
              send={async ({ backup }) => {
                await wallet.open(info.wallet)
                await wallet.backUpWithAddress(backup.trim())
                await done()
              }}
            />
          </div>
        </details>
      </Task>
    )
  return (
    <Task icon={KeyRoundIcon} title="Keep this on paper" text="It is shown once. Who has this key can take the money.">
      <Facts
        of={[
          ["Recovery key", <Address>{key.secret()}</Address>],
          ["Wallet", <Address>{info.wallet}</Address>],
          ["Token", <Address>{info.token}</Address>],
        ]}
      />
      <div className="flex flex-wrap gap-2" data-no-print>
        <Button variant="outline" onClick={() => print()}>
          <PrinterIcon />
          Print it
        </Button>
        <Do variant="outline" icon={DownloadIcon} act={recover}>
          Save the page that uses it
        </Do>
      </div>
      <Ask
        label="I kept it. Turn it on"
        icon={LifeBuoyIcon}
        fields={[{ name: "end", label: "The last 6 letters of the key, to show that you kept it" }]}
        send={async ({ end }) => {
          if (end.trim().toUpperCase() !== key.secret().slice(-6)) throw new Error("Those are not the last 6 letters of the key.")
          await wallet.open(info.wallet)
          await wallet.backUpWithKey(key)
          await done()
        }}
      />
    </Task>
  )
}

/** The wallet of a supplier who uses a fingerprint, face or screen lock. */
function Wallet({ wallet, info, done }: { wallet: Json; info: Json; done: () => Promise<unknown> }) {
  const [sent, say] = useState("")
  return (
    <>
      <Title icon={WalletIcon}>{info.balance}</Title>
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
      <Task
        icon={SendIcon}
        title="Send money"
        text="For cash or bank money, send it to your own address at a service that takes this coin on Stellar and needs no memo."
      >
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

export default function Supplier({ link, about }: { link: string; about: Json }) {
  const [token, code] = link.split("."),
    wallet = useRef<Json>(null)
  const [info, set] = useState<Json>(),
    [open, setOpen] = useState<Json>(),
    [done, finish] = useState(false)
  const passkeys = info?.passkeys && canTouch()
  useEffect(() => {
    const start = async () => {
      if (!token) {
        const settings = await api("wallet/settings")
        wallet.current = await library(settings)
        return set({ passkeys: true })
      }
      const found = await api(`supplier/${token}`)
      if (!found.passkeys || !canTouch()) return set(found)
      const mine = await api(`wallet/invite/${token}`)
      wallet.current = await library(mine, token)
      set({ ...found, step: mine.step, wallet: mine.wallet })
    }
    start().catch((error: Error) => set({ failed: error.message }))
  }, [token])
  const show = async () => setOpen(await api(`wallet/passkey/${wallet.current.passkey()}`))
  useEffect(() => {
    ;(window as Json).supplierWallet = wallet.current
  }, [info]) // for the tests
  if (!info || info.failed) return <Waiting data={info} />
  if (open) return <Wallet wallet={wallet.current} info={open} done={show} />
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
        You can close this page.
      </Notice>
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
                variant={passkeys ? "outline" : "default"}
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
