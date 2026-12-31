import {
  BanknoteArrowDownIcon,
  BuildingIcon,
  CheckCheckIcon,
  FileTextIcon,
  HistoryIcon,
  HomeIcon,
  LogOutIcon,
  NotebookPenIcon,
  TruckIcon,
  UsersIcon,
} from "lucide-react"
import { lazy, StrictMode, Suspense, useEffect, useState } from "react"
import { createRoot } from "react-dom/client"
import { Waiting, useServer } from "@/components/parts"
import { Button } from "@/components/ui/button"
import type { About, Home as HomeAnswer } from "@/lib/answers"
import { api, go, place, setToken, signedIn } from "@/lib/server"
import { Approve } from "@/pages/approve"
import { File } from "@/pages/file"
import { Home } from "@/pages/home"
import { Log, People } from "@/pages/people"
import { Orders } from "@/pages/orders"
import { Pay, Statements } from "@/pages/money"
import { SignIn } from "@/pages/sign-in"
import { Suppliers } from "@/pages/suppliers"
import "./index.css"

const Demo = lazy(() => import("@/pages/demo"))
const Part = lazy(() => import("@/pages/part"))
const Wallet = lazy(() => import("@/pages/wallet"))
const Supplier = lazy(() => import("@/pages/supplier"))

const pages = {
  home: [HomeIcon, "Payments", Home],
  approve: [CheckCheckIcon, "Approve", Approve],
  orders: [NotebookPenIcon, "Orders", Orders],
  suppliers: [TruckIcon, "Suppliers", Suppliers],
  statements: [FileTextIcon, "Statements", Statements],
  people: [UsersIcon, "People", People],
  log: [HistoryIcon, "Log", Log],
} as const
const menu: Record<string, (keyof typeof pages)[]> = {
  approver: ["approve", "home"],
  preparer: ["home", "statements"],
  colleague: ["orders"],
}
const all = ["orders", "suppliers", "people", "log"] as const
const more: Record<string, readonly (keyof typeof pages)[]> = { approver: all, preparer: all, colleague: ["people"] }

function Office({ about, at }: { about: About; at: string[] }) {
  const [home, reload] = useServer<HomeAnswer>("home", 20)
  const me = home?.me,
    mine = me ? menu[me.role] : []
  const name = (at[0] === "file" ? "file" : at[0] in pages && home?.open ? at[0] : mine[0]) as keyof typeof pages | "file"
  const Page =
    name === "file"
      ? File
      : home?.open || me?.role === "approver" || me?.role === "preparer"
        ? pages[home?.open ? name : "home"]?.[2]
        : Home
  return (
    <>
      <header className="flex flex-wrap items-center gap-x-1 gap-y-2 border-b pb-3">
        <span className="mr-3 flex items-center gap-2 font-semibold">
          <BuildingIcon className="size-5" aria-hidden />
          {about.company}
        </span>
        <nav className="flex flex-wrap gap-1">
          {home?.open &&
            mine.map((key) => {
              const [Icon, label] = pages[key]
              return (
                <Button key={key} asChild size="sm" variant={key === name ? "secondary" : "ghost"}>
                  <a href={`#/${key}`} aria-current={key === name ? "page" : undefined}>
                    <Icon />
                    {label}
                  </a>
                </Button>
              )
            })}
        </nav>
        <Button
          className="ml-auto"
          size="sm"
          variant="ghost"
          onClick={async () => {
            await api("logout", {}).catch(() => {})
            setToken("")
            location.reload()
          }}
        >
          <LogOutIcon />
          {me?.name ?? "Sign out"}
          <span className="sr-only">, sign out</span>
        </Button>
      </header>
      <Waiting data={home}>{home && !home.failed && <Page home={home} about={about} reload={reload} at={at} />}</Waiting>
      <footer className="flex gap-4 text-sm underline">
        {home?.open &&
          more[me!.role].map((key) => (
            <a href={`#/${key}`} key={key}>
              {pages[key][1]}
            </a>
          ))}
      </footer>
    </>
  )
}

function App() {
  const [at, set] = useState(place),
    [about] = useServer<About>("about")
  useEffect(() => {
    const moved = () => set(place())
    addEventListener("hashchange", moved)
    return () => removeEventListener("hashchange", moved)
  }, [])
  useEffect(() => {
    if (about?.demo && !at.path.length) go("/demo")
  }, [about, at])
  const [first] = at.path
  return (
    <div className="mx-auto max-w-5xl space-y-6 px-4 py-4 sm:px-6">
      <p className="text-center text-xs text-muted-foreground">
        <BanknoteArrowDownIcon className="mr-1 inline size-4" aria-hidden />
        {about?.practice ? "Practice: no real money moves here." : "Stellar's test network. The money is test money."}
      </p>
      <main className="space-y-6">
        <Waiting data={about}>
          <Suspense fallback={<Waiting data={null} />}>
            {first === "demo" ? (
              <Demo about={about!} />
            ) : first === "supplier" ? (
              <Supplier link={at.path[1] ?? ""} about={about!} />
            ) : first === "part" ? (
              <Part bill={at.path[1] ?? ""} to={at.path[2] ?? ""} about={about!} />
            ) : first === "wallet" ? (
              <Wallet link={at.path[1] ?? ""} about={about!} />
            ) : first === "pay" ? (
              <Pay about={about!} query={at.query} />
            ) : signedIn() ? (
              <Office about={about!} at={at.path.length ? at.path : [""]} />
            ) : (
              <SignIn about={about!} />
            )}
          </Suspense>
        </Waiting>
      </main>
    </div>
  )
}

createRoot(document.getElementById("app")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
