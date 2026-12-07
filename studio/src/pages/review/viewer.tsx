import {
  Captions, ChevronDown, LocateFixed, Pause, Play, SkipBack, SkipForward, TriangleAlert, Volume1, Volume2, VolumeX,
} from "lucide-react"
import { useEffect, useRef } from "react"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuLabel, DropdownMenuRadioGroup, DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Kbd } from "@/components/ui/kbd"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { Slider } from "@/components/ui/slider"
import { Toggle } from "@/components/ui/toggle"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { media } from "@/lib/api"
import { clock } from "@/lib/format"
import { useT } from "@/lib/i18n"
import type { Line, ProjectStatus } from "@/lib/types"
import { cn } from "@/lib/utils"
import type { Player } from "./player"

export type Picture = "source" | "lipsync"

const RATES = [0.5, 0.75, 1, 1.25, 1.5]

/** The picture with the line being said written over it, and the transport under it. */
export function Viewer({ project, player, picture, setPicture, lipsOld, subtitles, setSubtitles, current, follow,
  setFollow, duration, onPrev, onNext }: {
  project: ProjectStatus
  player: Player
  picture: Picture
  setPicture: (p: Picture) => void
  lipsOld: boolean
  subtitles: boolean
  setSubtitles: (v: boolean) => void
  current: Line | null
  follow: boolean
  setFollow: (v: boolean) => void
  duration: number
  onPrev: () => void
  onNext: () => void
}) {
  const t = useT()
  const { refs, playing, source, time } = player
  const name = project.name
  const hasDub = Boolean(project.outputs.mix)
  const hasLips = Boolean(project.outputs.lipsync)
  const mixV = project.outputs.mix?.mtime
  const videoSrc = picture === "lipsync" && hasLips
    ? media.video(name, "lipsync", project.outputs.lipsync?.mtime)
    : project.video ? media.video(name, "source") : undefined

  const { setHasDub } = player
  useEffect(() => setHasDub(hasDub), [hasDub, setHasDub])

  // A new picture or a new mix stops playback, since the new file starts from its beginning, and the picture
  // goes back to the place the screen is at once it has loaded (on the first load, the first line's start).
  const live = useRef(player)
  useEffect(() => {
    live.current = player
  })
  useEffect(() => {
    if (live.current.playing) live.current.pause()
  }, [mixV])
  useEffect(() => {
    const v = refs.video.current
    if (!v) return
    if (live.current.playing) live.current.pause()
    const resume = () => live.current.seek(live.current.clock.current)
    v.addEventListener("loadedmetadata", resume, { once: true })
    return () => v.removeEventListener("loadedmetadata", resume)
  }, [videoSrc, refs.video])

  const text = current ? (source === "dub" ? (current.mute ? "" : current.original ? current.transcript : current.dub)
    : current.transcript) : ""
  // the picture fits the stage whatever its shape: as wide as it can be without being taller than the stage
  const ratio = project.video ? project.video.width / project.video.height : 16 / 9
  const box = { width: `min(100cqw, calc(100cqh * ${ratio}))`, height: `min(100cqh, calc(100cqw / ${ratio}))` }

  return (
    <div className="flex h-full min-w-0 flex-col">
      <div className="relative min-h-0 flex-1 overflow-hidden bg-[oklch(0.13_0.003_60)] p-1.5 md:p-3">
        {videoSrc ? (
          <div className="grid size-full place-items-center [container-type:size]">
          <div className="relative" style={box}>
            <video ref={refs.video} src={videoSrc} muted playsInline preload="auto"
              poster={media.poster(name)} onClick={player.toggle}
              className="absolute inset-0 size-full rounded-md bg-black object-contain shadow-lg" />
            {subtitles && text && (
              <div className="pointer-events-none absolute inset-x-[6%] bottom-[6%] flex justify-center">
                <span className="rounded-[0.3em] bg-black/65 px-[0.6em] py-[0.25em] text-center leading-snug font-bold text-white shadow-sm [text-wrap:balance]"
                  style={{ fontSize: `max(11px, calc(${box.width} * 0.032))` }}>
                  {text}
                </span>
              </div>
            )}
            <div className="pointer-events-none absolute top-2.5 left-2.5 flex items-center gap-1.5">
              <span className={cn("rounded-full px-2 py-0.5 text-[11px] font-bold shadow-sm backdrop-blur",
                source === "dub" ? "bg-brand text-brand-foreground" : "bg-white/85 text-black")}>
                {source === "dub" ? t("rev.player.dub") : t("rev.player.original")}
              </span>
            </div>
          </div>
          </div>
        ) : (
          <p className="grid size-full place-items-center text-sm text-white/60">{t("rev.player.noVideo")}</p>
        )}
        <audio ref={refs.original} src={media.audio(name, "original")} preload="auto" />
        {hasDub && <audio ref={refs.dub} src={media.audio(name, "dub", mixV)} preload="auto" />}
        <audio ref={refs.take} preload="none" />
      </div>

      <div className="@container flex h-12 shrink-0 items-center gap-1 overflow-hidden border-t bg-panel px-2.5 *:shrink-0">
        <Tooltip>
          <TooltipTrigger asChild>
            <Button variant="ghost" size="icon-sm" onClick={onPrev} aria-label={t("rev.player.prev")}><SkipBack /></Button>
          </TooltipTrigger>
          <TooltipContent>{t("rev.player.prev")} <Kbd>↑</Kbd></TooltipContent>
        </Tooltip>
        <Tooltip>
          <TooltipTrigger asChild>
            <Button size="icon" className="rounded-full" onClick={player.toggle}
              aria-label={playing ? t("rev.player.pause") : t("rev.player.play")}>
              {playing ? <Pause className="fill-current" /> : <Play className="translate-x-px fill-current" />}
            </Button>
          </TooltipTrigger>
          <TooltipContent>{playing ? t("rev.player.pause") : t("rev.player.play")} <Kbd>Space</Kbd></TooltipContent>
        </Tooltip>
        <Tooltip>
          <TooltipTrigger asChild>
            <Button variant="ghost" size="icon-sm" onClick={onNext} aria-label={t("rev.player.next")}><SkipForward /></Button>
          </TooltipTrigger>
          <TooltipContent>{t("rev.player.next")} <Kbd>↓</Kbd></TooltipContent>
        </Tooltip>

        <div className="ml-1.5 tabular text-[13px] font-medium whitespace-nowrap">
          {clock(time)}
          <span className="hidden text-muted-foreground @lg:inline"> / {clock(duration)}</span>
        </div>

        <div className="mx-auto" />

        <Tooltip>
          <TooltipTrigger asChild>
            <div role="radiogroup" aria-label={t("rev.player.ab")}
              className="flex h-8 items-center rounded-lg border bg-sunken p-0.5 text-xs font-bold whitespace-nowrap">
              {(["dub", "original"] as const).map((s) => (
                <button key={s} role="radio" aria-checked={source === s} disabled={s === "dub" && !hasDub}
                  onClick={() => player.setSource(s)}
                  className={cn("h-full rounded-md px-3 transition-colors disabled:opacity-40",
                    source === s
                      ? s === "dub" ? "bg-brand text-brand-foreground shadow-xs" : "bg-panel text-foreground shadow-xs"
                      : "text-muted-foreground hover:text-foreground")}>
                  {s === "dub" ? t("rev.player.dub") : t("rev.player.original")}
                </button>
              ))}
            </div>
          </TooltipTrigger>
          <TooltipContent>{hasDub ? t("rev.player.ab") : t("rev.player.noDub")}</TooltipContent>
        </Tooltip>

        <div className="mx-auto" />

        {hasLips && (
          <div className="hidden @2xl:block"><DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="sm" className="gap-1 text-xs">
                {lipsOld && picture === "lipsync" && <TriangleAlert className="text-warn-ink" />}
                {picture === "lipsync" ? t("rev.player.pictureLips") : t("rev.player.pictureSource")}
                <ChevronDown className="text-muted-foreground" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-64">
              <DropdownMenuLabel className="text-xs text-muted-foreground">{t("rev.player.picture")}</DropdownMenuLabel>
              <DropdownMenuRadioGroup value={picture} onValueChange={(v) => setPicture(v as Picture)}>
                <DropdownMenuRadioItem value="lipsync">{t("rev.player.pictureLips")}</DropdownMenuRadioItem>
                <DropdownMenuRadioItem value="source">{t("rev.player.pictureSource")}</DropdownMenuRadioItem>
              </DropdownMenuRadioGroup>
              {lipsOld && (
                <p className="flex gap-1.5 px-2 pt-1 pb-1.5 text-xs text-muted-foreground">
                  <TriangleAlert className="mt-px size-3.5 shrink-0 text-warn-ink" />{t("rev.player.lipsOld")}
                </p>
              )}
            </DropdownMenuContent>
          </DropdownMenu></div>
        )}

        <Tooltip>
          <TooltipTrigger asChild>
            <Toggle size="sm" pressed={follow} onPressedChange={setFollow} aria-label={t("rev.player.follow")}>
              <LocateFixed />
            </Toggle>
          </TooltipTrigger>
          <TooltipContent>{t("rev.player.follow")}</TooltipContent>
        </Tooltip>

        <Tooltip>
          <TooltipTrigger asChild>
            <Toggle size="sm" pressed={subtitles} onPressedChange={setSubtitles} aria-label={t("rev.player.subtitles")}
              className="hidden @md:inline-flex">
              <Captions />
            </Toggle>
          </TooltipTrigger>
          <TooltipContent>{t("rev.player.subtitles")}</TooltipContent>
        </Tooltip>

        <DropdownMenu>
          <Tooltip>
            <TooltipTrigger asChild>
              <DropdownMenuTrigger asChild>
                <Button variant="ghost" size="sm" className="hidden w-12 tabular text-xs @md:inline-flex" aria-label={t("rev.player.speed")}>
                  {player.rate}×
                </Button>
              </DropdownMenuTrigger>
            </TooltipTrigger>
            <TooltipContent>{t("rev.player.speed")}</TooltipContent>
          </Tooltip>
          <DropdownMenuContent align="end">
            <DropdownMenuRadioGroup value={String(player.rate)} onValueChange={(v) => player.setRate(Number(v))}>
              {RATES.map((r) => <DropdownMenuRadioItem key={r} value={String(r)} className="tabular">{r}×</DropdownMenuRadioItem>)}
            </DropdownMenuRadioGroup>
          </DropdownMenuContent>
        </DropdownMenu>

        <Popover>
          <Tooltip>
            <TooltipTrigger asChild>
              <PopoverTrigger asChild>
                <Button variant="ghost" size="icon-sm" aria-label={t("rev.player.volume")}>
                  {player.volume === 0 ? <VolumeX /> : player.volume < 0.5 ? <Volume1 /> : <Volume2 />}
                </Button>
              </PopoverTrigger>
            </TooltipTrigger>
            <TooltipContent>{t("rev.player.volume")}</TooltipContent>
          </Tooltip>
          <PopoverContent align="end" className="w-52 p-3">
            <Slider value={[player.volume * 100]} max={100} step={1} onValueChange={([v]) => player.setVolume(v / 100)}
              aria-label={t("rev.player.volume")} />
          </PopoverContent>
        </Popover>
      </div>
    </div>
  )
}
