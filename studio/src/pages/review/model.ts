import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { api, keys } from "@/lib/api"
import type { Line, LineEdit, LinesData } from "@/lib/types"

export type Filter = "all" | "check" | "changed"

/** A line still to be checked: something likely wrong was found on it and nobody has marked it as checked. */
export function needsCheck(l: Line) {
  return !l.checked && l.issues.some((i) => i.level === "warn")
}

export function flagged(l: Line) {
  return l.issues.some((i) => i.level === "warn")
}

export function lineMode(l: Pick<Line, "original" | "mute">): "dub" | "original" | "mute" {
  return l.mute ? "mute" : l.original ? "original" : "dub"
}

/** The parts of a line the inspector edits as text before saving. */
export interface Draft {
  dub: string
  reading: string
  /** the dub text the reading was made for; null for a reading typed by hand, which is saved as it is */
  readingOf: string | null
  say: string
  style: string
  start: number
  end: number
}

export function draftOf(l: Line): Draft {
  return { dub: l.dub, reading: l.reading, readingOf: l.dub, say: l.say, style: l.style, start: l.start, end: l.end }
}

const near = (a: number, b: number) => Math.abs(a - b) < 0.0005

/** What changed between a line and its draft, as an edit for the server. A reading made for other text than
 *  the dub is left out, so the server makes one for the dub. */
export function changes(l: Line, d: Draft): LineEdit {
  const e: LineEdit = {}
  const current = d.readingOf === null || d.readingOf === d.dub.trim()
  if (d.dub.trim() !== l.dub) e.dub = d.dub
  if (current && d.reading.trim() !== l.reading) e.reading = d.reading
  if (d.say.trim() !== l.say) e.say = d.say
  if (d.style.trim() !== l.style) e.style = d.style
  if (!near(d.start, l.start)) e.start = Math.round(d.start * 1000) / 1000
  if (!near(d.end, l.end)) e.end = Math.round(d.end * 1000) / 1000
  return e
}

export function isDirty(l: Line | undefined, d: Draft | null) {
  return Boolean(l && d && Object.keys(changes(l, d)).length)
}

export function matches(l: Line, q: string) {
  if (!q) return true
  const s = q.toLowerCase()
  return [l.dub, l.transcript, l.say, l.id].some((x) => x.toLowerCase().includes(s))
}

/** Edits to lines, kept in step with the cached lines and project so the screen answers at once. */
export function useLineMutations(name: string) {
  const qc = useQueryClient()
  // returned, so a mutation settles only once the screen shows its result
  const refresh = () => Promise.all([
    qc.invalidateQueries({ queryKey: keys.lines(name) }),
    qc.invalidateQueries({ queryKey: keys.project(name) }),
  ])
  const patchCache = (id: string, f: (l: Line) => Line) =>
    qc.setQueryData<LinesData>(keys.lines(name), (d) => d && { ...d, lines: d.lines.map((l) => (l.id === id ? f(l) : l)) })

  const edit = useMutation({
    mutationFn: ({ id, edit }: { id: string; edit: LineEdit }) => api.editLine(name, id, edit),
    onSuccess: refresh,
    onError: (e) => toast.error(e.message),
  })
  const check = useMutation({
    mutationFn: ({ id, checked }: { id: string; checked: boolean }) => api.setChecked(name, id, checked),
    // a refetch already on its way may have read the marks before this one: it must not undo it on screen
    onMutate: async ({ id, checked }) => {
      await qc.cancelQueries({ queryKey: keys.lines(name) })
      patchCache(id, (l) => ({ ...l, checked }))
    },
    onError: (e, { id, checked }) => {
      patchCache(id, (l) => ({ ...l, checked: !checked }))
      toast.error(e.message)
    },
    // the refetch cancelled above may have been the one after a save
    onSettled: () => qc.invalidateQueries({ queryKey: keys.lines(name) }),
  })
  const add = useMutation({
    mutationFn: (body: Parameters<typeof api.addLine>[1]) => api.addLine(name, body),
    onSuccess: refresh,
    onError: (e) => toast.error(e.message),
  })
  return { edit, check, add }
}

/** Direction phrases the quick buttons add, the same words synth.py adds when it evens out a take's loudness. */
export const STYLE_PHRASES = {
  softer: "Keep the voice down: low vocal effort, as if close to the microphone, never raising the voice.",
  louder: "Raise the voice: strong, projected vocal effort, as loud as the moment demands.",
  faster: "Speak a little faster, with tight pacing.",
  slower: "Speak slowly, leaving room between the words.",
} as const

export function addPhrase(style: string, phrase: string) {
  const s = style.trim()
  if (s.includes(phrase)) return s
  return s ? `${s.replace(/[.\s]*$/, ".")} ${phrase}` : phrase
}
