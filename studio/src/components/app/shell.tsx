import {
  Check, ChevronsUpDown, Clapperboard, Download, Laptop, ListChecks, MessageSquareText, Moon, Settings, Sun, Users,
} from "lucide-react"
import { useTheme } from "next-themes"
import { type ReactNode, useState } from "react"
import { Link, NavLink, useNavigate } from "react-router"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { isBusy, useProjectMenu } from "@/lib/api"
import { clockShort } from "@/lib/format"
import { useLang, useT } from "@/lib/i18n"
import type { ProjectStatus } from "@/lib/types"
import { cn } from "@/lib/utils"
import { Logo } from "./logo"
import { RunPill } from "./run-pill"

const TABS = [
  ["progress", "nav.overview", ListChecks],
  ["review", "nav.review", MessageSquareText],
  ["cast", "nav.cast", Users],
  ["lipsync", "nav.lipsync", Clapperboard],
  ["export", "nav.export", Download],
] as const

/** The frame of every screen: the top bar, then the screen filling the rest of the window. On a phone a
 *  project's screens are switched from a bar at the foot instead of the top bar. */
export function AppShell({ project, children }: { project?: ProjectStatus; children: ReactNode }) {
  return (
    <div className="relative flex h-dvh flex-col overflow-hidden">
      <TopBar project={project} />
      <main className="min-h-0 flex-1">{children}</main>
      {project && <BottomTabs project={project} />}
    </div>
  )
}

function BottomTabs({ project }: { project: ProjectStatus }) {
  const t = useT()
  return (
    <nav className="grid shrink-0 grid-cols-5 border-t bg-panel pb-[env(safe-area-inset-bottom)] lg:hidden"
      aria-label={project.name}>
      {TABS.map(([path, key, Icon]) => (
        <NavLink key={path} to={`/p/${encodeURIComponent(project.name)}/${path}`}
          className={({ isActive }) => cn(
            "relative flex h-14 flex-col items-center justify-center gap-1 text-[10px] font-bold transition-colors",
            isActive ? "text-brand" : "text-muted-foreground",
          )}>
          <Icon className="size-5" />
          {t(key)}
          {path === "review" && project.edited > 0 && (
            <span className="absolute top-2 left-[calc(50%+8px)] size-1.5 rounded-full bg-brand" aria-hidden />
          )}
        </NavLink>
      ))}
    </nav>
  )
}

function TopBar({ project }: { project?: ProjectStatus }) {
  const t = useT()
  return (
    <header className="relative z-20 flex h-12 shrink-0 items-center gap-2 border-b bg-panel/80 px-3 backdrop-blur-xl">
      <Link to="/" className="flex shrink-0 items-center gap-2 rounded-lg px-1.5 py-1 transition-colors hover:bg-muted/70"
        aria-label={t("app.name")}>
        <Logo className="size-6" />
        <span className={cn("text-[15px] font-extrabold tracking-tight", project && "hidden lg:inline")}>{t("app.name")}</span>
      </Link>
      {project && (
        <>
          <span className="hidden select-none text-muted-foreground/40 lg:inline">/</span>
          <ProjectSwitcher current={project} />
          <nav className="ml-2 hidden items-center gap-0.5 lg:flex" aria-label={project.name}>
            {TABS.map(([path, key]) => (
              <NavLink key={path} to={`/p/${encodeURIComponent(project.name)}/${path}`}
                className={({ isActive }) => cn(
                  "relative rounded-lg px-3 py-1.5 text-[13px] font-medium text-muted-foreground transition-colors",
                  "hover:bg-muted/70 hover:text-foreground",
                  isActive && "bg-muted text-foreground",
                )}>
                {t(key)}
                {path === "review" && project.edited > 0 && (
                  <span className="absolute top-1 right-1 size-1.5 rounded-full bg-brand" aria-hidden />
                )}
              </NavLink>
            ))}
          </nav>
        </>
      )}
      <div className="ml-auto flex items-center gap-1.5">
        {project && <RunPill project={project} />}
        <div className="hidden items-center gap-1.5 md:flex">
          <LanguageSwitch />
          <ThemeMenu />
        </div>
        <Tooltip>
          <TooltipTrigger asChild>
            <Button variant="ghost" size="icon-sm" asChild>
              <Link to="/settings" aria-label={t("nav.settings")}><Settings /></Link>
            </Button>
          </TooltipTrigger>
          <TooltipContent>{t("nav.settings")}</TooltipContent>
        </Tooltip>
      </div>
    </header>
  )
}

function ProjectSwitcher({ current }: { current: ProjectStatus }) {
  const t = useT()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const { data } = useProjectMenu(open)
  return (
    <DropdownMenu open={open} onOpenChange={setOpen}>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="sm" className="min-w-0 max-w-64 gap-1.5 px-2 text-[13px] font-bold">
          <span className="truncate">{current.name}</span>
          <ChevronsUpDown className="text-muted-foreground" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-72">
        <DropdownMenuLabel className="text-xs text-muted-foreground">{t("nav.projects")}</DropdownMenuLabel>
        {(data ?? []).map((p) => (
          <DropdownMenuItem key={p.name} onSelect={() => navigate(`/p/${encodeURIComponent(p.name)}`)} className="gap-2">
            <span className={cn("size-1.5 rounded-full", isBusy(p) ? "bg-brand" : "bg-transparent")} />
            <span className="flex-1 truncate">{p.name}</span>
            {p.video && <span className="tabular text-xs text-muted-foreground">{clockShort(p.video.duration)}</span>}
            {p.name === current.name && <Check className="size-3.5" />}
          </DropdownMenuItem>
        ))}
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => navigate("/")}>{t("common.backToProjects")}</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

function LanguageSwitch() {
  const { lang, setLang } = useLang()
  const t = useT()
  return (
    <div role="radiogroup" aria-label={t("lang.label")}
      className="flex h-7 items-center rounded-lg border bg-background/60 p-0.5 text-[11px] font-bold">
      {(["en", "ja"] as const).map((l) => (
        <button key={l} role="radio" aria-checked={lang === l} onClick={() => setLang(l)}
          className={cn("h-full rounded-md px-2 tracking-wide text-muted-foreground transition-colors",
            lang === l ? "bg-muted text-foreground shadow-xs" : "hover:text-foreground")}>
          {l.toUpperCase()}
        </button>
      ))}
    </div>
  )
}

function ThemeMenu() {
  const t = useT()
  const { theme, setTheme } = useTheme()
  const items = [["light", Sun, "theme.light"], ["dark", Moon, "theme.dark"], ["system", Laptop, "theme.system"]] as const
  return (
    <DropdownMenu>
      <Tooltip>
        <TooltipTrigger asChild>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon-sm" aria-label={t("theme.label")}>
              <Sun className="dark:hidden" />
              <Moon className="hidden dark:block" />
            </Button>
          </DropdownMenuTrigger>
        </TooltipTrigger>
        <TooltipContent>{t("theme.label")}</TooltipContent>
      </Tooltip>
      <DropdownMenuContent align="end" className="w-48">
        {items.map(([value, Icon, key]) => (
          <DropdownMenuItem key={value} onSelect={() => setTheme(value)} className="gap-2">
            <Icon className="size-4" />
            <span className="flex-1">{t(key)}</span>
            {theme === value && <Check className="size-3.5" />}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
