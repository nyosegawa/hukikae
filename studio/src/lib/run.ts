import type { ProjectStatus } from "./types"

/** Exit codes of a run that was stopped rather than one that failed: SIGINT, SIGTERM and SIGKILL, as Python
 *  reports them (negative) and as a shell does (128 + the signal). Stop sends SIGINT, then SIGTERM. */
const STOPPED = new Set([-2, -9, -15, 130, 137, 143])

/** How the studio's last run or review ended, once it has: failed, stopped by the user, or neither. */
export function lastRun(p: ProjectStatus): "failed" | "stopped" | null {
  const task = p.task
  if (!task || task.running || task.exit === null || task.exit === 0) return null
  return STOPPED.has(task.exit) ? "stopped" : "failed"
}

/** Where the run that is going stops: the run itself says so (null is "at the end"), also when it was started
 *  in a terminal; the studio's own last task only counts when it is the run. */
export function runUntil(p: ProjectStatus): string | null {
  if (p.running) return p.running.until ?? null
  return p.task?.running ? p.task.until ?? null : null
}
