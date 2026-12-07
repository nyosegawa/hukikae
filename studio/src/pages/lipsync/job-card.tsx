import { ArrowUpRight, ChevronLeft, ChevronRight, Clapperboard, Compass, Maximize2, Pause, Play, RotateCcw, Undo2, X,
  type LucideIcon } from "lucide-react"
import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from "react"
import { Link } from "react-router"
import { SpeakerAvatar } from "@/components/app/speaker-avatar"
import { Button } from "@/components/ui/button"
import { Dialog, DialogClose, DialogContent, DialogTitle } from "@/components/ui/dialog"
import { Kbd } from "@/components/ui/kbd"
import { Spinner } from "@/components/ui/spinner"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { enc, media } from "@/lib/api"
import { clock, seconds } from "@/lib/format"
import { useT } from "@/lib/i18n"
import { displayName } from "@/lib/speakers"
import type { Character, Job, Line } from "@/lib/types"
import { cn } from "@/lib/utils"
import { STATE_ICON, STATE_TONE, type Piece } from "./pieces"

export type JobState = Job["state"]

/** How each job shows on the bar under a piece. */
const PART_TONE: Record<JobState, string> = {
  done: "bg-brand", failed: "bg-bad", todo: "bg-muted-foreground/45", off: "bg-muted-foreground/20",
}

export function StateLabel({ state, className }: { state: JobState; className?: string }) {
  const t = useT()
  const Icon = STATE_ICON[state]
  return (
    <span className={cn("inline-flex items-center gap-1 text-xs font-bold", STATE_TONE[state], className)}>
      <Icon className="size-3.5" />{t(`lipsync.state.${state}`)}
    </span>
  )
}

/** What a piece shows and does, shared by its card and its dialog. */
interface PieceProps {
  project: string
  piece: Piece
  lines: Map<string, Line>
  characters: Map<string, Character>
  colors: Map<string, string>
  /** when the lip-synced video was made; none before it first is */
  version?: number
  busy: boolean
  pending: boolean
  onAction: (body: { on?: boolean; retry?: boolean }) => void
}

/** Becomes true once the element has come near the screen, and stays so: media is fetched only then. */
function useSeen<T extends Element>() {
  const ref = useRef<T>(null)
  const [seen, setSeen] = useState(false)
  useEffect(() => {
    const el = ref.current
    if (!el || seen) return
    const io = new IntersectionObserver(([e]) => {
      if (e.isIntersecting) {
        setSeen(true)
        io.disconnect()
      }
    }, { rootMargin: "300px 0px" })
    io.observe(el)
    return () => io.disconnect()
  }, [seen])
  return [ref, seen] as const
}

/** The piece from the source beside the same piece from the lip-synced video, playing together. Both are cut from
 *  the videos themselves, so they carry their sound and none of the blurring of the crop TBDub was given. */
function usePair() {
  const before = useRef<HTMLVideoElement>(null)
  const after = useRef<HTMLVideoElement>(null)
  const [playing, setPlaying] = useState(false)
  const both = () => [before.current, after.current].filter((v): v is HTMLVideoElement => Boolean(v))
  const pause = () => {
    for (const v of both()) v.pause()
    setPlaying(false)
  }
  const play = () => {
    const vs = both()
    const at = vs[0]?.currentTime ?? 0
    for (const v of vs) if (Math.abs(v.currentTime - at) > 0.05) v.currentTime = at
    setPlaying(true)
    // One the browser refused to start (with sound before a click, or a file it cannot play) stops the other too,
    // so the button offers to play; one stopped by a pause on the way needs nothing.
    Promise.all(vs.map((v) => v.play())).catch((e: unknown) => {
      if (!(e instanceof DOMException && e.name === "AbortError")) pause()
    })
  }
  const seek = (t: number) => {
    for (const v of both()) v.currentTime = t
  }
  // the result follows the source, which keeps the time
  const keepUp = () => {
    const a = before.current, b = after.current
    if (a && b && Math.abs(a.currentTime - b.currentTime) > 0.08) b.currentTime = a.currentTime
  }
  return { before, after, playing, play, pause, seek, keepUp }
}

function Pair({ project, piece, version, pair, load, big, sound }: {
  project: string
  piece: Piece
  version?: number
  pair: ReturnType<typeof usePair>
  load: boolean
  big?: boolean
  /** which of the two is heard */
  sound?: "final" | "source"
}) {
  const t = useT()
  const clip = (which: "source" | "final") =>
    load ? media.jobClip(project, piece.id, which, which === "final" ? version : undefined, piece.planned) : undefined
  return (
    <div className="grid grid-cols-2 gap-px bg-border">
      <Crop label={t("lipsync.before")} big={big}>
        <video ref={pair.before} src={clip("source")} preload={load ? "metadata" : "none"} muted={sound !== "source"}
          loop playsInline disablePictureInPicture onTimeUpdate={pair.keepUp} className="size-full object-cover" />
      </Crop>
      <Crop label={piece.state === "todo" && version ? t("lipsync.afterOld") : t("lipsync.after")}
        dim={piece.state === "off"} big={big}>
        {version ? (
          <video ref={pair.after} src={clip("final")} preload={load ? "metadata" : "none"} muted={sound !== "final"}
            loop playsInline disablePictureInPicture className="size-full object-cover" />
        ) : (
          <div className="flex size-full flex-col items-center justify-center gap-2 bg-sunken px-3 text-center">
            <Clapperboard className="size-5 text-muted-foreground" />
            <span className="text-xs font-medium text-muted-foreground">{t("lipsync.noOutput.todo")}</span>
          </div>
        )}
      </Crop>
    </div>
  )
}

/** The piece's time with the parts each job lip-syncs, coloured by their state, and where the pictures are; a
 *  press or the arrow keys move both pictures. */
function Parts({ piece, pair, big }: { piece: Piece; pair: ReturnType<typeof usePair>; big?: boolean }) {
  const t = useT()
  const [at, setAt] = useState(0)
  const dur = Math.max(0.01, piece.end - piece.start)
  useEffect(() => {
    const v = pair.before.current
    if (!v) return
    let id = 0
    const tick = () => {
      setAt(v.currentTime)
      id = requestAnimationFrame(tick)
    }
    const once = () => setAt(v.currentTime)
    if (pair.playing) id = requestAnimationFrame(tick)
    v.addEventListener("seeked", once)
    return () => {
      cancelAnimationFrame(id)
      v.removeEventListener("seeked", once)
    }
  }, [pair.playing, pair.before])
  const pct = (s: number) => `${Math.min(100, Math.max(0, (s / dur) * 100))}%`
  const move = (to: number) => {
    const s = Math.min(dur - 0.01, Math.max(0, to))
    pair.seek(s)
    setAt(s)
  }
  const press = (e: PointerEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect()
    move(((e.clientX - r.left) / r.width) * dur)
  }
  const key = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return
    e.preventDefault()
    e.stopPropagation()
    move(at + (e.key === "ArrowLeft" ? -0.25 : 0.25))
  }
  return (
    <div role="slider" tabIndex={0} aria-label={t("lipsync.parts")} aria-valuemin={0} aria-valuemax={Math.round(dur * 100) / 100}
      aria-valuenow={Math.round(at * 100) / 100} aria-valuetext={clock(piece.start + at)}
      onPointerDown={press} onKeyDown={key}
      className={cn("relative cursor-pointer bg-sunken outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
        big ? "h-3" : "h-2")}>
      {piece.jobs.map((j) => (
        <span key={j.id} className={cn("absolute inset-y-0", PART_TONE[j.state])}
          style={{ left: pct(j.start - piece.start), width: pct(j.end - j.start) }} />
      ))}
      <span className="pointer-events-none absolute -inset-y-0.5 w-0.5 -translate-x-1/2 rounded-full bg-foreground"
        style={{ left: pct(at) }} />
    </div>
  )
}

/** One piece: the source beside the result over its lines, the parts that were lip-synced, who speaks, which
 *  lines, and what to do with it. The pictures play without sound while the pointer is over them; a click opens
 *  the piece with sound. */
export function PieceCard({ onOpen, ...props }: PieceProps & { onOpen: () => void }) {
  const t = useT()
  const { project, piece, version } = props
  const [ref, seen] = useSeen<HTMLDivElement>()
  const pair = usePair()
  return (
    <article ref={ref} onMouseEnter={pair.play} onMouseLeave={pair.pause}
      className={cn("flex flex-col overflow-hidden rounded-xl border bg-panel shadow-xs", piece.state === "failed" && "border-bad/40")}>
      <button type="button" onClick={onOpen} aria-label={t("lipsync.open")}
        className="group/media relative block cursor-pointer text-left outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
        <Pair project={project} piece={piece} version={version} pair={pair} load={seen} />
        <span className="absolute bottom-2 left-1/2 grid size-8 -translate-x-1/2 place-items-center rounded-full
          bg-background/85 text-foreground shadow-sm backdrop-blur transition-opacity
          opacity-0 group-hover/media:opacity-100 group-focus-visible/media:opacity-100 [@media(hover:none)]:opacity-100">
          <Maximize2 className="size-4" />
        </span>
      </button>
      <Parts piece={piece} pair={pair} />
      <Details {...props} />
    </article>
  )
}

/** A piece at a size that shows the mouth, with its sound: the dub of the result or the original of the source,
 *  playing on a loop. The arrow keys go to the piece before or after. */
export function PieceDialog({ onClose, onPrev, onNext, ...props }: PieceProps & {
  onClose: () => void
  onPrev?: () => void
  onNext?: () => void
}) {
  const t = useT()
  const { project, piece, version } = props
  const pair = usePair()
  const [sound, setSound] = useState<"final" | "source">(version ? "final" : "source")
  const heard = version ? sound : "source"

  // a new piece starts playing at once; the click that opened it lets it play with sound
  useEffect(() => {
    const id = requestAnimationFrame(() => pair.play())
    return () => cancelAnimationFrame(id)
  }, [piece.id]) // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] gap-0 overflow-y-auto p-0 sm:max-w-3xl" aria-describedby={undefined}
        showCloseButton={false}
        onKeyDown={(e) => {
          if (e.target instanceof HTMLElement && e.target.closest("button, a, input, [role=slider]")) return
          if (e.key === "ArrowLeft" && onPrev) { e.preventDefault(); onPrev() }
          if (e.key === "ArrowRight" && onNext) { e.preventDefault(); onNext() }
          if (e.key === " ") { e.preventDefault(); if (pair.playing) pair.pause(); else pair.play() }
        }}>
        <DialogTitle className="sr-only">{clock(piece.start)}–{clock(piece.end)}</DialogTitle>
        <Pair project={project} piece={piece} version={version} pair={pair} load big sound={heard} />
        <Parts piece={piece} pair={pair} big />
        <div className="flex items-center gap-2 border-b px-3 py-2">
          <Button size="icon-sm" className="rounded-full" onClick={() => (pair.playing ? pair.pause() : pair.play())}
            aria-label={pair.playing ? t("lipsync.pause") : t("lipsync.play")}>
            {pair.playing ? <Pause className="fill-current" /> : <Play className="translate-x-px fill-current" />}
          </Button>
          <div role="radiogroup" aria-label={t("lipsync.sound")}
            className="flex h-8 items-center rounded-lg border bg-sunken p-0.5 text-xs font-bold">
            {(["final", "source"] as const).map((s) => (
              <button key={s} role="radio" aria-checked={heard === s} disabled={s === "final" && !version}
                onClick={() => setSound(s)}
                className={cn("h-full rounded-md px-3 transition-colors disabled:opacity-40",
                  heard === s
                    ? s === "final" ? "bg-brand text-brand-foreground shadow-xs" : "bg-panel text-foreground shadow-xs"
                    : "text-muted-foreground hover:text-foreground")}>
                {s === "final" ? t("lipsync.soundDub") : t("lipsync.soundOriginal")}
              </button>
            ))}
          </div>
          <div className="ml-auto flex items-center gap-0.5">
            <Tooltip>
              <TooltipTrigger asChild>
                <Button variant="ghost" size="icon-sm" disabled={!onPrev} onClick={onPrev} aria-label={t("lipsync.prev")}>
                  <ChevronLeft />
                </Button>
              </TooltipTrigger>
              <TooltipContent>{t("lipsync.prev")} <Kbd>←</Kbd></TooltipContent>
            </Tooltip>
            <Tooltip>
              <TooltipTrigger asChild>
                <Button variant="ghost" size="icon-sm" disabled={!onNext} onClick={onNext} aria-label={t("lipsync.next")}>
                  <ChevronRight />
                </Button>
              </TooltipTrigger>
              <TooltipContent>{t("lipsync.next")} <Kbd>→</Kbd></TooltipContent>
            </Tooltip>
            <DialogClose asChild>
              <Button variant="ghost" size="icon-sm" aria-label={t("common.close")}><X /></Button>
            </DialogClose>
          </div>
        </div>
        <Details {...props} />
      </DialogContent>
    </Dialog>
  )
}

function Details({ project, piece, lines, characters, colors, busy, pending, onAction }: PieceProps) {
  const t = useT()
  const speakers = piece.speakers.map((sid) => ({ sid, name: displayName(characters.get(sid), sid) }))
  const own = piece.lines.map((id) => lines.get(id)).filter((l): l is Line => Boolean(l))
  const error = piece.jobs.find((j) => j.state === "failed" && j.error)?.error
  const yaws = piece.jobs.map((j) => j.yaw).filter((y): y is number => y != null)
  const allOff = piece.jobs.every((j) => j.state === "off")
  return (
    <div className="flex flex-1 flex-col gap-2.5 p-3.5">
      <div className="flex items-center justify-between gap-2">
        <span className="tabular text-[13px] font-bold">
          {clock(piece.start)}<span className="mx-1 font-normal text-muted-foreground">–</span>{clock(piece.end)}
          <span className="ml-2 text-xs font-normal text-muted-foreground">{t("common.sec", { v: seconds(piece.end - piece.start) })}</span>
        </span>
        <StateLabel state={piece.state} />
      </div>

      {speakers.length > 0 && (
        <div className="flex min-w-0 items-center gap-2">
          <span className="flex shrink-0 -space-x-1.5">
            {speakers.map((s) => (
              <SpeakerAvatar key={s.sid} project={project} sid={s.sid} name={s.name} color={colors.get(s.sid)} size={20} />
            ))}
          </span>
          <span className="truncate text-[13px] font-medium">{speakers.map((s) => s.name).join(", ")}</span>
        </div>
      )}

      {own.length > 0 ? (
        <ul className="space-y-0.5">
          {own.map((l) => (
            <li key={l.id}>
              <Tooltip>
                <TooltipTrigger asChild>
                  <Link to={`/p/${enc(project)}/review?line=${enc(l.id)}`}
                    className="group/line -mx-1.5 flex min-w-0 items-baseline gap-2 rounded-md px-1.5 py-0.5 text-[13px] transition-colors hover:bg-muted/70">
                    <span className="tabular shrink-0 text-xs text-muted-foreground">{clock(l.start)}</span>
                    <span className="min-w-0 flex-1 truncate">{l.dub || l.transcript}</span>
                    <ArrowUpRight className="size-3.5 shrink-0 self-center text-muted-foreground opacity-0 transition-opacity group-hover/line:opacity-100" />
                  </Link>
                </TooltipTrigger>
                <TooltipContent>{t("lipsync.openLine")}</TooltipContent>
              </Tooltip>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-xs text-muted-foreground">{t("lipsync.noLine")}</p>
      )}

      {error && (
        <p className="rounded-lg bg-bad-soft px-2.5 py-2 font-mono text-[11px] leading-relaxed break-words text-bad">{error}</p>
      )}

      <div className="mt-auto flex items-center justify-between gap-2 border-t pt-2.5">
        <div className="flex min-w-0 items-center gap-3 text-xs text-muted-foreground">
          {yaws.length > 0 && (
            <span className="tabular flex items-center gap-1">
              <Compass className="size-3.5" />{t("lipsync.yaw", { v: Math.round(Math.max(...yaws)) })}
            </span>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {pending && <Spinner className="size-3.5 text-muted-foreground" />}
          {piece.state === "failed" && (
            <Action icon={RotateCcw} disabled={busy || pending}
              onClick={() => onAction({ retry: true })}>{t("lipsync.retry")}</Action>
          )}
          {allOff ? (
            <Action icon={Clapperboard} disabled={busy || pending}
              onClick={() => onAction({ on: true })}>{t("lipsync.turnOn")}</Action>
          ) : (
            <Action icon={Undo2} disabled={busy || pending}
              onClick={() => onAction({ on: false })}>{t("lipsync.keepOriginal")}</Action>
          )}
        </div>
      </div>
    </div>
  )
}

function Crop({ label, dim, big, children }: { label: string; dim?: boolean; big?: boolean; children: ReactNode }) {
  return (
    <div className="relative aspect-square overflow-hidden bg-black">
      <div className={cn("size-full transition-opacity", dim && "opacity-40")}>{children}</div>
      <span className={cn("pointer-events-none absolute top-2 left-2 rounded-md bg-black/55 px-1.5 py-0.5 font-bold text-white backdrop-blur-sm",
        big ? "text-xs" : "text-[11px]")}>
        {label}
      </span>
    </div>
  )
}

function Action({ icon: Icon, disabled, onClick, children }: {
  icon: LucideIcon; disabled?: boolean; onClick: () => void; children: ReactNode
}) {
  return (
    <Button size="xs" variant="outline" disabled={disabled} onClick={onClick}>
      <Icon />{children}
    </Button>
  )
}
