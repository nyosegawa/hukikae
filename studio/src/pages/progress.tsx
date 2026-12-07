import { AudioLines, CircleCheck, CircleDashed, OctagonX, ScrollText, type LucideIcon } from "lucide-react"
import { Page, PageHeader, Panel } from "@/components/app/page"
import { isBusy } from "@/lib/api"
import { clockShort } from "@/lib/format"
import { useT } from "@/lib/i18n"
import type { ProjectStatus, Reached } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useProjectContext } from "@/pages/project-layout"
import { LogPanel } from "./progress/log-panel"
import { Outcome } from "./progress/outcome"
import { Pipeline } from "./progress/pipeline"
import { RunControls } from "./progress/run-controls"
import { CostPanel, PathField, RevealButton } from "./progress/shared"
import { Summary } from "./progress/summary"
import { useLog } from "./progress/use-log"

const REACHED: Record<NonNullable<Reached> | "none", { icon: LucideIcon; tone: string }> = {
  none: { icon: CircleDashed, tone: "text-muted-foreground" },
  script: { icon: ScrollText, tone: "text-info" },
  audio: { icon: AudioLines, tone: "text-info" },
  end: { icon: CircleCheck, tone: "text-good-ink" },
}

function ReachedBadge({ reached }: { reached: Reached }) {
  const t = useT()
  const key = reached ?? "none"
  const { icon: Icon, tone } = REACHED[key]
  return (
    <span className="inline-flex h-6 shrink-0 items-center gap-1.5 rounded-full border bg-panel px-2.5 text-xs font-medium shadow-xs">
      <Icon className={cn("size-3.5", tone)} aria-hidden />
      {t(`reached.${key}`)}
    </span>
  )
}

function basename(path: string) {
  return path.split(/[\\/]/).pop() || path
}

/** The control room of a project: how far it has come, the run going now and its log, and the facts beside them. */
export function ProgressPage() {
  const { project, name } = useProjectContext()
  const t = useT()
  const busy = isBusy(project)
  const log = useLog(name, busy, `${project.task?.started ?? ""}:${project.task?.exit ?? ""}`)
  const dubbing = Boolean(project.running) || Boolean(project.task?.running && project.task.kind === "dub")

  return (
    <Page wide>
      <PageHeader
        title={
          <span className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1.5">
            <span className="truncate">{project.name}</span>
            <ReachedBadge reached={project.reached} />
          </span>
        }
        description={<Subtitle project={project} />}
        actions={<RunControls project={project} />}
      />

      {project.error && (
        <div role="alert" className="mb-6 flex items-start gap-3 rounded-xl border border-destructive/25 bg-bad-soft p-4">
          <OctagonX className="mt-0.5 size-5 shrink-0 text-destructive" aria-hidden />
          <div className="min-w-0">
            <div className="text-[14px] font-bold text-destructive">{t("overview.error")}</div>
            <p className="mt-0.5 font-mono text-xs break-all text-foreground/80">{project.error}</p>
          </div>
        </div>
      )}

      <div className="grid items-start gap-x-6 gap-y-8 lg:grid-cols-[minmax(0,1fr)_19rem] xl:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="flex min-w-0 flex-col gap-8">
          <Outcome project={project} failure={log.failure} />
          <Pipeline project={project} />
          <LogPanel lines={log.lines} loaded={log.loaded} live={dubbing} />
        </div>
        <aside className="flex flex-col gap-4">
          <Summary project={project} />
          <CostPanel project={project} />
          <Panel className="space-y-3 p-4">
            <h2 className="text-[13px] font-bold">{t("overview.files")}</h2>
            {project.input && <PathField label={t("overview.input")} path={project.input} />}
            <PathField label={t("overview.workDir")} path={project.dir}
              actions={<RevealButton name={project.name} />} />
          </Panel>
        </aside>
      </div>
    </Page>
  )
}

function Subtitle({ project }: { project: ProjectStatus }) {
  const parts = [
    project.input ? basename(project.input) : null,
    project.video ? clockShort(project.video.duration) : null,
    project.video ? `${project.video.width}×${project.video.height}` : null,
  ].filter(Boolean)
  if (!parts.length) return null
  return (
    <span className="tabular flex flex-wrap items-center gap-x-2">
      {parts.map((p, i) => (
        <span key={i} className="inline-flex items-center gap-2">
          {i > 0 && <span className="text-muted-foreground/40" aria-hidden>·</span>}
          {p}
        </span>
      ))}
    </span>
  )
}
