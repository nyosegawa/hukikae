import { useQuery } from "@tanstack/react-query"
import {
  ArrowLeft, AudioLines, ChevronDown, ChevronUp, CircleCheck, Clapperboard, Eye, EyeOff, Minus,
  MousePointerClick, Play, Plus, RotateCcw, Waves,
} from "lucide-react"
import { useEffect, useState, type ReactNode } from "react"
import { Link } from "react-router"
import { IssueIcon, issueReason, issueTitle, issueValue } from "@/components/app/issue"
import { SpeakerAvatar } from "@/components/app/speaker-avatar"
import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Empty, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Input } from "@/components/ui/input"
import { Kbd } from "@/components/ui/kbd"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Spinner } from "@/components/ui/spinner"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Textarea } from "@/components/ui/textarea"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { modKey } from "@/hooks/use-hotkeys"
import { api, enc } from "@/lib/api"
import { clock } from "@/lib/format"
import { useT } from "@/lib/i18n"
import { lineLength } from "@/lib/length"
import { displayName } from "@/lib/speakers"
import type { Character, Issue, Line, LinesData } from "@/lib/types"
import { cn } from "@/lib/utils"
import { addPhrase, changes, isDirty, lineMode, STYLE_PHRASES, type Draft } from "./model"
import { SuggestButton } from "./suggest"

const FAST = 1.3

export type InspectorTab = "line" | "acting" | "take" | "timing"

/** Everything about the selected line. Playing it, how it is voiced and what was flagged stay in view; the dub
 *  line, the direction, the take and the timing each have a tab. Text is edited as a draft and saved together;
 *  the speaker, the voicing mode, a new take and the checked state change at once. */
export function Inspector({ project, line, draft, setDraft, characters, colors, target, busy, saving,
  nextStart, onSave, onRevert, onEdit, onChecked, onPlayLine, onPlayOriginal, onPlayTake, onPrev, onNext, dubRef,
  tab, setTab, onBack }: {
  project: string
  line: Line | undefined
  draft: Draft | null
  setDraft: (f: (d: Draft) => Draft) => void
  characters: Character[]
  colors: Map<string, string>
  target: LinesData["target"]
  busy: boolean
  saving: boolean
  /** where the next line in the chapter starts, or the chapter ends */
  nextStart: number
  onSave: () => void
  onRevert: () => void
  onEdit: (e: { speaker_id?: string; mode?: "dub" | "original" | "mute"; retake?: boolean }) => void
  onChecked: (v: boolean) => void
  onPlayLine: () => void
  onPlayOriginal: () => void
  onPlayTake: () => void
  onPrev: () => void
  onNext: () => void
  dubRef: React.RefObject<HTMLTextAreaElement | null>
  tab: InspectorTab
  setTab: (t: InspectorTab) => void
  /** on a phone, where the list and the line take turns: back to the list */
  onBack?: () => void
}) {
  const t = useT()
  if (!line || !draft) {
    return (
      <Empty className="h-full">
        <EmptyHeader>
          <EmptyMedia variant="icon"><MousePointerClick /></EmptyMedia>
          <EmptyTitle>{t("rev.ins.none")}</EmptyTitle>
        </EmptyHeader>
      </Empty>
    )
  }
  const dirty = isDirty(line, draft)
  const mode = lineMode(line)
  const character = characters.find((c) => c.speaker_id === line.speaker_id)
  const name = displayName(character, line.speaker_id)
  // the tabs holding unsaved changes, marked so a change in a tab not in view is not forgotten
  const changed = changes(line, draft)
  const unsaved: Record<InspectorTab, boolean> = {
    line: "dub" in changed || "reading" in changed || "say" in changed,
    acting: "style" in changed,
    take: false,
    timing: "start" in changed || "end" in changed,
  }
  const timing = <Timing draft={draft} setDraft={setDraft} busy={busy} />

  return (
    <div className="flex h-full flex-col">
      {/* header */}
      <div className={cn("flex items-center gap-2 border-b py-2 pr-4", onBack ? "pl-1" : "pl-4")}>
        {onBack && (
          <Button variant="ghost" size="icon-sm" onClick={onBack} aria-label={t("rev.ins.back")}><ArrowLeft /></Button>
        )}
        <SpeakerAvatar project={project} sid={line.speaker_id} name={name} color={colors.get(line.speaker_id)} size={28} />
        <div className="min-w-0 flex-1">
          <Select value={line.speaker_id} disabled={busy} onValueChange={(v) => onEdit({ speaker_id: v })}>
            <SelectTrigger size="sm" className="-ml-2 h-6 max-w-full border-transparent px-2 text-sm font-bold shadow-none hover:bg-muted dark:bg-transparent"
              aria-label={t("rev.ins.speaker")}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {characters.map((c) => (
                <SelectItem key={c.speaker_id} value={c.speaker_id}>
                  <span className="size-2.5 rounded-[3px]" style={{ background: colors.get(c.speaker_id) }} />
                  {displayName(c)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
            <span className="tabular">{clock(draft.start)}–{clock(draft.end)}</span>
            {line.visible !== null && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <span className="inline-flex" aria-label={t(line.visible ? "rev.ins.onScreen" : "rev.ins.offScreen")}>
                    {line.visible ? <Eye className="size-3.5" /> : <EyeOff className="size-3.5" />}
                  </span>
                </TooltipTrigger>
                <TooltipContent>{t(line.visible ? "rev.ins.onScreen" : "rev.ins.offScreen")}</TooltipContent>
              </Tooltip>
            )}
            {line.jobs.length > 0 && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <Link to={`/p/${enc(project)}/lipsync?line=${line.id}`}
                    className="tabular inline-flex items-center gap-0.5 hover:text-foreground"
                    aria-label={t("rev.ins.lipsyncShots", { n: line.jobs.length })}>
                    <Clapperboard className="size-3.5" />{line.jobs.length}
                  </Link>
                </TooltipTrigger>
                <TooltipContent>{t("rev.ins.lipsyncShots", { n: line.jobs.length })}</TooltipContent>
              </Tooltip>
            )}
          </div>
        </div>
        <Tooltip>
          <TooltipTrigger asChild>
            <Button variant="ghost" size="icon-sm" onClick={onPrev} aria-label={t("rev.player.prev")}><ChevronUp /></Button>
          </TooltipTrigger>
          <TooltipContent>{t("rev.player.prev")} <Kbd>↑</Kbd></TooltipContent>
        </Tooltip>
        <Tooltip>
          <TooltipTrigger asChild>
            <Button variant="ghost" size="icon-sm" onClick={onNext} aria-label={t("rev.player.next")}><ChevronDown /></Button>
          </TooltipTrigger>
          <TooltipContent>{t("rev.player.next")} <Kbd>↓</Kbd></TooltipContent>
        </Tooltip>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto scrollbar-thin">
        {/* listen, and how the line is voiced */}
        <div className="flex flex-col gap-2 px-4 pt-3 pb-2.5">
          <div className="flex gap-1.5">
            <Button size="sm" className="flex-1" onClick={onPlayLine}>
              <Play className="fill-current" />{t("rev.ins.playLine")}<Kbd className="ml-auto bg-white/15 text-current">↵</Kbd>
            </Button>
            <Button size="sm" variant="outline" className="flex-1" onClick={onPlayOriginal}>
              <Waves />{t("rev.ins.playOriginal")}<Kbd className="ml-auto">O</Kbd>
            </Button>
          </div>
          <div className="flex items-center gap-2">
            <span className="w-8 shrink-0 text-xs font-bold text-muted-foreground" aria-hidden>{t("rev.ins.mode")}</span>
            <div role="radiogroup" aria-label={t("rev.ins.mode")} className="grid flex-1 grid-cols-3 gap-0.5 rounded-lg bg-sunken p-0.5">
              {(["dub", "original", "mute"] as const).map((m) => (
                <button key={m} role="radio" aria-checked={mode === m} disabled={busy}
                  onClick={() => mode !== m && onEdit({ mode: m })}
                  className={cn("h-6 rounded-md text-[11.5px] font-bold transition-colors disabled:opacity-50",
                    mode === m ? "bg-panel text-foreground shadow-xs" : "text-muted-foreground hover:text-foreground")}>
                  {t(`rev.mode.${m}`)}
                </button>
              ))}
            </div>
          </div>
        </div>

        {line.issues.length > 0 && (
          <ul className="flex flex-col gap-1 border-t border-border/70 px-4 py-2.5" aria-label={t("rev.ins.issues")}>
            {line.issues.map((i, k) => <IssueRow key={k} issue={i} />)}
          </ul>
        )}

        {mode === "dub" ? (
          <Tabs value={tab} onValueChange={(v) => setTab(v as InspectorTab)} className="gap-0">
            <TabsList variant="line" className="sticky top-0 z-10 h-9 w-full gap-0 rounded-none border-y border-border/70 bg-panel px-2 py-0">
              {(["line", "acting", "take", "timing"] as const).map((k) => (
                <TabsTrigger key={k} value={k}
                  className="h-full rounded-none px-1 text-[12.5px] font-bold after:bg-brand group-data-horizontal/tabs:after:bottom-[-1px]">
                  {t(`rev.tab.${k}`)}
                  {unsaved[k] && <span className="size-1.5 rounded-full bg-brand" aria-label={t("rev.ins.unsaved")} />}
                </TabsTrigger>
              ))}
            </TabsList>
            {/* kept mounted, so what was typed or asked of Gemini in one tab stays while another is open */}
            <TabsContent value="line" forceMount className="data-[state=inactive]:hidden">
              <LineTab key={line.id} project={project} line={line} draft={draft} setDraft={setDraft} target={target}
                busy={busy} nextStart={nextStart} dubRef={dubRef} />
            </TabsContent>
            <TabsContent value="acting" forceMount className="data-[state=inactive]:hidden">
              <ActingTab line={line} draft={draft} setDraft={setDraft} busy={busy} />
            </TabsContent>
            <TabsContent value="take" forceMount className="data-[state=inactive]:hidden">
              <TakeTab line={line} busy={busy} onPlayTake={onPlayTake} onRetake={() => onEdit({ retake: true })} />
            </TabsContent>
            <TabsContent value="timing" forceMount className="px-4 py-3 data-[state=inactive]:hidden">
              {timing}
            </TabsContent>
          </Tabs>
        ) : (
          <section className="border-t border-border/70 px-4 py-3">
            <Label>{t("rev.ins.timing")}</Label>
            {timing}
          </section>
        )}
      </div>

      {/* footer */}
      <div className="flex items-center gap-2 border-t bg-panel px-3 py-2.5">
        {dirty ? (
          <>
            <span className="flex min-w-0 flex-1 items-center gap-1.5 text-xs font-bold">
              <span className="size-1.5 shrink-0 rounded-full bg-brand" />
              <span className="truncate">{t("rev.ins.unsaved")}</span>
            </span>
            <Button variant="ghost" size="sm" onClick={onRevert} disabled={saving}>{t("rev.ins.revert")}</Button>
            <Button size="sm" onClick={onSave} disabled={saving || busy}>
              {saving && <Spinner />}{t("common.save")}
              <Kbd className="bg-white/15 text-current">{modKey}↵</Kbd>
            </Button>
          </>
        ) : (
          <Button variant={line.checked ? "secondary" : "outline"} size="sm" className="flex-1"
            onClick={() => onChecked(!line.checked)}>
            <CircleCheck className={cn(line.checked && "text-good-ink")} />
            {line.checked ? t("rev.ins.checked") : t("rev.ins.markChecked")}
            <Kbd className="ml-auto">C</Kbd>
          </Button>
        )}
      </div>
    </div>
  )
}

/** One issue in a line or two: its title and the value it is about. Why it was raised shows on hover, and a
 *  Gemini note shows two lines until it is clicked. */
function IssueRow({ issue }: { issue: Issue }) {
  const t = useT()
  const [open, setOpen] = useState(false)
  const value = issueValue(t, issue)
  const reason = issueReason(t, issue)
  const note = issue.kind === "review" ? issue.detail : null
  const row = (
    <li className="flex gap-2 text-[12.5px] leading-snug">
      <IssueIcon issue={issue} className="mt-[3px]" />
      <div className="min-w-0">
        <p>
          <span className="font-bold">{issueTitle(t, issue)}</span>
          {value && <span className="ml-1.5 text-muted-foreground">{value}</span>}
        </p>
        {note && (
          <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open}
            className={cn("mt-0.5 cursor-pointer text-left text-muted-foreground", !open && "line-clamp-2")}>
            {note}
          </button>
        )}
      </div>
    </li>
  )
  if (!reason) return row
  return (
    <Tooltip>
      <TooltipTrigger asChild>{row}</TooltipTrigger>
      <TooltipContent className="max-w-64">{reason}</TooltipContent>
    </Tooltip>
  )
}

function Label({ children, actions }: { children: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-1 flex min-h-6 items-center gap-1">
      <h3 className="text-xs font-bold text-muted-foreground">{children}</h3>
      {actions && <div className="ml-auto flex items-center gap-0.5">{actions}</div>}
    </div>
  )
}

/** The original, the dub line, its reading and say fields, and how long it is against the time it has. Made anew
 *  for each line, so what was asked of Gemini for one line never carries over to the next. */
function LineTab({ project, line, draft, setDraft, target, busy, nextStart, dubRef }: {
  project: string
  line: Line
  draft: Draft
  setDraft: (f: (d: Draft) => Draft) => void
  target: LinesData["target"]
  busy: boolean
  nextStart: number
  dubRef: React.RefObject<HTMLTextAreaElement | null>
}) {
  const t = useT()
  const [touched, setTouched] = useState(false)
  const [asked, setAsked] = useState(0)
  const [sayOpen, setSayOpen] = useState(Boolean(line.say) || line.issues.some((i) => i.kind === "misread"))

  // A changed line gets a new reading from Gemini once typing stops, unless the reading was edited by hand.
  const wanted = draft.dub.trim()
  const auto = !touched && wanted !== line.dub && wanted.length > 0
  const [debounced, setDebounced] = useState(wanted)
  useEffect(() => {
    const id = setTimeout(() => setDebounced(wanted), 900)
    return () => clearTimeout(id)
  }, [wanted])
  const reading = useQuery({
    queryKey: ["reading", project, debounced, asked],
    queryFn: () => api.reading(project, debounced),
    enabled: !touched && ((auto && debounced === wanted) || asked > 0),
    staleTime: Infinity,
    retry: false,
  })
  useEffect(() => {
    if (reading.data && !touched && debounced === draft.dub.trim()) {
      setDraft((d) => ({ ...d, reading: reading.data.reading, readingOf: debounced }))
    }
  }, [reading.data]) // eslint-disable-line react-hooks/exhaustive-deps

  // the time a take may fill: up to just before the next line, as synth.py plans it (GAP, MIN_SLOT)
  const changedTiming = Math.abs(draft.start - line.start) > 0.0005 || Math.abs(draft.end - line.end) > 0.0005
  const budget = !changedTiming && line.take?.slot ? line.take.slot
    : Math.max(nextStart - 0.12 - draft.start, draft.end - draft.start, 0.4)
  const max = Math.max(1, Math.floor(budget * target.rate))
  const stale = auto && (reading.isFetching || debounced !== wanted)
  const n = lineLength(draft.reading || draft.dub, target.unit)
  const ratio = n / max
  const state = ratio <= 1 ? "ok" : ratio <= FAST ? "fast" : "long"
  const unit = t(`rev.unit.${target.unit}`)

  return (
    <div className="flex flex-col gap-2.5 px-4 py-3">
      <p className="text-[13px] leading-snug text-muted-foreground">
        <span className="mr-2 text-xs font-bold">{t("rev.ins.original")}</span>{line.transcript}
      </p>

      <div>
        <Label actions={
          <SuggestButton project={project} lineId={line.id} unit={target.unit} max={max} disabled={busy}
            onUse={(s) => {
              setTouched(true)
              // a wording that came without a reading keeps the old one only as the reading of the old text
              setDraft((d) => ({ ...d, dub: s.dub, reading: s.reading || d.reading,
                readingOf: s.reading ? s.dub.trim() : d.readingOf ?? d.dub.trim(), style: s.style || d.style }))
            }} />
        }>
          {t("rev.ins.dub")}
        </Label>
        <Textarea ref={dubRef} value={draft.dub} disabled={busy} rows={2}
          onChange={(e) => {
            const dub = e.target.value
            // back to the line's own text, a reading made for other text gives way to the line's reading
            setDraft((d) => (dub.trim() === line.dub && d.readingOf !== null && d.readingOf !== line.dub
              ? { ...d, dub, reading: line.reading, readingOf: line.dub } : { ...d, dub }))
          }}
          className="min-h-14 resize-none text-[16px] leading-relaxed font-medium md:text-[16px]" />
        <div className="mt-1.5 flex items-center gap-2 text-[11px]">
          {state !== "ok" && (
            <span className={cn("shrink-0 font-bold", state === "fast" ? "text-warn-ink" : "text-bad")}>
              {t(state === "fast" ? "rev.ins.lengthFast" : "rev.ins.lengthLong")}
            </span>
          )}
          <Meter ratio={ratio} state={state} />
          <span className="tabular shrink-0 text-muted-foreground">{t("rev.ins.lengthOf", { n, max, unit })}</span>
        </div>
      </div>

      <div className="flex items-center gap-1.5">
        <span className="w-8 shrink-0 text-xs font-bold text-muted-foreground">{t("rev.ins.reading")}</span>
        <Input value={draft.reading} disabled={busy} aria-label={t("rev.ins.reading")} onChange={(e) => {
          setTouched(true)
          setDraft((d) => ({ ...d, reading: e.target.value, readingOf: null }))
        }} className={cn("h-7 text-[13px] text-muted-foreground md:text-[13px]", stale && "opacity-50")} />
        {stale ? (
          <Spinner className="size-3.5 shrink-0 text-muted-foreground" aria-label={t("rev.ins.readingBusy")} />
        ) : (
          <Tooltip>
            <TooltipTrigger asChild>
              <Button variant="ghost" size="icon-xs" disabled={busy || reading.isFetching} aria-label={t("rev.ins.readingAgain")}
                onClick={() => {
                  setTouched(false)
                  setDebounced(draft.dub.trim())
                  setAsked((a) => a + 1)
                }}>
                <RotateCcw />
              </Button>
            </TooltipTrigger>
            <TooltipContent>{t("rev.ins.readingAgain")}</TooltipContent>
          </Tooltip>
        )}
      </div>

      <Collapsible open={sayOpen} onOpenChange={setSayOpen}>
        <CollapsibleTrigger className="flex w-full items-center gap-1 text-left">
          <span className="shrink-0 text-xs font-bold text-muted-foreground">{t("rev.ins.say")}</span>
          {draft.say && !sayOpen && <span className="ml-1 truncate text-xs">{draft.say}</span>}
          <ChevronDown className={cn("ml-auto size-4 shrink-0 text-muted-foreground transition-transform", sayOpen && "rotate-180")} />
        </CollapsibleTrigger>
        <CollapsibleContent>
          <div className="mt-1.5 flex gap-1.5">
            <Input value={draft.say} disabled={busy} placeholder={t("rev.ins.sayPlaceholder")} aria-label={t("rev.ins.say")}
              onChange={(e) => setDraft((d) => ({ ...d, say: e.target.value }))} className="h-7 text-[13px] md:text-[13px]" />
            <Button variant="outline" size="sm" className="h-7" disabled={busy || !draft.reading}
              onClick={() => setDraft((d) => ({ ...d, say: d.reading }))}>
              {t("rev.ins.sayFromReading")}
            </Button>
          </div>
        </CollapsibleContent>
      </Collapsible>
    </div>
  )
}

/** The direction the voice is given, with quick changes to it, above how the original was acted. */
function ActingTab({ line, draft, setDraft, busy }: {
  line: Line; draft: Draft; setDraft: (f: (d: Draft) => Draft) => void; busy: boolean
}) {
  const t = useT()
  return (
    <div className="flex flex-col gap-2.5 px-4 py-3">
      <div>
        <Label>{t("rev.ins.style")}</Label>
        <Textarea value={draft.style} disabled={busy} rows={3}
          onChange={(e) => setDraft((d) => ({ ...d, style: e.target.value }))}
          className="min-h-12 resize-none text-[13px] leading-relaxed md:text-[13px]" />
        <div className="mt-1.5 flex flex-wrap gap-1">
          {(["softer", "louder", "faster", "slower"] as const).map((k) => {
            const opposite = { softer: "louder", louder: "softer", faster: "slower", slower: "faster" }[k]
            const on = draft.style.includes(STYLE_PHRASES[k])
            return (
              <button key={k} disabled={busy}
                onClick={() => setDraft((d) => {
                  const without = (s: string, p: string) => s.replace(` ${p}`, "").replace(p, "").trim()
                  if (on) return { ...d, style: without(d.style, STYLE_PHRASES[k]) }
                  return { ...d, style: addPhrase(without(d.style, STYLE_PHRASES[opposite as keyof typeof STYLE_PHRASES]), STYLE_PHRASES[k]) }
                })}
                className={cn("h-6 rounded-full border px-2.5 text-[11px] font-bold transition-colors disabled:opacity-50",
                  on ? "border-brand/40 bg-brand-soft text-brand" : "text-muted-foreground hover:bg-muted hover:text-foreground")}>
                {t(`rev.style.${k}`)}
              </button>
            )
          })}
        </div>
      </div>
      {(line.emotion || line.delivery) && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
          {line.emotion && <><dt className="font-bold text-muted-foreground">{t("rev.ins.emotion")}</dt><dd>{line.emotion}</dd></>}
          {line.delivery && <><dt className="font-bold text-muted-foreground">{t("rev.ins.delivery")}</dt><dd>{line.delivery}</dd></>}
        </dl>
      )}
    </div>
  )
}

function Meter({ ratio, state }: { ratio: number; state: "ok" | "fast" | "long" }) {
  // the bar covers up to 1.5 times the budget; the tick marks where the budget ends
  const w = Math.min(1, ratio / 1.5) * 100
  return (
    <div className="relative h-1.5 min-w-12 flex-1 rounded-full bg-muted">
      <div className={cn("h-full rounded-full transition-[width]",
        state === "ok" ? "bg-good" : state === "fast" ? "bg-warn" : "bg-bad")} style={{ width: `${w}%` }} />
      <span className="absolute top-1/2 h-3 w-0.5 -translate-y-1/2 rounded-full bg-foreground/50" style={{ left: `${100 / 1.5}%` }} />
    </div>
  )
}

function Timing({ draft, setDraft, busy }: {
  draft: Draft; setDraft: (f: (d: Draft) => Draft) => void; busy: boolean
}) {
  const t = useT()
  const nudge = (k: "start" | "end", by: number) => setDraft((d) => {
    const v = Math.max(0, Math.round((d[k] + by) * 1000) / 1000)
    if (k === "start" && v > d.end - 0.2) return d
    if (k === "end" && v < d.start + 0.2) return d
    return { ...d, [k]: v }
  })
  const row = (k: "start" | "end") => (
    <div className="flex items-center gap-1">
      <span className="w-9 text-xs font-bold text-muted-foreground">{t(`rev.ins.${k}`)}</span>
      <Tooltip>
        <TooltipTrigger asChild>
          <Button variant="outline" size="icon-xs" disabled={busy} onClick={() => nudge(k, -0.1)} aria-label={t("rev.ins.earlier")}><Minus /></Button>
        </TooltipTrigger>
        <TooltipContent>{t("rev.ins.earlier")}</TooltipContent>
      </Tooltip>
      <span className="tabular w-16 text-center text-[13px] font-medium">{clock(draft[k], 2)}</span>
      <Tooltip>
        <TooltipTrigger asChild>
          <Button variant="outline" size="icon-xs" disabled={busy} onClick={() => nudge(k, 0.1)} aria-label={t("rev.ins.later")}><Plus /></Button>
        </TooltipTrigger>
        <TooltipContent>{t("rev.ins.later")}</TooltipContent>
      </Tooltip>
    </div>
  )
  return (
    <div className="flex items-end justify-between gap-2">
      <div className="flex flex-col gap-1.5">
        {row("start")}
        {row("end")}
      </div>
      <div className="text-right">
        <p className="text-[11px] font-bold text-muted-foreground">{t("rev.ins.duration")}</p>
        <p className="tabular text-[15px] font-bold">{t("common.sec", { v: (draft.end - draft.start).toFixed(2) })}</p>
      </div>
    </div>
  )
}

/** The take: how it fits its slot, what was given to the voice when that differs from the line, and the readings
 *  tried before it. */
function TakeTab({ line, busy, onPlayTake, onRetake }: {
  line: Line; busy: boolean; onPlayTake: () => void; onRetake: () => void
}) {
  const t = useT()
  const take = line.take
  return (
    <div className="flex flex-col gap-2 px-4 py-3">
      <div className="flex items-center gap-2.5">
        {take ? (
          <>
            <Tooltip>
              <TooltipTrigger asChild>
                <Button variant="outline" size="icon-sm" className="rounded-full" onClick={onPlayTake} aria-label={t("rev.ins.takePlay")}>
                  <AudioLines />
                </Button>
              </TooltipTrigger>
              <TooltipContent>{t("rev.ins.takePlay")} <Kbd>P</Kbd></TooltipContent>
            </Tooltip>
            <p className="tabular min-w-0 flex-1 text-[12.5px] leading-snug font-medium">
              {t("rev.ins.takeFit", { dur: take.final_dur.toFixed(2), slot: take.slot.toFixed(2) })}
              {take.stretch && Math.abs(take.stretch - 1) > 0.01 && (
                <span className="ml-2 whitespace-nowrap text-muted-foreground">{t("rev.ins.takeSpeed", { v: take.stretch.toFixed(2) })}</span>
              )}
            </p>
          </>
        ) : (
          <p className="flex-1 text-[13px] text-muted-foreground">{t("rev.ins.takeNone")}</p>
        )}
        <Button variant="ghost" size="xs" disabled={busy} onClick={onRetake}><RotateCcw />{t("rev.ins.retake")}</Button>
      </div>
      {take && line.edited && (
        <p className="rounded-md bg-brand-soft px-2.5 py-1.5 text-xs font-medium">
          {take.text === line.dub ? t("rev.ins.retakeQueued") : t("rev.ins.takeOld")}
        </p>
      )}
      {take?.said && take.said !== take.text && <p className="truncate text-xs text-muted-foreground">“{take.said}”</p>}
      {take?.attempts && take.attempts.length > 1 && (
        <div>
          <Label>{t("rev.ins.attempts")}</Label>
          <ol className="flex flex-col gap-1">
            {take.attempts.map((a, i) => (
              <li key={i} className="flex items-baseline gap-2 text-xs">
                <span className="w-20 shrink-0 font-bold text-muted-foreground">{t(`rev.attempt.${a.style}`)}</span>
                <span className="min-w-0 flex-1 truncate">{a.text}</span>
                <span className="tabular shrink-0 text-muted-foreground">{t("common.sec", { v: a.dur.toFixed(2) })}</span>
              </li>
            ))}
          </ol>
        </div>
      )}
    </div>
  )
}
