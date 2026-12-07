import { AudioLines, ChevronDown, Clapperboard, Play, RotateCcw, ScrollText, Square, type LucideIcon } from "lucide-react"
import { useEffect, useState } from "react"
import { toast } from "sonner"
import { pendingWork } from "@/components/app/apply-bar"
import { useElapsed } from "@/components/app/run-pill"
import { Button } from "@/components/ui/button"
import { ButtonGroup, ButtonGroupSeparator } from "@/components/ui/button-group"
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Spinner } from "@/components/ui/spinner"
import { isBusy, useRun, useStop } from "@/lib/api"
import { clockShort } from "@/lib/format"
import { useT, type Key } from "@/lib/i18n"
import type { ProjectStatus, Until } from "@/lib/types"
import { runningStage } from "./shared"

interface Choice { until: Until | null; title: Key; icon: LucideIcon }

/** The three places a run can go to: the first two stop for the user to check the work. */
function choices(lips: boolean): Choice[] {
  return [
    { until: "script", title: "until.script", icon: ScrollText },
    { until: "audio", title: "until.audio", icon: AudioLines },
    { until: null, title: "until.end", icon: Clapperboard },
  ].filter((c) => lips || c.until !== "audio") as Choice[]
}

/** The next sensible run, given how far the project has come. Nothing yet: the user picks from the menu. */
function nextRun(p: ProjectStatus): { until: Until | null; label: Key; strong: boolean; again?: boolean } | null {
  const lips = p.options?.lipsync !== false
  if (p.reached === null) return null
  if (p.reached === "script") return { until: "audio", label: "overview.run.toAudio", strong: true }
  if (p.reached === "audio" && lips) return { until: null, label: "overview.run.toEnd", strong: true }
  const work = pendingWork(p)
  return { until: null, label: "overview.run.again", strong: work.audio || work.lips, again: true }
}

/** Starts, continues or stops the project's run. While it goes: the stage it is at and how long it has taken. */
export function RunControls({ project }: { project: ProjectStatus }) {
  const t = useT()
  const run = useRun(project.name)
  const busy = isBusy(project)
  const lips = project.options?.lipsync !== false

  if (busy) return <Running project={project} />

  const start = (until: Until | null) =>
    run.mutate(until, { onError: (e) => toast.error(t("common.error"), { description: e.message }) })

  const next = nextRun(project)
  const menu = choices(lips).filter((c) => !next || c.until !== next.until)
  const menuContent = (
    <DropdownMenuContent align="end" className="w-80">
      <DropdownMenuLabel className="text-xs text-muted-foreground">{t("overview.run.until")}</DropdownMenuLabel>
      {menu.map((c) => (
        <DropdownMenuItem key={c.title} onSelect={() => start(c.until)} className="items-start gap-2.5 py-2">
          <c.icon className="mt-0.5 size-4 text-muted-foreground" />
          <span className="min-w-0 text-[13px] font-medium">{t(c.title)}</span>
        </DropdownMenuItem>
      ))}
    </DropdownMenuContent>
  )

  if (run.isPending) {
    return (
      <Button disabled>
        <Spinner />
        {t("overview.run.starting")}
      </Button>
    )
  }

  if (!next) {
    return (
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button>
            <Play className="fill-current" />
            {t("overview.run.start")}
            <ChevronDown className="opacity-70" />
          </Button>
        </DropdownMenuTrigger>
        {menuContent}
      </DropdownMenu>
    )
  }

  const variant = next.strong ? "default" : "outline"
  return (
    <ButtonGroup>
      <Button variant={variant} onClick={() => start(next.until)}>
        {next.again ? <RotateCcw /> : <Play className="fill-current" />}
        {t(next.label)}
      </Button>
      {next.strong && <ButtonGroupSeparator className="bg-primary-foreground/20" />}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant={variant} size="icon" aria-label={t("overview.run.more")}>
            <ChevronDown />
          </Button>
        </DropdownMenuTrigger>
        {menuContent}
      </DropdownMenu>
    </ButtonGroup>
  )
}

function Running({ project }: { project: ProjectStatus }) {
  const t = useT()
  const stop = useStop(project.name)
  const [stopping, setStopping] = useState(false)
  const since = project.running?.started ?? project.task?.started ?? null
  const elapsed = useElapsed(since)
  const reviewing = project.task?.running && project.task.kind === "review"
  const stage = runningStage(project)
  const busy = isBusy(project)

  useEffect(() => {
    if (!busy) setStopping(false)
  }, [busy])

  const onStop = () => {
    setStopping(true)
    stop.mutate(undefined, {
      onError: (e) => {
        setStopping(false)
        toast.error(t("common.error"), { description: e.message })
      },
    })
  }

  return (
    <div className="flex items-center gap-2">
      <div role="status" className="flex h-8 items-center gap-2.5 rounded-lg border border-brand/25 bg-brand-soft pr-3 pl-2.5 text-[13px]">
        <Spinner className="size-3.5 text-brand" />
        <span className="font-bold">
          {reviewing ? t("run.reviewing") : stage ? t(`stage.${stage}`) : t("run.running")}
        </span>
        <span className="h-3.5 w-px bg-brand/25" aria-hidden />
        <span className="tabular text-muted-foreground" aria-label={t("overview.elapsed")}>{clockShort(elapsed)}</span>
      </div>
      <Button variant="outline" onClick={onStop} disabled={stopping}>
        {stopping ? <Spinner /> : <Square className="size-3 fill-current" />}
        {stopping ? t("overview.stopping") : t("common.stop")}
      </Button>
    </div>
  )
}
