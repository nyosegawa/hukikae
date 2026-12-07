// Pieces the progress and export screens share: what a run is doing, copying text, paths and the cost.
import { Check, Copy, FolderOpen, Info } from "lucide-react"
import { useEffect, useRef, useState, type ReactNode } from "react"
import { toast } from "sonner"
import { currentStage } from "@/components/app/run-pill"
import { Panel } from "@/components/app/page"
import { Button } from "@/components/ui/button"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { api } from "@/lib/api"
import { usd } from "@/lib/format"
import { runUntil } from "@/lib/run"
import { useLang, useT } from "@/lib/i18n"
import type { ProjectStatus, StageId } from "@/lib/types"
import { cn } from "@/lib/utils"

export const STAGES: StageId[] = [
  "ingest", "separate", "bedvox", "languages", "transcribe", "chapters",
  "listen", "timing", "script", "cast", "synth", "mix",
  "track", "assign", "prepare", "lipsync", "paste",
]

/** The stage a dub is working on: the first unfinished one, as long as it lies before where the run stops. */
export function runningStage(p: ProjectStatus): StageId | null {
  const dubbing = Boolean(p.running) || (p.task?.running && p.task.kind === "dub")
  if (!dubbing) return null
  const stage = currentStage(p)
  if (!stage) return null
  const until = runUntil(p)
  const last = until === "script" ? "cast" : until === "audio" ? "mix" : null
  if (last && STAGES.indexOf(stage) > STAGES.indexOf(last)) return null
  return stage
}

/** Where a run that is going stops: "script", "audio", or "end". */
export function runTarget(p: ProjectStatus): "script" | "audio" | "end" | null {
  const dubbing = Boolean(p.running) || (p.task?.running && p.task.kind === "dub")
  if (!dubbing) return null
  const until = runUntil(p)
  return until === "script" || until === "audio" ? until : "end"
}

/** "a b" -> "'a b'": a path as one word of a POSIX shell. */
export function shellQuote(s: string) {
  return /^[\w@%+=:,./-]+$/.test(s) ? s : `'${s.replace(/'/g, `'\\''`)}'`
}

export function CopyButton({ text, label, className }: { text: string; label?: string; className?: string }) {
  const t = useT()
  const [copied, setCopied] = useState(false)
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined)
  useEffect(() => () => clearTimeout(timer.current), [])
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      toast.success(t("common.copied"))
      clearTimeout(timer.current)
      timer.current = setTimeout(() => setCopied(false), 1600)
    } catch (e) {
      toast.error(t("common.error"), { description: e instanceof Error ? e.message : String(e) })
    }
  }
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button variant="ghost" size="icon-xs" onClick={copy} aria-label={label ?? t("common.copy")}
          className={cn("text-muted-foreground hover:text-foreground", className)}>
          {copied ? <Check className="text-good-ink" /> : <Copy />}
        </Button>
      </TooltipTrigger>
      <TooltipContent>{copied ? t("common.copied") : label ?? t("common.copy")}</TooltipContent>
    </Tooltip>
  )
}

/** Shows the project's work folder (or one of its outputs) in Finder. */
export function RevealButton({ name, what = "", label }: { name: string; what?: "" | "lipsync" | "dubbed" | "mix"; label?: string }) {
  const t = useT()
  const reveal = () => {
    api.reveal(name, what).catch((e) => toast.error(t("common.error"), { description: String(e.message ?? e) }))
  }
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button variant="ghost" size="icon-xs" onClick={reveal} aria-label={label ?? t("common.showInFinder")}
          className="text-muted-foreground hover:text-foreground">
          <FolderOpen />
        </Button>
      </TooltipTrigger>
      <TooltipContent>{label ?? t("common.showInFinder")}</TooltipContent>
    </Tooltip>
  )
}

/** A file or folder path, in full, with buttons to copy it and (for the work folder) to show it in Finder. */
export function PathField({ label, path, actions }: { label: ReactNode; path: string; actions?: ReactNode }) {
  return (
    <div>
      <div className="mb-1 text-xs font-medium text-muted-foreground">{label}</div>
      <div className="flex items-start gap-1 rounded-lg border bg-sunken/70 py-1 pr-1 pl-2.5">
        <span className="min-w-0 flex-1 py-0.5 font-mono text-[11.5px] leading-[18px] break-all text-foreground/85">{path}</span>
        <div className="flex shrink-0 items-center">
          <CopyButton text={path} />
          {actions}
        </div>
      </div>
    </div>
  )
}

/** What Gemini has cost this project so far, model by model. Modal bills its part on its own. */
export function CostPanel({ project, className }: { project: ProjectStatus; className?: string }) {
  const t = useT()
  const { lang } = useLang()
  const compact = new Intl.NumberFormat(lang, { notation: "compact", maximumFractionDigits: 1 })
  const models = Object.entries(project.cost.models).sort((a, b) => b[1].usd - a[1].usd)
  return (
    <Panel className={cn("p-4", className)}>
      <h2 className="text-[13px] font-bold">{t("overview.cost")}</h2>
      <div className="mt-2 flex items-baseline gap-2">
        <span className="tabular text-[26px] leading-none font-extrabold tracking-tight">{usd(project.cost.gemini)}</span>
        <span className="text-xs text-muted-foreground">{t("overview.costTotal")}</span>
      </div>
      {models.length ? (
        <ul className="mt-3.5 divide-y border-t">
          {models.map(([model, m]) => (
            <li key={model} className="flex items-start gap-3 py-2">
              <div className="min-w-0 flex-1">
                <div className="truncate text-[12.5px] font-medium" title={model}>{model}</div>
                <div className="tabular text-[11.5px] text-muted-foreground">
                  {t("overview.costCalls", { n: m.calls.toLocaleString(lang) })}
                  {" · "}
                  {t("overview.costTokens", { input: compact.format(m.input), output: compact.format(m.output) })}
                </div>
              </div>
              <span className="tabular text-[12.5px] font-bold">{usd(m.usd)}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-3 text-[13px] text-muted-foreground">{t("overview.costNone")}</p>
      )}
      <p className="mt-2 flex gap-1.5 text-xs leading-relaxed text-muted-foreground">
        <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />
        <span>{t("overview.costModal")}</span>
      </p>
    </Panel>
  )
}
