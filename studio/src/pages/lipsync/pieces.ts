import { CircleCheck, CircleDashed, CircleX, Film, type LucideIcon } from "lucide-react"
import type { Job } from "@/lib/types"

type JobState = Job["state"]

export const STATE_ICON: Record<JobState, LucideIcon> = {
  done: CircleCheck, failed: CircleX, todo: CircleDashed, off: Film,
}

export const STATE_TONE: Record<JobState, string> = {
  done: "text-good-ink", failed: "text-bad", todo: "text-muted-foreground", off: "text-muted-foreground",
}

/** The jobs of one shot that share a line, shown together over the whole of their lines (the server's pieces): a
 *  job covers only the frames in which the face was found, and a line is checked whole. */
export interface Piece {
  /** its first job's id */
  id: string
  chapter: number
  start: number
  end: number
  jobs: Job[]
  lines: string[]
  speakers: string[]
  /** the state that asks most of the user: failed, then not run, then done; original footage when all are */
  state: Job["state"]
  planned: number
}

export function piecesOf(jobs: Job[]): Piece[] {
  const by = new Map<string, Job[]>()
  for (const j of jobs) by.set(j.piece, [...(by.get(j.piece) ?? []), j])
  return [...by.values()].map((js) => {
    js.sort((a, b) => a.start - b.start)
    const states = new Set(js.map((j) => j.state))
    const state: Job["state"] = states.has("failed") ? "failed" : states.has("todo") ? "todo" : states.has("done") ? "done" : "off"
    return {
      id: js[0].piece, chapter: js[0].chapter, start: js[0].piece_start, end: js[0].piece_end, jobs: js,
      lines: [...new Set(js.flatMap((j) => j.lines))].sort(),
      speakers: [...new Set(js.flatMap((j) => j.speakers))].sort(), state, planned: js[0].planned,
    }
  }).sort((a, b) => a.chapter - b.chapter || a.start - b.start)
}
