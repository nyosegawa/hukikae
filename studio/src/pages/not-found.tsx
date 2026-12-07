import { isRouteErrorResponse, Link, useRouteError } from "react-router"
import { AppShell } from "@/components/app/shell"
import { Button } from "@/components/ui/button"
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty"
import { useT } from "@/lib/i18n"

/** An address no page answers. */
export function NotFoundPage() {
  const t = useT()
  return (
    <AppShell>
      <Empty className="h-full">
        <EmptyHeader>
          <EmptyTitle>{t("common.pageNotFound")}</EmptyTitle>
          <EmptyDescription className="font-mono text-xs">{location.pathname}</EmptyDescription>
        </EmptyHeader>
        <Button asChild variant="outline"><Link to="/">{t("common.backToProjects")}</Link></Button>
      </Empty>
    </AppShell>
  )
}

/** A page that failed while drawing: what went wrong and a way to load it again, in place of React Router's
 *  page for developers. */
export function RouteError() {
  const t = useT()
  const error = useRouteError()
  if (isRouteErrorResponse(error) && error.status === 404) return <NotFoundPage />
  const message = error instanceof Error ? error.message : isRouteErrorResponse(error) ? error.statusText : String(error)
  return (
    <AppShell>
      <Empty className="h-full">
        <EmptyHeader>
          <EmptyTitle>{t("common.error")}</EmptyTitle>
          <EmptyDescription className="font-mono text-xs break-words">{message}</EmptyDescription>
        </EmptyHeader>
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => location.reload()}>{t("common.retry")}</Button>
          <Button asChild variant="ghost"><Link to="/">{t("common.backToProjects")}</Link></Button>
        </div>
      </Empty>
    </AppShell>
  )
}
