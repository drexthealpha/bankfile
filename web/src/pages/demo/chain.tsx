// Steps 7 to 9: one bill pays three companies in a row, one customer payment locks the money for them, and one of them has a
// contract of its own.
import { BanknoteIcon, CheckCheckIcon, HandCoinsIcon, LinkIcon } from "lucide-react"
import { act, makesWallet } from "@/lib/demo"
import { kept, prepare, signRequest, sureOf } from "@/lib/keys"
import type { KnownSupplier, PartAnswer, Request } from "@/lib/answers"
import { api } from "@/lib/server"
import { simple, type Play, type Step } from "@/pages/demo/play"
import { passOn } from "@/pages/part"
import { aboutBill } from "@/pages/supplier"

export function chain({ state, memory, site, practice, change, refresh, done }: Play): Step[] {
  return [
    {
      who: "Steel Ltd, supplier",
      title: "One bill pays three companies in a row, before the money is there",
      icon: LinkIcon,
      text: "The bill of 800.00 is approved for a day in two months. Steel Ltd owes Ore Ltd 500.00 today, and Ore Ltd owes Mine Co 300.00. Both pay with this one bill, and nobody lends them money. Ore Ltd and Mine Co have no wallet, so each makes one behind a link from who pays it. The importer holds only 270.00 now, so the parts wait for its next customer.",
      button: () => {
        const bill = state.files[0].lines[4],
          wallets = memory.wallets ?? []
        const pays = async (to: string, cents: number) =>
          (await aboutBill(
            memory.token!,
            await api<KnownSupplier>(`supplier/${memory.token}`),
            bill.id,
            { cents, to, waits: true },
            memory.steel,
          )) || "done"
        if (!memory.allowed)
          return simple("Ben and Carla let Steel Ltd use up to 1000.00", CheckCheckIcon, "Signing twice", async () => {
            for (const name of ["ben", "carla"]) await (await prepare(memory.me[name], "allow", `${bill.account}|100000`, "", name)).send()
            change({ allowed: true })
          })
        if (!memory.ore)
          return simple("Steel Ltd pays Ore Ltd 500.00 with the bill", LinkIcon, "Signing", async () => {
            const ore = await makesWallet(`supplier/${memory.token}/wallet`, { line: bill.id })
            change({ wallets: [ore], ore: await pays(ore, 50000) })
          })
        return simple("Ore Ltd pays Mine Co 300.00 with its part", LinkIcon, "Signing", async () => {
          const { address } = await api<PartAnswer>(`part/${bill.key}`),
            mine = await makesWallet(`part/${bill.key}/wallet`, { address: wallets[0] }),
            paid = await passOn(bill.key, address, wallets[0], mine, 30000)
          await done(
            "200.00 waits for Ore Ltd and 300.00 for Mine Co. None of the importer's money is locked yet, and it can still cancel.",
            [
              ["What Ore Ltd sees", `#/part/${bill.key}/${wallets[0]}`],
              ["What Mine Co sees", `#/part/${bill.key}/${mine}`],
              ["Ore Ltd's part", site && memory.ore!],
              ["Mine Co's part", paid],
            ],
            { wallets: [...wallets, mine] },
          )
        })
      },
    },
    {
      who: "Mill BV, customer",
      title: "One customer payment locks the money for the whole chain",
      icon: HandCoinsIcon,
      text: "200.00 waits for Ore Ltd and 300.00 for Mine Co, but the importer holds only 270.00. Its customer Mill BV now pays 1480.00. The contract then sets the 500.00 aside for both.",
      button: () =>
        simple("Mill BV pays invoice 2026-0042", BanknoteIcon, "The customer's wallet pays", async () => {
          const paid = await act<{ tx: string; locked: string[]; page: string }>("customer-pays")
          await done(
            `Mill BV paid 1480.00 to an address that exists for this invoice alone. The contract then locked 500.00 at once for Ore Ltd and Mine Co. The importer cannot use that money for anything else, and a cancel no longer stops it.`,
            [
              ["The payment page", paid.page],
              ["The payment", paid.tx],
              ["The lock", paid.locked[0]],
              ["What Mine Co sees now", `#/part/${state.files[0].lines[4].key}/${memory.wallets?.[1]}`],
            ],
          )
        }),
    },
    {
      who: "Ben, Steel Ltd and Ore Ltd",
      title: practice
        ? "A small bill, due in one minute, pays the same companies"
        : "Ore Ltd has a contract too, and a small bill is due in one minute",
      icon: LinkIcon,
      text: `Two months are too long to wait here. So Ana uploads a bill of 90.00 that is due in one minute. Ben approves it, and Steel Ltd pays Ore Ltd 60.00 with it. ${
        practice
          ? "Ore Ltd pays Mine Co 40.00 with its part."
          : "This time Ore Ltd is paid at a contract of its own, with its own two approvers, played by this page. They approve a bill of 40.00 from Mine Co for the same minute."
      }`,
      button: () =>
        simple(
          "Ben approves, and both pay with it",
          LinkIcon,
          practice ? "Three signatures, before its day" : "Ore Ltd opens its contract, then all sign",
          async () => {
            const [ore, mine] = memory.wallets!,
              next = practice ? null : await oreOpens(mine) // first, because the small bill leaves one minute
            await act("small-bill")
            const file = (await refresh()).files.at(-1)!,
              [bill] = file.lines,
              info = () => api<KnownSupplier>(`supplier/${memory.token}`)
            await (await prepare(memory.me.ben, "approve", file.batch!.id, "", "ben")).send()
            await aboutBill(memory.token!, await info(), bill.id, { cents: 6000, to: next?.contract ?? ore }, memory.steel)
            if (!next) {
              await passOn(bill.key, (await info()).address, ore, mine, 4000)
              return done(
                "The contract holds 20.00 for Ore Ltd and 40.00 for Mine Co. The last step shows what happens when the day comes.",
              )
            }
            const { batch, lines, tx } = await act<{ batch: string; lines: string; tx: string }>("ore-approves", {
              supplier: mine,
              key: bill.key,
              signature: next.signature,
            })
            await api(`part/${bill.key}/next`, { address: next.contract, batch, lines })
            await done(
              "60.00 of the bill is locked for Ore Ltd's contract, which is still empty. Ore Ltd approved 40.00 for Mine Co there. The last step shows what happens when the minute is over.",
              [
                ["Ore Ltd's contract", next.tx],
                ["Ore Ltd's approval", tx],
              ],
            )
          },
        ),
    },
  ]
}

/** Ore Ltd makes a contract, and Mine Co signs there where it is paid. */
async function oreOpens(mine: string) {
  const { contract, request, tx } = await act<{ contract: string; request: Request; tx: string }>("ore-opens", { supplier: mine })
  sureOf(request, contract, "link_payee", [mine], 1) // after the address comes the code of the link
  return { contract, tx, signature: await signRequest(request, mine, kept(`wallet ${mine}`).own) }
}
