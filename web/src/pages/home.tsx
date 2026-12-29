// The first page of the company: open the account once, then hand in a file and see what became of each.
import {
  BanknoteIcon,
  CheckCheckIcon,
  FileUpIcon,
  FilesIcon,
  FingerprintIcon,
  InboxIcon,
  KeyRoundIcon,
  LaptopIcon,
  NotebookPenIcon,
  OctagonXIcon,
  PlayIcon,
  UserCheckIcon,
  VaultIcon,
} from "lucide-react"
import { useEffect, useRef } from "react"
import { day, Do, money, Notice, Rows, Sign, Task, Title } from "@/components/parts"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Input } from "@/components/ui/input"
import { canTouch, isThisPage, kept, makeFinger, newSecret, useThisPage, walletAddress, type Me } from "@/lib/keys"
import { api, go, type Json } from "@/lib/server"

const VARIAL = "https://chromewebstore.google.com/detail/bcacfldlkkdogcmkkibnjlakofdplcbk"
export type Props = { home: Json; about: Json; reload: () => Promise<void>; at: string[] }

/** A third approver costs a sign-in before the account is open, and three signatures after it. */
export const ThirdApprover = () => (
  <Notice kind="todo" title="Have three approvers, best before the account is open">
    With two, nobody can replace one who loses the key. Let the third sign in too.
  </Notice>
)

/** What a person's own browser still needs. Shown on every page until it is done; null when nothing is missing. */
export function MyKeys({ home, about, reload }: Omit<Props, "at">) {
  const me: Me = home.me,
    approver = me.role === "approver",
    asked = useRef(false)
  const first = !me.page && !approver && !asked.current
  useEffect(() => {
    if (first) {
      asked.current = true
      useThisPage(me).then(reload)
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
              With your fingerprint, face or screen lock there is nothing to install. It works in this browser only. Or use a Stellar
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
            {!about.practice && canTouch() && (
              <Do
                icon={FingerprintIcon}
                busy="Use your fingerprint, face or screen lock"
                act={async () => {
                  await useThisPage(me, { address: kept(me.name).finger?.address ?? (await makeFinger(me)) })
                  await reload()
                }}
              >
                Approve with my fingerprint
              </Do>
            )}
            <Do
              icon={KeyRoundIcon}
              variant={about.practice || !canTouch() ? "default" : "outline"}
              busy="Look at your wallet"
              act={async () => {
                await useThisPage(me, about.practice ? { secret: kept(me.name).own ?? newSecret() } : { address: await walletAddress() })
                await reload()
              }}
            >
              {about.practice ? "Make a practice key" : "Connect my wallet"}
            </Do>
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
              await useThisPage(me)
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
        title="Who takes part"
        text="Everybody signs in once, each in an own browser. Who joins later needs the word of two approvers."
        action={
          home.me.role === "approver" &&
          home.ready && (
            <Do
              icon={VaultIcon}
              busy="Opening. About 30 seconds"
              act={async () => {
                await api("open", {})
                await reload()
              }}
            >
              Open the account
            </Do>
          )
        }
      >
        <Rows
          heads={["Name", "Work", "State"]}
          rows={home.people.map((p: Json) => [
            p.name,
            p.role,
            <Badge variant={p.page ? "default" : "outline"}>{p.page ? "Ready" : "Not here yet"}</Badge>,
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
      title="Hand in a payment file"
      text="The file that your accounting system makes for the bank, or CSV or Excel. What is in order goes to the approvers by itself. A new supplier? Write the order down first, on the page Orders."
      action={
        <Do id="hand-in" icon={FileUpIcon} busy="Checking every line" act={send}>
          Hand it in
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
        <Notice kind="todo" title={`${home.unknown} ${home.unknown === 1 ? "bill waits" : "bills wait"} for who ordered`}>
          Nobody here has paid the account before.{" "}
          <a className="underline" href="#/orders">
            <NotebookPenIcon className="mr-1 inline size-4" />
            Orders
          </a>
        </Notice>
      )}
      {approver && home.waiting.length > 0 && (
        <Notice kind="todo" title={`${home.waiting.length} to approve`}>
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
            heads={["File", "Handed in", "Amount", "Lines"]}
            rows={home.files.map((f: Json) => [
              <a className="font-medium underline underline-offset-4" href={`#/file/${f.id}`}>
                {f.filename}
              </a>,
              `${day(f.uploaded_at)}, ${f.uploaded_by}`,
              money(f.cents),
              f.state === "open"
                ? [
                    f.paid && `${f.paid} paid`,
                    f.open && `${f.open} on the way`,
                    f.held && `${f.held} held`,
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
              <EmptyMedia variant="icon">
                <InboxIcon />
              </EmptyMedia>
              <EmptyTitle>No files yet</EmptyTitle>
              <EmptyDescription>The first one shows here.</EmptyDescription>
            </EmptyHeader>
          </Empty>
        )}
      </Task>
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
              {money(home.left)} left for one approver alone
            </a>
          </Button>
        </div>
      )}
    </>
  )
}
