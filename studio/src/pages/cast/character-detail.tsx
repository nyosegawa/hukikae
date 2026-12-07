import { ArrowLeft, Check, Info, Library, Pencil, Replace, RotateCcw, TriangleAlert, type LucideIcon } from "lucide-react"
import { useEffect, useRef, useState, type ReactNode } from "react"
import { toast } from "sonner"
import { Section } from "@/components/app/page"
import { SpeakerAvatar } from "@/components/app/speaker-avatar"
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import { Textarea } from "@/components/ui/textarea"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { useT } from "@/lib/i18n"
import { displayName } from "@/lib/speakers"
import type { Character, Voice } from "@/lib/types"
import { cn } from "@/lib/utils"
import { PlayButton } from "./player"
import { asGender, asPitch, castingUrl, sampleSource, useEditCharacter, voiceName } from "./util"

export interface Draft { persona: string; style: string }

/** One character: who they are, the voice that dubs them next to the original, and how they are acted. */
export function CharacterDetail({ project, c, color, voices, usage, text, draft, onDraft, onChooseVoice, onOpenPicker,
  busy, onBack }: {
  project: string
  c: Character
  color?: string
  voices: Map<string, Voice>
  usage: Map<string, Character[]>
  text: string
  draft?: Draft
  onDraft: (d: Draft | undefined) => void
  onChooseVoice: (voice: string) => void
  onOpenPicker: () => void
  busy: boolean
  /** on a phone, where the list and the character take turns: back to the list */
  onBack?: () => void
}) {
  const t = useT()
  const edit = useEditCharacter(project)
  const sid = c.speaker_id
  const name = displayName(c)
  const gender = asGender(c.gender)
  const saved = { persona: c.dub_persona ?? "", style: c.base_style ?? "" }
  const persona = draft?.persona ?? saved.persona
  const style = draft?.style ?? saved.style
  const voice = c.voice ? voices.get(c.voice) : undefined
  const others = (c.voice ? usage.get(c.voice) ?? [] : []).filter((o) => o.speaker_id !== sid)
  const voiceGender = asGender(voice?.gender)
  const mismatch = gender && voiceGender && gender !== "neutral" && voiceGender !== "neutral" && gender !== voiceGender
  const original = castingUrl(project, c, "original")
  const candidates = [...new Set([...(c.voice_candidates ?? []), ...c.samples.voices])]
  const reason = c.casting_reason === "chosen by hand" ? t("cast.reasonByHand")
    : c.casting_reason === "only candidate that synthesized" ? t("cast.reasonOnly") : c.casting_reason

  const setField = (field: keyof Draft, value: string) => {
    const next = { persona, style, [field]: value }
    onDraft(next.persona === saved.persona && next.style === saved.style ? undefined : next)
  }
  const styleChanged = style.trim() !== saved.style.trim()
  const dirty = persona.trim() !== saved.persona.trim() || styleChanged
  const [confirmStyle, setConfirmStyle] = useState(false)

  const save = () => {
    const body: { dub_persona?: string; base_style?: string } = {}
    if (persona.trim() !== saved.persona.trim()) body.dub_persona = persona
    if (styleChanged) body.base_style = style
    edit.mutate({ sid, body }, {
      onSuccess: () => {
        onDraft(undefined)
        toast.success(t("cast.saved"))
      },
    })
  }

  return (
    <div className="mx-auto w-full max-w-3xl px-4 pt-3 pb-16 md:px-8 md:pt-8">
      {onBack && (
        <Button variant="ghost" size="sm" onClick={onBack} className="mb-3 -ml-2 text-muted-foreground">
          <ArrowLeft />{t("cast.title")}
        </Button>
      )}
      {busy && <Notice icon={Info} tone="info" className="mb-6">{t("cast.busy")}</Notice>}

      <header className="mb-9 flex items-start gap-4 md:gap-5">
        <SpeakerAvatar project={project} sid={sid} name={name} color={color} size={onBack ? 56 : 72}
          className="text-xl ring-[3px] ring-offset-2" />
        <div className="min-w-0 flex-1 pt-1">
          <NameEditor value={c.name ?? ""} placeholder={sid} disabled={busy}
            onSave={(next) => edit.mutate({ sid, body: { name: next } }, { onSuccess: () => toast.success(t("cast.renamed")) })} />
          <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-muted-foreground">
            <Tooltip>
              <TooltipTrigger asChild>
                <code className="rounded-md bg-muted px-1.5 py-px font-mono text-xs text-foreground/75">{sid}</code>
              </TooltipTrigger>
              <TooltipContent>{t("cast.speakerId")}</TooltipContent>
            </Tooltip>
            {gender && <><Dot /><span>{t(`cast.gender.${gender}`)}</span></>}
            {c.age_range && <><Dot /><span className="tabular">{t("cast.age", { v: c.age_range })}</span></>}
            <Dot /><span className="tabular">{t("common.lines", { n: c.lines })}</span>
          </div>
          {c.personality && <p className="mt-3 text-[13px] leading-relaxed text-muted-foreground">{c.personality}</p>}
        </div>
      </header>

      <Section title={t("cast.voice")}>
        <div className="grid overflow-hidden rounded-xl border bg-panel shadow-xs sm:grid-cols-2">
          <div className="p-4 max-sm:border-b sm:border-r">
            <CellLabel>{t("cast.original")}</CellLabel>
            <div className="mt-3 flex items-start gap-3">
              {original && <PlayButton id={`orig:${sid}`} source={original} label={t("cast.playOriginal")} size="icon" />}
              <div className="min-w-0 pt-0.5">
                {c.original_voice && <p className="text-[13px] leading-relaxed">{c.original_voice}</p>}
                {!original && <p className="mt-1 text-xs text-muted-foreground">{t("cast.noOriginal")}</p>}
              </div>
            </div>
          </div>
          <div className="p-4">
            <div className="flex items-center justify-between gap-2">
              <CellLabel>{t("cast.dub")}</CellLabel>
              <Button size="xs" variant="outline" onClick={onOpenPicker} disabled={busy} className="-my-1">
                <Replace />{c.voice ? t("cast.change") : t("cast.choose")}
              </Button>
            </div>
            {c.voice ? (
              <div className="mt-3 flex items-start gap-3">
                <PlayButton id={`cur:${sid}:${c.voice}`} label={t("cast.playVoice")} size="icon"
                  source={castingUrl(project, c, c.voice) ?? sampleSource(project, c.voice, text, saved.style)} />
                <div className="min-w-0 pt-0.5">
                  <div className="text-[14px] font-bold">{voiceName(voices, c.voice)}</div>
                  <VoiceMeta voice={voice} className="mt-0.5" />
                  {voice?.description && (
                    <p className="mt-1.5 text-xs leading-relaxed text-muted-foreground" lang="en">{voice.description}</p>
                  )}
                </div>
              </div>
            ) : (
              <p className="mt-3 text-[13px] leading-relaxed text-muted-foreground">{t("cast.noVoiceInfo")}</p>
            )}
          </div>
        </div>

        {(others.length > 0 || mismatch) && (
          <div className="mt-3 space-y-2">
            {others.length > 0 && (
              <Notice icon={TriangleAlert} tone="warn">
                {t("cast.sharedWith", { names: others.map((o) => displayName(o)).join(", ") })}
              </Notice>
            )}
            {mismatch && (
              <Notice icon={Info} tone="info">
                {t("cast.genderMismatch", {
                  voice: t(`cast.gender.${voiceGender}`).toLowerCase(),
                  character: t(`cast.gender.${gender}`).toLowerCase(),
                })}
              </Notice>
            )}
          </div>
        )}

        {reason && (
          <div className="mt-3 rounded-xl bg-sunken px-4 py-3">
            <CellLabel>{t("cast.reason")}</CellLabel>
            <p className="mt-1 text-[13px] leading-relaxed">{reason}</p>
          </div>
        )}
      </Section>

      <Section title={t("cast.candidates")}>
        <div className="overflow-hidden rounded-xl border bg-panel shadow-xs">
          <ul className="divide-y">
            {candidates.map((id) => {
              const v = voices.get(id)
              const current = id === c.voice
              const users = (usage.get(id) ?? []).filter((o) => o.speaker_id !== sid)
              return (
                <li key={id} className={cn("flex items-center gap-3 px-4 py-2.5", current && "bg-brand-soft")}>
                  <PlayButton id={`cand:${sid}:${id}`} label={t("cast.playVoice")}
                    source={castingUrl(project, c, id) ?? sampleSource(project, id, text, saved.style)} />
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-[13px] font-bold">{voiceName(voices, id)}</div>
                    <VoiceMeta voice={v} />
                    {users.length > 0 && (
                      <div className="mt-0.5 flex items-center gap-1.5 text-xs text-warn-ink">
                        <TriangleAlert className="size-3.5 shrink-0" />
                        <span className="truncate">{t("cast.pickerUsedBy", { name: users.map((o) => displayName(o)).join(", ") })}</span>
                      </div>
                    )}
                  </div>
                  {current ? (
                    <span className="flex shrink-0 items-center gap-1 px-2 text-xs font-bold text-brand">
                      <Check className="size-3.5" />{t("cast.current")}
                    </span>
                  ) : (
                    <Button size="xs" variant="outline" className="shrink-0" disabled={busy} onClick={() => onChooseVoice(id)}>
                      {t("cast.useVoice")}
                    </Button>
                  )}
                </li>
              )
            })}
          </ul>
          <div className={cn("bg-sunken/50 px-2 py-1.5", candidates.length > 0 && "border-t")}>
            <Button variant="ghost" size="sm" onClick={onOpenPicker} disabled={busy} className="text-muted-foreground">
              <Library />{t("cast.otherVoices")}
            </Button>
          </div>
        </div>
      </Section>

      <Section title={t("cast.acting")} className="mb-0">
        <div className="space-y-5 rounded-xl border bg-panel p-4 shadow-xs">
          <Field label={t("cast.persona")} htmlFor={`persona-${sid}`}>
            <Textarea id={`persona-${sid}`} value={persona} onChange={(e) => setField("persona", e.target.value)}
              disabled={busy} rows={3} className="min-h-0 text-[13px] leading-relaxed" />
          </Field>
          <Field label={t("cast.baseStyle")} htmlFor={`style-${sid}`}
            action={c.voice && (
              <PlayButton id={`style:${sid}`} label={t("cast.tryStyle")}
                source={sampleSource(project, c.voice, text, style)} />
            )}>
            <Textarea id={`style-${sid}`} lang="en" value={style} onChange={(e) => setField("style", e.target.value)}
              disabled={busy} rows={3} className="min-h-0 text-[13px] leading-relaxed" />
          </Field>
          <div className="-mx-4 -mb-4 flex min-h-12 items-center gap-3 rounded-b-xl border-t bg-sunken/50 px-4 py-2">
            {dirty && (
              <span className="flex min-w-0 items-center gap-2 text-xs text-muted-foreground">
                <span className="size-1.5 shrink-0 rounded-full bg-brand" aria-hidden />
                <span>{t("cast.unsaved")}</span>
              </span>
            )}
            <div className="ml-auto flex shrink-0 gap-2">
              <Button variant="ghost" size="sm" disabled={!dirty || edit.isPending} onClick={() => onDraft(undefined)}>
                <RotateCcw />{t("cast.revert")}
              </Button>
              <Button size="sm" disabled={!dirty || busy || edit.isPending}
                onClick={() => (styleChanged ? setConfirmStyle(true) : save())}>
                {edit.isPending && <Spinner />}{t("common.save")}
              </Button>
            </div>
          </div>
        </div>
      </Section>

      <AlertDialog open={confirmStyle} onOpenChange={setConfirmStyle}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t("cast.confirmStyleTitle")}</AlertDialogTitle>
            <AlertDialogDescription>{t("cast.confirmStyleBody", { name, n: c.lines })}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t("common.cancel")}</AlertDialogCancel>
            <AlertDialogAction onClick={save}>{t("cast.confirmStyleOk")}</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}

function NameEditor({ value, placeholder, disabled, onSave }: {
  value: string; placeholder: string; disabled?: boolean; onSave: (next: string) => void
}) {
  const t = useT()
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(value)
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (editing) input.current?.select()
  }, [editing])
  const start = () => {
    if (disabled) return
    setText(value)
    setEditing(true)
  }
  const finish = (keep: boolean) => {
    setEditing(false)
    const next = text.trim()
    if (keep && next && next !== value) onSave(next)
  }
  if (editing) {
    return (
      <Input ref={input} value={text} onChange={(e) => setText(e.target.value)} aria-label={t("cast.nameLabel")}
        onBlur={() => finish(true)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.nativeEvent.isComposing) finish(true)
          if (e.key === "Escape") {
            e.stopPropagation()
            finish(false)
          }
        }}
        className="-ml-2 h-9 max-w-md px-2 text-xl font-extrabold tracking-tight md:text-xl" />
    )
  }
  return (
    <div className="group/name flex min-w-0 items-center gap-1">
      <h1 className="truncate text-xl leading-9 font-extrabold tracking-tight" onDoubleClick={start}>{value || placeholder}</h1>
      <Tooltip>
        <TooltipTrigger asChild>
          <Button variant="ghost" size="icon-xs" onClick={start} disabled={disabled} aria-label={t("cast.rename")}
            className="text-muted-foreground/60 hover:text-foreground">
            <Pencil />
          </Button>
        </TooltipTrigger>
        <TooltipContent>{t("cast.rename")}</TooltipContent>
      </Tooltip>
    </div>
  )
}

/** "Male · Low · Tokyo Japanese" for a voice. */
function VoiceMeta({ voice, className }: { voice?: Voice; className?: string }) {
  const t = useT()
  const g = asGender(voice?.gender)
  const p = asPitch(voice?.pitch)
  const parts = [g && t(`cast.gender.${g}`), p && t("cast.pitchOf", { v: t(`cast.pitch.${p}`) }), voice?.accent].filter(Boolean)
  if (!parts.length) return null
  return (
    <div className={cn("flex min-w-0 flex-wrap items-center gap-x-1.5 text-xs text-muted-foreground", className)}>
      {parts.map((s, i) => (
        <span key={i} className="flex items-center gap-1.5">{i > 0 && <Dot />}{s}</span>
      ))}
    </div>
  )
}

function Dot() {
  return <span aria-hidden className="text-muted-foreground/40">·</span>
}

function CellLabel({ children }: { children: ReactNode }) {
  return <div className="text-xs font-bold text-muted-foreground">{children}</div>
}

function Field({ label, htmlFor, action, children }: {
  label: string; htmlFor: string; action?: ReactNode; children: ReactNode
}) {
  return (
    <div>
      <div className="mb-1.5 flex items-end justify-between gap-3">
        <label htmlFor={htmlFor} className="min-w-0 text-[13px] font-bold">{label}</label>
        {action}
      </div>
      {children}
    </div>
  )
}

export function Notice({ icon: Icon, tone, children, className }: {
  icon: LucideIcon; tone: "warn" | "info"; children: ReactNode; className?: string
}) {
  return (
    <div className={cn("flex items-start gap-2.5 rounded-lg px-3 py-2.5 text-[13px] leading-relaxed",
      tone === "warn" ? "bg-warn-soft" : "bg-info-soft", className)}>
      <Icon className={cn("mt-0.5 size-4 shrink-0", tone === "warn" ? "text-warn-ink" : "text-info")} />
      <p className="min-w-0">{children}</p>
    </div>
  )
}
