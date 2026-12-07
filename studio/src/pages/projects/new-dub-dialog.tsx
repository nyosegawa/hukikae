import { useQueryClient } from "@tanstack/react-query"
import {
  AudioLines, ChevronDown, CircleAlert, CircleCheck, CircleDollarSign, Clapperboard, Clock, Cloud, FileText, FileVideo, FolderSearch,
  HardDrive, Info, RotateCw, ScanFace, TriangleAlert, Upload as UploadIcon, X,
} from "lucide-react"
import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent, type ReactNode } from "react"
import { useNavigate } from "react-router"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Progress } from "@/components/ui/progress"
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group"
import { Select, SelectContent, SelectItem, SelectSeparator, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Spinner } from "@/components/ui/spinner"
import { Switch } from "@/components/ui/switch"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { api, enc, keys, useEnv, useLanguages, useProjects } from "@/lib/api"
import { bytes } from "@/lib/format"
import { useLang, useT, type Key } from "@/lib/i18n"
import type { Language } from "@/lib/types"
import { cn } from "@/lib/utils"
import { FileBrowser } from "./file-browser"
import { NAME_RE, VIDEO_ACCEPT, isVideoName, projectName, upload, UploadAborted, type Upload } from "./upload"

type Chosen =
  | { kind: "upload"; file: File; progress: number; status: "uploading" | "done" | "failed"; path?: string; error?: string }
  | { kind: "local"; path: string; name: string; size?: number }

type UntilChoice = "script" | "audio" | "end"

const UNTIL_ICON = { script: FileText, audio: AudioLines, end: Clapperboard } as const

/** The advanced settings as they start, and what a field emptied goes back to. */
const DEFAULTS = { chapterSec: 300, yawMax: 60, gpus: 4 }

/** Choose a video (upload it, or pick it where it is), set the options, and start the dub. */
export function NewDubDialog({ open, onOpenChange, file }: {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** A video dropped on the page: uploading starts as soon as it arrives. */
  file?: File | null
}) {
  const t = useT()
  const { lang } = useLang()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const { data: projects } = useProjects()
  const { data: languages } = useLanguages()
  const { data: env } = useEnv()
  const banditOk = env?.checks.find((c) => c.id === "bandit")?.ok ?? true

  const [tab, setTab] = useState<"upload" | "browse">("upload")
  const [chosen, setChosen] = useState<Chosen | null>(null)
  const job = useRef<Upload | null>(null)
  // where the finished upload was put, until a dub is made from it or it is discarded
  const uploaded = useRef<string | null>(null)
  const [name, setNameState] = useState("")
  const nameEdited = useRef(false)
  const [source, setSource] = useState("auto")
  const [target, setTarget] = useState("ja")
  const [remote, setRemote] = useState(true)
  const [lipsync, setLipsync] = useState(true)
  const [until, setUntil] = useState<UntilChoice>("end")
  const [advanced, setAdvanced] = useState(false)
  const [chapterSec, setChapterSec] = useState(String(DEFAULTS.chapterSec))
  const [yawMax, setYawMax] = useState(String(DEFAULTS.yawMax))
  const [gpus, setGpus] = useState(String(DEFAULTS.gpus))
  const [creating, setCreating] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [tried, setTried] = useState(false)

  const suggestName = (path: string) => {
    if (!nameEdited.current) setNameState(projectName(path))
  }

  /** A video uploaded for a dub that was not made is deleted again, so _inputs/ keeps only what projects use. */
  const discard = useCallback(() => {
    if (uploaded.current) api.discardUpload(uploaded.current).catch(() => {})
    uploaded.current = null
  }, [])

  const startUpload = useCallback((f: File) => {
    job.current?.abort()
    discard()
    setError(null)
    setChosen({ kind: "upload", file: f, progress: 0, status: "uploading" })
    if (!nameEdited.current) setNameState(projectName(f.name))
    const mine = (c: Chosen | null): c is Extract<Chosen, { kind: "upload" }> => c?.kind === "upload" && c.file === f
    const u = upload(f, (p) => setChosen((c) => (mine(c) ? { ...c, progress: p } : c)))
    job.current = u
    u.promise.then(
      (r) => {
        uploaded.current = r.path
        setChosen((c) => (mine(c) ? { ...c, progress: 1, status: "done", path: r.path } : c))
      },
      (e: unknown) => {
        if (e instanceof UploadAborted) return
        setChosen((c) => (mine(c) ? { ...c, status: "failed", error: e instanceof Error ? e.message : String(e) } : c))
      },
    )
  }, [discard])

  useEffect(() => {
    if (file) startUpload(file)
  }, [file, startUpload])

  useEffect(() => () => {
    job.current?.abort()
    discard()
  }, [discard])

  const clearChoice = () => {
    job.current?.abort()
    job.current = null
    discard()
    setChosen(null)
  }

  // ------------------------------------------------------------------ derived

  const collator = useMemo(() => new Intl.Collator(lang), [lang])
  const label = useCallback((l: Language) => (lang === "ja" ? l.name_ja : l.name), [lang])
  const all = useMemo(
    () => [...(languages ?? [])].sort((a, b) => collator.compare(label(a), label(b))),
    [languages, collator, label],
  )
  const dubbable = useMemo(() => all.filter((l) => l.tts), [all])
  const sourceGroups = useMemo(() => splitCommon(all), [all])
  const targetGroups = useMemo(() => splitCommon(dubbable), [dubbable])

  const trimmed = name.trim()
  const nameError: Key | null = !trimmed
    ? (tried || nameEdited.current ? "projects.nameEmpty" : null)
    : !NAME_RE.test(trimmed) ? "projects.nameBad"
    : projects?.some((p) => p.name === trimmed) ? "projects.nameTaken"
    : null

  const inputPath = chosen?.kind === "local" ? chosen.path
    : chosen?.kind === "upload" && chosen.status === "done" ? chosen.path ?? null
    : null
  const uploading = chosen?.kind === "upload" && chosen.status === "uploading"
  const blocker: Key | null = !chosen ? "projects.needVideo"
    : uploading ? "projects.waitUpload"
    : !inputPath ? "projects.needVideo"
    : !trimmed ? "projects.nameEmpty"
    : nameError ? nameError
    : source === target ? "projects.same"
    : !remote && !banditOk ? "projects.needRemote"
    : null
  const shownUntil: UntilChoice = !lipsync && until === "end" ? "audio" : until

  const create = async () => {
    setTried(true)
    if (blocker || !inputPath || creating) return
    setCreating(true)
    setError(null)
    try {
      const res = await api.create({
        name: trimmed, input: inputPath, source, target, remote, lipsync,
        chapter_sec: numberIn(chapterSec, DEFAULTS.chapterSec, 30, 3600),
        yaw_max: numberIn(yawMax, DEFAULTS.yawMax, 0, 90),
        gpus: Math.round(numberIn(gpus, DEFAULTS.gpus, 1, 32)),
        until: shownUntil === "end" ? null : shownUntil,
      })
      uploaded.current = null // the dub uses it now
      qc.invalidateQueries({ queryKey: keys.projects })
      onOpenChange(false)
      navigate(`/p/${enc(res.name)}/progress`)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setCreating(false)
    }
  }

  const change = (o: boolean) => {
    if (!o) {
      if (creating) return
      job.current?.abort()
      discard()
    }
    onOpenChange(o)
  }

  return (
    <Dialog open={open} onOpenChange={change}>
      <DialogContent aria-describedby={undefined}
        className="flex max-h-[min(92dvh,940px)] flex-col gap-0 overflow-hidden p-0 sm:max-w-[720px]"
        onInteractOutside={(e) => { if (chosen || creating) e.preventDefault() }}>
        <DialogHeader className="gap-1 border-b px-6 pt-5 pb-4">
          <DialogTitle className="text-lg font-extrabold tracking-tight">{t("projects.dialog.title")}</DialogTitle>
        </DialogHeader>

        <div className="min-h-0 flex-1 space-y-7 overflow-y-auto px-6 py-5 scrollbar-thin">
          <Step n={1} title={t("projects.step.video")}>
            {chosen ? (
              <ChosenFile chosen={chosen} onChange={clearChoice}
                onRetry={() => chosen.kind === "upload" && startUpload(chosen.file)} />
            ) : (
              <Tabs value={tab} onValueChange={(v) => setTab(v as "upload" | "browse")} className="gap-3">
                <TabsList className="h-8 max-sm:w-full">
                  <TabsTrigger value="upload" className="px-3 text-[13px] max-sm:px-2 max-sm:text-xs"><UploadIcon />{t("projects.tab.upload")}</TabsTrigger>
                  <TabsTrigger value="browse" className="px-3 text-[13px] max-sm:px-2 max-sm:text-xs"><FolderSearch />{t("projects.tab.browse")}</TabsTrigger>
                </TabsList>
                <TabsContent value="upload">
                  <DropZone onFile={startUpload} />
                </TabsContent>
                <TabsContent value="browse">
                  <FileBrowser onChoose={(e) => {
                    setError(null)
                    setChosen({ kind: "local", path: e.path, name: e.name, size: e.size })
                    suggestName(e.path)
                  }} />
                </TabsContent>
              </Tabs>
            )}
          </Step>

          <Step n={2} title={t("projects.step.settings")}>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label={t("projects.name")} htmlFor="dub-name" className="sm:col-span-2"
                error={nameError ? t(nameError) : null}>
                <Input id="dub-name" value={name} autoComplete="off" spellCheck={false} maxLength={80}
                  aria-invalid={Boolean(nameError)}
                  onChange={(e) => {
                    nameEdited.current = true
                    setNameState(e.target.value)
                  }}
                  onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) void create() }}
                  className="h-9 font-medium" />
              </Field>

              <Field label={t("projects.source")} htmlFor="dub-source">
                <Select value={source} onValueChange={setSource}>
                  <SelectTrigger id="dub-source" className="h-9 w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent className="max-h-80">
                    <SelectItem value="auto">{t("projects.auto")}</SelectItem>
                    <SelectSeparator />
                    <LanguageItems groups={sourceGroups} label={label} />
                  </SelectContent>
                </Select>
              </Field>

              <Field label={t("projects.target")} htmlFor="dub-target"
                warn={source === target ? t("projects.same") : undefined}>
                <Select value={target} onValueChange={setTarget}>
                  <SelectTrigger id="dub-target" className="h-9 w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent className="max-h-80">
                    {dubbable.length === 0 && <SelectItem value="ja">{lang === "ja" ? "日本語" : "Japanese"}</SelectItem>}
                    <LanguageItems groups={targetGroups} label={label} />
                  </SelectContent>
                </Select>
              </Field>
            </div>

            <div className="mt-5 divide-y overflow-hidden rounded-xl border bg-panel">
              <ToggleRow id="dub-remote" icon={<Cloud />} title={t("projects.remote")}
                checked={remote} onChange={setRemote}>
                {!remote && !banditOk && (
                  <p className="mt-2 flex gap-1.5 rounded-lg bg-warn-soft px-2.5 py-2 text-xs leading-relaxed text-warn-ink">
                    <TriangleAlert className="mt-px size-3.5 shrink-0" />
                    {t("projects.banditMissing")}
                  </p>
                )}
              </ToggleRow>
              <ToggleRow id="dub-lipsync" icon={<ScanFace />} title={t("projects.lipsync")}
                checked={lipsync} onChange={setLipsync} />
            </div>

            <div className="mt-5">
              <Label className="mb-2 text-[13px] font-semibold">{t("projects.until")}</Label>
              <RadioGroup value={shownUntil} onValueChange={(v) => setUntil(v as UntilChoice)}
                className="grid gap-2 sm:grid-cols-3">
                {(["script", "audio", "end"] as const).map((u) => {
                  const Icon = UNTIL_ICON[u]
                  const off = u === "end" && !lipsync
                  return (
                    <label key={u} htmlFor={`dub-until-${u}`}
                      className={cn(
                        "flex cursor-pointer flex-col gap-1.5 rounded-xl border bg-panel p-3 transition-colors hover:bg-muted/40",
                        "has-[[aria-checked=true]]:border-brand/60 has-[[aria-checked=true]]:bg-brand-soft has-[[aria-checked=true]]:ring-1 has-[[aria-checked=true]]:ring-brand/25",
                        off && "cursor-not-allowed opacity-45 hover:bg-panel",
                      )}>
                      <span className="flex items-center justify-between">
                        <Icon className="size-4 text-muted-foreground" aria-hidden />
                        <RadioGroupItem id={`dub-until-${u}`} value={u} disabled={off} />
                      </span>
                      <span className="text-[13px] leading-snug font-semibold">{t(`until.${u}`)}</span>
                    </label>
                  )
                })}
              </RadioGroup>
            </div>

            <Collapsible open={advanced} onOpenChange={setAdvanced} className="mt-5">
              <CollapsibleTrigger asChild>
                <button type="button"
                  className="flex items-center gap-1 rounded-md py-1 text-[13px] font-semibold text-muted-foreground transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none">
                  <ChevronDown className={cn("size-4 transition-transform", !advanced && "-rotate-90")} />
                  {t("projects.advanced")}
                </button>
              </CollapsibleTrigger>
              <CollapsibleContent>
                <div className="mt-2 grid gap-4 rounded-xl border bg-sunken/50 p-4 sm:grid-cols-3">
                  <NumberField id="dub-chapter" label={t("projects.chapterSec")}
                    value={chapterSec} onChange={setChapterSec} unit={t("projects.unit.sec")} min={30} max={3600} step={30}
                    fallback={DEFAULTS.chapterSec} />
                  <NumberField id="dub-yaw" label={t("projects.yawMax")}
                    value={yawMax} onChange={setYawMax} unit={t("projects.unit.deg")} min={0} max={90} step={5}
                    fallback={DEFAULTS.yawMax} disabled={!lipsync} />
                  <NumberField id="dub-gpus" label={t("projects.gpus")}
                    value={gpus} onChange={setGpus} min={1} max={32} step={1} fallback={DEFAULTS.gpus}
                    disabled={!lipsync} />
                </div>
              </CollapsibleContent>
            </Collapsible>
          </Step>

          <Estimate />
        </div>

        <div className="border-t bg-muted/30 px-6 py-3.5">
          {error && (
            <Alert variant="destructive" className="mb-3 border-bad/30 bg-bad-soft text-bad">
              <CircleAlert />
              <AlertTitle className="font-semibold">{t("projects.createError")}</AlertTitle>
              <AlertDescription className="text-xs break-words text-bad/90">{error}</AlertDescription>
            </Alert>
          )}
          <div className="flex items-center gap-3 max-sm:flex-wrap">
            <p className="min-w-0 flex-1 truncate text-xs text-muted-foreground max-sm:basis-full max-sm:empty:hidden">
              {blocker && !creating ? t(blocker) : ""}
            </p>
            <Button variant="ghost" onClick={() => change(false)} disabled={creating} className="max-sm:ml-auto">
              {t("common.cancel")}
            </Button>
            <Button onClick={() => void create()} disabled={Boolean(blocker) || creating}
              className="min-w-36 bg-brand font-bold text-brand-foreground hover:bg-brand/90">
              {creating ? <><Spinner className="size-3.5" />{t("projects.creating")}</> : t("projects.create")}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}

/** Languages most dubs use, listed first; the rest follow in the UI language's order. */
const COMMON = ["ja", "en", "zh", "ko", "es", "fr", "de"]

function splitCommon(list: Language[]) {
  const common = COMMON.map((c) => list.find((l) => l.code === c)).filter((l): l is Language => Boolean(l))
  return { common, rest: list.filter((l) => !COMMON.includes(l.code)) }
}

function LanguageItems({ groups, label }: { groups: { common: Language[]; rest: Language[] }; label: (l: Language) => string }) {
  return (
    <>
      {groups.common.map((l) => <SelectItem key={l.code} value={l.code}>{label(l)}</SelectItem>)}
      {groups.common.length > 0 && groups.rest.length > 0 && <SelectSeparator />}
      {groups.rest.map((l) => <SelectItem key={l.code} value={l.code}>{label(l)}</SelectItem>)}
    </>
  )
}

function numberIn(v: string, fallback: number, min: number, max: number) {
  const n = Number(v)
  if (!Number.isFinite(n) || v.trim() === "") return fallback
  return Math.min(max, Math.max(min, n))
}

// ------------------------------------------------------------------------------------------------ pieces

function Step({ n, title, children }: { n: number; title: string; children: ReactNode }) {
  return (
    <section>
      <div className="mb-3 flex items-center gap-2.5">
        <span className="grid size-5 place-items-center rounded-full bg-foreground text-[11px] font-bold text-background tabular">{n}</span>
        <h3 className="text-[14px] font-bold">{title}</h3>
      </div>
      {children}
    </section>
  )
}

function Field({ label, htmlFor, error, warn, children, className }: {
  label: string; htmlFor: string; error?: string | null; warn?: string; children: ReactNode; className?: string
}) {
  return (
    <div className={cn("flex min-w-0 flex-col gap-1.5", className)}>
      <Label htmlFor={htmlFor} className="text-[13px] font-semibold">{label}</Label>
      {children}
      {error ? (
        <p className="flex items-center gap-1.5 text-xs text-bad"><CircleAlert className="size-3.5 shrink-0" />{error}</p>
      ) : warn ? (
        <p className="flex items-center gap-1.5 text-xs text-warn-ink"><TriangleAlert className="size-3.5 shrink-0" />{warn}</p>
      ) : null}
    </div>
  )
}

function ToggleRow({ id, icon, title, checked, onChange, children }: {
  id: string; icon: ReactNode; title: string; checked: boolean; onChange: (v: boolean) => void
  children?: ReactNode
}) {
  return (
    <div className="flex items-start gap-3 px-3.5 py-3">
      <div className="mt-0.5 grid size-8 shrink-0 place-items-center rounded-lg bg-sunken text-muted-foreground [&_svg]:size-4">
        {icon}
      </div>
      <div className="min-w-0 flex-1">
        <Label htmlFor={id} className="min-h-9 cursor-pointer text-[13px] font-semibold">{title}</Label>
        {children}
      </div>
      <Switch id={id} checked={checked} onCheckedChange={onChange} className="mt-1.5" />
    </div>
  )
}

function NumberField({ id, label, value, onChange, unit, min, max, step, fallback, disabled }: {
  id: string; label: string; value: string; onChange: (v: string) => void; unit?: string
  min: number; max: number; step: number
  /** what an emptied field goes back to */
  fallback: number
  disabled?: boolean
}) {
  return (
    <div className={cn("flex min-w-0 flex-col gap-1.5", disabled && "opacity-50")}>
      <Label htmlFor={id} className="text-xs font-semibold">{label}</Label>
      <div className="relative">
        <Input id={id} type="number" inputMode="numeric" value={value} min={min} max={max} step={step} disabled={disabled}
          onChange={(e) => onChange(e.target.value)}
          onBlur={() => onChange(String(numberIn(value, fallback, min, max)))}
          className={cn(
            "h-8 bg-panel tabular [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none",
            unit && "pr-9",
          )} />
        {unit && (
          <span className="pointer-events-none absolute inset-y-0 right-2.5 flex items-center text-xs text-muted-foreground">{unit}</span>
        )}
      </div>
    </div>
  )
}

function DropZone({ onFile }: { onFile: (f: File) => void }) {
  const t = useT()
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const [notVideo, setNotVideo] = useState<string | null>(null)

  const take = (files: FileList | null) => {
    const f = files?.[0]
    if (!f) return
    if (!isVideoName(f.name)) {
      setNotVideo(f.name)
      return
    }
    setNotVideo(null)
    onFile(f)
  }

  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    e.stopPropagation()
    setOver(false)
    take(e.dataTransfer.files)
  }

  return (
    <div>
      <div role="button" tabIndex={0}
        onClick={() => input.current?.click()}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.current?.click() } }}
        onDragOver={(e) => { e.preventDefault(); e.stopPropagation(); setOver(true) }}
        onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setOver(false) }}
        onDrop={onDrop}
        className={cn(
          "flex flex-col items-center justify-center gap-3 rounded-xl border-2 border-dashed px-6 py-10 text-center outline-none transition-colors",
          "focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/40",
          over ? "border-brand bg-brand-soft" : "border-border bg-muted/25 hover:border-foreground/25 hover:bg-muted/45",
        )}>
        <div className={cn("grid size-12 place-items-center rounded-full border bg-panel shadow-xs transition-transform",
          over && "scale-110 border-brand/40 text-brand")}>
          <UploadIcon className="size-5" />
        </div>
        <div className="space-y-1">
          <p className="text-[14px] font-semibold">{t("projects.zone.title")}</p>
          <p className="text-xs text-muted-foreground">{t("projects.zone.formats")}</p>
        </div>
        <Button type="button" variant="outline" size="sm" tabIndex={-1}
          onClick={(e) => { e.stopPropagation(); input.current?.click() }}>
          {t("projects.zone.choose")}
        </Button>
        <input ref={input} type="file" accept={VIDEO_ACCEPT} className="hidden"
          onChange={(e) => { take(e.target.files); e.target.value = "" }} />
      </div>
      {notVideo && (
        <p className="mt-2 flex items-center gap-1.5 text-xs text-bad">
          <CircleAlert className="size-3.5 shrink-0" />
          {t("projects.drop.notVideo", { name: notVideo })}
        </p>
      )}
    </div>
  )
}

function ChosenFile({ chosen, onChange, onRetry }: { chosen: Chosen; onChange: () => void; onRetry: () => void }) {
  const t = useT()
  const fileName = chosen.kind === "upload" ? chosen.file.name : chosen.name
  const size = chosen.kind === "upload" ? chosen.file.size : chosen.size
  const failed = chosen.kind === "upload" && chosen.status === "failed"
  const uploading = chosen.kind === "upload" && chosen.status === "uploading"
  return (
    <div className={cn("relative overflow-hidden rounded-xl border bg-panel p-3", failed && "border-bad/40")}>
      <div className="flex items-center gap-3">
        <div className={cn("grid size-11 shrink-0 place-items-center rounded-lg bg-sunken", failed ? "text-bad" : "text-info")}>
          <FileVideo className="size-5" />
        </div>
        <div className="min-w-0 flex-1">
          <p className="truncate text-[13px] font-semibold" title={fileName}>{fileName}</p>
          <div className="mt-0.5 flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground">
            {size !== undefined && <span className="shrink-0 tabular">{bytes(size)}</span>}
            {size !== undefined && <span aria-hidden className="opacity-50">·</span>}
            {chosen.kind === "local" ? (
              <span className="flex min-w-0 items-center gap-1" title={chosen.path}>
                <HardDrive className="size-3.5 shrink-0" />
                <span className="truncate">{t("projects.local")}</span>
              </span>
            ) : chosen.status === "uploading" ? (
              <span className="flex items-center gap-1 tabular">
                <Spinner className="size-3" />
                {t("projects.upload.progress", { p: Math.floor(chosen.progress * 100) })}
              </span>
            ) : chosen.status === "done" ? (
              <span className="flex items-center gap-1 text-good-ink">
                <CircleCheck className="size-3.5" />
                {t("projects.upload.done")}
              </span>
            ) : (
              <span className="flex min-w-0 items-center gap-1 text-bad">
                <CircleAlert className="size-3.5 shrink-0" />
                <span className="truncate" title={chosen.error}>{t("projects.upload.failed", { error: chosen.error ?? "" })}</span>
              </span>
            )}
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {failed && (
            <Button type="button" variant="outline" size="sm" onClick={onRetry}>
              <RotateCw />
              {t("projects.upload.retry")}
            </Button>
          )}
          {uploading ? (
            <Button type="button" variant="ghost" size="sm" onClick={onChange}>
              <X />
              {t("projects.upload.cancel")}
            </Button>
          ) : (
            <Button type="button" variant="outline" size="sm" onClick={onChange}>{t("projects.change")}</Button>
          )}
        </div>
      </div>
      {chosen.kind === "local" && (
        <p className="mt-2 truncate rounded-md bg-sunken px-2 py-1 font-mono text-[11px] text-muted-foreground" title={chosen.path}>
          {chosen.path}
        </p>
      )}
      {uploading && (
        <Progress value={chosen.progress * 100} aria-label={fileName}
          className="absolute inset-x-0 bottom-0 h-[3px] rounded-none bg-transparent [&>*]:bg-brand" />
      )}
    </div>
  )
}

function Estimate() {
  const t = useT()
  const tiles: { icon: ReactNode; label: string; value: string; note?: string }[] = [
    { icon: <CircleDollarSign className="size-3.5" />, label: t("projects.estimate.gemini"), value: "$2–10" },
    { icon: <Cloud className="size-3.5" />, label: t("projects.estimate.modal"), value: "$1–2.5", note: t("projects.estimate.modalNote") },
    { icon: <Clock className="size-3.5" />, label: t("projects.estimate.time"), value: t("projects.estimate.timeValue") },
  ]
  return (
    <section className="rounded-xl border bg-sunken/60 p-3.5">
      <p className="mb-2.5 flex items-center gap-1.5 text-xs font-semibold text-muted-foreground">
        <Info className="size-3.5" />
        {t("projects.estimate.title")}
      </p>
      <div className="grid grid-cols-3 gap-2">
        {tiles.map((tile) => (
          <div key={tile.label} className="rounded-lg border bg-panel px-3 py-2">
            <div className="flex items-center gap-1.5 text-[11px] font-medium text-muted-foreground">
              <span className="grid size-4 place-items-center">{tile.icon}</span>
              {tile.label}
            </div>
            <div className="mt-0.5 text-[15px] font-bold tabular">{tile.value}</div>
            {tile.note && <div className="text-[11px] text-muted-foreground">{tile.note}</div>}
          </div>
        ))}
      </div>
    </section>
  )
}
