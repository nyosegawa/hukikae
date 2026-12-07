import { Check, Search, TriangleAlert, X } from "lucide-react"
import { useDeferredValue, useMemo, useRef, useState } from "react"
import { SpeakerAvatar } from "@/components/app/speaker-avatar"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { useT } from "@/lib/i18n"
import { displayName } from "@/lib/speakers"
import type { Character, Voice } from "@/lib/types"
import { cn } from "@/lib/utils"
import { PlayButton, usePlayer } from "./player"
import { asGender, asPitch, byName, sampleSource, type Gender } from "./util"

/** Every voice of the dub's language, to hear reading this character's line and to choose from. */
export function VoicePicker({ open, onOpenChange, project, c, voices, usage, colors, text: initialText, style, onChoose,
  disabled }: {
  open: boolean
  onOpenChange: (open: boolean) => void
  project: string
  c: Character
  voices: Voice[]
  usage: Map<string, Character[]>
  colors: Map<string, string>
  text: string
  style: string
  onChoose: (voice: string) => void
  disabled?: boolean
}) {
  const t = useT()
  const { stop } = usePlayer()
  const own = asGender(c.gender)
  const [gender, setGender] = useState<"all" | Gender>(own && own !== "neutral" ? own : "all")
  const [query, setQuery] = useState("")
  const [free, setFree] = useState(false)
  const [text, setText] = useState(initialText)
  const search = useRef<HTMLInputElement>(null)
  const q = useDeferredValue(query.trim().toLowerCase())
  const name = displayName(c)
  const candidates = useMemo(() => new Set([...(c.voice_candidates ?? []), ...c.samples.voices]), [c])

  const list = useMemo(() => {
    const rank = (v: Voice) => (v.id === c.voice ? 0 : candidates.has(v.id) ? 1 : 2)
    return voices
      .filter((v) => gender === "all" || v.gender === gender)
      .filter((v) => !free || v.id === c.voice || !(usage.get(v.id) ?? []).some((o) => o.speaker_id !== c.speaker_id))
      .filter((v) => !q || [v.id, v.display_name, v.description, v.persona, v.accent]
        .some((s) => s?.toLowerCase().includes(q)))
      .sort((a, b) => rank(a) - rank(b) || byName.compare(a.display_name ?? a.id, b.display_name ?? b.id))
  }, [voices, gender, free, q, usage, c, candidates])

  const close = (next: boolean) => {
    if (!next) stop()
    onOpenChange(next)
  }
  const said = text.trim() || initialText

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="flex h-[min(760px,90dvh)] flex-col gap-0 overflow-hidden p-0 sm:max-w-2xl"
        aria-describedby={undefined}
        onOpenAutoFocus={(e) => {
          e.preventDefault()
          search.current?.focus()
        }}>
        <DialogHeader className="gap-1 border-b px-5 pt-5 pb-4">
          <DialogTitle className="flex items-center gap-2.5 text-base font-bold">
            <SpeakerAvatar project={project} sid={c.speaker_id} name={name} color={colors.get(c.speaker_id)} size={26} />
            {t("cast.pickerTitle", { name })}
          </DialogTitle>
        </DialogHeader>

        <div className="space-y-3 border-b bg-sunken/50 px-5 py-3.5">
          <label className="block">
            <span className="mb-1.5 block text-xs font-bold text-muted-foreground">{t("cast.pickerSampleText")}</span>
            <Textarea value={text} onChange={(e) => setText(e.target.value)} rows={2}
              className="min-h-0 resize-none bg-panel text-[13px] leading-relaxed" />
          </label>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative min-w-48 flex-1">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground" />
              <Input ref={search} value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("cast.pickerSearch")}
                className="h-8 bg-panel pr-8 pl-8 text-[13px]" aria-label={t("cast.pickerSearch")} />
              {query && (
                <Button variant="ghost" size="icon-xs" onClick={() => setQuery("")} aria-label={t("cast.clearSearch")}
                  className="absolute top-1/2 right-1 -translate-y-1/2 text-muted-foreground">
                  <X />
                </Button>
              )}
            </div>
            <ToggleGroup type="single" variant="outline" size="sm" spacing={0} value={gender}
              onValueChange={(v) => v && setGender(v as "all" | Gender)} className="bg-panel">
              <ToggleGroupItem value="all">{t("cast.pickerAll")}</ToggleGroupItem>
              <ToggleGroupItem value="male">{t("cast.gender.male")}</ToggleGroupItem>
              <ToggleGroupItem value="female">{t("cast.gender.female")}</ToggleGroupItem>
              <ToggleGroupItem value="neutral">{t("cast.gender.neutral")}</ToggleGroupItem>
            </ToggleGroup>
            <label className="flex h-8 cursor-pointer items-center gap-2 px-1 text-xs font-medium">
              <Switch checked={free} onCheckedChange={setFree} size="sm" />
              {t("cast.pickerFree")}
            </label>
          </div>
        </div>

        <ul className="min-h-0 flex-1 divide-y overflow-y-auto scrollbar-thin" aria-label={t("cast.pickerCount", { n: list.length })}>
          {list.map((v) => {
            const current = v.id === c.voice
            const others = (usage.get(v.id) ?? []).filter((o) => o.speaker_id !== c.speaker_id)
            const g = asGender(v.gender)
            const p = asPitch(v.pitch)
            return (
              <li key={v.id} className={cn("flex items-center gap-3 px-5 py-2.5 transition-colors hover:bg-muted/40",
                current && "bg-brand-soft hover:bg-brand-soft")}>
                <PlayButton id={`pick:${c.speaker_id}:${v.id}`} label={t("cast.playVoice")}
                  source={sampleSource(project, v.id, said, style)} />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="truncate text-[13px] font-bold">{v.display_name || v.id}</span>
                    {candidates.has(v.id) && (
                      <Badge variant="outline" className="h-4 px-1.5 text-[10px] text-muted-foreground">
                        {t("cast.pickerCandidate")}
                      </Badge>
                    )}
                  </div>
                  <div className="mt-0.5 flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground">
                    {g && <span className="shrink-0">{t(`cast.gender.${g}`)}</span>}
                    {g && p && <span aria-hidden className="text-muted-foreground/40">·</span>}
                    {p && <span className="shrink-0">{t("cast.pitchOf", { v: t(`cast.pitch.${p}`) })}</span>}
                    {v.description && (
                      <>
                        <span aria-hidden className="text-muted-foreground/40">·</span>
                        <span className="truncate" title={v.description} lang="en">{v.description}</span>
                      </>
                    )}
                  </div>
                  {others.length > 0 && (
                    <div className="mt-1 flex items-center gap-1.5 text-xs text-warn-ink">
                      <TriangleAlert className="size-3.5 shrink-0" />
                      <span className="truncate">{t("cast.pickerUsedBy", { name: others.map((o) => displayName(o)).join(", ") })}</span>
                    </div>
                  )}
                </div>
                {current ? (
                  <span className="flex shrink-0 items-center gap-1 px-2 text-xs font-bold text-brand">
                    <Check className="size-3.5" />{t("cast.current")}
                  </span>
                ) : (
                  <Button size="xs" variant="outline" className="shrink-0" disabled={disabled} onClick={() => onChoose(v.id)}>
                    {t("cast.pickerChoose")}
                  </Button>
                )}
              </li>
            )
          })}
          {list.length === 0 && (
            <li className="px-5 py-12 text-center text-[13px] text-muted-foreground">{t("cast.pickerNone")}</li>
          )}
        </ul>

        <div className="tabular border-t bg-sunken/50 px-5 py-2.5 text-xs text-muted-foreground">
          {t("cast.pickerCount", { n: list.length })}
        </div>
      </DialogContent>
    </Dialog>
  )
}
