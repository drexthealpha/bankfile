import { ShieldAlertIcon, TruckIcon } from "lucide-react"
import { Address, day, Facts, Notice, Sign, Task, Title, upTo, useServer, Waiting } from "@/components/parts"
import { Badge } from "@/components/ui/badge"
import type { Suppliers as Answer } from "@/lib/answers"
import type { Props } from "@/pages/home"

export function Suppliers({ home, reload }: Props) {
  const [data, again] = useServer<Answer>("suppliers"),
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
          {data?.rows?.map((s) => (
            <Task
              key={s.id}
              icon={TruckIcon}
              title={
                <>
                  {s.name}
                  <Badge variant={s.state === "linked" ? "default" : "outline"}>
                    {s.state === "linked" ? "Can be paid" : s.state === "invited" ? "Waiting for their reply" : "No order confirmed"}
                  </Badge>
                </>
              }
            >
              <Facts
                of={[
                  ["Bank account", s.accounts.join(", ")],
                  ["Wallet to pay", s.address ? <Address short>{s.address}</Address> : "Not given yet"],
                  ...(s.order ? [["Ordered by", `${s.order.who}, ${upTo(s.order)}`] as [string, string]] : []),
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
            </Task>
          ))}
        </div>
      </Waiting>
    </>
  )
}
