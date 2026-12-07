import { AudioLines, AudioWaveform, CircleCheck, CircleStop, Flag, ScanFace, ScrollText, type LucideIcon } from "lucide-react"
import { Fragment } from "react"
import { Panel, Section } from "@/components/app/page"
import { StageIcon, StageStateLabel } from "@/components/app/stage-state"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { clockShort } from "@/lib/format"
import { useT } from "@/lib/i18n"
import type { ProjectStatus, StageId, StageState } from "@/lib/types"
import { cn } from "@/lib/utils"
import { runningStage, runTarget } from "./shared"

type PhaseId = "prepare" | "script" | "audio" | "lipsync"

const PHASES: { id: PhaseId; icon: LucideIcon; stages: StageId[]; stop?: "script" | "audio" }[] = [
  { id: "prepare", icon: AudioWaveform, stages: ["ingest", "separate", "bedvox", "languages", "transcribe", "chapters"] },
  { id: "script", icon: ScrollText, stages: ["listen", "timing", "script", "cast"], stop: "script" },
  { id: "audio", icon: AudioLines, stages: ["synth", "mix"], stop: "audio" },
  { id: "lipsync", icon: ScanFace, stages: ["track", "assign", "prepare", "lipsync", "paste"] },
]

const RANK = { script: 1, audio: 2, end: 3 } as const

/** The state of a whole phase, from the states of its stages. */
function phaseState(states: StageState[]): StageState {
  if (states.every((s) => s === "done" || s === "skip")) return states.every((s) => s === "skip") ? "skip" : "done"
  if (states.includes("running")) return "running"
  if (states.includes("stale")) return "stale"
  if (states.some((s) => s === "done" || s === "partial")) return "partial"
  return "todo"
}

const MARK: Record<StageState, string> = {
  done: "bg-good",
  todo: "border border-muted-foreground/35 bg-transparent",
  stale: "bg-warn",
  partial: "bg-info",
  running: "bg-brand animate-pulse",
  skip: "bg-muted-foreground/20",
}

/** The seventeen stages of a dub in four phases, with the two points where a run can stop between them. */
export function Pipeline({ project }: { project: ProjectStatus }) {
  const t = useT()
  const current = runningStage(project)
  const target = runTarget(project)
  const byId = new Map(project.stages.map((s) => [s.id, s]))
  const stateOf = (id: StageId): StageState => (id === current ? "running" : byId.get(id)?.state ?? "todo")
  const lips = project.options?.lipsync !== false
  const counted = project.stages.filter((s) => s.state !== "skip")
  const done = counted.filter((s) => s.state === "done").length
  const reached = project.reached ? RANK[project.reached] : 0

  return (
    <Section className="mb-0" title={t("overview.pipeline")}
      actions={<span className="tabular text-xs whitespace-nowrap text-muted-foreground">
        {t("overview.steps", { done, total: counted.length })}
      </span>}>
      <Panel className="overflow-hidden">
        {PHASES.map((phase, i) => {
          const off = phase.id === "lipsync" && !lips
          const ruled = i > 0 && !PHASES[i - 1].stop
          return (
            <Fragment key={phase.id}>
              <Phase phase={phase} off={off} ruled={ruled} stateOf={stateOf} project={project} />
              {phase.stop && (
                <StopPoint until={phase.stop} reached={reached >= RANK[phase.stop]} target={target === phase.stop} />
              )}
            </Fragment>
          )
        })}
      </Panel>
    </Section>
  )
}

function Phase({ phase, off, ruled, stateOf, project }: {
  phase: (typeof PHASES)[number]; off: boolean; ruled: boolean; stateOf: (id: StageId) => StageState; project: ProjectStatus
}) {
  const t = useT()
  const states = phase.stages.map(stateOf)
  const summary = off ? "skip" : phaseState(states)
  const done = states.filter((s) => s === "done").length
  const Icon = phase.icon
  return (
    <div className={cn(ruled && "border-t", off && "bg-sunken/40")}>
      <div className="flex items-center gap-3 px-4 pt-4 pb-2.5">
        <span className={cn(
          "grid size-8 shrink-0 place-items-center rounded-lg border bg-background",
          summary === "running" ? "border-brand/30 bg-brand-soft text-brand" : "text-muted-foreground",
        )}>
          <Icon className="size-4" aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          <h3 className={cn("text-[13.5px] font-bold", off && "text-muted-foreground")}>{t(`overview.phase.${phase.id}`)}</h3>
          {off && <p className="text-xs text-muted-foreground">{t("overview.phase.lipsyncOff")}</p>}
        </div>
        {off ? (
          <StageStateLabel state="skip" />
        ) : (
          <span className="flex items-center gap-2">
            <span className="tabular text-xs text-muted-foreground">{done}/{phase.stages.length}</span>
            <StageIcon state={summary} />
          </span>
        )}
      </div>
      {!off && (
        <ul className="pb-2">
          {phase.stages.map((id) => (
            <StageRow key={id} id={id} state={stateOf(id)} project={project} />
          ))}
        </ul>
      )}
      {off && <div className="pb-2" />}
    </div>
  )
}

function StageRow({ id, state, project }: { id: StageId; state: StageState; project: ProjectStatus }) {
  const t = useT()
  const stage = project.stages.find((s) => s.id === id)
  const perChapter = stage?.scope === "chapter" && project.chapters.length > 0
  const running = state === "running"
  return (
    <li className={cn(
      "relative grid grid-cols-[1rem_minmax(0,1fr)_auto] items-center gap-x-3 py-[7px] pr-4 pl-6 sm:grid-cols-[1rem_minmax(0,1fr)_auto_7.5rem]",
      running && "bg-brand-soft before:absolute before:inset-y-1.5 before:left-2.5 before:w-[3px] before:rounded-full before:bg-brand",
    )} aria-current={running ? "step" : undefined}>
      <StageIcon state={state} />
      <div className={cn("min-w-0 text-[13px] font-medium", state === "skip" && "text-muted-foreground")}>{t(`stage.${id}`)}</div>
      <div className="hidden justify-end sm:flex">
        {perChapter && <ChapterMarks id={id} project={project} running={running} />}
      </div>
      <StageStateLabel state={state}
        className={cn("justify-end whitespace-nowrap", state === "done" && "text-muted-foreground")} />
    </li>
  )
}

/** One small square per chapter, for the stages that run chapter by chapter. */
function ChapterMarks({ id, project, running }: { id: StageId; project: ProjectStatus; running: boolean }) {
  const t = useT()
  return (
    <div className="flex max-w-44 flex-wrap justify-end gap-[3px]" role="list" aria-label={t("overview.perChapter")}>
      {project.chapters.map((c) => {
        let state: StageState = c.stages[id] ?? "todo"
        if (running && state !== "done" && state !== "skip") state = "running"
        const label = t("overview.chapterMark", { n: c.index + 1, from: clockShort(c.t0), to: clockShort(c.t1) })
        return (
          <Tooltip key={c.index}>
            <TooltipTrigger asChild>
              <span role="listitem" tabIndex={0} aria-label={`${label}: ${t(`state.${state}`)}`}
                className={cn("size-2.5 rounded-[3px] outline-none focus-visible:ring-2 focus-visible:ring-ring", MARK[state])} />
            </TooltipTrigger>
            <TooltipContent className="flex flex-col items-start gap-1">
              <span className="tabular font-medium">{label}</span>
              <span>{t(`state.${state}`)}</span>
            </TooltipContent>
          </Tooltip>
        )
      })}
    </div>
  )
}

/** Between two phases: a point where a run can stop for the user to check the work. */
function StopPoint({ until, reached, target }: { until: "script" | "audio"; reached: boolean; target: boolean }) {
  const t = useT()
  return (
    <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 border-y border-dashed bg-sunken/60 px-4 py-2 text-xs">
      <Flag className={cn("size-3.5 shrink-0", reached ? "text-good-ink" : target ? "text-brand" : "text-muted-foreground")}
        aria-hidden />
      <span className="font-bold">{t(`overview.stop.${until}`)}</span>
      <span className="ml-auto">
        {target ? (
          <span className="inline-flex items-center gap-1.5 font-medium text-brand">
            <CircleStop className="size-3.5" aria-hidden />
            {t("overview.stop.target")}
          </span>
        ) : reached ? (
          <span className="inline-flex items-center gap-1.5 font-medium text-good-ink">
            <CircleCheck className="size-3.5" aria-hidden />
            {t("overview.stop.reached")}
          </span>
        ) : null}
      </span>
    </div>
  )
}
