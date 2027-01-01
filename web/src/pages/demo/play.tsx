// What every step of the demo gets: who plays, what was done, and how to say that a step is done.
import type { LucideIcon } from "lucide-react"
import type { ReactNode } from "react"
import { Do } from "@/components/parts"
import type { DemoState, Memory } from "@/lib/demo"

export type Play = {
  state: DemoState
  memory: Memory
  site: string
  practice: boolean // one company only, no network
  tx: (hash: string) => string
  change: (more: Partial<Memory>) => void
  refresh: () => Promise<DemoState>
  done: (text: string, links?: [string, string][], more?: Partial<Memory>) => Promise<void>
}
export type Step = { who: string; title: string; icon: LucideIcon; text?: string; button: () => ReactNode }

export const simple = (label: string, icon: LucideIcon, busy: string, work: () => Promise<void>) => (
  <Do icon={icon} busy={busy} act={work}>
    {label}
  </Do>
)
