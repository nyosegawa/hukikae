import { Pause, Play } from "lucide-react"
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { Spinner } from "@/components/ui/spinner"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { cn } from "@/lib/utils"

/** One sound at a time across the page: starting one stops the other. A source may be a URL or a function that
 *  makes one first (a voice sample TTS has to read), during which the key shows as loading. */
interface Player {
  playing: string | null
  loading: string | null
  progress: number
  toggle: (key: string, source: string | (() => Promise<string>)) => void
  stop: () => void
}

const Ctx = createContext<Player | null>(null)

export function PlayerProvider({ children }: { children: ReactNode }) {
  const audio = useRef<HTMLAudioElement | null>(null)
  const pending = useRef<string | null>(null)
  const [playing, setPlaying] = useState<string | null>(null)
  const [loading, setLoading] = useState<string | null>(null)
  const [progress, setProgress] = useState(0)

  const stop = useCallback(() => {
    pending.current = null
    if (audio.current) {
      audio.current.pause()
      audio.current.src = ""
      audio.current = null
    }
    setPlaying(null)
    setLoading(null)
    setProgress(0)
  }, [])

  const toggle = useCallback((key: string, source: string | (() => Promise<string>)) => {
    if (playing === key || loading === key) {
      stop()
      return
    }
    stop()
    pending.current = key
    const start = (url: string) => {
      if (pending.current !== key) return
      const a = new Audio(url)
      audio.current = a
      a.ontimeupdate = () => setProgress(a.duration ? a.currentTime / a.duration : 0)
      a.onended = () => {
        if (audio.current === a) stop()
      }
      a.onerror = () => {
        if (audio.current === a) stop()
      }
      setLoading(key)
      a.play().then(() => {
        if (audio.current !== a) return
        setLoading(null)
        setPlaying(key)
      }).catch(() => {
        if (audio.current === a) stop()
      })
    }
    if (typeof source === "string") {
      start(source)
      return
    }
    setLoading(key)
    source().then(start).catch((e: Error) => {
      if (pending.current === key) stop()
      toast.error(e.message)
    })
  }, [playing, loading, stop])

  useEffect(() => stop, [stop])
  const value = useMemo(() => ({ playing, loading, progress, toggle, stop }), [playing, loading, progress, toggle, stop])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function usePlayer() {
  const p = useContext(Ctx)
  if (!p) throw new Error("usePlayer outside PlayerProvider")
  return p
}

/** A round play button for one sound, with a ring that fills as it plays. */
export function PlayButton({ id, source, label, size = "icon-sm", variant = "outline", className, disabled }: {
  id: string
  source: string | (() => Promise<string>)
  label: string
  size?: "icon-xs" | "icon-sm" | "icon"
  variant?: "outline" | "ghost" | "secondary"
  className?: string
  disabled?: boolean
}) {
  const { playing, loading, progress, toggle } = usePlayer()
  const on = playing === id
  const busy = loading === id
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button type="button" variant={variant} size={size} disabled={disabled} aria-label={label} aria-pressed={on}
          onClick={(e) => {
            e.stopPropagation()
            toggle(id, source)
          }}
          className={cn("relative shrink-0 rounded-full", on && "border-brand/50 text-brand", className)}>
          {busy ? <Spinner className="size-3.5" /> : on ? <Pause className="fill-current" /> : <Play className="fill-current" />}
          {on && (
            <svg className="pointer-events-none absolute inset-[-2px] -rotate-90" viewBox="0 0 36 36" aria-hidden>
              <circle cx="18" cy="18" r="16.5" fill="none" stroke="var(--brand)" strokeWidth="2"
                strokeDasharray={`${Math.max(0.01, progress) * 103.7} 103.7`} strokeLinecap="round" />
            </svg>
          )}
        </Button>
      </TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  )
}
