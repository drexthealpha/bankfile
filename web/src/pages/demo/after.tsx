// Steps 10 to 12: a repeated invoice, the statement, and the day of the small bill.
import { BanknoteIcon, FileUpIcon, ReceiptTextIcon, ShieldXIcon } from "lucide-react"
import { money } from "@/components/parts"
import { act } from "@/lib/demo"
import type { PassedOn } from "@/lib/answers"
import { simple, type Play, type Step } from "@/pages/demo/play"

export function after({ memory, practice, done }: Play): Step[] {
  return [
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
            const now = await act<{ paid: boolean; key: string; parts: PassedOn[]; next: string }>("small-bill-paid"),
              part = now.parts.find(({ to }) => !practice || to === memory.wallets![1])!
            if (now.paid && practice)
              return done(
                "One payment gave Mine Co 40.00, Ore Ltd 20.00 and Steel Ltd 30.00, each in its own wallet. Mine Co made that wallet in its browser. In Circle's test dollars, its page also sends the money to a bank, played by Stellar's test service.",
                [
                  ["The payment", part.tx],
                  ["What Mine Co sees", `#/part/${now.key}/${part.to}`],
                ],
              )
            if (now.paid)
              return done(
                now.next === part.tx
                  ? "One payment did it all. The importer's contract paid Steel Ltd 30.00 and Ore Ltd's contract 60.00. In the same moment Ore Ltd's contract paid 40.00 of it to Mine Co, in the wallet that Mine Co made in its browser."
                  : "The importer's contract paid Steel Ltd 30.00 and Ore Ltd's contract 60.00. Ore Ltd's contract did not take part in that payment, so Mine Co is paid when Ore Ltd sends its own.",
                [
                  [now.next === part.tx ? "The payment through both contracts" : "The payment", part.tx],
                  ["What Ore Ltd sees", `#/part/${now.key}/${part.to}`],
                ],
              )
            if (tries > 90) throw new Error("The payment is not confirmed yet. Press again in a minute.")
            await new Promise((next) => setTimeout(next, 2000))
          }
        }),
    },
  ]
}
