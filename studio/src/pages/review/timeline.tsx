import { useQuery } from "@tanstack/react-query"
import { ZoomIn, ZoomOut } from "lucide-react"
import { useTheme } from "next-themes"
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import { Kbd } from "@/components/ui/kbd"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { media } from "@/lib/api"
import { clock } from "@/lib/format"
import { useT } from "@/lib/i18n"
import { displayName } from "@/lib/speakers"
import type { Character, Line } from "@/lib/types"
import { cn } from "@/lib/utils"

const RULER = 22
const LINES = 46
const MIN_SPAN = 2
const SNAP_PX = 6
const EDGE_PX = 6
const MIN_LINE = 0.2
const TICKS = [0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1200]

export interface View { start: number; span: number }

function lanes(h: number) {
  const wave = Math.max(18, (h - RULER - LINES) / 2)
  return {
    ruler: [0, RULER] as const,
    original: [RULER, RULER + wave] as const,
    lines: [RULER + wave, RULER + wave + LINES] as const,
    dub: [RULER + wave + LINES, h] as const,
  }
}

function usePeaks(project: string, kind: "original" | "dub", version: number | undefined, enabled: boolean) {
  return useQuery({
    queryKey: ["peaks", project, kind, version],
    enabled,
    staleTime: Infinity,
    queryFn: async () => {
      const res = await fetch(media.peaks(project, kind))
      if (!res.ok) return null
      const rate = Number(res.headers.get("X-Peaks-Per-Second") ?? 100)
      return { rate, data: new Uint8Array(await res.arrayBuffer()) }
    },
  })
}

/** Colours the canvas draws with, read from the theme's CSS variables. */
function readColors(slots: number) {
  const css = getComputedStyle(document.documentElement)
  const v = (n: string) => css.getPropertyValue(n).trim()
  return {
    fg: v("--foreground"), muted: v("--muted-foreground"), border: v("--border"), grid: v("--grid"),
    panel: v("--panel"), sunken: v("--sunken"), brand: v("--brand"), wave: v("--wave"), waveDub: v("--wave-dub"),
    warn: v("--warn"), info: v("--info"), other: v("--spk-other"),
    spk: Array.from({ length: slots }, (_, i) => v(`--spk-${i + 1}`)),
    dark: document.documentElement.classList.contains("dark"),
  }
}

type Drag =
  | { kind: "seek" }
  | { kind: "edge"; edge: "start" | "end"; id: string; start: number; end: number }
  | { kind: "move"; id: string; start: number; end: number; t0: number; moved: boolean }
  | { kind: "pending"; id: string; t0: number; x0: number }

/** Original audio, the lines as blocks coloured by speaker, and the dubbed audio, on one time axis. Clicking seeks
 *  and picks lines; the selected line's edges and body can be dragged to retime it, snapping to cuts and the
 *  playhead (hold Alt to turn snapping off). Scroll to pan, pinch or Ctrl/⌘-scroll to zoom. */
export function Timeline({ project, lines, characters, colors, cuts, duration, time, playing, follow, selected, timing,
  dubVersion, hasDub, onSeek, onSelect, onPlayLine, onTiming, onAddAt, view, setView }: {
  project: string
  lines: Line[]
  characters: Character[]
  colors: Map<string, string>
  cuts: number[]
  duration: number
  time: number
  playing: boolean
  /** keep the playhead in view while playing */
  follow: boolean
  selected: string | null
  timing: { start: number; end: number } | null
  dubVersion?: number
  hasDub: boolean
  onSeek: (t: number) => void
  onSelect: (id: string) => void
  onPlayLine: (id: string) => void
  onTiming: (start: number, end: number) => void
  onAddAt: (t: number) => void
  view: View
  setView: (f: (v: View) => View) => void
}) {
  const t = useT()
  const { resolvedTheme } = useTheme()
  const wrap = useRef<HTMLDivElement>(null)
  const base = useRef<HTMLCanvasElement>(null)
  const over = useRef<HTMLCanvasElement>(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const [hover, setHover] = useState<number | null>(null)
  const [cursor, setCursor] = useState("default")
  const [fontsReady, setFontsReady] = useState(false)
  const drag = useRef<Drag | null>(null)
  const [preview, setPreview] = useState<{ id: string; start: number; end: number } | null>(null)
  const original = usePeaks(project, "original", undefined, true)
  const dub = usePeaks(project, "dub", dubVersion, hasDub)

  const slotOf = useMemo(() => {
    const m = new Map<string, number>()
    characters.forEach((c, i) => m.set(c.speaker_id, i))
    return m
  }, [characters])

  useLayoutEffect(() => {
    const el = wrap.current
    if (!el) return
    const ro = new ResizeObserver(([e]) => setSize({ w: e.contentRect.width, h: e.contentRect.height }))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  useEffect(() => {
    document.fonts.ready.then(() => setFontsReady(true))
  }, [])

  const pps = size.w > 0 ? size.w / view.span : 1
  const xOf = useCallback((s: number) => (s - view.start) * pps, [view.start, pps])
  const tOf = useCallback((x: number) => view.start + x / pps, [view.start, pps])

  // Keep the playhead in view while playing.
  useEffect(() => {
    if (!follow || !playing) return
    if (time < view.start || time > view.start + view.span * 0.94) {
      setView((v) => ({ ...v, start: clampStart(time - v.span * 0.06, v.span, duration) }))
    }
  }, [time, playing, follow, view.start, view.span, duration, setView])

  // Bring the selected line into view when it is picked elsewhere.
  useEffect(() => {
    const l = lines.find((x) => x.id === selected)
    if (!l) return
    setView((v) => {
      if (l.start >= v.start && l.end <= v.start + v.span) return v
      const span = Math.max(v.span, Math.min(duration, (l.end - l.start) * 1.6))
      return { span, start: clampStart((l.start + l.end) / 2 - span / 2, span, duration) }
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected])

  const shown = useCallback((l: Line) => {
    if (preview && preview.id === l.id) return { start: preview.start, end: preview.end }
    if (timing && l.id === selected) return timing
    return { start: l.start, end: l.end }
  }, [preview, timing, selected])

  // ------------------------------------------------------------------ the static layer
  useEffect(() => {
    const cv = base.current
    if (!cv || !size.w || !size.h) return
    const dpr = window.devicePixelRatio || 1
    cv.width = Math.round(size.w * dpr)
    cv.height = Math.round(size.h * dpr)
    const ctx = cv.getContext("2d")!
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, size.w, size.h)
    const c = readColors(8)
    const L = lanes(size.h)
    const v0 = view.start
    const v1 = view.start + view.span
    const colorOf = (sid: string) => {
      const i = slotOf.get(sid)
      return i !== undefined && i < 8 ? c.spk[i] : c.other
    }

    // lanes
    ctx.fillStyle = c.sunken
    ctx.fillRect(0, L.lines[0], size.w, LINES)
    ctx.fillStyle = c.border
    for (const y of [L.original[0], L.lines[0], L.lines[1]]) ctx.fillRect(0, Math.round(y) - 0.5, size.w, 1)

    // ruler
    const step = TICKS.find((s) => s * pps >= 72) ?? TICKS[TICKS.length - 1]
    const minor = step / (step >= 1 && [2, 20, 120, 1200].includes(step) ? 4 : 5)
    ctx.font = `500 10px ${getComputedStyle(document.body).fontFamily}`
    ctx.textBaseline = "middle"
    for (let s = Math.floor(v0 / minor) * minor; s <= v1; s += minor) {
      const x = Math.round(xOf(s)) + 0.5
      const major = Math.abs(s / step - Math.round(s / step)) < 1e-6
      ctx.fillStyle = major ? c.muted : c.grid
      ctx.fillRect(x, major ? RULER - 8 : RULER - 4, 1, major ? 8 : 4)
      if (major) {
        ctx.fillStyle = c.grid
        ctx.fillRect(x, RULER, 1, size.h - RULER)
        ctx.fillStyle = c.muted
        ctx.fillText(clock(Math.max(0, s), step < 1 ? 1 : 0), x + 4, RULER / 2 - 1)
      }
    }

    // waveforms
    const wave = (peaks: { rate: number; data: Uint8Array } | null | undefined, y0: number, y1: number,
      color: string, spans?: { start: number; end: number; color: string }[]) => {
      if (!peaks) return
      const mid = (y0 + y1) / 2
      const half = (y1 - y0) / 2 - 3
      const cols = Math.ceil(size.w * dpr)
      const per = 1 / (pps * dpr)
      const bars = new Float32Array(cols)
      for (let i = 0; i < cols; i++) {
        const a = Math.floor((v0 + i * per) * peaks.rate)
        const b = Math.max(a + 1, Math.floor((v0 + (i + 1) * per) * peaks.rate))
        let m = 0
        for (let k = Math.max(0, a); k < Math.min(b, peaks.data.length); k++) if (peaks.data[k] > m) m = peaks.data[k]
        bars[i] = (m / 255) * half
      }
      const paint = (fill: string, from = 0, to = cols) => {
        ctx.fillStyle = fill
        for (let i = Math.max(0, from); i < Math.min(cols, to); i++) {
          const h = Math.max(0.5, bars[i])
          ctx.fillRect(i / dpr, mid - h, 1 / dpr, h * 2)
        }
      }
      paint(color)
      for (const sp of spans ?? []) {
        if (sp.end < v0 || sp.start > v1) continue
        ctx.globalAlpha = c.dark ? 0.85 : 0.75
        paint(sp.color, Math.floor((sp.start - v0) * pps * dpr), Math.ceil((sp.end - v0) * pps * dpr))
        ctx.globalAlpha = 1
      }
    }
    const visible = lines.filter((l) => {
      const s = shown(l)
      return s.end >= v0 && s.start <= v1
    })
    wave(original.data, L.original[0], L.original[1], c.wave,
      visible.filter((l) => !l.mute).map((l) => ({ ...shown(l), color: colorOf(l.speaker_id) })))
    wave(dub.data, L.dub[0], L.dub[1], c.waveDub)

    // cuts
    ctx.save()
    ctx.setLineDash([3, 3])
    ctx.strokeStyle = c.muted
    ctx.globalAlpha = 0.5
    for (const cut of cuts) {
      if (cut < v0 || cut > v1) continue
      const x = Math.round(xOf(cut)) + 0.5
      ctx.beginPath()
      ctx.moveTo(x, RULER)
      ctx.lineTo(x, size.h)
      ctx.stroke()
    }
    ctx.restore()

    // line blocks
    const y0 = L.lines[0] + 5
    const bh = LINES - 14
    ctx.font = `700 11px ${getComputedStyle(document.body).fontFamily}`
    for (const l of visible) {
      const s = shown(l)
      const x0 = xOf(s.start)
      const x1 = Math.max(x0 + 3, xOf(s.end))
      const col = colorOf(l.speaker_id)
      const sel = l.id === selected
      ctx.save()
      roundRect(ctx, x0 + 0.5, y0, x1 - x0 - 1, bh, 4)
      ctx.globalAlpha = l.mute ? 0.12 : sel ? (c.dark ? 0.5 : 0.36) : c.dark ? 0.3 : 0.2
      ctx.fillStyle = col
      ctx.fill()
      ctx.globalAlpha = 1
      if (l.original) {
        ctx.setLineDash([3, 2])
        ctx.strokeStyle = col
        ctx.lineWidth = 1
        ctx.stroke()
        ctx.setLineDash([])
      }
      ctx.clip()
      ctx.fillStyle = col
      ctx.fillRect(x0, y0, 3, bh)
      if (x1 - x0 > 22) {
        ctx.fillStyle = l.mute ? c.muted : c.fg
        ctx.textBaseline = "middle"
        const label = l.mute || l.original ? l.transcript : l.dub
        ctx.fillText(fit(ctx, label, x1 - x0 - 12), x0 + 7, y0 + bh / 2 + 0.5)
      }
      ctx.restore()
      if (sel) {
        ctx.save()
        roundRect(ctx, x0 - 0.5, y0 - 1.5, x1 - x0 + 1, bh + 3, 5)
        ctx.strokeStyle = c.fg
        ctx.lineWidth = 1.5
        ctx.stroke()
        ctx.fillStyle = c.fg
        for (const ex of [x0, x1]) {
          roundRect(ctx, ex - 1.5, y0 + bh / 2 - 7, 3, 14, 1.5)
          ctx.fill()
        }
        ctx.restore()
      }
      // the take's own length under the block; past the line's end it shows in amber
      if (l.take && !l.mute && !l.original) {
        const tx1 = xOf(s.start + l.take.final_dur)
        const ty = y0 + bh + 3
        ctx.fillStyle = col
        ctx.globalAlpha = 0.7
        ctx.fillRect(x0, ty, Math.min(tx1, x1) - x0, 2.5)
        ctx.globalAlpha = 1
        if (tx1 > x1 + 1) {
          ctx.fillStyle = c.warn
          ctx.fillRect(x1, ty, tx1 - x1, 2.5)
        }
      }
      // what is left to check, as a dot on the block's top edge: amber for likely problems, blue for notes
      if (!l.checked && l.issues.length) {
        const warn = l.issues.some((i) => i.level === "warn")
        ctx.beginPath()
        ctx.arc(Math.max(x0 + 5, x1 - 6), y0 - 0.5, 3.2, 0, Math.PI * 2)
        ctx.fillStyle = warn ? c.warn : c.info
        ctx.strokeStyle = c.panel
        ctx.lineWidth = 1.5
        ctx.fill()
        ctx.stroke()
      }
    }
  }, [size, view, pps, xOf, lines, shown, selected, original.data, dub.data, cuts, slotOf, resolvedTheme, fontsReady])

  // ------------------------------------------------------------------ the moving layer
  useEffect(() => {
    const cv = over.current
    if (!cv || !size.w || !size.h) return
    const dpr = window.devicePixelRatio || 1
    if (cv.width !== Math.round(size.w * dpr)) cv.width = Math.round(size.w * dpr)
    if (cv.height !== Math.round(size.h * dpr)) cv.height = Math.round(size.h * dpr)
    const ctx = cv.getContext("2d")!
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, size.w, size.h)
    const c = readColors(0)
    if (hover !== null && drag.current?.kind !== "edge" && drag.current?.kind !== "move") {
      const x = Math.round(xOf(hover)) + 0.5
      ctx.fillStyle = c.muted
      ctx.globalAlpha = 0.5
      ctx.fillRect(x, RULER, 1, size.h - RULER)
      ctx.globalAlpha = 1
    }
    const x = Math.round(xOf(time))
    if (x >= -8 && x <= size.w + 8) {
      ctx.fillStyle = c.brand
      ctx.fillRect(x - 0.75, 0, 1.5, size.h)
      ctx.beginPath()
      ctx.moveTo(x - 5.5, 0)
      ctx.lineTo(x + 5.5, 0)
      ctx.lineTo(x + 5.5, 7)
      ctx.lineTo(x, 12)
      ctx.lineTo(x - 5.5, 7)
      ctx.closePath()
      ctx.fill()
    }
    if (hover !== null) {
      const label = clock(hover, 2)
      ctx.font = `700 10px ${getComputedStyle(document.body).fontFamily}`
      const w = ctx.measureText(label).width + 10
      const hx = Math.min(size.w - w - 2, Math.max(2, xOf(hover) - w / 2))
      ctx.fillStyle = c.fg
      roundRect(ctx, hx, 3, w, 15, 4)
      ctx.fill()
      ctx.fillStyle = c.panel
      ctx.textBaseline = "middle"
      ctx.fillText(label, hx + 5, 11)
    }
  }, [size, time, hover, xOf, resolvedTheme])

  // ------------------------------------------------------------------ input
  const L = lanes(size.h)

  const snap = useCallback((s: number, alt: boolean) => {
    if (alt) return s
    let best = s
    let dist = SNAP_PX / pps
    for (const p of [...cuts, time]) {
      if (Math.abs(p - s) < dist) {
        dist = Math.abs(p - s)
        best = p
      }
    }
    return best
  }, [cuts, time, pps])

  const hit = useCallback((x: number, y: number): { id: string; part: "start" | "end" | "body" } | null => {
    if (y < L.lines[0] || y > L.lines[1]) return null
    const sel = lines.find((l) => l.id === selected)
    if (sel) {
      const s = shown(sel)
      if (Math.abs(x - xOf(s.start)) <= EDGE_PX) return { id: sel.id, part: "start" }
      if (Math.abs(x - xOf(s.end)) <= EDGE_PX) return { id: sel.id, part: "end" }
    }
    const at = tOf(x)
    const under = lines.filter((l) => {
      const s = shown(l)
      return s.start <= at && at <= s.end
    })
    if (!under.length) return null
    const pick = under.find((l) => l.id === selected) ?? under.reduce((a, b) => (b.end - b.start < a.end - a.start ? b : a))
    return { id: pick.id, part: "body" }
  }, [L.lines, lines, selected, shown, xOf, tOf])

  const point = (e: React.PointerEvent | React.MouseEvent) => {
    const r = over.current!.getBoundingClientRect()
    return { x: e.clientX - r.left, y: e.clientY - r.top }
  }

  const onPointerDown = (e: React.PointerEvent) => {
    if (e.button !== 0) return
    const { x, y } = point(e)
    over.current!.setPointerCapture(e.pointerId)
    const h = hit(x, y)
    if (h && h.id === selected && h.part !== "body") {
      const l = lines.find((q) => q.id === h.id)!
      drag.current = { kind: "edge", edge: h.part, id: h.id, ...shown(l) }
      return
    }
    if (h) {
      if (h.id === selected) {
        const l = lines.find((q) => q.id === h.id)!
        drag.current = { kind: "move", id: h.id, ...shown(l), t0: tOf(x), moved: false }
      } else {
        drag.current = { kind: "pending", id: h.id, t0: tOf(x), x0: x }
        onSelect(h.id)
      }
      return
    }
    drag.current = { kind: "seek" }
    onSeek(Math.max(0, Math.min(duration, tOf(x))))
  }

  const onPointerMove = (e: React.PointerEvent) => {
    const { x, y } = point(e)
    const at = Math.max(0, Math.min(duration, tOf(x)))
    setHover(at)
    const d = drag.current
    if (!d) {
      const h = hit(x, y)
      setCursor(h && h.id === selected ? (h.part === "body" ? "grab" : "ew-resize") : h ? "pointer" : "text")
      return
    }
    if (d.kind === "seek") onSeek(at)
    else if (d.kind === "edge") {
      const s = snap(at, e.altKey)
      const next = d.edge === "start"
        ? { start: Math.min(s, d.end - MIN_LINE), end: d.end }
        : { start: d.start, end: Math.max(s, d.start + MIN_LINE) }
      setPreview({ id: d.id, ...next })
    } else if (d.kind === "move") {
      const delta = at - d.t0
      if (!d.moved && Math.abs(delta * pps) < 3) return
      d.moved = true
      setCursor("grabbing")
      let start = Math.max(0, d.start + delta)
      const len = d.end - d.start
      const snapped = snap(start, e.altKey)
      const snappedEnd = snap(start + len, e.altKey)
      if (snapped !== start) start = snapped
      else if (snappedEnd !== start + len) start = snappedEnd - len
      start = Math.min(start, duration - len)
      setPreview({ id: d.id, start, end: start + len })
    }
  }

  const onPointerUp = () => {
    const d = drag.current
    drag.current = null
    if (!d) return
    if ((d.kind === "edge" || (d.kind === "move" && d.moved)) && preview) {
      onTiming(preview.start, preview.end)
      setPreview(null)
    } else if (d.kind === "move" && !d.moved) {
      onSeek(d.t0)
    } else if (d.kind === "pending") {
      const l = lines.find((q) => q.id === d.id)
      if (l) onSeek(l.start)
    }
  }

  const onDoubleClick = (e: React.MouseEvent) => {
    const { x, y } = point(e)
    const h = hit(x, y)
    if (h) onPlayLine(h.id)
    else if (y >= L.lines[0] && y <= L.lines[1]) onAddAt(tOf(x))
  }

  // Wheel zooms with Ctrl/⌘ or a pinch, and pans otherwise. It is bound by hand so it can prevent the page scroll.
  useEffect(() => {
    const el = over.current
    if (!el) return
    const onWheel = (e: WheelEvent) => {
      e.preventDefault()
      const r = el.getBoundingClientRect()
      const x = e.clientX - r.left
      if (e.ctrlKey || e.metaKey) {
        const f = Math.exp(e.deltaY * 0.0025)
        setView((v) => {
          const span = Math.max(MIN_SPAN, Math.min(Math.max(duration, MIN_SPAN), v.span * f))
          const anchor = v.start + (x / r.width) * v.span
          return { span, start: clampStart(anchor - (x / r.width) * span, span, duration) }
        })
      } else {
        const d = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY
        setView((v) => ({ ...v, start: clampStart(v.start + (d / r.width) * v.span, v.span, duration) }))
      }
    }
    el.addEventListener("wheel", onWheel, { passive: false })
    return () => el.removeEventListener("wheel", onWheel)
  }, [duration, setView])

  const zoom = (f: number) => setView((v) => {
    const span = Math.max(MIN_SPAN, Math.min(Math.max(duration, MIN_SPAN), v.span * f))
    const anchor = time >= v.start && time <= v.start + v.span ? time : v.start + v.span / 2
    const ratio = (anchor - v.start) / v.span
    return { span, start: clampStart(anchor - ratio * span, span, duration) }
  })

  const speakers = useMemo(() => characters.filter((c) => c.lines > 0), [characters])

  return (
    <div className="flex h-full flex-col bg-panel">
      <div className="flex h-9 shrink-0 items-center gap-3 border-b pr-2 pl-3">
        <div className="no-scrollbar flex min-w-0 flex-1 items-center gap-3 overflow-x-auto">
          {speakers.map((c) => (
            <span key={c.speaker_id} className="flex shrink-0 items-center gap-1.5 text-[11px] font-medium text-muted-foreground">
              <span className="size-2.5 rounded-[3px]" style={{ background: colors.get(c.speaker_id) }} />
              {displayName(c)}
            </span>
          ))}
        </div>
        <span className="tabular text-[11px] text-muted-foreground">
          {clock(view.start, 0)}–{clock(Math.min(duration, view.start + view.span), 0)}
        </span>
        <div className="flex items-center gap-0.5">
          <Tooltip>
            <TooltipTrigger asChild>
              <Button variant="ghost" size="icon-sm" onClick={() => zoom(1.5)} aria-label={t("rev.tl.zoomOut")}><ZoomOut /></Button>
            </TooltipTrigger>
            <TooltipContent>{t("rev.tl.zoomOut")} <Kbd>-</Kbd></TooltipContent>
          </Tooltip>
          <Tooltip>
            <TooltipTrigger asChild>
              <Button variant="ghost" size="icon-sm" onClick={() => zoom(1 / 1.5)} aria-label={t("rev.tl.zoomIn")}><ZoomIn /></Button>
            </TooltipTrigger>
            <TooltipContent>{t("rev.tl.zoomIn")} <Kbd>+</Kbd></TooltipContent>
          </Tooltip>
        </div>
      </div>
      <div className="flex min-h-0 flex-1">
        <div className="relative w-14 shrink-0 border-r bg-panel text-[10px] font-bold text-muted-foreground">
          {([["original", "rev.tl.original"], ["lines", "rev.tl.lines"], ["dub", "rev.tl.dub"]] as const).map(([k, key]) => (
            <span key={k} className="absolute right-2 left-2 -translate-y-1/2 text-right"
              style={{ top: (L[k][0] + L[k][1]) / 2 }}>
              {t(key)}
            </span>
          ))}
        </div>
        <div ref={wrap} className="relative min-w-0 flex-1 select-none">
          <canvas ref={base} className="absolute inset-0 size-full" />
          <canvas ref={over} className={cn("absolute inset-0 size-full touch-none")} style={{ cursor }}
            onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp}
            onPointerLeave={() => !drag.current && setHover(null)} onDoubleClick={onDoubleClick} />
        </div>
      </div>
    </div>
  )
}

export function clampStart(start: number, span: number, duration: number) {
  return Math.max(0, Math.min(start, Math.max(0, duration - span)))
}

function roundRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath()
  ctx.roundRect(x, y, Math.max(0, w), h, Math.min(r, w / 2, h / 2))
}

function fit(ctx: CanvasRenderingContext2D, text: string, width: number) {
  if (ctx.measureText(text).width <= width) return text
  const chars = Array.from(text)
  let lo = 0
  let hi = chars.length
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1
    if (ctx.measureText(chars.slice(0, mid).join("") + "…").width <= width) lo = mid
    else hi = mid - 1
  }
  return lo ? chars.slice(0, lo).join("") + "…" : ""
}
