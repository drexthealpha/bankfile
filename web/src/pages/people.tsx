import { ArrowRightLeftIcon, HistoryIcon, KeyRoundIcon, UserCheckIcon, UserMinusIcon, UserPlusIcon, UsersIcon, XIcon } from "lucide-react"
import { useState } from "react"
import { Address, Ask, day, Rows, Sign, Task, Title, useServer, Waiting } from "@/components/parts"
import { Badge } from "@/components/ui/badge"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import type { LogAnswer, Me, People as Answer, Person } from "@/lib/answers"
import { api } from "@/lib/server"
import { MyKeys, ThirdApprover, type Props } from "@/pages/home"

/** For signing in only: who signs is decided by two approvers. */
function NewPassword({ done }: { done: () => unknown }) {
  const [role, choose] = useState(""),
    [said, tell] = useState("")
  return (
    <Task icon={KeyRoundIcon} title="Add a person, or give a new password" text={said || "Choose a role only for a new person."}>
      <Select value={role} onValueChange={choose}>
        <SelectTrigger aria-label="Role">
          <SelectValue placeholder="Role" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="preparer">Hands in files</SelectItem>
          <SelectItem value="approver">Approves</SelectItem>
          <SelectItem value="colleague">Orders</SelectItem>
        </SelectContent>
      </Select>
      <Ask
        fields={[{ name: "name", label: "Name" }]}
        label="Create the password"
        send={async ({ name }) => {
          tell(`Tell ${name} now, it is shown once: ${(await api<{ password: string }>("people", { name, role })).password}`)
          done()
        }}
      />
    </Task>
  )
}

/** Who may do what. The contract keeps the list, and two approvers together change it. */
export function People(props: Props) {
  const { home, reload } = props,
    me: Me = home.me
  const [data, again] = useServer<Answer>("people", 20),
    done = async () => {
      await Promise.all([again(), reload()])
    }
  const may = me.role === "approver" && me.known
  const own = (u: Person) => u.address || u.page
  return (
    <>
      <Title icon={UsersIcon}>People</Title>
      <MyKeys {...props} />
      <Waiting data={data}>
        {data?.users &&
          (() => {
            const name = (address: string) => data.users.find((u: Person) => own(u) === address)?.name ?? "Somebody who left"
            const counted = (u: Person) => data.counted.some((c) => c.address === own(u) && c.page === u.page)
            const subject = (u: Person) => `${data.counted.some((c) => c.address === own(u)) ? own(u) : ""}>${own(u)}>${u.page}`
            const gone = data.counted.filter((c) => !data.users.some((u: Person) => own(u) === c.address))
            const approvers = data.counted.filter((c) => c.address !== c.page).length
            return (
              <>
                {data.changes.map((c) => (
                  <Task
                    key={c.remove + c.add + c.page}
                    icon={ArrowRightLeftIcon}
                    title={
                      c.add === c.remove
                        ? `${name(c.add)} goes on in another browser`
                        : `${c.remove ? `${name(c.remove)} leaves` : ""}${c.remove && c.add ? ", " : ""}${c.add ? `${name(c.add)} joins` : ""}`
                    }
                    text={
                      !c.ready_at
                        ? "Another approver must agree. Call the person first."
                        : c.ready_at * 1000 > Date.now()
                          ? `It counts from ${day(c.ready_at)}. Until then it can be stopped.`
                          : c.add
                            ? `${name(c.add)} must now sign.`
                            : "It counts in a moment."
                    }
                    action={
                      <>
                        {may && !c.ready_at && c.by !== own(me) && (
                          <Sign
                            me={me}
                            purpose="approver_request"
                            subject={`${c.remove}>${c.add}>${c.page}`}
                            icon={UserCheckIcon}
                            title="Do you agree?"
                            label="Agree"
                            done={done}
                          />
                        )}
                        {c.ready_at && c.ready_at * 1000 <= Date.now() && c.add === own(me) && c.page === me.page && (
                          <Sign
                            me={me}
                            purpose="approver_apply"
                            subject={`${c.remove}>${c.add}>${c.page}`}
                            icon={UserCheckIcon}
                            title="Take part from now on?"
                            label="Take part"
                            done={done}
                          />
                        )}
                        {may && c.remove !== own(me) && (
                          <Sign
                            me={me}
                            purpose="approver_cancel"
                            subject={`${c.remove}>${c.add}>${c.page}`}
                            variant="outline"
                            icon={XIcon}
                            title="Stop this change?"
                            label="Stop it"
                            done={done}
                          />
                        )}
                      </>
                    }
                  />
                ))}
                <Task
                  icon={UsersIcon}
                  title="Who works in BankFile"
                  text="Preparers upload the files. Colleagues confirm what they ordered. Approvers approve the payments."
                >
                  <Rows
                    heads={["Name", "Role", "Wallet", ""]}
                    rows={[
                      ...data.users.map((u: Person) => [
                        <b className="font-medium">{u.name}</b>,
                        u.role,
                        own(u) ? <Address>{own(u)}</Address> : "Not signed in yet",
                        counted(u) ? (
                          <>
                            <Badge>Can sign</Badge>{" "}
                            {may && u.name !== me.name && (approvers > 2 || !u.address) && (
                              <Sign
                                me={me}
                                size="sm"
                                variant="ghost"
                                purpose="approver_request"
                                subject={`${own(u)}>>`}
                                icon={UserMinusIcon}
                                title={`Remove ${u.name}?`}
                                label="Remove"
                                done={done}
                              />
                            )}
                          </>
                        ) : u.page && may && !data.changes.some((c) => c.page === u.page) ? (
                          <Sign
                            me={me}
                            size="sm"
                            purpose="approver_request"
                            subject={subject(u)}
                            icon={UserPlusIcon}
                            title={`Let ${u.name} in with this browser?`}
                            label="Let in"
                            done={done}
                          />
                        ) : (
                          <Badge variant="outline">Cannot sign yet</Badge>
                        ),
                      ]),
                      ...gone.map((c) => [
                        "Somebody who left",
                        c.address === c.page ? "colleague" : "approver",
                        <Address short>{c.address}</Address>,
                        may && (
                          <Sign
                            me={me}
                            size="sm"
                            variant="ghost"
                            purpose="approver_request"
                            subject={`${c.address}>>`}
                            icon={UserMinusIcon}
                            title="Remove this one?"
                            label="Remove"
                            done={done}
                          />
                        ),
                      ]),
                    ]}
                  />
                </Task>
                {me.role === "approver" && <NewPassword done={done} />}
                {approvers < 3 && <ThirdApprover />}
              </>
            )
          })()}
      </Waiting>
    </>
  )
}

export function Log() {
  const [data] = useServer<LogAnswer>("log")
  return (
    <>
      <Title icon={HistoryIcon}>Log</Title>
      <Waiting data={data}>
        {data?.rows && <Rows heads={["When", "Who", "What"]} rows={data.rows.map((r) => [day(r.at), r.who, r.what])} />}
      </Waiting>
    </>
  )
}
