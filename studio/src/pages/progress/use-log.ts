import { useEffect, useRef, useState } from "react"
import { api, isGone } from "@/lib/api"

/** Lines kept on screen; older ones are dropped. */
const CAP = 2000
/** The server returns at most this many bytes from the end of the log. */
const WINDOW = 200_000
const POLL_MS = 1500

export interface LogState {
  lines: string[]
  /** The end of the studio's own log of a run that failed, for the alert. */
  failure: string
  loaded: boolean
}

/** The pipeline's log (logs/pipeline.log): read once, then polled for new lines while the project is busy.
 *  `run` names the studio's last run (its start and exit), so the log is read again when that run ends. */
export function useLog(name: string, busy: boolean, run = ""): LogState {
  const [state, setState] = useState<LogState>({ lines: [], failure: "", loaded: false })
  const offset = useRef(0)
  const rest = useRef("") // an unfinished last line, completed by the next read

  useEffect(() => {
    offset.current = 0
    rest.current = ""
    setState({ lines: [], failure: "", loaded: false })
  }, [name])

  useEffect(() => {
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const read = async () => {
      let gone = false // a deleted project, whose last status may still say busy
      try {
        const r = await api.log(name, offset.current)
        if (cancelled) return
        const reset = r.next < offset.current // the log was started anew
        const from = reset ? 0 : offset.current
        let text = r.text
        if (r.next - from > WINDOW) {
          // The read began inside a line; drop it, and whatever was waiting to be completed.
          const nl = text.indexOf("\n")
          text = nl >= 0 ? text.slice(nl + 1) : ""
        } else if (!reset) {
          text = rest.current + text
        }
        const parts = text.split("\n")
        rest.current = parts.pop() ?? ""
        offset.current = r.next
        setState((s) => {
          if (!reset && !parts.length && s.failure === r.failure && s.loaded) return s
          const base = reset ? [] : s.lines
          return { lines: parts.length ? [...base, ...parts].slice(-CAP) : base, failure: r.failure, loaded: true }
        })
      } catch (e) {
        gone = isGone(e)
        if (!cancelled) setState((s) => (s.loaded ? s : { ...s, loaded: true }))
      }
      if (!cancelled && busy && !gone) timer = setTimeout(read, POLL_MS)
    }
    read()
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [name, busy, run])

  return state
}
