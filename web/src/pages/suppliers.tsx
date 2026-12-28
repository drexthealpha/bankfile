import { ShieldAlertIcon, TruckIcon, XIcon } from "lucide-react"
import { Address, day, Do, Facts, money, Notice, Sign, Task, Title, useServer, Waiting } from "@/components/parts"
import { Badge } from "@/components/ui/badge"
import { api, type Json } from "@/lib/server"
import type { Props } from "@/pages/home"

export function Suppliers({ home, reload }: Props) {
  const [data, again] = useServer("suppliers"),
    done = async () => {
      await Promise.all([again(), reload()])
    }
  const approver = home.me.role === "approver"
  return (
    <>
      <Title icon={TruckIcon}>Suppliers</Title>
      <Waiting data={data}>
        {data?.rows?.length === 0 && <Notice title="No suppliers yet">They come with the first file.</Notice>}
        <div className="grid gap-4 md:grid-cols-2">
          {data?.rows?.map((s: Json) => (
            <Task
              key={s.id}
              icon={TruckIcon}
              title={
                <>
                  {s.name}
                  <Badge variant={s.state === "linked" ? "default" : "outline"}>
                    {s.state === "linked" ? "Is paid" : s.state === "invited" ? "Has a link" : "Unknown"}
                  </Badge>
                </>
              }
            >
              <Facts
                of={[
                  ["Bank account", s.accounts.join(", ")],
                  ["Paid at", s.address ? <Address>{s.address}</Address> : "nobody said yet"],
                  ...(s.order ? [["Ordered by", `${s.order.who}, up to ${money(s.order.cents)}`] as [string, string]] : []),
                ]}
              />
              {s.change && (
                <Notice kind="bad" title="A new address waits">
                  <Address>{s.change.new}</Address> is used from {day(s.change.ready_at)}. If the supplier knows nothing of it, stop it.
                  {approver && (
                    <Sign
                      me={home.me}
                      size="sm"
                      variant="outline"
                      icon={ShieldAlertIcon}
                      purpose="cancel_change"
                      subject={s.id}
                      title="Stop this new address?"
                      label="Stop it"
                      done={done}
                    />
                  )}
                </Notice>
              )}
              {s.expected.map((e: Json) => (
                <div key={e.cents} className="flex flex-wrap items-center gap-2 text-sm">
                  Equal payments of {money(e.cents)} are normal: {e.reason} ({e.who})
                  {approver && (
                    <Do
                      size="sm"
                      variant="ghost"
                      icon={XIcon}
                      act={async () => {
                        await api("suppliers/unexpect", { supplier: s.id, cents: e.cents })
                        await done()
                      }}
                    >
                      No longer
                    </Do>
                  )}
                </div>
              ))}
            </Task>
          ))}
        </div>
      </Waiting>
    </>
  )
}
