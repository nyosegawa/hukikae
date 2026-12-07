import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Clapperboard, Info, Layers } from "lucide-react"
import { useMemo, useState } from "react"
import { Link, useSearchParams } from "react-router"
import { toast } from "sonner"
import { ApplyBar } from "@/components/app/apply-bar"
import { Page, PageHeader, Section } from "@/components/app/page"
import { Button } from "@/components/ui/button"
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Spinner } from "@/components/ui/spinner"
import { api, enc, isBusy, keys, useLines } from "@/lib/api"
import { clockShort } from "@/lib/format"
import { useT } from "@/lib/i18n"
import { speakerColors } from "@/lib/speakers"
import { cn } from "@/lib/utils"
import { PieceCard, PieceDialog, StateLabel, type JobState } from "./lipsync/job-card"
import { piecesOf, STATE_ICON, STATE_TONE, type Piece } from "./lipsync/pieces"
import { useProjectContext } from "./project-layout"

type Filter = "all" | JobState
const FILTERS: Filter[] = ["all", "done", "failed", "off", "todo"]

/** Every lip-synced piece (the jobs of a shot that share a line, over the whole of their lines), its result beside
 *  the original, grouped by chapter; pieces can keep the original footage. */
export function LipsyncPage() {
  const { project } = useProjectContext()
  return (
    <div className="flex h-full flex-col">
      <div className="min-h-0 flex-1">
        {project.options?.lipsync ? <Jobs /> : <Off />}
      </div>
      <ApplyBar project={project} />
    </div>
  )
}

function Off() {
  const t = useT()
  return (
    <Empty className="h-full">
      <EmptyHeader>
        <EmptyMedia variant="icon"><Clapperboard /></EmptyMedia>
        <EmptyTitle>{t("lipsync.offTitle")}</EmptyTitle>
      </EmptyHeader>
    </Empty>
  )
}

function Jobs() {
  const t = useT()
  const qc = useQueryClient()
  const { project, name } = useProjectContext()
  const { data, isLoading, error } = useLines(name)
  const [params, setParams] = useSearchParams()
  const [pending, setPending] = useState<ReadonlySet<string>>(new Set())
  const busy = isBusy(project)

  const raw = params.get("state")
  const filter: Filter = FILTERS.includes(raw as Filter) ? (raw as Filter) : "all"
  const chapter = params.get("chapter") ?? "all"
  const setParam = (key: string, value: string) => setParams((p) => {
    if (value === "all") p.delete(key)
    else p.set(key, value)
    return p
  }, { replace: true })

  // a piece's change goes to each of its jobs it applies to, one after another
  const action = useMutation({
    mutationFn: async ({ piece, body }: { piece: Piece; body: { on?: boolean; retry?: boolean } }) => {
      const to = piece.jobs.filter((j) => body.retry ? j.state === "failed" : body.on ? j.state === "off" : j.state !== "off")
      for (const j of to) await api.lipsync(name, j.id, body)
    },
    onMutate: ({ piece }) => setPending((s) => new Set(s).add(piece.id)),
    onSettled: (_, __, { piece }) => setPending((s) => {
      const next = new Set(s)
      next.delete(piece.id)
      return next
    }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.lines(name) })
      qc.invalidateQueries({ queryKey: keys.project(name) })
      toast.success(t("lipsync.changed"))
    },
    onError: (e: Error) => toast.error(e.message),
  })

  const jobs = useMemo(() => piecesOf(data?.jobs ?? []), [data])
  const lines = useMemo(() => new Map((data?.lines ?? []).map((l) => [l.id, l] as const)), [data])
  const characters = useMemo(() => new Map((data?.characters ?? []).map((c) => [c.speaker_id, c] as const)), [data])
  const colors = useMemo(() => speakerColors(data?.characters ?? []), [data])
  const chapters = useMemo(() => [...new Set(jobs.map((j) => j.chapter))], [jobs])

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
  if (jobs.length === 0) {
    return (
      <Empty className="h-full">
        <EmptyHeader>
          <EmptyMedia variant="icon"><Clapperboard /></EmptyMedia>
          <EmptyTitle>{t("lipsync.noneTitle")}</EmptyTitle>
        </EmptyHeader>
        <EmptyContent>
          <Button variant="outline" size="sm" asChild>
            <Link to={`/p/${enc(name)}/progress`}>{t("lipsync.toProgress")}</Link>
          </Button>
        </EmptyContent>
      </Empty>
    )
  }

  const inChapter = jobs.filter((j) => chapter === "all" || String(j.chapter) === chapter)
  const counts: Record<Filter, number> = { all: inChapter.length, done: 0, failed: 0, todo: 0, off: 0 }
  for (const j of inChapter) counts[j.state]++
  const shown = inChapter.filter((j) => filter === "all" || j.state === filter)
  const groups = new Map<number, Piece[]>()
  for (const j of shown) groups.set(j.chapter, [...(groups.get(j.chapter) ?? []), j])
  const span = (i: number) => data.chapters.find((c) => c.index === i) ?? project.chapters.find((c) => c.index === i)

  // the piece open in the dialog: ?shot=, or the piece of a line a link came from (?line=)
  const order = [...groups.values()].flat()
  const line = params.get("line")
  const open = jobs.find((j) => j.id === params.get("shot")) ?? (line ? jobs.find((j) => j.lines.includes(line)) : undefined)
  const at = open ? order.findIndex((j) => j.id === open.id) : -1
  const show = (id: string | null) => setParams((p) => {
    p.delete("line")
    if (id) p.set("shot", id)
    else p.delete("shot")
    return p
  }, { replace: true })
  const shared = (p: Piece) => ({
    project: name, piece: p, lines, characters, colors, version: project.outputs.lipsync?.mtime, busy,
    pending: pending.has(p.id), onAction: (body: { on?: boolean; retry?: boolean }) => action.mutate({ piece: p, body }),
  })

  return (
    <Page wide>
      <PageHeader title={t("lipsync.title")}
        actions={chapters.length > 1 && (
          <Select value={chapter} onValueChange={(v) => setParam("chapter", v)}>
            <SelectTrigger size="sm" className="min-w-40 bg-panel text-[13px]" aria-label={t("lipsync.chapterLabel")}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent align="end">
              <SelectItem value="all">{t("lipsync.chapterAll")}</SelectItem>
              {chapters.map((i) => (
                <SelectItem key={i} value={String(i)}>{t("common.chapter", { n: i + 1 })}</SelectItem>
              ))}
            </SelectContent>
          </Select>
        )} />

      <div role="radiogroup" aria-label={t("lipsync.title")}
        className={cn("flex gap-2 overflow-x-auto no-scrollbar sm:grid sm:grid-cols-3 lg:grid-cols-5", !busy && "mb-8")}>
        {FILTERS.map((k) => {
          const Icon = k === "all" ? Layers : STATE_ICON[k]
          const n = counts[k]
          const active = filter === k
          return (
            <button key={k} type="button" role="radio" aria-checked={active} onClick={() => setParam("state", k)}
              className={cn("rounded-xl border bg-panel px-3.5 py-3 text-left shadow-xs transition-[border-color,box-shadow] outline-none",
                "max-sm:flex max-sm:shrink-0 max-sm:items-center max-sm:gap-2 max-sm:py-2",
                "hover:border-foreground/20 focus-visible:ring-3 focus-visible:ring-ring/50",
                active && "border-brand/60 ring-2 ring-brand/15 hover:border-brand/60",
                k === "failed" && n > 0 && !active && "border-bad/40")}>
              <span className={cn("flex items-center gap-1.5 text-xs font-bold",
                k !== "all" && n > 0 ? STATE_TONE[k] : "text-muted-foreground")}>
                <Icon className="size-3.5" />{k === "all" ? t("lipsync.all") : t(`lipsync.state.${k}`)}
              </span>
              <span className="tabular mt-1 block text-2xl font-extrabold tracking-tight max-sm:mt-0 max-sm:text-base">{n}</span>
            </button>
          )
        })}
      </div>

      {busy && (
        <p className="mt-3 mb-8 flex items-center gap-1.5 text-xs text-muted-foreground">
          <Info className="size-3.5 shrink-0" />{t("lipsync.busy")}
        </p>
      )}

      {shown.length === 0 && (
        <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed py-14 text-center">
          <p className="text-[13px] text-muted-foreground">{t("lipsync.noMatch")}</p>
          <Button variant="outline" size="sm" onClick={() => setParams(new URLSearchParams(), { replace: true })}>
            {t("lipsync.showAll")}
          </Button>
        </div>
      )}

      {[...groups].map(([i, group]) => {
        const s = span(i)
        const failed = group.filter((j) => j.state === "failed").length
        return (
          <Section key={i} title={t("common.chapter", { n: i + 1 })}
            description={
              <span className="tabular">
                {s && <>{clockShort(s.t0)} – {clockShort(s.t1)}<span className="mx-1.5 text-muted-foreground/50">·</span></>}
                {t("lipsync.shots", { n: group.length })}
              </span>
            }
            actions={failed > 0 && filter !== "failed" && (
              <span className="flex items-center gap-1 text-xs">
                <StateLabel state="failed" /><span className="tabular font-bold text-bad">{failed}</span>
              </span>
            )}>
            <div className="grid grid-cols-[repeat(auto-fill,minmax(320px,1fr))] gap-3">
              {group.map((p) => <PieceCard key={p.id} {...shared(p)} onOpen={() => show(p.id)} />)}
            </div>
          </Section>
        )
      })}

      {open && (
        <PieceDialog {...shared(open)} onClose={() => show(null)}
          onPrev={at > 0 ? () => show(order[at - 1].id) : undefined}
          onNext={at >= 0 && at < order.length - 1 ? () => show(order[at + 1].id) : undefined} />
      )}
    </Page>
  )
}
