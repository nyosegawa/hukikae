import {
  ArrowRight, AudioLines, CircleCheck, CircleDashed, CircleDollarSign, CircleStop, Clock, Film, FileText, FolderOpen,
  MessageSquareText, TriangleAlert,
} from "lucide-react"
import { useState, type ReactNode } from "react"
import { Link } from "react-router"
import { Button } from "@/components/ui/button"
import { Spinner } from "@/components/ui/spinner"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { currentStage, useElapsed } from "@/components/app/run-pill"
import { api, enc, isBusy, media } from "@/lib/api"
import { ago, clockShort, languageName, usd } from "@/lib/format"
import { useLang, useT } from "@/lib/i18n"
import { lastRun } from "@/lib/run"
import type { Language, ProjectStatus, Reached } from "@/lib/types"
import { cn } from "@/lib/utils"

/** How the last dub run ended; a review that ended is not the dub's state. */
function runOutcome(p: ProjectStatus) {
  return p.task?.kind === "dub" ? lastRun(p) : null
}

/** "23 min. ago" / "23 分前": the short form, so the card's last row fits on one line. */
function agoShort(ts: number, lang: string) {
  const diff = ts - Date.now() / 1000
  const abs = Math.abs(diff)
  const rtf = new Intl.RelativeTimeFormat(lang, { numeric: "auto", style: "short" })
  if (abs < 60) return rtf.format(0, "second")
  if (abs < 3600) return rtf.format(Math.round(diff / 60), "minute")
  if (abs < 86400) return rtf.format(Math.round(diff / 3600), "hour")
  if (abs < 86400 * 30) return rtf.format(Math.round(diff / 86400), "day")
  return new Date(ts * 1000).toLocaleDateString(lang, { month: "short", day: "numeric" })
}

export function ProjectCard({ project: p, languages }: { project: ProjectStatus; languages?: Language[] }) {
  if (p.error) return <BrokenCard project={p} />
  return <HealthyCard project={p} languages={languages} />
}

function HealthyCard({ project: p, languages }: { project: ProjectStatus; languages?: Language[] }) {
  const t = useT()
  const { lang } = useLang()
  const busy = isBusy(p)
  const outcome = runOutcome(p)
  const counted = p.stages.filter((s) => s.state !== "skip")
  const done = counted.filter((s) => s.state === "done").length

  const sourceCode = p.languages?.source ?? (p.options?.source !== "auto" ? p.options?.source : null)
  const targetCode = p.languages?.target ?? p.options?.target ?? null

  return (
    <Link to={`/p/${enc(p.name)}`} aria-label={t("projects.open", { name: p.name })}
      className={cn(
        "group flex min-w-0 flex-col overflow-hidden rounded-xl border bg-panel shadow-xs outline-none",
        "transition-[border-color,box-shadow] duration-150 hover:border-foreground/20 hover:shadow-md",
        "focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/40",
        busy && "border-brand/40",
      )}>
      <div className="relative aspect-video overflow-hidden bg-sunken">
        <Poster key={p.video ? "video" : "none"} name={p.name} hasVideo={Boolean(p.video)} />
        <div className="absolute top-2.5 left-2.5">
          <ReachedBadge reached={p.reached} />
        </div>
        {p.video && (
          <span className="absolute right-2.5 bottom-2.5 rounded-md bg-black/65 px-1.5 py-0.5 text-[11px] font-semibold text-white tabular backdrop-blur-sm">
            {clockShort(p.video.duration)}
          </span>
        )}
        {busy && <RunningBadge project={p} />}
        {busy && counted.length > 0 && (
          <div className="absolute inset-x-0 bottom-0 h-[3px] bg-black/30" role="progressbar"
            aria-valuemin={0} aria-valuemax={counted.length} aria-valuenow={done}
            aria-label={t("projects.progress", { done, total: counted.length })}>
            <div className="h-full bg-brand transition-[width] duration-700" style={{ width: `${(done / counted.length) * 100}%` }} />
          </div>
        )}
      </div>

      <div className="flex min-w-0 flex-1 flex-col gap-1.5 px-3.5 pt-3 pb-3">
        <div className="flex items-center gap-2">
          <h3 className="min-w-0 flex-1 truncate text-[14px] font-bold" title={p.name}>{p.name}</h3>
          <ArrowRight className="size-3.5 shrink-0 -translate-x-1 text-muted-foreground opacity-0 transition-all group-hover:translate-x-0 group-hover:opacity-100" />
        </div>
        <div className="flex min-w-0 items-center gap-1.5 text-[13px] text-muted-foreground">
          {sourceCode ? (
            <span className="truncate">{languageName(sourceCode, lang, languages)}</span>
          ) : (
            <span className="truncate">{t("projects.autoShort")}</span>
          )}
          <ArrowRight className="size-3 shrink-0 opacity-70" aria-hidden />
          <span className="truncate font-medium text-foreground/80">{targetCode ? languageName(targetCode, lang, languages) : "–"}</span>
        </div>

        {outcome && (
          <div className={cn("flex items-center gap-1.5 text-xs font-medium", outcome === "failed" ? "text-bad" : "text-muted-foreground")}>
            {outcome === "failed" ? <TriangleAlert className="size-3.5" /> : <CircleStop className="size-3.5" />}
            {t(outcome === "failed" ? "run.failed" : "run.stopped")}
          </div>
        )}

        <div className="mt-auto flex min-w-0 items-center gap-3 border-t border-border/70 pt-2.5 text-xs text-muted-foreground tabular">
          {p.lines > 0 && (
            <span className="flex shrink-0 items-center gap-1">
              <MessageSquareText className="size-3.5 opacity-70" aria-hidden />
              {t("common.lines", { n: p.lines })}
            </span>
          )}
          {p.cost.gemini > 0 && (
            <Tooltip>
              <TooltipTrigger asChild>
                <span className="flex shrink-0 items-center gap-1">
                  <CircleDollarSign className="size-3.5 opacity-70" aria-hidden />
                  {usd(p.cost.gemini)}
                </span>
              </TooltipTrigger>
              <TooltipContent>{t("projects.costTitle")}</TooltipContent>
            </Tooltip>
          )}
          {p.modified && (
            <Tooltip>
              <TooltipTrigger asChild>
                <span className="ml-auto flex min-w-0 items-center gap-1">
                  <Clock className="size-3.5 shrink-0 opacity-70" aria-hidden />
                  <span className="truncate">{agoShort(p.modified, lang)}</span>
                </span>
              </TooltipTrigger>
              <TooltipContent>
                {t("projects.updated", { ago: ago(p.modified, lang) })} · {new Date(p.modified * 1000).toLocaleString(lang)}
              </TooltipContent>
            </Tooltip>
          )}
        </div>
      </div>
    </Link>
  )
}

function Poster({ name, hasVideo }: { name: string; hasVideo: boolean }) {
  const t = useT()
  const [failed, setFailed] = useState(false)
  const [loaded, setLoaded] = useState(false)
  if (failed || !hasVideo) {
    return (
      <div className="absolute inset-0 grid place-items-center bg-[repeating-linear-gradient(135deg,transparent_0_10px,var(--grid,rgba(0,0,0,0.03))_10px_11px)]">
        <div className="flex flex-col items-center gap-1.5 text-muted-foreground/70">
          <Film className="size-7" strokeWidth={1.5} />
          {!hasVideo && <span className="text-[11px] font-medium">{t("projects.noVideo")}</span>}
        </div>
      </div>
    )
  }
  return (
    <>
      <img src={media.poster(name)} alt="" draggable={false} loading="lazy" decoding="async"
        onLoad={() => setLoaded(true)} onError={() => setFailed(true)}
        className={cn("absolute inset-0 size-full object-cover transition-[opacity,transform] duration-500 group-hover:scale-[1.03]",
          loaded ? "opacity-100" : "opacity-0")} />
      {/* Keeps the badges and the duration readable on bright frames. */}
      <div className={cn("pointer-events-none absolute inset-0 bg-linear-to-t from-black/45 via-transparent to-black/10 transition-opacity duration-500",
        loaded ? "opacity-100" : "opacity-0")} />
    </>
  )
}

const REACHED: Record<NonNullable<Reached> | "none", { icon: typeof CircleCheck; tone: string }> = {
  none: { icon: CircleDashed, tone: "text-muted-foreground" },
  script: { icon: FileText, tone: "text-info" },
  audio: { icon: AudioLines, tone: "text-info" },
  end: { icon: CircleCheck, tone: "text-good-ink" },
}

export function ReachedBadge({ reached, className }: { reached: Reached; className?: string }) {
  const t = useT()
  const key = reached ?? "none"
  const { icon: Icon, tone } = REACHED[key]
  return (
    <span className={cn(
      "inline-flex h-6 items-center gap-1.5 rounded-full border border-black/5 bg-panel/92 pr-2.5 pl-2 text-[11px] font-semibold text-foreground shadow-xs backdrop-blur-md dark:border-white/10",
      className,
    )}>
      <Icon className={cn("size-3.5", tone)} aria-hidden />
      {t(`reached.${key}`)}
    </span>
  )
}

function RunningBadge({ project: p }: { project: ProjectStatus }) {
  const t = useT()
  const reviewing = p.task?.running && p.task.kind === "review"
  const since = p.running?.started ?? p.task?.started ?? null
  const elapsed = useElapsed(since)
  const stage = currentStage(p)
  return (
    <span className="absolute bottom-2.5 left-2.5 inline-flex h-6 max-w-[calc(100%-5rem)] items-center gap-1.5 rounded-full border border-black/5 bg-panel/92 pr-2.5 pl-2 text-[11px] font-semibold shadow-xs backdrop-blur-md dark:border-white/10">
      <Spinner className="size-3 text-brand" />
      <span className="truncate">{reviewing ? t("run.reviewing") : stage ? t(`stage.${stage}`) : t("run.running")}</span>
      {since && <span className="shrink-0 font-medium text-muted-foreground tabular">{clockShort(elapsed)}</span>}
    </span>
  )
}

function BrokenCard({ project: p }: { project: ProjectStatus }) {
  const t = useT()
  return (
    <div className="flex min-w-0 flex-col overflow-hidden rounded-xl border border-bad/30 bg-panel shadow-xs">
      <div className="grid aspect-video place-items-center bg-bad-soft">
        <TriangleAlert className="size-7 text-bad" strokeWidth={1.75} />
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-1.5 px-3.5 pt-3 pb-3">
        <h3 className="truncate text-[14px] font-bold" title={p.name}>{p.name}</h3>
        <p className="flex items-center gap-1.5 text-xs font-medium text-bad">
          <TriangleAlert className="size-3.5 shrink-0" aria-hidden />
          {t("projects.broken")}
        </p>
        <Detail>{p.error}</Detail>
        <div className="mt-auto pt-1.5">
          <Button variant="outline" size="xs" onClick={() => api.reveal(p.name).catch(() => {})}>
            <FolderOpen />
            {t("common.showInFinder")}
          </Button>
        </div>
      </div>
    </div>
  )
}

function Detail({ children }: { children: ReactNode }) {
  return (
    <p className="line-clamp-3 rounded-md bg-sunken px-2 py-1.5 font-mono text-[11px] leading-relaxed break-all text-muted-foreground">
      {children}
    </p>
  )
}

export function ProjectCardSkeleton() {
  return (
    <div className="overflow-hidden rounded-xl border bg-panel shadow-xs">
      <div className="aspect-video animate-pulse bg-muted" />
      <div className="space-y-2.5 p-3.5">
        <div className="h-4 w-2/3 animate-pulse rounded bg-muted" />
        <div className="h-3 w-1/2 animate-pulse rounded bg-muted" />
        <div className="h-3 w-full animate-pulse rounded bg-muted/70" />
      </div>
    </div>
  )
}
