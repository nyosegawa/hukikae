import { Search, TriangleAlert, Users, X } from "lucide-react"
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react"
import { useSearchParams } from "react-router"
import { toast } from "sonner"
import { ApplyBar } from "@/components/app/apply-bar"
import { SpeakerAvatar } from "@/components/app/speaker-avatar"
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Button } from "@/components/ui/button"
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { useIsMobile } from "@/hooks/use-mobile"
import { isBusy, useLines, useVoices } from "@/lib/api"
import { useT } from "@/lib/i18n"
import { displayName, speakerColors } from "@/lib/speakers"
import type { Character, Voice } from "@/lib/types"
import { cn } from "@/lib/utils"
import { CharacterDetail, Notice, type Draft } from "./cast/character-detail"
import { PlayerProvider, usePlayer } from "./cast/player"
import { sampleText, useEditCharacter, voiceName, voiceUsage, type CharacterEdit } from "./cast/util"
import { VoicePicker } from "./cast/voice-picker"
import { useProjectContext } from "./project-layout"

/** The cast: every character on the left, the chosen one on the right with its voice and acting. */
export function CastPage() {
  return (
    <PlayerProvider>
      <Cast />
    </PlayerProvider>
  )
}

function Cast() {
  const t = useT()
  const { project, name } = useProjectContext()
  const { data, isLoading, error } = useLines(name)
  const voiceList = useVoices(name, project.languages?.target)
  const { stop } = usePlayer()
  const edit = useEditCharacter(name)
  const busy = isBusy(project)
  const [params, setParams] = useSearchParams()
  // On a phone the list and the chosen character take turns, and choosing one is a step the back button undoes.
  const mobile = useIsMobile()
  const chosen = params.get("c")
  const [query, setQuery] = useState("")
  const [drafts, setDrafts] = useState<Record<string, Draft>>({})
  const [picker, setPicker] = useState(false)
  const [confirm, setConfirm] = useState<{ sid: string; voice: string } | null>(null)
  const detail = useRef<HTMLDivElement>(null)
  const rows = useRef(new Map<string, HTMLButtonElement>())

  const characters = useMemo(() => data?.characters ?? [], [data])
  const colors = useMemo(() => speakerColors(characters), [characters])
  const voices = useMemo(() => new Map((voiceList.data ?? []).map((v) => [v.id, v] as const)), [voiceList.data])
  const usage = useMemo(() => voiceUsage(characters), [characters])
  const selected = characters.find((c) => c.speaker_id === params.get("c")) ?? characters[0]
  const sid = selected?.speaker_id

  const q = query.trim().toLowerCase()
  const shown = characters.filter((c) => !q || [c.name, c.speaker_id, voiceName(voices, c.voice)]
    .some((s) => s?.toLowerCase().includes(q)))

  useEffect(() => {
    detail.current?.scrollTo({ top: 0 })
  }, [sid])

  const select = (next: string, focus = false) => {
    setParams((p) => {
      p.set("c", next)
      return p
    }, { replace: !mobile })
    if (focus) rows.current.get(next)?.focus()
  }

  const onListKey = (e: KeyboardEvent) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return
    e.preventDefault()
    // From the focused row, not the selection, so keys pressed faster than the screen redraws still step one by one.
    const focused = shown.findIndex((c) => rows.current.get(c.speaker_id) === e.target)
    const i = focused >= 0 ? focused : shown.findIndex((c) => c.speaker_id === sid)
    const next = shown[Math.min(shown.length - 1, Math.max(0, i + (e.key === "ArrowDown" ? 1 : -1)))]
    if (next) select(next.speaker_id, true)
  }

  if (isLoading) {
    return <div className="grid h-full place-items-center"><Spinner className="size-5 text-muted-foreground" /></div>
  }
  if (error || !data) {
    return (
      <Empty className="h-full">
        <EmptyHeader>
          <EmptyTitle>{t("common.error")}</EmptyTitle>
          <EmptyDescription>{error?.message}</EmptyDescription>
        </EmptyHeader>
      </Empty>
    )
  }

  const target = confirm ? characters.find((c) => c.speaker_id === confirm.sid) : undefined
  const sharedAfter = confirm ? (usage.get(confirm.voice) ?? []).filter((o) => o.speaker_id !== confirm.sid) : []
  const text = selected ? sampleText(data.lines, selected.speaker_id, project.languages?.target) : ""

  /** Saves every character's persona and direction drafts, as their own Save does; true when all were saved. */
  const saveAll = async () => {
    const results = await Promise.all(Object.entries(drafts).map(async ([id, d]) => {
      const c = characters.find((x) => x.speaker_id === id)
      if (!c) return true
      const body: CharacterEdit = {}
      if (d.persona.trim() !== (c.dub_persona ?? "").trim()) body.dub_persona = d.persona
      if (d.style.trim() !== (c.base_style ?? "").trim()) body.base_style = d.style
      if (!Object.keys(body).length) return true
      try {
        await edit.mutateAsync({ sid: id, body })
      } catch {
        return false // the mutation shows the error
      }
      setDrafts((s) => Object.fromEntries(Object.entries(s).filter(([k]) => k !== id)))
      return true
    }))
    return results.every(Boolean)
  }

  const applyVoice = () => {
    if (!confirm) return
    edit.mutate({ sid: confirm.sid, body: { voice: confirm.voice } }, {
      onSuccess: () => {
        stop()
        setPicker(false)
        toast.success(t("cast.voiceChanged"))
      },
    })
  }

  return (
    <div className="flex h-full flex-col">
      {characters.length === 0 ? (
        <Empty className="min-h-0 flex-1">
          <EmptyHeader>
            <EmptyMedia variant="icon"><Users /></EmptyMedia>
            <EmptyTitle>{t("cast.emptyTitle")}</EmptyTitle>
          </EmptyHeader>
        </Empty>
      ) : (
        <div className="flex min-h-0 flex-1">
          <aside className={cn("flex shrink-0 flex-col bg-panel/50",
            mobile ? (chosen ? "hidden" : "w-full") : "w-[296px] border-r")}>
            <div className="space-y-3 border-b px-4 pt-5 pb-3.5">
              <div className="flex items-baseline justify-between gap-2">
                <h1 className="text-lg font-extrabold tracking-tight">{t("cast.title")}</h1>
                <span className="tabular text-xs text-muted-foreground">{t("cast.count", { n: characters.length })}</span>
              </div>
              <div className="relative">
                <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground" />
                <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("cast.search")}
                  aria-label={t("cast.search")} className="h-8 bg-panel pr-8 pl-8 text-[13px]" />
                {query && (
                  <Button variant="ghost" size="icon-xs" onClick={() => setQuery("")} aria-label={t("cast.clearSearch")}
                    className="absolute top-1/2 right-1 -translate-y-1/2 text-muted-foreground">
                    <X />
                  </Button>
                )}
              </div>
            </div>
            <nav className="min-h-0 flex-1 space-y-0.5 overflow-y-auto p-2 scrollbar-thin" aria-label={t("cast.title")}
              onKeyDown={onListKey}>
              {shown.map((c) => (
                <CharacterRow key={c.speaker_id} project={name} c={c} color={colors.get(c.speaker_id)}
                  voices={voices} shared={(usage.get(c.voice ?? "")?.length ?? 0) > 1}
                  draft={Boolean(drafts[c.speaker_id])} active={c.speaker_id === sid}
                  onSelect={() => select(c.speaker_id)}
                  buttonRef={(el) => {
                    if (el) rows.current.set(c.speaker_id, el)
                    else rows.current.delete(c.speaker_id)
                  }} />
              ))}
              {shown.length === 0 && (
                <p className="px-3 py-8 text-center text-[13px] text-muted-foreground">{t("cast.noMatch")}</p>
              )}
            </nav>
          </aside>
          <div ref={detail} className={cn("min-w-0 flex-1 overflow-y-auto scrollbar-thin", mobile && !chosen && "hidden")}>
            {selected && (
              <CharacterDetail key={selected.speaker_id} project={name} c={selected}
                color={colors.get(selected.speaker_id)} voices={voices} usage={usage} text={text}
                draft={drafts[selected.speaker_id]} busy={busy}
                onDraft={(d) => setDrafts(({ [selected.speaker_id]: _, ...rest }) => (d ? { ...rest, [selected.speaker_id]: d } : rest))}
                onChooseVoice={(voice) => setConfirm({ sid: selected.speaker_id, voice })}
                onOpenPicker={() => setPicker(true)}
                onBack={mobile ? () => setParams((p) => {
                  p.delete("c")
                  return p
                }) : undefined} />
            )}
          </div>
        </div>
      )}

      {selected && (
        <VoicePicker key={selected.speaker_id} open={picker} onOpenChange={setPicker} project={name} c={selected}
          voices={voiceList.data ?? []} usage={usage} colors={colors} text={text} disabled={busy}
          style={drafts[selected.speaker_id]?.style ?? selected.base_style ?? ""}
          onChoose={(voice) => setConfirm({ sid: selected.speaker_id, voice })} />
      )}

      <AlertDialog open={Boolean(confirm)} onOpenChange={(open) => !open && setConfirm(null)}>
        <AlertDialogContent className="data-[size=default]:sm:max-w-md">
          <AlertDialogHeader>
            <AlertDialogTitle>{t("cast.confirmVoiceTitle", { name: displayName(target) })}</AlertDialogTitle>
            <AlertDialogDescription>
              {t("cast.confirmVoiceBody", { voice: voiceName(voices, confirm?.voice), n: target?.lines ?? 0 })}
            </AlertDialogDescription>
          </AlertDialogHeader>
          {sharedAfter.length > 0 && (
            <Notice icon={TriangleAlert} tone="warn">
              {t("cast.sharedWith", { names: sharedAfter.map((o) => displayName(o)).join(", ") })}
            </Notice>
          )}
          <AlertDialogFooter>
            <AlertDialogCancel>{t("common.cancel")}</AlertDialogCancel>
            <AlertDialogAction onClick={applyVoice}>{t("cast.confirmVoiceOk")}</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <ApplyBar project={project} beforeRun={saveAll} />
    </div>
  )
}

function CharacterRow({ project, c, color, voices, shared, draft, active, onSelect, buttonRef }: {
  project: string
  c: Character
  color?: string
  voices: Map<string, Voice>
  shared: boolean
  draft: boolean
  active: boolean
  onSelect: () => void
  buttonRef: (el: HTMLButtonElement | null) => void
}) {
  const t = useT()
  const name = displayName(c)
  return (
    <button ref={buttonRef} type="button" onClick={onSelect} aria-current={active ? "true" : undefined}
      className={cn("relative flex w-full items-center gap-3 rounded-lg py-2 pr-2.5 pl-3 text-left transition-colors outline-none",
        "hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring/50",
        active && "bg-muted hover:bg-muted")}>
      {active && <span aria-hidden className="absolute top-2.5 bottom-2.5 left-0 w-[3px] rounded-full" style={{ background: color }} />}
      <SpeakerAvatar project={project} sid={c.speaker_id} name={name} color={color} size={32} />
      <span className="min-w-0 flex-1">
        <span className="flex items-center gap-1.5">
          <span className="truncate text-[13px] font-bold">{name}</span>
          {draft && (
            <Tooltip>
              <TooltipTrigger asChild>
                <span className="size-1.5 shrink-0 rounded-full bg-brand" aria-label={t("cast.unsaved")} />
              </TooltipTrigger>
              <TooltipContent>{t("cast.unsaved")}</TooltipContent>
            </Tooltip>
          )}
        </span>
        <span className={cn("mt-0.5 flex items-center gap-1 truncate text-xs", c.voice ? "text-muted-foreground" : "text-warn-ink")}>
          {(!c.voice || shared) && <TriangleAlert className="size-3 shrink-0 text-warn-ink" />}
          <span className="truncate">{c.voice ? voiceName(voices, c.voice) : t("cast.noVoice")}</span>
          {c.voice && shared && <span className="shrink-0 text-warn-ink">· {t("cast.sharedShort")}</span>}
        </span>
      </span>
      <span className="tabular shrink-0 self-start pt-0.5 text-xs text-muted-foreground">{t("common.lines", { n: c.lines })}</span>
    </button>
  )
}
