// Steps 7 to 9: one bill pays three companies in a row, and one customer payment locks the money for all of them.
import { BanknoteIcon, CheckCheckIcon, HandCoinsIcon, LinkIcon } from "lucide-react"
import { act, makesWallet } from "@/lib/demo"
import { prepare } from "@/lib/keys"
import type { KnownSupplier, PartAnswer } from "@/lib/answers"
import { api } from "@/lib/server"
import { simple, type Play, type Step } from "@/pages/demo/play"
import { passOn } from "@/pages/part"
import { aboutBill } from "@/pages/supplier"

export function chain({ state, memory, site, change, refresh, done }: Play): Step[] {
  return [
    {
      who: "Steel Ltd, supplier",
      title: "One bill pays three companies in a row, before the money is there",
      icon: LinkIcon,
      text: "The bill of 800.00 is approved for a day in two months. Steel Ltd owes Ore Ltd 500.00 and Truck Co 200.00 today. Ore Ltd owes Mine Co 300.00. All pay with this one bill, and nobody lends them money. None of the three has a wallet, so each makes one behind a link from who pays it. The importer holds only 270.00 now, so the parts wait for its next customer.",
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
        if (!memory.truck)
          return simple("Steel Ltd pays Truck Co 200.00 with it", LinkIcon, "Signing", async () => {
            const truck = await makesWallet(`supplier/${memory.token}/wallet`, { line: bill.id })
            change({ wallets: [wallets[0], truck], truck: await pays(truck, 20000) })
          })
        return simple("Ore Ltd pays Mine Co 300.00 with its part", LinkIcon, "Signing", async () => {
          const { address } = await api<PartAnswer>(`part/${bill.key}`),
            mine = await makesWallet(`part/${bill.key}/wallet`, { address: wallets[0] }),
            paid = await passOn(bill.key, address, wallets[0], mine, 30000)
          await done(
            "200.00 waits for Ore Ltd, 300.00 for Mine Co and 200.00 for Truck Co. None of the importer's money is locked yet, and it can still cancel.",
            [
              ["What Ore Ltd sees", `#/part/${bill.key}/${wallets[0]}`],
              ["What Mine Co sees", `#/part/${bill.key}/${mine}`],
              ["Ore Ltd's part", site && memory.ore!],
              ["Truck Co's part", site && memory.truck!],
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
      text: "200.00 waits for Ore Ltd, 300.00 for Mine Co and 200.00 for Truck Co, but the importer holds only 270.00. Its customer Mill BV now pays 1480.00. The contract then sets the 700.00 aside for the three.",
      button: () =>
        simple("Mill BV pays invoice 2026-0042", BanknoteIcon, "The customer's wallet pays", async () => {
          const paid = await act<{ tx: string; locked: string[]; page: string }>("customer-pays")
          await done(
            `Mill BV paid 1480.00 to an address that exists for this invoice alone. The contract then locked 700.00 at once for Ore Ltd, Mine Co and Truck Co. The importer cannot use that money for anything else, and a cancel no longer stops it.`,
            [
              ["The payment page", paid.page],
              ["The payment", paid.tx],
              ["The lock", paid.locked[0]],
              ["What Mine Co sees now", `#/part/${state.files[0].lines[4].key}/${memory.wallets?.[2]}`],
            ],
          )
        }),
    },
    {
      who: "Ben, Steel Ltd and Ore Ltd",
      title: "A small bill, due in one minute, pays the same three companies",
      icon: LinkIcon,
      text: "Two months are too long to wait here. So Ana uploads a bill of 90.00 that is due in one minute. Ben approves it. Steel Ltd pays Ore Ltd 60.00 with it, and Ore Ltd pays Mine Co 40.00.",
      button: () =>
        simple("Ben approves, and both pay with it", LinkIcon, "Three signatures, before its day", async () => {
          await act("small-bill")
          const file = (await refresh()).files.at(-1)!,
            [bill] = file.lines,
            [ore, , mine] = memory.wallets!,
            info = () => api<KnownSupplier>(`supplier/${memory.token}`)
          await (await prepare(memory.me.ben, "approve", file.batch!.id, "", "ben")).send()
          await aboutBill(memory.token!, await info(), bill.id, { cents: 6000, to: ore }, memory.steel)
          await passOn(bill.key, (await info()).address, ore, mine, 4000)
          await done("The contract holds 20.00 for Ore Ltd and 40.00 for Mine Co. The last step shows what happens when the day comes.")
        }),
    },
  ]
}
