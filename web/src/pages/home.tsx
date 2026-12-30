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
import { isThisPage, kept, newSecret, takeThisPage, walletAddress, type Me } from "@/lib/keys"
import { api, post, go, type Json } from "@/lib/server"

const VARIAL = "https://chromewebstore.google.com/detail/bcacfldlkkdogcmkkibnjlakofdplcbk"
export type Props = { home: Json; about: Json; reload: () => Promise<void>; at: string[] }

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
          rows={home.people.map((p: Json) => [
            p.name,
            p.role,
            <Badge variant={p.page ? "default" : "outline"}>{p.page ? "Signed in" : "Not signed in yet"}</Badge>,
          ])}
        />
      </Task>
      {home.people.filter((p: Json) => p.role === "approver" && p.page).length < 3 && <ThirdApprover />}
    </>
  )
}

function Upload() {
  const chosen = useRef<HTMLInputElement>(null)
  const send = async () => {
    const form = new FormData()
    if (chosen.current?.files?.[0]) form.append("file", chosen.current.files[0])
    go(`/file/${(await api("files", form)).id}`)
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

/** How much of the account suppliers may use now, by paying others with their approved bills. */
function SetAside({ home, about, reload }: Omit<Props, "at">) {
  const { now, most, asked } = home.aside,
    [much, say] = useState(money(asked?.cents ?? most)),
    cents = Math.round(Number(much) * 100)
  const me: Me = home.me,
    may = me.role === "approver" && me.known,
    bills: Json[] = home.aside.bills,
    all = bills.reduce((sum, b) => sum + b.cents, 0)
  if (!may && !most && !now) return null
  return (
    <Task
      icon={HandshakeIcon}
      title={most || now ? `${about.currency} ${money(now)} is set aside for bills` : "Let suppliers pay with your bills"}
      text="A supplier can pay its own suppliers with a bill that you approved, before its day. Why allow it: a supplier that cannot buy material stops your order. The cost: you cannot use that money for anything else until the bill's day. When you do not hold it yet, the supplier's part waits, and your next customer's payment covers it. You say how much it may be, all together. To allow more, two approvers sign the same amount. One can lower it."
      action={
        may && (
          <Sign
            me={me}
            purpose="allow"
            subject={cents >= 0 ? cents : ""}
            icon={HandshakeIcon}
            variant={asked && asked.who !== me.name ? "default" : "outline"}
            title="Let suppliers use this much?"
            label={asked && asked.who !== me.name && asked.cents === cents ? "Agree" : "Sign"}
            done={reload}
          />
        )
      }
    >
      <Facts
        of={[
          ["Allowed now", money(most)],
          ...(asked ? [["Waits for another approver", `${money(asked.cents)}, asked by ${asked.who}`] as [string, string]] : []),
        ]}
      />
      {may && <Input aria-label="The most that may be set aside" inputMode="decimal" value={much} onChange={(e) => say(e.target.value)} />}
      {bills.length > 0 && (
        <>
          <p>
            With {money(cents >= 0 ? cents : 0)}, at most <b className="font-medium">{money(Math.min(cents >= 0 ? cents : 0, all))}</b>{" "}
            could be locked now, for up to {Math.max(...bills.map((b) => b.days))} days. These are the bills:
          </p>
          <Rows
            heads={["Supplier", "Bill", "Amount", "Locked until", "Days", "Locked now"]}
            rows={bills.map((b) => [b.name, b.reference, money(b.cents), dayOnly(b.date), `${b.days}`, money(b.locked)])}
          />
        </>
      )}
      {!bills.length && may && (
        <p className="text-muted-foreground">No approved bill has a later day now, so nothing could be locked today.</p>
      )}
    </Task>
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
            rows={home.files.map((f: Json) => [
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
