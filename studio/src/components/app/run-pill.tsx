import { useEffect, useState } from "react"
import { useNavigate } from "react-router"
import { Spinner } from "@/components/ui/spinner"
import { clockShort } from "@/lib/format"
import { useT } from "@/lib/i18n"
import { runUntil } from "@/lib/run"
import type { ProjectStatus, StageId } from "@/lib/types"

const LAST: Record<string, StageId> = { script: "cast", audio: "mix" }

/** The stage a running dub is at: the first one, in pipeline order, that is neither done nor off, among the
 *  stages this run goes through (a run that stops at the audio never reaches lip sync). */
export function currentStage(p: ProjectStatus): StageId | null {
  const until = runUntil(p)
  const end = until && LAST[until] ? p.stages.findIndex((s) => s.id === LAST[until]) : p.stages.length - 1
  const s = p.stages.slice(0, end + 1).find((s) => s.state !== "done" && s.state !== "skip")
  return s?.id ?? null
}

export function useElapsed(since?: number | null) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!since) return
    const id = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(id)
  }, [since])
  return since ? Math.max(0, now / 1000 - since) : 0
}

/** Shown in the top bar while the project is being dubbed or reviewed; opens the progress screen. */
export function RunPill({ project }: { project: ProjectStatus }) {
  const t = useT()
  const navigate = useNavigate()
  const reviewing = project.task?.running && project.task.kind === "review"
  const running = Boolean(project.running) || (project.task?.running && project.task.kind === "dub")
  const since = project.running?.started ?? project.task?.started ?? null
  const elapsed = useElapsed(running || reviewing ? since : null)
  if (!running && !reviewing) return null
  const stage = currentStage(project)
  return (
    <button onClick={() => navigate(`/p/${encodeURIComponent(project.name)}/progress`)}
      className="flex h-7 items-center gap-2 rounded-full border border-brand/30 bg-brand-soft pr-3 pl-2 text-xs font-medium text-foreground transition-colors hover:bg-brand/15">
      <Spinner className="size-3.5 text-brand" />
      <span>{reviewing ? t("run.reviewing") : stage ? t(`stage.${stage}`) : t("run.running")}</span>
      <span className="tabular text-muted-foreground">{clockShort(elapsed)}</span>
    </button>
  )
}
