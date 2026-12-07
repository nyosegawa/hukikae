import { CircleCheck, CircleDashed, CircleDot, CircleMinus, LoaderCircle, RefreshCw } from "lucide-react"
import { useT } from "@/lib/i18n"
import type { StageState } from "@/lib/types"
import { cn } from "@/lib/utils"

const ICON = {
  done: CircleCheck, todo: CircleDashed, stale: RefreshCw, partial: CircleDot, running: LoaderCircle, skip: CircleMinus,
} as const

const TONE: Record<StageState, string> = {
  done: "text-good-ink",
  todo: "text-muted-foreground/60",
  stale: "text-warn-ink",
  partial: "text-info",
  running: "text-brand",
  skip: "text-muted-foreground/40",
}

export function StageIcon({ state, className }: { state: StageState; className?: string }) {
  const Icon = ICON[state]
  return <Icon className={cn("size-4 shrink-0", TONE[state], state === "running" && "animate-spin", className)} aria-hidden />
}

export function StageStateLabel({ state, className }: { state: StageState; className?: string }) {
  const t = useT()
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-xs font-medium", TONE[state], className)}>
      <StageIcon state={state} className="size-3.5" />
      {t(`state.${state}`)}
    </span>
  )
}
