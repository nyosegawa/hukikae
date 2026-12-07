import { CircleCheck, Plus, VolumeX, Waves } from "lucide-react"
import { memo, useEffect, useMemo, useRef } from "react"
import { IssueIcon, issueTitle } from "@/components/app/issue"
import { SpeakerAvatar } from "@/components/app/speaker-avatar"
import { Button } from "@/components/ui/button"
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { clock } from "@/lib/format"
import { useT } from "@/lib/i18n"
import { displayName } from "@/lib/speakers"
import type { Character, ChapterSummary, Dropped, Issue, Line } from "@/lib/types"
import { cn } from "@/lib/utils"

export type Row = { kind: "line"; line: Line } | { kind: "dropped"; item: Dropped; key: string }

/** The lines in time order, a header at the start of each chapter, and what was heard but left out of the script
 *  between them. The selected line stays in view. The line being played shows its time in the brand colour, and
 *  while following playback it is also tinted and kept in the middle of the list. */
export function LineList({ project, rows, chapters, characters, colors, selected, current, follow, onSelect, onPlay,
  onAddDropped, empty }: {
  project: string
  rows: Row[]
  chapters: ChapterSummary[]
  characters: Map<string, Character>
  colors: Map<string, string>
  selected: string | null
  current: string | null
  /** keep the line being played in view */
  follow: boolean
  onSelect: (id: string) => void
  onPlay: (id: string) => void
  onAddDropped: (d: Dropped) => void
  empty: { title: string; body?: string }
}) {
  const t = useT()
  const box = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!selected || !box.current) return
    const el = box.current.querySelector<HTMLElement>(`[data-line="${selected}"]`)
    el?.scrollIntoView({ block: "nearest" })
  }, [selected, rows])

  // While following playback, the line being played sits in the middle of the list.
  useEffect(() => {
    if (!follow || !current || !box.current) return
    const el = box.current.querySelector<HTMLElement>(`[data-line="${current}"]`)
    el?.scrollIntoView({ block: "center", behavior: "smooth" })
  }, [follow, current])

  const starts = useMemo(() => {
    // the row each chapter header goes before: the first row inside the chapter
    const m = new Map<number, ChapterSummary>()
    if (chapters.length < 2) return m
    let ci = -1
    rows.forEach((r, i) => {
      const c = r.kind === "line" ? r.line.chapter : r.item.chapter
      if (c !== ci) {
        const ch = chapters.find((x) => x.index === c)
        if (ch) m.set(i, ch)
        ci = c
      }
    })
    return m
  }, [rows, chapters])

  if (!rows.length) {
    return (
      <Empty className="h-full">
        <EmptyHeader>
          <EmptyMedia variant="icon"><CircleCheck /></EmptyMedia>
          <EmptyTitle>{empty.title}</EmptyTitle>
          {empty.body && <EmptyDescription>{empty.body}</EmptyDescription>}
        </EmptyHeader>
      </Empty>
    )
  }

  return (
    <div ref={box} className="h-full overflow-y-auto scrollbar-thin" role="listbox"
      aria-label={t("rev.ins.dub")}>
      {rows.map((r, i) => (
        <div key={r.kind === "line" ? r.line.id : r.key}>
          {starts.has(i) && <ChapterHeader ch={starts.get(i)!} />}
          {r.kind === "line" ? (
            <LineRow line={r.line} project={project} character={characters.get(r.line.speaker_id)}
              color={colors.get(r.line.speaker_id)} selected={r.line.id === selected} current={r.line.id === current}
              live={follow && r.line.id === current} onSelect={onSelect} onPlay={onPlay} />
          ) : (
            <DroppedRow item={r.item} onAdd={() => onAddDropped(r.item)} />
          )}
        </div>
      ))}
    </div>
  )
}

function ChapterHeader({ ch }: { ch: ChapterSummary }) {
  const t = useT()
  return (
    <div className="sticky top-0 z-10 flex items-baseline gap-2 border-b bg-panel/95 px-4 py-1.5 backdrop-blur">
      <span className="text-[11px] font-bold tracking-wide text-muted-foreground uppercase">
        {t("common.chapter", { n: ch.index + 1 })}
      </span>
      <span className="tabular text-[11px] text-muted-foreground/80">{clock(ch.t0, 0)}–{clock(ch.t1, 0)}</span>
      {ch.summary && (
        <Tooltip>
          <TooltipTrigger asChild>
            <span className="min-w-0 flex-1 truncate text-[11px] text-muted-foreground/80">{ch.summary}</span>
          </TooltipTrigger>
          <TooltipContent className="max-w-sm">{ch.summary}</TooltipContent>
        </Tooltip>
      )}
    </div>
  )
}

const LineRow = memo(function LineRow({ line, project, character, color, selected, current, live, onSelect, onPlay }: {
  line: Line
  project: string
  character?: Character
  color?: string
  selected: boolean
  current: boolean
  /** being played while the list follows playback */
  live: boolean
  onSelect: (id: string) => void
  onPlay: (id: string) => void
}) {
  const t = useT()
  const name = displayName(character, line.speaker_id)
  const warn = line.issues.filter((i) => i.level === "warn")
  const shown = dedupe(warn.length ? warn : line.issues)
  const quiet = line.mute || line.original
  return (
    <div
      role="option"
      aria-selected={selected}
      data-line={line.id}
      tabIndex={-1}
      onClick={() => onSelect(line.id)}
      onDoubleClick={() => onPlay(line.id)}
      className={cn(
        "group relative cursor-default border-b border-border/60 py-2.5 pr-3 pl-4 outline-none transition-colors",
        "[contain-intrinsic-size:auto_84px] [content-visibility:auto]",
        selected ? "bg-brand-soft" : live ? "bg-brand-soft/55" : "hover:bg-muted/60",
      )}
    >
      <span className={cn("absolute inset-y-0 left-0 w-[3px] transition-opacity", selected || live ? "opacity-100" : "opacity-0")}
        style={{ background: selected ? color ?? "var(--spk-other)" : "var(--brand)" }} aria-hidden />
      <div className="flex items-center gap-2">
        <SpeakerAvatar project={project} sid={line.speaker_id} name={name} color={color} size={20} />
        <span className="min-w-0 truncate text-xs font-bold">{name}</span>
        <span className={cn("tabular text-[11px]", current ? "font-bold text-brand" : "text-muted-foreground")}>
          {clock(line.start)}
        </span>
        <span className="ml-auto flex shrink-0 items-center gap-1.5">
          {line.edited && (
            <Tooltip>
              <TooltipTrigger asChild>
                <span className="rounded-full bg-brand-soft px-1.5 py-px text-[10px] font-bold text-brand">
                  {t("rev.badge.edited")}
                </span>
              </TooltipTrigger>
              <TooltipContent>{t("rev.badge.editedInfo")}</TooltipContent>
            </Tooltip>
          )}
          {shown.slice(0, 3).map((i, k) => (
            <Tooltip key={k}>
              <TooltipTrigger asChild>
                <span className="inline-flex"><IssueIcon issue={i} /></span>
              </TooltipTrigger>
              <TooltipContent>{issueTitle(t, i)}</TooltipContent>
            </Tooltip>
          ))}
          {shown.length > 3 && <span className="text-[10px] font-bold text-muted-foreground">+{shown.length - 3}</span>}
          {line.checked && (
            <Tooltip>
              <TooltipTrigger asChild>
                <CircleCheck className="size-3.5 text-good-ink" aria-label={t("rev.badge.checked")} />
              </TooltipTrigger>
              <TooltipContent>{t("rev.badge.checked")}</TooltipContent>
            </Tooltip>
          )}
        </span>
      </div>
      <p className={cn("mt-1 line-clamp-2 text-[13.5px] leading-snug font-medium",
        quiet && "text-muted-foreground line-through decoration-muted-foreground/40")}>
        {line.dub}
      </p>
      <div className="mt-0.5 flex items-center gap-1.5">
        {line.original && <Mode icon={Waves} label={t("rev.badge.original")} />}
        {line.mute && <Mode icon={VolumeX} label={t("rev.badge.mute")} />}
        {line.added && <Mode icon={Plus} label={t("rev.badge.added")} />}
        <p className="min-w-0 truncate text-xs text-muted-foreground">{line.transcript}</p>
      </div>
    </div>
  )
})

function Mode({ icon: Icon, label }: { icon: typeof Waves; label: string }) {
  return (
    <span className="inline-flex shrink-0 items-center gap-0.5 rounded bg-muted px-1 py-px text-[10px] font-bold text-muted-foreground">
      <Icon className="size-3" />{label}
    </span>
  )
}

function DroppedRow({ item, onAdd }: { item: Dropped; onAdd: () => void }) {
  const t = useT()
  return (
    <div className="group flex items-start gap-2 border-b border-border/60 bg-sunken/60 py-2 pr-3 pl-4">
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
          <span className="font-bold">{t("rev.dropped")}</span>
          <span className="tabular">{clock(item.start)}</span>
        </div>
        <p className="mt-0.5 truncate text-xs text-muted-foreground italic">{item.text || "…"}</p>
      </div>
      <Button size="xs" variant="ghost" className="opacity-0 group-hover:opacity-100 focus-visible:opacity-100"
        onClick={onAdd}>
        <Plus />{t("rev.addAsLine")}
      </Button>
    </div>
  )
}

/** One icon per kind: a line flagged twice for the same thing shows it once. */
function dedupe(issues: Issue[]) {
  const seen = new Set<string>()
  return issues.filter((i) => {
    const k = i.kind === "review" ? `review:${i.review}` : i.kind
    if (seen.has(k)) return false
    seen.add(k)
    return true
  })
}
