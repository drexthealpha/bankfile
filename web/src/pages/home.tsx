// The first page of the company: open the account once, then hand in a file and see what became of each.
import {
  BanknoteIcon,
  CheckCheckIcon,
  FileUpIcon,
  FilesIcon,
  HandshakeIcon,
  InboxIcon,
  KeyRoundIcon,
  LaptopIcon,
  NotebookPenIcon,
  OctagonXIcon,
  PlayIcon,
  UserCheckIcon,
  VaultIcon,
  WalletIcon,
} from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { day, dayOnly, Do, Facts, money, Notice, Rows, Sign, Task, Title } from "@/components/parts"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Input } from "@/components/ui/input"
import { isThisPage, kept, newSecret, takeThisPage, walletAddress } from "@/lib/keys"
import type { About, Home as Answer, Limit as LimitOf, Me } from "@/lib/answers"
import { api, post, go } from "@/lib/server"

const VARIAL = "https://chromewebstore.google.com/detail/bcacfldlkkdogcmkkibnjlakofdplcbk"
export type Props = { home: Answer; about: About; reload: () => Promise<void>; at: string[] }

export const ThirdApprover = () => (
  <Notice kind="todo" title="You need a third approver">
    With only two, nobody can replace an approver who loses the key.
  </Notice>
)

/** What a person's own browser still needs, on every page until it is done. */
export function MyKeys({ home, about, reload }: Omit<Props, "at">) {
  const me: Me = home.me,
    approver = me.role === "approver",
    asked = useRef(false)
  const first = !me.page && !approver && !asked.current
  useEffect(() => {
    if (first) {
      asked.current = true
      takeThisPage(me).then(reload)
    }
  }, [first]) // eslint-disable-line
  const elsewhere = me.page && !isThisPage(me)
  if (approver && (!me.address || elsewhere))
    return (
      <Task
        icon={KeyRoundIcon}
        title={elsewhere ? "You approved in another browser before" : "How do you approve?"}
        text={
          elsewhere ? (
            "Go on there. Is it lost? Choose here: two approvers then let you in on the page People and remove the old key."
          ) : about.practice ? (
            "Practice has no network, so it plays with a key that is made in this browser."
          ) : (
            <>
              There is nothing to install: this browser makes a key and keeps it. It works in this browser only. Or connect a Stellar
              wallet, such as{" "}
              <a className="underline" href={VARIAL} target="_blank" rel="noopener">
                Varial
              </a>{" "}
              (called Freighter before), set to the test network.
            </>
          )
        }
        action={
          <>
            <Do
              icon={KeyRoundIcon}
              act={async () => {
                await takeThisPage(me, { secret: kept(me.name).own ?? newSecret() })
                await reload()
              }}
            >
              {about.practice ? "Make a practice key" : "Approve with this browser"}
            </Do>
            {!about.practice && (
              <Do
                icon={WalletIcon}
                variant="outline"
                busy="Look at your wallet"
                act={async () => {
                  await takeThisPage(me, { address: await walletAddress() })
                  await reload()
                }}
              >
                Connect my wallet
              </Do>
            )}
          </>
        }
      />
    )
  if (elsewhere)
    return (
      <Task
        icon={LaptopIcon}
        title="You signed in another browser before"
        text="Go on there, or use this one from now on: two approvers must then agree on the page People."
        action={
          <Do
            variant="outline"
            icon={LaptopIcon}
            act={async () => {
              await takeThisPage(me)
              await reload()
            }}
          >
            Use this browser from now on
          </Do>
        }
      />
    )
  if (home.open && me.page && !me.known)
    return (
      <Notice kind="todo" title="The contract does not know you in this browser yet">
        Two approvers let you in on the page People. Until then you can look, but not sign.
      </Notice>
    )
  return null
}

function OpenAccount({ home, about, reload }: Omit<Props, "at">) {
  return (
    <>
      <Title icon={VaultIcon}>Open the company account</Title>
      <MyKeys {...{ home, about, reload }} />
      <Task
        icon={UserCheckIcon}
        title="Who works in BankFile"
        text="Everybody signs in once, each in an own browser. Who joins later needs the word of two approvers."
        action={
          home.me.role === "approver" &&
          home.ready && (
            <Do icon={VaultIcon} busy="Opening. About 30 seconds" act={post("open", reload)}>
              Open the account
            </Do>
          )
        }
      >
        <Rows
          heads={["Name", "Role", "State"]}
          rows={home.people.map((p) => [
            p.name,
            p.role,
            <Badge variant={p.page ? "default" : "outline"}>{p.page ? "Signed in" : "Not signed in yet"}</Badge>,
          ])}
        />
      </Task>
      {home.people.filter((p) => p.role === "approver" && p.page).length < 3 && <ThirdApprover />}
    </>
  )
}

function Upload() {
  const chosen = useRef<HTMLInputElement>(null)
  const send = async () => {
    const form = new FormData()
    if (chosen.current?.files?.[0]) form.append("file", chosen.current.files[0])
    go(`/file/${(await api<{ id: number }>("files", form)).id}`)
  }
  return (
    <Task
      icon={FileUpIcon}
      title="Upload a payment file"
      text="The file that your accounting system makes for the bank, or CSV or Excel. What is in order goes to the approvers by itself. A new supplier? Add the order first."
      action={
        <Do id="hand-in" icon={FileUpIcon} busy="Checking every line" act={send}>
          Upload
        </Do>
      }
    >
      <Input
        ref={chosen}
        type="file"
        name="file"
        aria-label="Payment file"
        onChange={(e) => e.target.value && document.getElementById("hand-in")?.click()}
      />
    </Task>
  )
}

/** How much of the account each supplier may lock now, by paying others with its approved bills. */
function SetAside({ home, about, reload }: Omit<Props, "at">) {
  const { now, suppliers } = home.aside,
    may = home.me.role === "approver" && home.me.known
  if (!suppliers.length) return null
  return (
    <Task
      icon={HandshakeIcon}
      title={now ? `${about.currency} ${money(now)} is set aside for bills` : "Let suppliers pay with your bills"}
      text="A supplier can pay its own suppliers with a bill that you approved, before its day. Why allow it: a supplier that cannot buy material stops your order. The cost: you cannot use that money for anything else until the bill's day. When you do not hold it yet, the supplier's part waits, and your next customer's payment covers it. You choose who may do it, and how much. To allow more, two approvers sign the same amount for the same supplier. One can lower it."
    >
      {suppliers.map((supplier) => (
        <Limit key={supplier.id} of={supplier} me={home.me} may={may} reload={reload} />
      ))}
    </Task>
  )
}

function Limit({ of, me, may, reload }: { of: LimitOf; me: Me; may: boolean; reload: Props["reload"] }) {
  const { now, most, asked } = of,
    { bills } = of,
    [much, say] = useState(money(asked?.cents ?? most)),
    cents = Math.max(0, Math.round(Number(much) * 100) || 0),
    all = bills.reduce((sum, b) => sum + b.cents, 0),
    rest = now - bills.reduce((sum, b) => sum + b.locked, 0),
    other = asked && asked.who !== me.name
  return (
    <section className="space-y-3 border-t pt-4 first:border-0 first:pt-0" aria-label={of.name}>
      <h3 className="font-medium">{of.name}</h3>
      <Facts
        of={[
          ["Locked now", money(now)],
          ["Allowed", money(most)],
          ...(asked ? [["Waits for another approver", `${money(asked.cents)}, asked by ${asked.who}`] as [string, string]] : []),
        ]}
      />
      {bills.length > 0 ? (
        <Rows
          heads={["Bill", "Amount", "Locked until", "Days", "Locked now"]}
          rows={[
            ...bills.map((b) => [b.reference, money(b.cents), dayOnly(b.date), `${b.days}`, money(b.locked)]),
            ...(rest > 0 ? [["Without a later day", "", "", "", money(rest)]] : []),
          ]}
        />
      ) : (
        <p className="text-muted-foreground">No approved bill of this supplier has a later day now.</p>
      )}
      {may && (
        <>
          {bills.length > 0 && (
            <p>
              With {money(cents)}, at most <b className="font-medium">{money(Math.min(cents, all))}</b> could be locked for it, for up to{" "}
              {Math.max(...bills.map((b) => b.days))} days.
            </p>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <Input
              className="w-40"
              aria-label={`The most that ${of.name} may use`}
              inputMode="decimal"
              value={much}
              onChange={(e) => say(e.target.value)}
            />
            <Sign
              me={me}
              purpose="allow"
              subject={`${of.id}|${cents}`}
              icon={HandshakeIcon}
              variant={other ? "default" : "outline"}
              title={`Let ${of.name} use this much?`}
              label={other && asked!.cents === cents ? "Agree" : "Sign"}
              done={reload}
            />
          </div>
        </>
      )}
    </section>
  )
}

export function Home(props: Props) {
  const { home, about, reload } = props,
    me: Me = home.me
  if (!home.open) return <OpenAccount {...props} />
  const approver = me.role === "approver"
  return (
    <>
      <Title icon={BanknoteIcon}>
        {about.currency} {money(home.balance)}
      </Title>
      <MyKeys {...props} />
      {home.paused && (
        <Notice kind="bad" title="Payments are stopped">
          Two approvers must agree to start again.
        </Notice>
      )}
      {!home.balance && (
        <Notice kind="todo" title="The account is empty">
          Fill it from a Stellar wallet, as a customer pays:{" "}
          <a className="underline" href="#/pay?reference=OPENING&amount=100.00">
            the payment page
          </a>
          . Circle gives free test dollars and euros at faucet.circle.com.
        </Notice>
      )}
      {home.unknown > 0 && (
        <Notice kind="todo" title={`${home.unknown} on hold: who ordered this?`}>
          We have never paid these accounts. The colleague who ordered must confirm.{" "}
          <a className="underline" href="#/orders">
            <NotebookPenIcon className="mr-1 inline size-4" />
            Orders
          </a>
        </Notice>
      )}
      {approver && home.waiting.length + home.offers.length > 0 && (
        <Notice kind="todo" title={`${home.waiting.length + home.offers.length} to approve`}>
          <a className="underline" href="#/approve">
            <CheckCheckIcon className="mr-1 inline size-4" />
            Approve
          </a>
        </Notice>
      )}
      {home.fees.low && (
        <Notice kind="bad" title="The money for network fees is running out">
          The server asks for more free test lumens. If this stays, payments will stop.
        </Notice>
      )}
      {me.role === "preparer" && <Upload />}
      <Task icon={FilesIcon} title="Files">
        {home.files.length ? (
          <Rows
            heads={["File", "Uploaded", "Amount", "Lines"]}
            rows={home.files.map((f) => [
              <a className="font-medium underline underline-offset-4" href={`#/file/${f.id}`}>
                {f.filename}
              </a>,
              `${day(f.uploaded_at)}, ${f.uploaded_by}`,
              money(f.cents),
              f.state === "open"
                ? [
                    f.paid && `${f.paid} paid`,
                    f.open && `${f.open} not paid yet`,
                    f.held && `${f.held} on hold`,
                    f.refused && `${f.refused} refused`,
                  ]
                    .filter(Boolean)
                    .join(", ")
                : f.state === "refused"
                  ? "Whole file refused"
                  : "Say which column is which",
            ])}
          />
        ) : (
          <Empty>
            <EmptyHeader>
              <EmptyMedia>
                <InboxIcon />
              </EmptyMedia>
              <EmptyTitle>No files yet</EmptyTitle>
              <EmptyDescription>The first one shows here.</EmptyDescription>
            </EmptyHeader>
          </Empty>
        )}
      </Task>
      <SetAside {...props} />
      {approver && me.known && (
        <div className="flex flex-wrap gap-2">
          {home.paused ? (
            <Sign me={me} purpose="resume" title="Start payments again?" label="Agree to start again" icon={PlayIcon} done={reload} />
          ) : (
            <Sign
              me={me}
              purpose="pause"
              title="Stop all payments?"
              label="Stop all payments"
              icon={OctagonXIcon}
              variant="outline"
              done={reload}
            />
          )}
          <Button asChild variant="ghost">
            <a href="#/approve">
              <CheckCheckIcon />
              One approver alone can still pay {money(home.left)} today
            </a>
          </Button>
        </div>
      )}
    </>
  )
}
