// Steps 1 to 6: a new company, its first file, the supplier's address, and two approvals that pay.
import { BanknoteIcon, Building2Icon, CheckCheckIcon, FileUpIcon, NotebookPenIcon, WalletIcon } from "lucide-react"
import { Sign } from "@/components/parts"
import { act, as, type DemoState } from "@/lib/demo"
import { isMyOrder, keep, newSecret, publicOf, signOrder, takeThisPage } from "@/lib/keys"
import type { Me, NewSupplier, Order } from "@/lib/answers"
import { api, play } from "@/lib/server"
import { simple, type Play, type Step } from "@/pages/demo/play"
import { makeLink } from "@/pages/orders"
import { sayWhere } from "@/pages/supplier"

const STEEL = "6200000000000000123"
const ORDER = { supplier: "Steel Ltd", amount: "2000.00", contact: "office@steel.example" }

export function setup({ state, memory, site, tx, refresh, done }: Play): Step[] {
  const open = async () => {
    const me: Record<string, Me> = {}
    for (const [name, approves] of [
      ["ben", true],
      ["carla", true],
      ["ana", false],
      ["dora", false],
    ] as const) {
      keep(name, { known: undefined })
      play(name)
      try {
        await takeThisPage((await api<{ me: Me }>("home")).me, approves ? { secret: newSecret() } : {})
        me[name] = (await api<{ me: Me }>("home")).me
      } finally {
        play("")
      }
    }
    const { id } = memory.order ?? (await as<Pick<Order, "id">>("dora", "orders", { ...ORDER, signature: await signOrder("dora", ORDER) }))
    if (!(await api<DemoState>("demo/state")).open) await act("open")
    const { contract } = await refresh()
    await done(
      "A new contract holds 2000.00 test dollars, worth nothing. Ben and Carla are its approvers, and above 1000.00 a day both must agree.",
      contract ? [["The contract", `${site}/contract/${contract}`]] : [],
      { me, order: { ...ORDER, id } },
    )
  }
  const ask = async () => {
    const order = (await as<{ mine: Order[] }>("dora", "orders")).mine[0]
    if (!(await isMyOrder("dora", order))) throw new Error("This is not what Dora wrote down.")
    const { code } = await makeLink(memory.me.dora, order, STEEL, "dora"),
      { token } = await as<{ token: string }>("dora", `orders/${order.id}/link`, { account: STEEL })
    await done(
      `Dora sent a private link to ${ORDER.contact}, the contact of her order. The third bill, from "Steel Limited" with another account, is not for her order. It may be a thief's, so it stays on hold.`,
      [],
      { token, code },
    )
  }
  const answer = async () => {
    const info = await api<NewSupplier>(`supplier/${memory.token}`),
      secret = newSecret()
    const hash = await sayWhere(memory.token!, info, memory.code!, publicOf(secret), secret)
    await done(
      "Steel Ltd opened its link and signed. Nobody else can say where it is paid, not even this server.",
      [["The transaction", hash]],
      { steel: secret },
    )
  }
  const approved = async (hash: string, name: string) => {
    for (let tries = 0; ; tries++) {
      const { lines, batch } = (await refresh()).files[0]
      if (name === "ben") return done("Ben approved. It is above 1000.00, so nothing is paid yet.", [["Ben's approval", tx(hash)]])
      if (lines[0].state === "paid")
        return done(
          "Steel Ltd is paid: 1730.00 for three invoices. The money left as soon as Carla approved. Two more, of 600.00 and 800.00, wait for their day.",
          [
            ["The payment", lines[0].tx],
            ["What Steel Ltd sees", `#/supplier/${memory.token}`],
          ],
        )
      if (tries > 90) throw new Error(batch?.problem || "The payment is not confirmed yet.")
      await new Promise((next) => setTimeout(next, 1000))
    }
  }
  const batch = state.files[0]?.batch
  const approve = (name: string, label: string) => (
    <Sign
      me={memory.me[name]}
      as={name}
      purpose="approve"
      subject={batch?.id}
      icon={CheckCheckIcon}
      title={`${label}: approve these payments?`}
      label={`${label} checks and approves`}
      done={(hash) => approved(hash, name)}
    />
  )
  return [
    {
      who: "Ben",
      title: "An importer opens its account",
      icon: Building2Icon,
      button: () => simple("Make the company", Building2Icon, state.progress || "Making it on Stellar's test network", open),
    },
    {
      who: "Ana, clerk",
      title: "The accounting system's bank file is uploaded",
      icon: FileUpIcon,
      button: () =>
        simple("Ana uploads the file", FileUpIcon, "Checking every line", async () => {
          await act("upload", { file: 1 })
          await done(
            "Four bills are from Steel Ltd in Singapore, with a plain account number. All are on hold: we have never paid these accounts.",
            [["The file", "demo/files/bank-file-1.xml"]],
          )
        }),
    },
    {
      who: "Dora, colleague",
      title: "The colleague who ordered confirms it",
      icon: NotebookPenIcon,
      text: `Dora wrote this down when she ordered: Steel Ltd, up to 2000.00, ${ORDER.contact}.`,
      button: () => simple("Dora says: that bill is for my order", NotebookPenIcon, "Telling the contract", ask),
    },
    {
      who: "Steel Ltd, supplier in Singapore",
      title: "The supplier says where to be paid",
      icon: WalletIcon,
      button: () => simple("Steel Ltd signs with a test wallet", WalletIcon, "Signing", answer),
    },
    { who: "Ben, approver", title: "First approval", icon: CheckCheckIcon, button: () => approve("ben", "Ben") },
    { who: "Carla, approver", title: "Second approval, and payment", icon: BanknoteIcon, button: () => approve("carla", "Carla") },
  ]
}
