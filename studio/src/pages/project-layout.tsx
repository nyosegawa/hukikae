import { useQueryClient } from "@tanstack/react-query"
import { useEffect, useRef } from "react"
import { Navigate, Outlet, useOutletContext, useParams } from "react-router"
import { toast } from "sonner"
import { AppShell } from "@/components/app/shell"
import { Button } from "@/components/ui/button"
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty"
import { Spinner } from "@/components/ui/spinner"
import { isBusy, isGone, keys, useProject } from "@/lib/api"
import { useT } from "@/lib/i18n"
import { lastRun } from "@/lib/run"
import type { ProjectStatus, Task } from "@/lib/types"
import { Link } from "react-router"

export interface ProjectContext { project: ProjectStatus; name: string }

/** The project of the screen under /p/:name, kept fresh by polling while it runs. */
export function useProjectContext() {
  return useOutletContext<ProjectContext>()
}

export function ProjectLayout() {
  const { name = "" } = useParams()
  const t = useT()
  const qc = useQueryClient()
  const { data: project, isLoading, error } = useProject(name)
  // whether this project was busy when last seen, and with which of the studio's own tasks; another project's run
  // says nothing about this one
  const last = useRef<{ name: string; busy: boolean; task: Task["kind"] | null } | null>(null)

  // When a run or review ends, the lines change: refresh them and say how it ended.
  useEffect(() => {
    if (!project || project.name !== name) return
    const busy = isBusy(project)
    if (last.current?.name === name && last.current.busy && !busy) {
      qc.invalidateQueries({ queryKey: keys.lines(name) })
      qc.invalidateQueries({ queryKey: keys.projects })
      // the studio's last task tells how the run ended only when it was that run, not one from a terminal
      const ended = last.current.task ? lastRun(project) : null
      if (ended === "failed") toast.error(t("run.failed"))
      else if (ended === "stopped") toast(t("run.stopped"))
      else if (last.current.task === "review") toast.success(t("run.reviewDone"))
      else toast.success(t(`reached.${project.reached ?? "none"}` as "reached.none"))
    }
    last.current = { name, busy, task: project.task?.running ? project.task.kind : null }
  }, [project, name, qc, t])

  if (isLoading) {
    return (
      <AppShell>
        <div className="grid h-full place-items-center"><Spinner className="size-5 text-muted-foreground" /></div>
      </AppShell>
    )
  }
  // a poll that fails keeps the project as it was; only one that never loaded, or that is gone, is "not found"
  if (!project || isGone(error)) {
    return (
      <AppShell>
        <Empty className="h-full">
          <EmptyHeader>
            <EmptyTitle>{t("common.notFound")}</EmptyTitle>
            <EmptyDescription>{name}</EmptyDescription>
          </EmptyHeader>
          <Button asChild variant="outline"><Link to="/">{t("common.backToProjects")}</Link></Button>
        </Empty>
      </AppShell>
    )
  }
  return (
    <AppShell project={project}>
      {/* Keyed by the project, so a page's drafts, filters and selection never carry over to the same page of
          another project when Back or Forward goes there; the review saves its drafts to its own project as it
          closes. */}
      <Outlet key={name} context={{ project, name } satisfies ProjectContext} />
    </AppShell>
  )
}

/** /p/:name opens the review once there is a script to review, the progress screen before that. */
export function ProjectIndex() {
  const { project } = useProjectContext()
  const ready = project.reached !== null && !isBusy(project)
  return <Navigate to={ready ? "review" : "progress"} replace />
}
