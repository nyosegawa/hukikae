import { Film, Plus, RotateCw, Search, TriangleAlert, Upload } from "lucide-react"
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { toast } from "sonner"
import { AppShell } from "@/components/app/shell"
import { Page, PageHeader } from "@/components/app/page"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Kbd } from "@/components/ui/kbd"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { isBusy, useLanguages, useProjects } from "@/lib/api"
import { useT } from "@/lib/i18n"
import type { ProjectStatus } from "@/lib/types"
import { cn } from "@/lib/utils"
import { NewDubDialog } from "./projects/new-dub-dialog"
import { ProjectCard, ProjectCardSkeleton } from "./projects/project-card"
import { isVideoName } from "./projects/upload"

/** Show the search field once there are more projects than fit on one screen. */
const SEARCH_FROM = 7

export function ProjectsPage() {
  const t = useT()
  const projects = useProjects()
  const { data: languages } = useLanguages()
  const [query, setQuery] = useState("")
  const [dialog, setDialog] = useState<{ open: boolean; key: number; file: File | null }>({ open: false, key: 0, file: null })

  const openNew = useCallback((file: File | null = null) => {
    setDialog((d) => (d.open ? { ...d, file: file ?? d.file } : { open: true, key: d.key + 1, file }))
  }, [])

  const dragging = usePageDrop(!dialog.open, (files) => {
    const videos = files.filter((f) => isVideoName(f.name))
    if (videos.length === 0) {
      if (files[0]) toast.error(t("projects.drop.notVideo", { name: files[0].name }))
      return
    }
    if (videos.length > 1) toast.info(t("projects.drop.many"))
    openNew(videos[0])
  })

  // N opens the dialog, as in other tools; not while typing.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "n" && e.key !== "N") return
      if (e.metaKey || e.ctrlKey || e.altKey || dialog.open) return
      const el = e.target as HTMLElement | null
      if (el?.closest("input, textarea, select, [contenteditable=true], [role=dialog], [role=menu]")) return
      e.preventDefault()
      openNew()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [dialog.open, openNew])

  const sorted = useMemo(() => sortProjects(projects.data ?? []), [projects.data])
  const q = query.trim().toLowerCase()
  const shown = q ? sorted.filter((p) => p.name.toLowerCase().includes(q)) : sorted
  const total = sorted.length

  return (
    <AppShell>
      <Page wide>
        <PageHeader
          title={t("projects.title")}
          actions={
            <Tooltip>
              <TooltipTrigger asChild>
                <Button onClick={() => openNew()} className="h-9 gap-1.5 bg-brand px-3.5 font-bold text-brand-foreground shadow-xs hover:bg-brand/90">
                  <Plus className="size-4" strokeWidth={2.5} />
                  {t("projects.new")}
                </Button>
              </TooltipTrigger>
              <TooltipContent>
                <Kbd>N</Kbd>
              </TooltipContent>
            </Tooltip>
          }
        />

        {projects.isPending ? (
          <Grid>
            {Array.from({ length: 4 }, (_, i) => <ProjectCardSkeleton key={i} />)}
          </Grid>
        ) : projects.isError && !projects.data ? (
          <LoadError message={projects.error.message} onRetry={() => projects.refetch()} retrying={projects.isFetching} />
        ) : total === 0 ? (
          <EmptyProjects onNew={() => openNew()} />
        ) : (
          <>
            <div className="mb-4 flex min-h-8 items-center gap-3">
              <p className="text-[13px] font-medium text-muted-foreground tabular">
                {t("projects.count", { n: total })}
              </p>
              {total >= SEARCH_FROM && (
                <div className="relative ml-auto w-64">
                  <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground" />
                  <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("projects.search")}
                    aria-label={t("projects.search")} className="h-8 bg-panel pl-8 text-[13px]" />
                </div>
              )}
            </div>
            {shown.length === 0 ? (
              <p className="rounded-xl border border-dashed px-6 py-12 text-center text-[13px] text-muted-foreground">
                {t("projects.noMatch", { q: query.trim() })}
              </p>
            ) : (
              <Grid>
                {shown.map((p) => <ProjectCard key={p.name} project={p} languages={languages} />)}
              </Grid>
            )}
          </>
        )}
      </Page>

      <NewDubDialog key={dialog.key} open={dialog.open} file={dialog.file}
        onOpenChange={(open) => setDialog((d) => ({ ...d, open, file: open ? d.file : null }))} />

      <DropOverlay visible={dragging} />
    </AppShell>
  )
}

function Grid({ children }: { children: ReactNode }) {
  return <div className="grid grid-cols-[repeat(auto-fill,minmax(260px,1fr))] gap-4">{children}</div>
}

/** Running projects first, then the most recently changed. */
function sortProjects(list: ProjectStatus[]) {
  return [...list].sort((a, b) => {
    const busy = Number(isBusy(b)) - Number(isBusy(a))
    if (busy) return busy
    return (b.modified ?? 0) - (a.modified ?? 0) || a.name.localeCompare(b.name)
  })
}

/**
 * Files dragged anywhere over the page. Returns whether a drag is over the page now; dragover fires every few
 * milliseconds while it is, so the flag clears shortly after the last one instead of counting enter and leave.
 */
function usePageDrop(enabled: boolean, onDrop: (files: File[]) => void) {
  const [dragging, setDragging] = useState(false)
  const timer = useRef<number | undefined>(undefined)
  const handler = useRef(onDrop)
  handler.current = onDrop

  useEffect(() => {
    const hasFiles = (e: DragEvent) => Boolean(e.dataTransfer?.types.includes("Files"))
    const over = (e: DragEvent) => {
      if (!hasFiles(e)) return
      e.preventDefault()
      if (e.dataTransfer) e.dataTransfer.dropEffect = "copy"
      if (enabled) setDragging(true)
      window.clearTimeout(timer.current)
      timer.current = window.setTimeout(() => setDragging(false), 150)
    }
    const drop = (e: DragEvent) => {
      if (!hasFiles(e)) return
      e.preventDefault()
      window.clearTimeout(timer.current)
      setDragging(false)
      // The dialog's own drop zone handles its drops and marks them handled.
      if (e.defaultPrevented && (e.target as HTMLElement | null)?.closest?.("[role=dialog]")) return
      const files = Array.from(e.dataTransfer?.files ?? [])
      if (files.length) handler.current(files)
    }
    window.addEventListener("dragover", over)
    window.addEventListener("drop", drop)
    return () => {
      window.removeEventListener("dragover", over)
      window.removeEventListener("drop", drop)
      window.clearTimeout(timer.current)
    }
  }, [enabled])

  return dragging && enabled
}

function DropOverlay({ visible }: { visible: boolean }) {
  const t = useT()
  return (
    <div aria-hidden={!visible} role="presentation"
      className={cn(
        "pointer-events-none fixed inset-0 z-50 grid place-items-center bg-background/75 p-4 backdrop-blur-sm transition-[opacity,visibility] duration-150",
        visible ? "visible opacity-100" : "invisible opacity-0",
      )}>
      <div className="absolute inset-4 rounded-2xl border-2 border-dashed border-brand/70" />
      <div className="relative flex flex-col items-center gap-3 text-center">
        <div className="grid size-16 place-items-center rounded-2xl bg-brand text-brand-foreground shadow-lg">
          <Upload className="size-7" />
        </div>
        <p className="text-lg font-extrabold tracking-tight">{t("projects.drop.title")}</p>
        <p className="text-[13px] text-muted-foreground">{t("projects.zone.formats")}</p>
      </div>
    </div>
  )
}

function EmptyProjects({ onNew }: { onNew: () => void }) {
  const t = useT()
  const [art, setArt] = useState(true)
  return (
    <div className="flex flex-col items-center rounded-2xl border border-dashed bg-panel/50 px-6 py-14 text-center">
      {art ? (
        <img src="/empty-projects.png" alt="" draggable={false} onError={() => setArt(false)}
          className="mb-5 h-40 w-auto select-none object-contain" />
      ) : (
        <div className="mb-5 grid size-16 place-items-center rounded-2xl border bg-panel text-muted-foreground shadow-xs">
          <Film className="size-7" strokeWidth={1.5} />
        </div>
      )}
      <h2 className="text-lg font-extrabold tracking-tight">{t("projects.empty.title")}</h2>
      <Button onClick={onNew} className="mt-5 h-9 gap-1.5 bg-brand px-4 font-bold text-brand-foreground hover:bg-brand/90">
        <Plus className="size-4" strokeWidth={2.5} />
        {t("projects.empty.action")}
      </Button>
    </div>
  )
}

function LoadError({ message, onRetry, retrying }: { message: string; onRetry: () => void; retrying: boolean }) {
  const t = useT()
  return (
    <div className="flex flex-col items-center rounded-2xl border border-bad/30 bg-bad-soft px-6 py-12 text-center">
      <TriangleAlert className="mb-3 size-6 text-bad" />
      <p className="text-[14px] font-bold">{t("projects.loadError")}</p>
      <p className="mt-1 max-w-lg font-mono text-xs break-all text-muted-foreground">{message}</p>
      <Button variant="outline" size="sm" onClick={onRetry} disabled={retrying} className="mt-4">
        <RotateCw className={cn(retrying && "animate-spin")} />
        {t("common.retry")}
      </Button>
    </div>
  )
}
