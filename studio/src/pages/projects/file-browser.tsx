import { keepPreviousData, useQuery } from "@tanstack/react-query"
import {
  ArrowUp, ChevronRight, Clapperboard, Download, FileVideo, Folder, House, Monitor, TriangleAlert,
} from "lucide-react"
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react"
import { Button } from "@/components/ui/button"
import { Spinner } from "@/components/ui/spinner"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { api } from "@/lib/api"
import { bytes } from "@/lib/format"
import { useT, type Key } from "@/lib/i18n"
import { cn } from "@/lib/utils"

const STORE = "hukikae.browse"

type Entry = { name: string; path: string; dir: boolean; size?: number }

const PLACE_ICON: Record<string, typeof House> = { "~": House, Downloads: Download, Movies: Clapperboard, Desktop: Monitor }

/** Folders and videos on the machine the studio runs on; a video is used where it is, without uploading it. */
export function FileBrowser({ onChoose }: { onChoose: (entry: { path: string; name: string; size?: number }) => void }) {
  const t = useT()
  const [path, setPath] = useState(() => localStorage.getItem(STORE) ?? "")
  const [selected, setSelected] = useState<string | null>(null)
  const list = useRef<HTMLDivElement>(null)

  const q = useQuery({
    queryKey: ["browse", path],
    queryFn: () => api.browse(path),
    placeholderData: keepPreviousData,
    staleTime: 10_000,
    retry: false,
  })
  const data = q.data

  useEffect(() => {
    if (data && !q.isPlaceholderData) localStorage.setItem(STORE, data.path)
  }, [data, q.isPlaceholderData])

  const go = (p: string) => {
    setSelected(null)
    setPath(p)
  }

  const entries = useMemo(() => data?.entries ?? [], [data])
  const chosen = entries.find((e) => e.path === selected)

  const activate = (e: Entry) => {
    if (e.dir) go(e.path)
    else onChoose({ path: e.path, name: e.name, size: e.size })
  }

  const onKey = (ev: KeyboardEvent<HTMLDivElement>) => {
    if (!entries.length) return
    const i = entries.findIndex((e) => e.path === selected)
    let next = -1
    if (ev.key === "ArrowDown") next = Math.min(entries.length - 1, i + 1)
    else if (ev.key === "ArrowUp") next = Math.max(0, i === -1 ? 0 : i - 1)
    else if (ev.key === "Home") next = 0
    else if (ev.key === "End") next = entries.length - 1
    else if (ev.key === "Enter" && chosen) {
      ev.preventDefault()
      activate(chosen)
      return
    } else if ((ev.key === "Backspace" || (ev.key === "ArrowLeft" && ev.metaKey)) && data?.parent) {
      ev.preventDefault()
      go(data.parent)
      return
    }
    if (next >= 0) {
      ev.preventDefault()
      setSelected(entries[next].path)
      list.current?.querySelector<HTMLElement>(`[data-index="${next}"]`)?.focus()
    }
  }

  const home = data?.places[0]?.path
  const crumbs = useMemo(() => breadcrumbs(data?.path ?? "", home), [data?.path, home])

  return (
    <div className="overflow-hidden rounded-xl border bg-panel">
      <div className="flex items-center gap-1 overflow-x-auto border-b bg-muted/40 px-1.5 py-1.5 no-scrollbar">
        {(data?.places ?? []).map((pl) => {
          const Icon = PLACE_ICON[pl.name] ?? Folder
          const label = pl.name === "~" ? t("projects.place.home") : placeLabel(t, pl.name)
          const active = data?.path === pl.path
          return (
            <button key={pl.path} type="button" onClick={() => go(pl.path)}
              className={cn(
                "flex h-7 shrink-0 items-center gap-1.5 rounded-md px-2 text-xs font-medium text-muted-foreground transition-colors",
                "hover:bg-background hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none",
                active && "bg-background text-foreground shadow-xs",
              )}>
              <Icon className="size-3.5" />
              {label}
            </button>
          )
        })}
      </div>

      <div className="flex h-9 items-center gap-1 border-b px-1.5">
        <Tooltip>
          <TooltipTrigger asChild>
            <Button type="button" variant="ghost" size="icon-xs" disabled={!data?.parent}
              onClick={() => data?.parent && go(data.parent)} aria-label={t("projects.browse.up")}>
              <ArrowUp />
            </Button>
          </TooltipTrigger>
          <TooltipContent>{t("projects.browse.up")}</TooltipContent>
        </Tooltip>
        <nav className="flex min-w-0 flex-1 items-center overflow-x-auto text-xs no-scrollbar" aria-label={data?.path}>
          {crumbs.map((c, i) => (
            <span key={c.path} className="flex shrink-0 items-center">
              {i > 0 && <ChevronRight className="mx-0.5 size-3 text-muted-foreground/50" aria-hidden />}
              <button type="button" onClick={() => go(c.path)}
                className={cn(
                  "flex items-center gap-1 rounded px-1 py-0.5 hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none",
                  i === crumbs.length - 1 ? "font-semibold text-foreground" : "text-muted-foreground",
                )}>
                {c.home ? <><House className="size-3" /><span className="sr-only">{t("projects.place.home")}</span></> : c.name}
              </button>
            </span>
          ))}
        </nav>
        {q.isFetching && <Spinner className="mr-1 size-3.5 text-muted-foreground" />}
      </div>

      <div ref={list} role="listbox" aria-label={data?.path} tabIndex={-1} onKeyDown={onKey}
        className="h-64 overflow-y-auto p-1 scrollbar-thin">
        {q.isPending ? (
          <div className="space-y-1 p-1">
            {Array.from({ length: 6 }, (_, i) => (
              <div key={i} className="flex h-8 items-center gap-2.5 px-2">
                <div className="size-4 animate-pulse rounded bg-muted" />
                <div className="h-3 animate-pulse rounded bg-muted" style={{ width: `${35 + ((i * 17) % 40)}%` }} />
              </div>
            ))}
          </div>
        ) : q.isError && !data ? (
          <div className="grid h-full place-items-center p-6 text-center">
            <div className="flex flex-col items-center gap-2 text-[13px] text-muted-foreground">
              <TriangleAlert className="size-5 text-bad" />
              <p className="font-medium text-foreground">{t("projects.browse.error")}</p>
              <p className="text-xs">{q.error.message}</p>
            </div>
          </div>
        ) : entries.length === 0 ? (
          <div className="grid h-full place-items-center p-6 text-center text-[13px] text-muted-foreground">
            <div className="flex flex-col items-center gap-2">
              <Folder className="size-6 opacity-50" strokeWidth={1.5} />
              {t("projects.browse.empty")}
            </div>
          </div>
        ) : (
          entries.map((e, i) => {
            const isSel = e.path === selected
            return (
              <button key={e.path} type="button" role="option" aria-selected={isSel} data-index={i}
                tabIndex={isSel || (!selected && i === 0) ? 0 : -1}
                onClick={() => setSelected(e.path)} onDoubleClick={() => activate(e)}
                className={cn(
                  "flex h-8 w-full items-center gap-2.5 rounded-md px-2 text-left text-[13px] outline-none transition-colors",
                  "focus-visible:ring-2 focus-visible:ring-ring/50",
                  isSel ? "bg-brand-soft text-foreground ring-1 ring-brand/30" : "hover:bg-muted/70",
                )}>
                {e.dir ? (
                  <Folder className="size-4 shrink-0 fill-current/15 text-muted-foreground" />
                ) : (
                  <FileVideo className="size-4 shrink-0 text-info" />
                )}
                <span className={cn("min-w-0 flex-1 truncate", !e.dir && "font-medium")}>{e.name}</span>
                {e.dir ? (
                  <ChevronRight className="size-3.5 shrink-0 text-muted-foreground/60" />
                ) : (
                  e.size !== undefined && <span className="shrink-0 text-xs text-muted-foreground tabular">{bytes(e.size)}</span>
                )}
              </button>
            )
          })
        )}
      </div>

      <div className="flex min-h-11 items-center gap-3 border-t bg-muted/30 px-3 py-1.5">
        <p className="min-w-0 flex-1 truncate text-xs text-muted-foreground">
          {chosen && !chosen.dir ? t("projects.browse.selected", { name: chosen.name }) : null}
        </p>
        <Button type="button" size="sm" disabled={!chosen || chosen.dir}
          onClick={() => chosen && !chosen.dir && activate(chosen)}>
          {t("projects.browse.use")}
        </Button>
      </div>
    </div>
  )
}

function placeLabel(t: (k: Key) => string, name: string) {
  if (name === "Downloads" || name === "Movies" || name === "Desktop") return t(`projects.place.${name}`)
  return name
}

/** "/Users/me/Movies" -> [~, Movies] when home is /Users/me, else [/, Users, me, Movies]. */
function breadcrumbs(path: string, home?: string) {
  if (!path) return []
  const out: { name: string; path: string; home?: boolean }[] = []
  let rest = path
  if (home && (path === home || path.startsWith(home + "/"))) {
    out.push({ name: "~", path: home, home: true })
    rest = path.slice(home.length)
  } else {
    out.push({ name: "/", path: "/" })
  }
  let acc = out[0].path === "/" ? "" : out[0].path
  for (const part of rest.split("/").filter(Boolean)) {
    acc = `${acc}/${part}`
    out.push({ name: part, path: acc })
  }
  return out
}
