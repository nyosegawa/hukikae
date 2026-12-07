import { useQueryClient } from "@tanstack/react-query"
import { Bot, Keyboard, Minus, Plus } from "lucide-react"
import { useEffect, useState } from "react"
import { toast } from "sonner"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Kbd, KbdGroup } from "@/components/ui/kbd"
import { Label } from "@/components/ui/label"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Spinner } from "@/components/ui/spinner"
import { Textarea } from "@/components/ui/textarea"
import { modKey } from "@/hooks/use-hotkeys"
import { api, isBusy, keys } from "@/lib/api"
import { clock } from "@/lib/format"
import { useT } from "@/lib/i18n"
import { displayName } from "@/lib/speakers"
import type { Character, LinesData, ProjectStatus } from "@/lib/types"
import { cn } from "@/lib/utils"

export interface NewLine { start: number; end: number; transcript: string; speaker_id: string }

export function AddLineDialog({ open, onOpenChange, initial, characters, colors, onAdd, pending }: {
  open: boolean
  onOpenChange: (v: boolean) => void
  initial: NewLine | null
  characters: Character[]
  colors: Map<string, string>
  onAdd: (body: NewLine & { dub: string; style?: string }) => void
  pending: boolean
}) {
  const t = useT()
  const [v, setV] = useState({ start: 0, end: 2, transcript: "", speaker_id: "", dub: "", style: "" })
  useEffect(() => {
    if (open && initial) setV({ ...initial, dub: "", style: "" })
  }, [open, initial])
  const nudge = (k: "start" | "end", by: number) =>
    setV((x) => ({ ...x, [k]: Math.max(0, Math.round((x[k] + by) * 10) / 10) }))
  const valid = v.dub.trim() && v.speaker_id && v.end - v.start >= 0.2

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg" aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>{t("rev.add.title")}</DialogTitle>
        </DialogHeader>
        <form className="flex flex-col gap-4" onSubmit={(e) => {
          e.preventDefault()
          if (valid) onAdd({ ...v, style: v.style.trim() || undefined })
        }}>
          <div className="grid grid-cols-[1fr_auto_auto] items-end gap-3">
            <div className="flex flex-col gap-1.5">
              <Label className="text-xs text-muted-foreground">{t("rev.ins.speaker")}</Label>
              <Select value={v.speaker_id} onValueChange={(s) => setV((x) => ({ ...x, speaker_id: s }))}>
                <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {characters.map((c) => (
                    <SelectItem key={c.speaker_id} value={c.speaker_id}>
                      <span className="size-2.5 rounded-[3px]" style={{ background: colors.get(c.speaker_id) }} />
                      {displayName(c)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            {(["start", "end"] as const).map((k) => (
              <div key={k} className="flex flex-col gap-1.5">
                <Label className="text-xs text-muted-foreground">{t(`rev.ins.${k}`)}</Label>
                <div className="flex h-8 items-center gap-0.5 rounded-lg border px-0.5">
                  <Button type="button" variant="ghost" size="icon-xs" onClick={() => nudge(k, -0.1)} aria-label={t("rev.ins.earlier")}><Minus /></Button>
                  <span className="tabular w-14 text-center text-[13px]">{clock(v[k])}</span>
                  <Button type="button" variant="ghost" size="icon-xs" onClick={() => nudge(k, 0.1)} aria-label={t("rev.ins.later")}><Plus /></Button>
                </div>
              </div>
            ))}
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="add-tr" className="text-xs text-muted-foreground">{t("rev.add.transcript")}</Label>
            <Input id="add-tr" value={v.transcript} placeholder={t("rev.add.transcriptPlaceholder")}
              onChange={(e) => setV((x) => ({ ...x, transcript: e.target.value }))} />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="add-dub" className="text-xs text-muted-foreground">{t("rev.add.dub")}</Label>
            <Textarea id="add-dub" value={v.dub} autoFocus rows={2} className="text-[15px] md:text-[15px]"
              onChange={(e) => setV((x) => ({ ...x, dub: e.target.value }))} />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="add-style" className="text-xs text-muted-foreground">{t("rev.add.style")}</Label>
            <Input id="add-style" value={v.style} onChange={(e) => setV((x) => ({ ...x, style: e.target.value }))} />
          </div>
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>{t("common.cancel")}</Button>
            <Button type="submit" disabled={!valid || pending}>{pending && <Spinner />}{t("rev.add.submit")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** Gemini's scores for each chapter, the notes that belong to no line, and the button that asks for a review. */
export function GeminiReview({ project, data, onSeek }: {
  project: ProjectStatus; data: LinesData; onSeek: (t: number) => void
}) {
  const t = useT()
  const [starting, setStarting] = useState(false)
  const busy = isBusy(project)
  const reviewing = project.task?.running && project.task.kind === "review"
  const noVideo = !project.outputs.dubbed
  const made = project.outputs.dubbed?.mtime ?? 0
  const loose = data.review.filter((n) => !n.line)
  const current = data.review.filter((n) => !n.outdated)
  const qc = useQueryClient()
  const start = async () => {
    setStarting(true)
    try {
      await api.review(project.name)
      await qc.invalidateQueries({ queryKey: keys.project(project.name) })
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setStarting(false)
    }
  }
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="sm" className="gap-1.5" aria-label={t("rev.gem.button")}>
          {reviewing ? <Spinner className="text-brand" /> : <Bot />}
          <span className="hidden lg:inline">{t("rev.gem.button")}</span>
          {current.length > 0 && <Badge variant="secondary" className="h-4 px-1.5 text-[10px]">{current.length}</Badge>}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-96 p-0">
        <div className="border-b p-4">
          <p className="text-sm font-bold">{t("rev.gem.title")}</p>
          <Button size="sm" className="mt-3 w-full" disabled={busy || noVideo || starting} onClick={start}>
            {(reviewing || starting) ? <Spinner /> : <Bot />}
            {reviewing ? t("run.reviewing") : t("rev.gem.run")}
          </Button>
          {noVideo && <p className="mt-2 text-xs text-muted-foreground">{t("rev.gem.noVideo")}</p>}
        </div>
        <div className="max-h-80 overflow-y-auto p-2 scrollbar-thin">
          {data.scores.length === 0 ? (
            <p className="p-2 text-xs text-muted-foreground">{t("rev.gem.none")}</p>
          ) : data.scores.map((s) => {
            const notes = current.filter((n) => n.chapter === s.chapter).length
            return (
              <div key={s.chapter} className="rounded-lg p-2">
                <div className="flex items-center gap-2">
                  <span className="text-xs font-bold">{t("common.chapter", { n: s.chapter + 1 })}</span>
                  <span className="text-[11px] text-muted-foreground">{t("rev.gem.notes", { n: notes })}</span>
                  {s.made && s.made < made - 1 && (
                    <span className="ml-auto text-[10px] font-bold text-warn-ink">{t("rev.gem.old")}</span>
                  )}
                </div>
                <div className="mt-1.5 grid grid-cols-3 gap-1.5">
                  {(["sync", "mix", "acting"] as const).map((k) => (
                    <Score key={k} label={t(`rev.gem.${k}`)} value={s.scores[k]} />
                  ))}
                </div>
                {s.overall && <p className="mt-1.5 text-xs leading-relaxed text-muted-foreground">{s.overall}</p>}
              </div>
            )
          })}
          {loose.length > 0 && (
            <div className="mt-1 border-t p-2">
              <p className="mb-1.5 text-xs font-bold text-muted-foreground">{t("rev.gem.loose")}</p>
              <ul className="flex flex-col gap-0.5">
                {loose.map((n, i) => (
                  <li key={i}>
                    <button onClick={() => onSeek(n.time)} className="flex w-full gap-2 rounded-md px-1.5 py-1 text-left text-xs hover:bg-muted">
                      <span className="tabular shrink-0 text-muted-foreground">{clock(n.time, 0)}</span>
                      <span className="min-w-0 flex-1">{n.detail}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </PopoverContent>
    </Popover>
  )
}

function Score({ label, value }: { label: string; value?: number }) {
  // Gemini scores each from 1 to 10
  const v = value ?? 0
  return (
    <div className="rounded-md bg-sunken px-2 py-1.5">
      <p className="text-[10px] font-bold text-muted-foreground">{label}</p>
      <div className="mt-0.5 flex items-center gap-1.5">
        <span className="tabular text-sm font-extrabold">{value ?? "–"}<span className="text-[10px] font-bold text-muted-foreground">/10</span></span>
        <div className="h-1 flex-1 rounded-full bg-muted" aria-hidden>
          <div className={cn("h-full rounded-full", v >= 8 ? "bg-good" : v >= 6 ? "bg-warn" : "bg-bad")}
            style={{ width: `${v * 10}%` }} />
        </div>
      </div>
    </div>
  )
}

export function ShortcutsDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) {
  const t = useT()
  const rows: [string[][], Parameters<typeof t>[0]][] = [
    [[["Space"]], "rev.keys.play"],
    [[["↵"]], "rev.keys.line"],
    [[["O"]], "rev.keys.original"],
    [[["P"]], "rev.keys.take"],
    [[["T"]], "rev.keys.ab"],
    [[["↑"], ["↓"]], "rev.keys.nav"],
    [[["←"], ["→"]], "rev.keys.seek"],
    [[["C"]], "rev.keys.check"],
    [[["E"]], "rev.keys.edit"],
    [[[modKey, "↵"]], "rev.keys.save"],
    [[["-"], ["+"]], "rev.keys.zoom"],
    [[["?"]], "rev.keys.help"],
  ]
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><Keyboard className="size-4" />{t("common.keyboard")}</DialogTitle>
        </DialogHeader>
        <dl className="flex flex-col">
          {rows.map(([keys, label]) => (
            <div key={label} className="flex items-center justify-between gap-4 border-b py-2 text-[13px] last:border-b-0">
              <dt>{t(label)}</dt>
              <dd className="flex shrink-0 items-center gap-1">
                {keys.map((combo, i) => (
                  <KbdGroup key={i}>{combo.map((k) => <Kbd key={k}>{k}</Kbd>)}</KbdGroup>
                ))}
              </dd>
            </div>
          ))}
        </dl>
      </DialogContent>
    </Dialog>
  )
}
