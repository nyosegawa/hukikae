import { ArrowRight, CircleCheck, CircleDashed, CircleMinus, CircleX, type LucideIcon } from "lucide-react"
import type { ReactNode } from "react"
import { Panel } from "@/components/app/page"
import { useLanguages } from "@/lib/api"
import { clockShort, duration, languageName } from "@/lib/format"
import { useLang, useT, type Key } from "@/lib/i18n"
import type { ProjectStatus } from "@/lib/types"
import { cn } from "@/lib/utils"

function Group({ title, children }: { title: ReactNode; children: ReactNode }) {
  return (
    <div className="border-t px-4 py-3 first:border-t-0">
      <h3 className="mb-1.5 text-xs font-bold text-muted-foreground">{title}</h3>
      <div className="space-y-1">{children}</div>
    </div>
  )
}

function Row({ label, children, className }: { label: ReactNode; children: ReactNode; className?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 text-[13px]">
      <span className="shrink-0 text-muted-foreground">{label}</span>
      <span className={cn("tabular min-w-0 text-right font-medium", className)}>{children}</span>
    </div>
  )
}

const JOBS: { key: "done" | "failed" | "todo" | "off"; icon: LucideIcon; tone: string; bar: string }[] = [
  { key: "done", icon: CircleCheck, tone: "text-good-ink", bar: "bg-good" },
  { key: "failed", icon: CircleX, tone: "text-destructive", bar: "bg-bad" },
  { key: "todo", icon: CircleDashed, tone: "text-muted-foreground", bar: "bg-muted-foreground/30" },
  { key: "off", icon: CircleMinus, tone: "text-muted-foreground", bar: "bg-muted-foreground/60" },
]

/** The facts of the project at a glance: the video, its languages, the options it runs with and what it has made. */
export function Summary({ project }: { project: ProjectStatus }) {
  const t = useT()
  const { lang } = useLang()
  const { data: names } = useLanguages()
  const v = project.video
  const o = project.options
  const langs = project.languages
  const total = project.jobs.done + project.jobs.failed + project.jobs.todo + project.jobs.off
  const dash = <span className="text-muted-foreground">–</span>
  const fps = v ? (Number.isInteger(v.fps) ? String(v.fps) : v.fps.toFixed(3).replace(/0+$/, "")) : ""

  return (
    <Panel>
      <div className="px-4 pt-3.5 pb-1">
        <h2 className="text-[13px] font-bold">{t("overview.summary")}</h2>
      </div>

      <Group title={t("overview.video")}>
        <Row label={t("overview.duration")}>{v ? clockShort(v.duration) : dash}</Row>
        <Row label={t("overview.resolution")}>{v ? `${v.width} × ${v.height}` : dash}</Row>
        <Row label={t("overview.frameRate")}>{v ? `${fps} fps` : dash}</Row>
      </Group>

      <Group title={t("overview.languages")}>
        <div className="flex items-center gap-2 text-[13px] font-medium">
          <span>{langs ? languageName(langs.source, lang, names) : o?.source && o.source !== "auto" ? languageName(o.source, lang, names) : "?"}</span>
          <ArrowRight className="size-3.5 text-muted-foreground" aria-hidden />
          <span>{languageName(langs?.target ?? o?.target, lang, names) || "?"}</span>
        </div>
        {o?.source === "auto" && <p className="text-xs text-muted-foreground">{t("overview.auto")}</p>}
      </Group>

      <Group title={t("overview.script")}>
        <Row label={t("overview.lineCount")}>{project.lines ? project.lines.toLocaleString(lang) : dash}</Row>
        <Row label={t("overview.chapters")}>{project.chapters.length || dash}</Row>
        {project.edited > 0 && (
          <Row label={t("overview.editedCount")} className="text-warn-ink">{project.edited}</Row>
        )}
      </Group>

      {o?.lipsync !== false && total > 0 && (
        <Group title={t("overview.jobs")}>
          <div className="mb-2 flex h-1.5 overflow-hidden rounded-full bg-muted" aria-hidden>
            {JOBS.map((j) => project.jobs[j.key] > 0 && (
              <span key={j.key} className={j.bar} style={{ width: `${(project.jobs[j.key] / total) * 100}%` }} />
            ))}
          </div>
          {JOBS.map((j) => (project.jobs[j.key] > 0 || j.key === "done") && (
            <Row key={j.key} label={
              <span className={cn("inline-flex items-center gap-1.5", j.tone)}>
                <j.icon className="size-3.5" aria-hidden />
                <span className="text-muted-foreground">{t(`overview.jobs.${j.key}` as Key)}</span>
              </span>
            }>
              {project.jobs[j.key]}
            </Row>
          ))}
        </Group>
      )}

      {o && (
        <Group title={t("overview.options")}>
          <Row label={t("overview.remote")}>{o.remote ? t("overview.remoteOn") : t("overview.remoteOff")}</Row>
          <Row label={t("overview.lipsync")}>{o.lipsync ? t("overview.on") : t("overview.off")}</Row>
          <Row label={t("overview.chapterSec")}>{duration(o.chapter_sec, lang)}</Row>
          {o.lipsync && <Row label={t("overview.yawMax")}>{o.yaw_max}°</Row>}
          {o.lipsync && <Row label={t("overview.gpus")}>{o.gpus}</Row>}
        </Group>
      )}
    </Panel>
  )
}
