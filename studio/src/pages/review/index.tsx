import { FileText, Keyboard, Plus, Search, X } from "lucide-react"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { useDefaultLayout } from "react-resizable-panels"
import { Link, useSearchParams } from "react-router"
import { toast } from "sonner"
import { ApplyBar } from "@/components/app/apply-bar"
import { Button } from "@/components/ui/button"
import { Empty, EmptyContent, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput } from "@/components/ui/input-group"
import { Kbd } from "@/components/ui/kbd"
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from "@/components/ui/resizable"
import { Select, SelectContent, SelectItem, SelectSeparator, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { useHotkeys } from "@/hooks/use-hotkeys"
import { useIsMobile } from "@/hooks/use-mobile"
import { useStored } from "@/hooks/use-stored"
import { useQueryClient } from "@tanstack/react-query"
import { isBusy, keys, media, useLines } from "@/lib/api"
import { useT } from "@/lib/i18n"
import { displayName, speakerColors } from "@/lib/speakers"
import type { Dropped, Line, LinesData, ProjectStatus } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useProjectContext } from "../project-layout"
import { AddLineDialog, GeminiReview, ShortcutsDialog, type NewLine } from "./extras"
import { Inspector, type InspectorTab } from "./inspector"
import { LineList, type Row } from "./line-list"
import {
  changes, draftOf, flagged, isDirty, matches, needsCheck, useLineMutations, type Draft, type Filter,
} from "./model"
import { usePlayer } from "./player"
import { clampStart, Timeline, type View } from "./timeline"
import { Viewer, type Picture } from "./viewer"

const PREROLL = 0.25
const TAIL = 0.35

export function ReviewPage() {
  const t = useT()
  const { project, name } = useProjectContext()
  const { data, isLoading } = useLines(name)
  if (isLoading) return <Loading />
  if (!data || (!data.lines.length && !data.dropped.length)) {
    return (
      <Empty className="h-full">
        <EmptyHeader>
          <EmptyMedia variant="icon"><FileText /></EmptyMedia>
          <EmptyTitle>{t("rev.noScript.title")}</EmptyTitle>
        </EmptyHeader>
        <EmptyContent>
          <Button asChild variant="outline"><Link to="../progress">{t("rev.noScript.cta")}</Link></Button>
        </EmptyContent>
      </Empty>
    )
  }
  return <Review project={project} data={data} />
}

function Loading() {
  return (
    <div className="flex h-full flex-col">
      <div className="h-11 border-b bg-panel" />
      <div className="flex min-h-0 flex-1">
        <div className="w-[26%] space-y-3 border-r p-4">
          {Array.from({ length: 7 }, (_, i) => <Skeleton key={i} className="h-16 w-full" />)}
        </div>
        <div className="flex-1 bg-[oklch(0.13_0.003_60)]" />
        <div className="w-[380px] space-y-3 border-l p-4">
          <Skeleton className="h-8 w-2/3" /><Skeleton className="h-24 w-full" /><Skeleton className="h-16 w-full" />
        </div>
      </div>
    </div>
  )
}

function Review({ project, data }: { project: ProjectStatus; data: LinesData }) {
  const t = useT()
  const name = project.name
  const busy = isBusy(project)
  const player = usePlayer()
  const { edit, check, add } = useLineMutations(name)
  const [params, setParams] = useSearchParams()
  const selected = params.get("line")
  const lines = data.lines

  // ------------------------------------------------------------------ filters
  const toCheck = useMemo(() => lines.filter(needsCheck).length, [lines])
  const [filter, setFilter] = useState<Filter>("all")
  const [speaker, setSpeaker] = useState("all")
  const [chapter, setChapter] = useState("all")
  const [query, setQuery] = useState("")
  const search = useRef<HTMLInputElement>(null)
  const colors = useMemo(() => speakerColors(data.characters), [data.characters])
  const byId = useMemo(() => new Map(data.characters.map((c) => [c.speaker_id, c])), [data.characters])
  const counts = useMemo(() => ({
    all: lines.length, check: toCheck, changed: lines.filter((l) => l.edited).length,
  }), [lines, toCheck])
  const progress = useMemo(() => {
    const f = lines.filter(flagged)
    return { done: f.filter((l) => l.checked).length, total: f.length }
  }, [lines])

  // A line keeps its place in the list until another line is picked, even once it is checked or saved.
  const [pinned, setPinned] = useState<string | null>(null)
  useEffect(() => setPinned(null), [filter, speaker, chapter, query])
  const shown = (l: Line) => {
    if (speaker !== "all" && l.speaker_id !== speaker) return false
    if (chapter !== "all" && String(l.chapter) !== chapter) return false
    if (!matches(l, query)) return false
    if (filter === "check") return needsCheck(l)
    if (filter === "changed") return l.edited
    return true
  }
  const visible = lines.filter((l) => l.id === pinned || shown(l))
  const rows: Row[] = useMemo(() => {
    const out: Row[] = visible.map((line) => ({ kind: "line", line }))
    if (filter !== "all" || query || speaker !== "all") return out
    const drops = data.dropped
      .filter((d) => chapter === "all" || String(d.chapter) === chapter)
      .map((item, i) => ({ kind: "dropped" as const, item, key: `d${i}-${item.start}` }))
    return [...out, ...drops].sort((a, b) =>
      (a.kind === "line" ? a.line.start : a.item.start) - (b.kind === "line" ? b.line.start : b.item.start))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visible.map((l) => l.id).join(), data.dropped, filter, query, speaker, chapter, lines])

  // ------------------------------------------------------------------ selection and drafts
  // Each line edited and not yet saved keeps its draft, so one whose save failed is still there to go back to.
  const line = lines.find((l) => l.id === selected)
  const [drafts, setDrafts] = useState<Record<string, Draft>>({})
  const draft = line ? drafts[line.id] ?? draftOf(line) : null
  const unsaved = useMemo(() => Object.entries(drafts)
    .filter(([id, d]) => isDirty(lines.find((l) => l.id === id), d)).map(([id]) => id), [drafts, lines])
  const dubRef = useRef<HTMLTextAreaElement>(null)
  const qc = useQueryClient()

  // Closing the window with an unsaved edit asks first.
  useEffect(() => {
    if (!unsaved.length) return
    const warn = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener("beforeunload", warn)
    return () => window.removeEventListener("beforeunload", warn)
  }, [unsaved.length])

  const setDraft = useCallback((f: (d: Draft) => Draft) => {
    if (!line) return
    setDrafts((s) => ({ ...s, [line.id]: f(s[line.id] ?? draftOf(line)) }))
  }, [line])

  /** Saves a line's draft; true once nothing of it is left unsaved. What was typed while the save went on stays
   *  in the draft, and the rest follows the line as the server now has it (a new reading, for one). */
  const save = useCallback(async (l = line, d = draft, quiet = false): Promise<boolean> => {
    if (!l || !d) return true
    const e = changes(l, d)
    if (!Object.keys(e).length) return true
    try {
      await edit.mutateAsync({ id: l.id, edit: e })
    } catch {
      return false // the mutation shows the error
    }
    const now = qc.getQueryData<LinesData>(keys.lines(name))?.lines.find((x) => x.id === l.id)
    setDrafts((s) => {
      const { [l.id]: cur, ...rest } = s
      if (!cur || cur === d || !now) return rest
      const base = draftOf(now)
      const typed: Partial<Draft> = Object.fromEntries(Object.entries(cur).filter(([k, v]) => v !== d[k as keyof Draft]))
      // A reading stays with the text it was made for; one made for the dub the server now has is not needed.
      if ("reading" in typed || "readingOf" in typed) {
        if (cur.readingOf === now.dub) {
          delete typed.reading
          delete typed.readingOf
        } else Object.assign(typed, { reading: cur.reading, readingOf: cur.readingOf })
      }
      const next = { ...base, ...typed }
      return isDirty(now, next) ? { ...rest, [l.id]: next } : rest
    })
    if (!quiet) toast.success(t("rev.toast.saved"), { duration: 2500 })
    return true
  }, [line, draft, edit, t, qc, name])

  /** Saves every line with a draft; true when all of them were saved. */
  const saveAll = useCallback(async () => {
    const results = await Promise.all(Object.entries(drafts).map(([id, d]) => {
      const l = lines.find((x) => x.id === id)
      return l && isDirty(l, d) ? save(l, d, true) : true
    }))
    return results.every(Boolean)
  }, [drafts, lines, save])

  const dropDraft = (id: string) => setDrafts(({ [id]: _, ...rest }) => rest)

  /** saved: the line being left was saved just now, and the draft seen here is from before that. */
  const select = useCallback((id: string | null, opts: { seek?: boolean; saved?: boolean } = {}) => {
    if (!opts.saved && line && draft && id !== line.id && isDirty(line, draft)) save(line, draft, true)
    setPinned(id)
    setParams((p) => {
      const n = new URLSearchParams(p)
      if (id) n.set("line", id)
      else n.delete("line")
      return n
    }, { replace: true })
    if (opts.seek && id) {
      const l = lines.find((x) => x.id === id)
      if (l) player.seek(l.start)
    }
  }, [line, draft, save, setParams, lines, player])

  // On opening: the line named in the address (from a link) is shown and played from, else the first line.
  useEffect(() => {
    const named = selected ? lines.find((l) => l.id === selected) : undefined
    if (named) {
      setPinned(named.id)
      player.seek(named.start)
    } else if (visible.length) select(visible[0].id, { seek: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const duration = data.duration || project.video?.duration || 0

  // Where the next line in the chapter starts: a take may run on into the pause before it.
  const nextStart = useMemo(() => {
    if (!line) return duration
    const from = draft?.start ?? line.start
    const later = lines.filter((l) => l.chapter === line.chapter && l.id !== line.id && !l.mute && l.start > from)
    const end = data.chapters.find((c) => c.index === line.chapter)?.t1 ?? duration
    return Math.min(end, ...later.map((l) => l.start))
  }, [line, draft?.start, lines, data.chapters, duration])

  const step = (by: 1 | -1) => {
    const ids = visible.map((l) => l.id)
    if (!ids.length) return
    const i = line ? ids.indexOf(line.id) : -1
    const next = i < 0 ? (by > 0 ? 0 : ids.length - 1) : Math.max(0, Math.min(ids.length - 1, i + by))
    select(ids[next], { seek: !player.playing })
  }

  // ------------------------------------------------------------------ playback
  /** A line is heard dubbed, or from the original when asked; either way only this once. */
  const playLine = (l: Line | undefined = line, from: "dub" | "original" = "dub") => {
    if (!l) return
    const takeEnd = from === "dub" && l.take ? l.start + l.take.final_dur : l.end
    player.playRange(Math.max(0, l.start - PREROLL), Math.max(l.end, takeEnd) + TAIL, from)
  }
  const playTake = () => {
    if (!line?.take) return
    player.playTake(media.take(name, line.id, line.take.made ? Math.round(line.take.made) : undefined), line.start)
  }
  const current = useMemo(() => {
    const at = player.time
    return lines.find((l) => l.start <= at && at <= l.end) ?? null
  }, [lines, player.time])

  const hasLips = Boolean(project.outputs.lipsync)
  const [pictureChoice, setPicture] = useStored<Picture>("hukikae.picture", "lipsync")
  const picture: Picture = hasLips ? pictureChoice : "source"
  const lipsOld = hasLips && (project.stages.find((s) => s.id === "paste")?.state === "stale" ||
    (project.outputs.mix?.mtime ?? 0) > (project.outputs.lipsync?.mtime ?? 0) + 1)
  const [subs, setSubs] = useStored<"on" | "off">("hukikae.subtitles", "on")
  // the list and the timeline keep the line being played in view
  const [followed, setFollowed] = useStored<"on" | "off">("hukikae.follow", "on")
  const [tab, setTab] = useStored<InspectorTab>("hukikae.inspector", "line")
  const follow = followed === "on"

  const [view, setViewState] = useState<View>(() => ({ start: 0, span: Math.min(30, Math.max(2, duration)) }))
  const setView = useCallback((f: (v: View) => View) => setViewState(f), [])
  const zoom = (f: number) => setView((v) => {
    const span = Math.max(2, Math.min(Math.max(duration, 2), v.span * f))
    const anchor = player.time >= v.start && player.time <= v.start + v.span ? player.time : v.start + v.span / 2
    return { span, start: clampStart(anchor - ((anchor - v.start) / v.span) * span, span, duration) }
  })

  // ------------------------------------------------------------------ adding lines
  const [adding, setAdding] = useState<NewLine | null>(null)
  const firstSpeaker = data.characters[0]?.speaker_id ?? ""
  const addAt = (start: number, end = start + 2, transcript = "", sid?: string) =>
    setAdding({ start: Math.round(start * 10) / 10, end: Math.round(Math.min(duration, end) * 10) / 10, transcript,
      speaker_id: sid ?? line?.speaker_id ?? firstSpeaker })
  const addDropped = (d: Dropped) => {
    const sid = data.characters.find((c) => c.speaker_id === d.speaker || c.name === d.speaker)?.speaker_id
    addAt(d.start, d.end, d.text, sid)
  }

  const markChecked = async (next: boolean) => {
    if (!line) return
    // A save after the mark would make the line edited after it was checked, so unchecked again.
    if (draft && isDirty(line, draft) && !(await save(line, draft, true))) return
    check.mutate({ id: line.id, checked: next })
    if (next && filter !== "all") {
      // go on to the next line in the list still to check, after this one in time
      const after = lines.filter((l) => l.id !== line.id && needsCheck(l) && shown(l))
      const nxt = after.find((l) => l.start > line.start) ?? after[0]
      if (nxt) select(nxt.id, { seek: true, saved: true })
    }
  }

  // ------------------------------------------------------------------ keys
  const [keysOpen, setKeysOpen] = useState(false)
  const mobile = useIsMobile(1024)
  const [pane, setPane] = useState<"list" | "line">("list")
  useHotkeys({
    space: () => player.toggle(),
    enter: () => playLine(),
    o: () => playLine(line, "original"),
    p: () => playTake(),
    t: () => player.setSource(player.source === "dub" ? "original" : "dub"),
    arrowup: () => step(-1),
    k: () => step(-1),
    arrowdown: () => step(1),
    j: () => step(1),
    arrowleft: () => player.seek(player.time - 1),
    arrowright: () => player.seek(player.time + 1),
    "shift+arrowleft": () => player.seek(player.time - 5),
    "shift+arrowright": () => player.seek(player.time + 5),
    c: () => line && void markChecked(!line.checked),
    e: () => {
      setTab("line")
      requestAnimationFrame(() => dubRef.current?.focus())
    },
    "mod+enter": () => save(),
    "mod+s": () => save(),
    "/": () => search.current?.focus(),
    "-": () => zoom(1.5),
    "=": () => zoom(1 / 1.5),
    "+": () => zoom(1 / 1.5),
    "?": () => setKeysOpen(true),
  })

  // Save what is being edited before leaving the screen.
  const pending = useRef(saveAll)
  useEffect(() => {
    pending.current = saveAll
  }, [saveAll])
  useEffect(() => () => void pending.current(), [])

  const hMain = useDefaultLayout({ id: "hukikae-review-v", storage: localStorage })
  const hTop = useDefaultLayout({ id: "hukikae-review-h", storage: localStorage })
  const emptyText = filter === "check" && !query && speaker === "all" && chapter === "all"
    ? { title: t("rev.empty.title"), body: t("rev.empty.check") }
    : { title: t("rev.empty.title") }

  const onSelectLine = (id: string) => {
    select(id, { seek: !player.playing })
    if (mobile) setPane("line")
  }
  const toolbar = (
    <div className="flex h-11 shrink-0 items-center gap-2 overflow-x-auto border-b bg-panel px-3 no-scrollbar *:shrink-0">
      <div role="tablist" className="flex h-8 items-center rounded-lg bg-sunken p-0.5">
        {(["check", "all", "changed"] as const).map((f) => (
          <button key={f} role="tab" aria-selected={filter === f} onClick={() => setFilter(f)}
            className={cn("flex h-full items-center gap-1.5 rounded-md px-2.5 text-xs font-bold whitespace-nowrap transition-colors",
              filter === f ? "bg-panel text-foreground shadow-xs" : "text-muted-foreground hover:text-foreground")}>
            {t(`rev.filter.${f}`)}
            <span className={cn("tabular rounded-full px-1.5 text-[10px]",
              f === "check" && counts.check ? "bg-warn-soft text-warn-ink" : "bg-muted text-muted-foreground")}>
              {counts[f]}
            </span>
          </button>
        ))}
      </div>

      <Select value={speaker} onValueChange={setSpeaker}>
        <SelectTrigger size="sm" className="h-8 w-36 text-xs xl:w-44"><SelectValue /></SelectTrigger>
        <SelectContent>
          <SelectItem value="all">{t("rev.filter.speakers")}</SelectItem>
          <SelectSeparator />
          {data.characters.filter((c) => c.lines > 0).map((c) => (
            <SelectItem key={c.speaker_id} value={c.speaker_id}>
              <span className="size-2.5 rounded-[3px]" style={{ background: colors.get(c.speaker_id) }} />
              {displayName(c)}
              <span className="tabular ml-auto text-[11px] text-muted-foreground">{c.lines}</span>
            </SelectItem>
          ))}
        </SelectContent>
      </Select>

      {data.chapters.length > 1 && (
        <Select value={chapter} onValueChange={setChapter}>
          <SelectTrigger size="sm" className="hidden h-8 w-32 text-xs lg:flex"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">{t("rev.filter.chapters")}</SelectItem>
            <SelectSeparator />
            {data.chapters.map((c) => (
              <SelectItem key={c.index} value={String(c.index)}>{t("common.chapter", { n: c.index + 1 })}</SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}

      <InputGroup className="h-8 w-40 xl:w-56">
        <InputGroupAddon><Search /></InputGroupAddon>
        <InputGroupInput ref={search} value={query} onChange={(e) => setQuery(e.target.value)}
          placeholder={t("rev.search")} className="text-xs md:text-xs"
          onKeyDown={(e) => e.key === "Escape" && (setQuery(""), e.currentTarget.blur())} />
        {query ? (
          <InputGroupAddon align="inline-end">
            <InputGroupButton size="icon-xs" onClick={() => setQuery("")} aria-label={t("common.close")}><X /></InputGroupButton>
          </InputGroupAddon>
        ) : (
          <InputGroupAddon align="inline-end" className="max-md:hidden"><Kbd>/</Kbd></InputGroupAddon>
        )}
      </InputGroup>

      <div className="ml-auto flex items-center gap-1">
        {progress.total > 0 && (
          <div className="mr-2 flex items-center gap-2 max-md:hidden">
            <span className="hidden tabular text-xs font-medium whitespace-nowrap text-muted-foreground xl:inline">
              {t("rev.progress", { n: progress.done, total: progress.total })}
            </span>
            <div className="h-1.5 w-20 overflow-hidden rounded-full bg-muted">
              <div className="h-full rounded-full bg-good transition-[width]"
                style={{ width: `${(progress.done / progress.total) * 100}%` }} />
            </div>
          </div>
        )}
        <Tooltip>
          <TooltipTrigger asChild>
            <Button variant="ghost" size="sm" disabled={busy} onClick={() => addAt(player.time)} aria-label={t("rev.add.title")}>
              <Plus /><span className="hidden xl:inline">{t("rev.add.title")}</span>
            </Button>
          </TooltipTrigger>
          <TooltipContent>{t("rev.add.here")}</TooltipContent>
        </Tooltip>
        <GeminiReview project={project} data={data} onSeek={(s) => player.seek(s)} />
        <Tooltip>
          <TooltipTrigger asChild>
            <Button variant="ghost" size="icon-sm" className="max-md:hidden" onClick={() => setKeysOpen(true)}
              aria-label={t("common.keyboard")}>
              <Keyboard />
            </Button>
          </TooltipTrigger>
          <TooltipContent>{t("common.keyboard")} <Kbd>?</Kbd></TooltipContent>
        </Tooltip>
      </div>
    </div>
  )
  const list = (
    <LineList project={name} rows={rows} chapters={data.chapters} characters={byId} colors={colors}
      selected={selected} current={current?.id ?? null} follow={follow && player.playing} empty={emptyText}
      onSelect={onSelectLine}
      onPlay={(id) => playLine(lines.find((l) => l.id === id))}
      onAddDropped={addDropped} />
  )
  const viewer = (
    <Viewer project={project} player={player} picture={picture} setPicture={setPicture} lipsOld={lipsOld}
      subtitles={subs === "on"} setSubtitles={(v) => setSubs(v ? "on" : "off")} current={current}
      follow={follow} setFollow={(v) => setFollowed(v ? "on" : "off")}
      duration={duration} onPrev={() => step(-1)} onNext={() => step(1)} />
  )
  const inspector = (
    <div className="flex h-full flex-col">
      {busy && (
        <p className="border-b bg-brand-soft px-4 py-2 text-xs font-medium">{t("rev.ins.busy")}</p>
      )}
      <div className="min-h-0 flex-1">
        <Inspector project={name} line={line} draft={draft} setDraft={setDraft} characters={data.characters}
          colors={colors} target={data.target} busy={busy} saving={edit.isPending}
          nextStart={nextStart} onSave={() => save()} onRevert={() => line && dropDraft(line.id)}
          onEdit={(e) => line && edit.mutate({ id: line.id, edit: e })}
          onChecked={markChecked}
          onPlayLine={() => playLine()} onPlayOriginal={() => playLine(line, "original")}
          onPlayTake={playTake} onPrev={() => step(-1)} onNext={() => step(1)} dubRef={dubRef} tab={tab} setTab={setTab}
          onBack={mobile ? () => setPane("list") : undefined} />
      </div>
    </div>
  )
  const extras = (
    <>
      <ApplyBar project={project} beforeRun={saveAll} />

      <AddLineDialog open={adding !== null} onOpenChange={(o) => !o && setAdding(null)} initial={adding}
        characters={data.characters} colors={colors} pending={add.isPending}
        onAdd={async (body) => {
          try {
            const res = await add.mutateAsync(body)
            setAdding(null)
            toast.success(t("rev.add.done"))
            setFilter("all")
            select(res.id)
            player.seek(body.start)
          } catch { /* shown by the mutation */ }
        }} />
      <ShortcutsDialog open={keysOpen} onOpenChange={setKeysOpen} />
    </>
  )

  // On a phone the picture stays at the top, and below it the list or the selected line takes the rest; there is
  // no timeline.
  if (mobile) {
    const ratio = project.video ? project.video.width / project.video.height : 16 / 9
    return (
      <div className="flex h-full flex-col">
        {pane === "list" && toolbar}
        <div className="shrink-0" style={{ height: `min(calc(100vw / ${ratio} + 60px), 42dvh)` }}>{viewer}</div>
        <div className="min-h-0 flex-1 border-t bg-panel">{pane === "list" ? list : inspector}</div>
        {extras}
      </div>
    )
  }

  return (
    <div className="flex h-full flex-col">
      {toolbar}

      <ResizablePanelGroup orientation="vertical" className="min-h-0 flex-1" id="hukikae-review-v"
        defaultLayout={hMain.defaultLayout} onLayoutChanged={hMain.onLayoutChanged}>
        <ResizablePanel id="top" minSize="30%">
          <ResizablePanelGroup orientation="horizontal" id="hukikae-review-h"
            defaultLayout={hTop.defaultLayout} onLayoutChanged={hTop.onLayoutChanged}>
            <ResizablePanel id="list" defaultSize="27%" minSize={260} maxSize="45%" className="bg-panel">
              {list}
            </ResizablePanel>
            <ResizableHandle />
            <ResizablePanel id="viewer" minSize="25%">
              {viewer}
            </ResizablePanel>
            <ResizableHandle />
            <ResizablePanel id="inspector" defaultSize={384} minSize={330} maxSize="45%" className="bg-panel">
              {inspector}
            </ResizablePanel>
          </ResizablePanelGroup>
        </ResizablePanel>
        <ResizableHandle />
        <ResizablePanel id="timeline" defaultSize={150} minSize={150} maxSize="60%">
          <Timeline project={name} lines={lines} characters={data.characters} colors={colors} cuts={data.cuts}
            duration={duration} time={player.time} playing={player.playing} follow={follow} selected={selected}
            timing={draft ? { start: draft.start, end: draft.end } : null}
            dubVersion={project.outputs.mix?.mtime} hasDub={Boolean(project.outputs.mix)}
            onSeek={(s) => player.seek(s)} onSelect={(id) => select(id)}
            onPlayLine={(id) => playLine(lines.find((l) => l.id === id))}
            onTiming={(start, end) => !busy && setDraft((d) => ({ ...d, start, end }))}
            onAddAt={(s) => !busy && addAt(s)} view={view} setView={setView} />
        </ResizablePanel>
      </ResizablePanelGroup>

      {extras}
    </div>
  )
}
