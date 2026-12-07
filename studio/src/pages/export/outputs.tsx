import { AudioLines, CircleCheck, CircleDashed, CircleDot, CircleMinus, Download, Play, RefreshCw, type LucideIcon } from "lucide-react"
import { useState } from "react"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { media } from "@/lib/api"
import { ago, bytes } from "@/lib/format"
import { useLang, useT, type Key } from "@/lib/i18n"
import type { FileInfo, ProjectStatus } from "@/lib/types"
import { cn } from "@/lib/utils"
import { RevealButton } from "@/pages/progress/shared"

export type OutputKind = "lipsync" | "dubbed" | "mix"
type FileState = "current" | "outdated" | "partial" | "missing" | "off"

const STATUS: Record<FileState, { icon: LucideIcon; label: Key; tone: string }> = {
  current: { icon: CircleCheck, label: "export.current", tone: "text-good-ink" },
  outdated: { icon: RefreshCw, label: "state.stale", tone: "text-warn-ink" },
  partial: { icon: CircleDot, label: "state.partial", tone: "text-info" },
  missing: { icon: CircleDashed, label: "export.missing", tone: "text-muted-foreground" },
  off: { icon: CircleMinus, label: "state.skip", tone: "text-muted-foreground" },
}

const FILES: Record<OutputKind, { title: Key; name: string }> = {
  lipsync: { title: "export.lipsync", name: "dubbed_lipsync.mp4" },
  dubbed: { title: "export.dubbed", name: "dubbed.mp4" },
  mix: { title: "export.mix", name: "dub_mix.wav" },
}

/** Whether an output holds the project as it is now, from the states of the stages that make it. */
export function outputState(p: ProjectStatus, kind: OutputKind): FileState {
  const state = Object.fromEntries(p.stages.map((s) => [s.id, s.state]))
  const audioCurrent = p.edited === 0 && state.synth === "done" && state.mix === "done"
  if (kind === "lipsync") {
    if (p.options && !p.options.lipsync) return "off"
    if (!p.outputs.lipsync) return "missing"
    if (!audioCurrent || state.paste !== "done" || state.prepare === "stale") return "outdated"
    if (state.lipsync === "partial" || p.jobs.todo > 0) return "partial"
    return "current"
  }
  if (!p.outputs[kind]) return "missing"
  return audioCurrent ? "current" : "outdated"
}

function FileStatus({ state }: { state: FileState }) {
  const t = useT()
  const { icon: Icon, label, tone } = STATUS[state]
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-xs font-medium whitespace-nowrap", tone)}>
      <Icon className="size-3.5" aria-hidden />
      {t(label)}
    </span>
  )
}

/** One output: what it is, whether it is current, and buttons to play, show and download it. */
export function OutputRow({ project, kind }: { project: ProjectStatus; kind: OutputKind }) {
  const t = useT()
  const { lang } = useLang()
  const [playing, setPlaying] = useState(false)
  const file = kind === "lipsync" ? project.outputs.lipsync : kind === "dubbed" ? project.outputs.dubbed : project.outputs.mix
  const state = outputState(project, kind)
  const spec = FILES[kind]
  const url = kind === "mix" ? media.audio(project.name, "dub", file?.mtime) : media.video(project.name, kind, file?.mtime)
  // the status says whether a file is current; only how much lip sync is missing needs more
  const note = state === "partial" ? t("export.partialInfo", { n: project.jobs.todo })
    : null

  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-3 px-4 py-4 sm:flex-nowrap">
      <Thumb project={project} kind={kind} file={file} onPlay={() => setPlaying(true)} />
      {/* on a narrow screen the buttons go to their own line, under the text */}
      <div className="min-w-0 flex-1 max-sm:basis-[calc(100%-7rem)]">
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-0.5">
          <h3 className={cn("text-[14px] font-bold", !file && "text-muted-foreground")}>{t(spec.title)}</h3>
          <FileStatus state={state} />
        </div>
        {file ? (
          <p className="tabular mt-1.5 flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
            <span className="font-mono text-[11.5px] text-foreground/80">{spec.name}</span>
            <span aria-hidden className="text-muted-foreground/40">·</span>
            <span>{bytes(file.size)}</span>
            <span aria-hidden className="text-muted-foreground/40">·</span>
            <span title={new Date(file.mtime * 1000).toLocaleString(lang)}>{t("export.made", { ago: ago(file.mtime, lang) })}</span>
          </p>
        ) : null}
        {note && (
          <p className={cn("mt-1.5 text-xs text-pretty", state === "outdated" ? "text-warn-ink" : "text-muted-foreground")}>{note}</p>
        )}
      </div>
      {file && (
        <div className="flex shrink-0 items-center gap-1 max-sm:ml-28">
          <Button variant="outline" size="sm" onClick={() => setPlaying(true)}>
            <Play className="fill-current" />
            {t("export.play")}
          </Button>
          <RevealButton name={project.name} what={kind} />
          <Tooltip>
            <TooltipTrigger asChild>
              <Button variant="ghost" size="icon-xs" asChild className="text-muted-foreground hover:text-foreground">
                <a href={url} download={`${project.name}_${spec.name}`} aria-label={t("export.download")}><Download /></a>
              </Button>
            </TooltipTrigger>
            <TooltipContent>{t("export.download")}</TooltipContent>
          </Tooltip>
        </div>
      )}
      {file && (
        <Dialog open={playing} onOpenChange={setPlaying}>
          <DialogContent className={cn("gap-0 overflow-hidden p-0", kind === "mix" ? "sm:max-w-lg" : "sm:max-w-5xl")}>
            <DialogHeader className="px-4 pt-3.5 pb-3">
              <DialogTitle className="text-[14px]">{t(spec.title)}</DialogTitle>
              <DialogDescription className="font-mono text-[11.5px]">{spec.name} · {bytes(file.size)}</DialogDescription>
            </DialogHeader>
            {playing && (kind === "mix" ? (
              <div className="border-t bg-sunken px-4 py-5">
                <audio src={url} controls autoPlay className="w-full" />
              </div>
            ) : (
              <video src={url} controls autoPlay playsInline poster={media.poster(project.name)}
                className="aspect-video max-h-[calc(100dvh-9rem)] w-full bg-black object-contain" />
            ))}
          </DialogContent>
        </Dialog>
      )}
    </li>
  )
}

/** A still of the video (or a tile for the audio) that also starts playback. */
function Thumb({ project, kind, file, onPlay }: {
  project: ProjectStatus; kind: OutputKind; file: FileInfo | null; onPlay: () => void
}) {
  const t = useT()
  const [broken, setBroken] = useState(false)
  const base = "relative grid h-[54px] w-24 shrink-0 place-items-center overflow-hidden rounded-lg border"
  if (kind === "mix" || broken || !project.video) {
    const content = <AudioLines className="size-5" aria-hidden />
    return file ? (
      <button type="button" onClick={onPlay} aria-label={t("export.play")}
        className={cn(base, "bg-sunken text-muted-foreground transition-colors hover:text-foreground")}>{content}</button>
    ) : (
      <span className={cn(base, "border-dashed bg-sunken/50 text-muted-foreground/50")}>{content}</span>
    )
  }
  return (
    <button type="button" onClick={file ? onPlay : undefined} disabled={!file} aria-label={t("export.play")}
      className={cn(base, "group", file ? "bg-black" : "cursor-default border-dashed bg-sunken")}>
      <img src={media.poster(project.name)} alt="" onError={() => setBroken(true)}
        className={cn("absolute inset-0 size-full object-cover transition-opacity", file ? "opacity-90 group-hover:opacity-70" : "opacity-30 grayscale")} />
      {file && (
        <span className="relative grid size-7 place-items-center rounded-full bg-black/55 text-white backdrop-blur-sm transition-transform group-hover:scale-110">
          <Play className="size-3.5 translate-x-px fill-current" aria-hidden />
        </span>
      )}
    </button>
  )
}
