// Steps 10 to 13: an earlier payment for less, a repeated invoice, the statement, and the day of the small bill.
import { BanknoteIcon, FileUpIcon, HandCoinsIcon, ReceiptTextIcon, ShieldXIcon } from "lucide-react"
import { money } from "@/components/parts"
import { act } from "@/lib/demo"
import { prepare } from "@/lib/keys"
import type { KnownSupplier, PassedOn } from "@/lib/answers"
import { api } from "@/lib/server"
import { simple, type Play, type Step } from "@/pages/demo/play"
import { aboutBill } from "@/pages/supplier"

export function after({ state, memory, tx, done }: Play): Step[] {
  return [
    {
      who: "Steel Ltd, supplier",
      title: "The supplier wants a later bill paid now",
      icon: HandCoinsIcon,
      text: "Its bill of 600.00 is approved for a day in two months. Steel Ltd offers to take 588.00 today, and Ben agrees. Nobody else gets a part.",
      button: () =>
        simple("Steel Ltd offers, Ben pays", HandCoinsIcon, "Signing twice", async () => {
          const { id } = state.files[0].lines[3],
            info = await api<KnownSupplier>(`supplier/${memory.token}`)
          const offered = await aboutBill(memory.token!, info, id, { cents: 58800 }, memory.steel),
            paid = await (await prepare(memory.me.ben, "early", id, "", "ben")).send()
          await done("Steel Ltd has its money two months before the day, and the company keeps 12.00.", [
            ["The offer", offered],
            ["The payment", tx(paid)],
          ])
        }),
    },
    {
      who: "Ana, clerk",
      title: "Next week's file asks for a paid invoice again",
      icon: ShieldXIcon,
      button: () =>
        simple("Ana uploads the next file", FileUpIcon, "Checking every line", async () => {
          await act("upload", { file: 2 })
          await done("Two bills are stopped, because both were paid last week. One has its number written in another way this time.", [
            ["The file", "demo/files/bank-file-2.xml"],
          ])
        }),
    },
    {
      who: "Ana, clerk",
      title: "The bank statement goes back",
      icon: ReceiptTextIcon,
      button: () =>
        simple("Ana makes the statement", ReceiptTextIcon, "Comparing with the contract", async () => {
          const made = await act<{ opening: number; closing: number; file: string }>("statement")
          await done(
            `It opens with ${money(made.opening)} and closes with ${money(made.closing)}. The accounting system reads it and marks the bills as paid.`,
            [["The statement (camt.053)", made.file]],
          )
        }),
    },
    {
      who: "Mine Co, at the end of the chain",
      title: "The day of the small bill comes, and Mine Co is paid",
      icon: BanknoteIcon,
      button: () =>
        simple("See what Mine Co got", BanknoteIcon, "Waiting for the hour of the bill", async () => {
          for (let tries = 0; ; tries++) {
            const now = await act<{ paid: boolean; key: string; parts: PassedOn[] }>("small-bill-paid"),
              mine = now.parts.find((part) => part.to === memory.wallets![2])!
            if (now.paid)
              return done(
                "One payment gave Mine Co 40.00, Ore Ltd 20.00 and Steel Ltd 30.00, each in its own wallet. Mine Co made that wallet in its browser. In Circle's test dollars, its page also sends the money to a bank, played by Stellar's test service.",
                [
                  ["The payment", mine.tx],
                  ["What Mine Co sees", `#/part/${now.key}/${mine.to}`],
                ],
              )
            if (tries > 90) throw new Error("The payment is not confirmed yet. Press again in a minute.")
            await new Promise((next) => setTimeout(next, 2000))
          }
        }),
    },
  ]
}
