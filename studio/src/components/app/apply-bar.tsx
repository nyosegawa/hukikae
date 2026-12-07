import { AudioLines, Clapperboard, Square } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { Spinner } from "@/components/ui/spinner"
import { isBusy, useRun, useStop } from "@/lib/api"
import { clockShort } from "@/lib/format"
import { useT } from "@/lib/i18n"
import type { ProjectStatus } from "@/lib/types"
import { cn } from "@/lib/utils"
import { currentStage, useElapsed } from "./run-pill"

/** What has changed since the outputs were made, from the project's status. */
export function pendingWork(p: ProjectStatus) {
  const state = Object.fromEntries(p.stages.map((s) => [s.id, s.state]))
  const audio = p.edited > 0 || state.synth === "stale" || state.mix === "stale"
  // once lip sync has been made, anything that changed since (lines, takes, shots set to the original footage)
  // can be carried into it
  const madeOnce = p.reached === "end" || Boolean(p.outputs.lipsync)
  const lips = Boolean(p.options?.lipsync) && madeOnce &&
    (audio || (["prepare", "lipsync", "paste"] as const).some((id) => state[id] === "stale" || state[id] === "partial"))
  return { audio, lips, edited: p.edited }
}

/** The bar at the foot of the editing screens: changes waiting to be made, and the two ways to make them
 *  (the dubbed audio only, which takes seconds, or lip sync as well). While a run goes, its stage and a stop.
 *  beforeRun saves what the screen has not saved yet; the run starts only once it says everything was saved. */
export function ApplyBar({ project, className, beforeRun }: {
  project: ProjectStatus
  className?: string
  beforeRun?: () => Promise<boolean>
}) {
  const t = useT()
  const run = useRun(project.name)
  const stop = useStop(project.name)
  const [saving, setSaving] = useState(false)
  const start = async (until: "audio" | null) => {
    if (beforeRun) {
      setSaving(true)
      const saved = await beforeRun().finally(() => setSaving(false))
      if (!saved) return
    }
    run.mutate(until, { onError: (e) => toast.error(e.message) })
  }
  const starting = saving || run.isPending
  const busy = isBusy(project)
  const work = pendingWork(project)
  const elapsed = useElapsed(busy ? project.running?.started ?? project.task?.started : null)
  const stage = currentStage(project)
  if (!busy && !work.audio && !work.lips) return null
  return (
    <div className={cn("flex items-center gap-3 border-t bg-panel px-4 py-2.5 max-md:flex-wrap max-md:gap-y-2", className)}
      role="status">
      {busy ? (
        <>
          <Spinner className="size-4 text-brand" />
          <div className="min-w-0 flex-1 text-[13px]">
            <span className="font-bold">
              {project.task?.running && project.task.kind === "review" ? t("run.reviewing")
                : stage ? t(`stage.${stage}`) : t("run.running")}
            </span>
            <span className="ml-2 tabular text-muted-foreground">{clockShort(elapsed)}</span>
          </div>
          <Button variant="outline" size="sm" disabled={stop.isPending}
            onClick={() => stop.mutate(undefined, { onError: (e) => toast.error(e.message) })}>
            <Square className="size-3 fill-current" />{t("common.stop")}
          </Button>
        </>
      ) : (
        <>
          <span className="size-2 shrink-0 rounded-full bg-brand" aria-hidden />
          <div className="min-w-0 flex-1 text-[13px] font-bold max-md:basis-[calc(100%-1.25rem)]">
            {work.edited > 0 ? t("apply.edited", { n: work.edited })
              : work.audio ? t("apply.outdated") : t("apply.lipsOutdated")}
          </div>
          {work.audio && (
            <Button size="sm" variant={work.lips ? "outline" : "default"} onClick={() => start("audio")}
              disabled={starting} className="max-md:flex-1">
              <AudioLines />{t("apply.audio")}
            </Button>
          )}
          {project.options?.lipsync && (
            <Button size="sm" variant={work.lips ? "default" : "outline"} onClick={() => start(null)}
              disabled={starting} className="max-md:flex-1">
              <Clapperboard />{t("apply.all")}
            </Button>
          )}
        </>
      )}
    </div>
  )
}
