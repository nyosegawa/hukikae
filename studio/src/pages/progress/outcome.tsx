import { ArrowRight, AudioLines, CircleStop, OctagonX, ScrollText, Users } from "lucide-react"
import { Link } from "react-router"
import { Button } from "@/components/ui/button"
import { enc, isBusy } from "@/lib/api"
import { useT } from "@/lib/i18n"
import type { ProjectStatus } from "@/lib/types"
import { lastRun } from "@/lib/run"
import { CopyButton } from "./shared"

/** How the last run ended, and what to do next: the error of a failed run, or what to check at a stopping point. */
export function Outcome({ project, failure }: { project: ProjectStatus; failure: string }) {
  const busy = isBusy(project)
  const ended = busy ? null : lastRun(project)
  const lips = project.options?.lipsync !== false
  const next = !busy && (project.reached === "script" || (project.reached === "audio" && lips)) ? project.reached : null
  if (!ended && !next) return null
  return (
    <div className="space-y-3">
      {ended === "failed" && <Failure project={project} failure={failure} />}
      {ended === "stopped" && <Stopped />}
      {next && <NextStep project={project} at={next} />}
    </div>
  )
}

function Failure({ project, failure }: { project: ProjectStatus; failure: string }) {
  const t = useT()
  return (
    <div role="alert" className="rounded-xl border border-destructive/25 bg-bad-soft p-4">
      <div className="flex items-start gap-3">
        <OctagonX className="mt-0.5 size-5 shrink-0 text-destructive" aria-hidden />
        <div className="min-w-0 flex-1 text-[14px] font-bold text-destructive">
          {t(project.task?.kind === "review" ? "overview.reviewFailed" : "overview.failed")}
        </div>
        {failure && <CopyButton text={failure} label={t("overview.copyError")} />}
      </div>
      {failure && (
        <pre className="scrollbar-thin mt-3 max-h-60 overflow-auto rounded-lg border bg-background/80 p-3 font-mono text-[11.5px] leading-[18px] whitespace-pre-wrap text-foreground/90">
          {failure}
        </pre>
      )}
    </div>
  )
}

function Stopped() {
  const t = useT()
  return (
    <div role="status" className="flex items-center gap-2.5 rounded-xl border bg-panel px-4 py-2.5 text-[13px] shadow-xs">
      <CircleStop className="size-4 shrink-0 text-muted-foreground" aria-hidden />
      <span className="font-bold">{t("run.stopped")}</span>
    </div>
  )
}

/** At a stopping point: say what is ready and lead to the screens where it is checked. */
function NextStep({ project, at }: { project: ProjectStatus; at: "script" | "audio" }) {
  const t = useT()
  const Icon = at === "script" ? ScrollText : AudioLines
  const base = `/p/${enc(project.name)}`
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-xl border bg-panel p-4 shadow-xs">
      <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-brand-soft text-brand">
        <Icon className="size-5" aria-hidden />
      </span>
      <div className="min-w-0 flex-1 basis-64 text-[14px] font-bold">{t(`overview.next.${at}`)}</div>
      <div className="flex shrink-0 items-center gap-2">
        <Button variant="outline" size="sm" asChild>
          <Link to={`${base}/cast`}><Users />{t("overview.next.cast")}</Link>
        </Button>
        <Button size="sm" asChild>
          <Link to={`${base}/review`}>{t("overview.next.review")}<ArrowRight /></Link>
        </Button>
      </div>
    </div>
  )
}
