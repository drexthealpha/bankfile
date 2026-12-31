// The last part of the guided demo: six ways to cheat. Each one asks the real contract, which refuses it.
import { CopyIcon, FishIcon, HandCoinsIcon, ShieldXIcon, SquarePenIcon, StampIcon, type LucideIcon } from "lucide-react"
import { Do, Ledger, Notice, Sign, Task, Title } from "@/components/parts"
import type { SignRequest } from "@/lib/answers"
import { act, as, type DemoFile, type Memory, type Tried } from "@/lib/demo"
import { kept, newSecret, publicOf, signBytes } from "@/lib/keys"

export function Cheats({
  memory,
  change,
  refresh,
  second,
}: {
  memory: Memory
  change: (more: Partial<Memory>) => void
  refresh: () => Promise<unknown>
  second?: DemoFile["batch"]
}) {
  const cheats: [string, string, string, LucideIcon][] = [
    [
      "other-page",
      "Sign on a thief's page",
      "Carla gets a false link. Her own wallet signs the 1320.00 there, on a page that looks like the company's.",
      FishIcon,
    ],
    ["pay-again", "Pay an invoice again", "The server sends the paid bill of 1250.00 once more.", CopyIcon],
    ["change-amount", "Change an amount", "Two people approved 1250.00. The server asks to pay 12500.00.", SquarePenIcon],
    ["let-in", "Let a thief in", "The server says that Steel Ltd is now paid at the server's own account.", ShieldXIcon],
    memory.steel
      ? [
          "pass-on-twice",
          "Pay with one bill twice",
          "Ben approves 100.00. Steel Ltd pays its own supplier with all of that bill, and then another one.",
          HandCoinsIcon,
        ]
      : ["pass-on", "Pay with a paid bill", "Steel Ltd pays its own supplier with a bill that was paid already.", HandCoinsIcon],
    ["approve-twice", "Approve twice", "1320.00 needs two people. Ben approves it, and then once more in Carla's place.", StampIcon],
  ]
  // What a thief's page gets: the real request, signed by Carla's wallet and by a key that the thief made.
  const phished = async () => {
    const asked = await as<SignRequest>("carla", "sign/begin", { purpose: "approve", subject: String(second?.id) }),
      thief = newSecret()
    return {
      id: asked.id,
      signature: await signBytes(kept("carla").own!, asked.payload),
      page_signature: await signBytes(thief, asked.page_payload),
      key: publicOf(thief),
    }
  }
  const cheat = async (id: string) => {
    let said = await act<Tried>(
      id,
      id === "other-page" ? await phished() : id === "pass-on-twice" ? { to: memory.wallets![1] } : { batch: second?.id },
    )
    while (said.sign) {
      const signed: Record<string, string> = {}
      for (const key of [kept("ben").page!, kept("ben").own!, memory.steel!])
        if (said.sign[publicOf(key)]) signed[publicOf(key)] = await signBytes(key, said.sign[publicOf(key)])
      said = await act<Tried>(id, { signed, to: memory.wallets![1] })
    }
    await refresh()
    change({ tries: { ...memory.tries, [id]: said } })
  }
  const press = (id: string, label: string, Icon: LucideIcon) =>
    id !== "approve-twice" || second?.approved_by.includes("ben") ? (
      <Do size="sm" variant="outline" icon={Icon} busy="Asking the contract" act={() => cheat(id)}>
        {label}
      </Do>
    ) : (
      <Sign
        me={memory.me.ben}
        as="ben"
        size="sm"
        variant="outline"
        purpose="approve"
        subject={second?.id}
        icon={Icon}
        title="Ben: approve this payment?"
        label={label}
        done={() => cheat(id)}
      />
    )

  return (
    <>
          <Title icon={ShieldXIcon}>Now cheat, as if this server were hacked</Title>
          <div className="grid gap-4 md:grid-cols-2">
            {cheats.map(([id, title, text, icon]) => {
              const said = memory.tries[id]
              return (
                <Task key={id} icon={icon} title={title} text={text} action={press(id, title, icon)}>
                  {said?.refusal && (
                    <Notice kind="good" title="Refused: no money moved">
                      {said.refusal.text[0].toUpperCase() + said.refusal.text.slice(1).replace(/\.$/, "")}.{" "}
                      {said.tx ? <Ledger href={said.tx}>The refused transaction</Ledger> : null}
                    </Notice>
                  )}
                </Task>
              )
            })}
          </div>
    </>
  )
}
