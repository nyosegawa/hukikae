import { Captions, Download, FolderOpen, SquareTerminal } from "lucide-react"
import { ApplyBar } from "@/components/app/apply-bar"
import { Page, PageHeader, Panel, Section } from "@/components/app/page"
import { Button } from "@/components/ui/button"
import { api, media, useLanguages } from "@/lib/api"
import { languageName } from "@/lib/format"
import { useLang, useT, type Key } from "@/lib/i18n"
import type { ProjectStatus } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useProjectContext } from "@/pages/project-layout"
import { OutputRow } from "./export/outputs"
import { CopyButton, CostPanel, PathField, RevealButton, shellQuote } from "./progress/shared"
import { toast } from "sonner"

/** The files a project has made, its subtitles, its work folder and what it cost, and how to go on in a terminal. */
export function ExportPage() {
  const { project } = useProjectContext()
  const t = useT()
  const reveal = () =>
    api.reveal(project.name).catch((e) => toast.error(t("common.error"), { description: String(e.message ?? e) }))

  return (
    <Page>
      <PageHeader title={t("nav.export")}
        actions={
          <Button variant="outline" onClick={reveal}>
            <FolderOpen />
            {t("common.showInFinder")}
          </Button>
        } />

      <ApplyBar project={project} className="mb-8 rounded-xl border shadow-xs" />

      <Section title={t("export.files")}>
        <Panel>
          <ul className="divide-y">
            <OutputRow project={project} kind="lipsync" />
            <OutputRow project={project} kind="dubbed" />
            <OutputRow project={project} kind="mix" />
          </ul>
        </Panel>
      </Section>

      <Section title={t("export.subtitles")}>
        <Subtitles project={project} />
      </Section>

      <div className="mb-9 grid items-start gap-x-6 gap-y-9 md:grid-cols-2">
        <Section className="mb-0" title={t("export.folder")}>
          <Panel className="p-4">
            <PathField label={t("overview.workDir")} path={project.dir} actions={<RevealButton name={project.name} />} />
            {project.input && <div className="mt-3"><PathField label={t("overview.input")} path={project.input} /></div>}
          </Panel>
        </Section>
        <Section className="mb-0" title={t("overview.cost")}>
          <CostPanel project={project} className="[&>h2]:sr-only" />
        </Section>
      </div>

      <Section title={t("export.cli")} className="mb-0">
        <Commands project={project} />
      </Section>
    </Page>
  )
}

function Subtitles({ project }: { project: ProjectStatus }) {
  const t = useT()
  const { lang } = useLang()
  const { data: names } = useLanguages()
  const ready = project.lines > 0
  const target = project.languages?.target ?? project.options?.target
  const source = project.languages?.source ?? (project.options?.source !== "auto" ? project.options?.source : undefined)
  const rows: { title: Key; code?: string; original: boolean }[] = [
    { title: "export.srtDub", code: target, original: false },
    { title: "export.srtOriginal", code: source, original: true },
  ]
  return (
    <Panel>
      <ul className="divide-y">
        {rows.map((r) => {
          const file = `${project.name}${r.original ? "_original" : ""}.srt`
          return (
            <li key={r.title} className="flex items-center gap-4 px-4 py-3">
              <span className={cn("grid size-9 shrink-0 place-items-center rounded-lg border bg-sunken",
                ready ? "text-muted-foreground" : "border-dashed text-muted-foreground/50")}>
                <Captions className="size-4" aria-hidden />
              </span>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-baseline gap-x-2">
                  <span className={cn("text-[13.5px] font-bold", !ready && "text-muted-foreground")}>{t(r.title)}</span>
                  {r.code && <span className="text-xs text-muted-foreground">{languageName(r.code, lang, names)}</span>}
                </div>
                <div className="text-xs text-muted-foreground">
                  {ready ? <span className="font-mono text-[11.5px]">{file}</span> : t("export.srtNone")}
                </div>
              </div>
              {ready && (
                <Button variant="outline" size="sm" asChild>
                  <a href={media.srt(project.name, r.original)} download={file}>
                    <Download />
                    {t("export.download")}
                  </a>
                </Button>
              )}
            </li>
          )
        })}
      </ul>
    </Panel>
  )
}

/** Commands for this project, ready to paste into a terminal or hand to an agent. */
function Commands({ project }: { project: ProjectStatus }) {
  const dir = shellQuote(project.dir)
  const commands = [
    `uv run hukikae status ${dir}`,
    `uv run hukikae lines ${dir} --check`,
    `uv run hukikae resume ${dir}`,
  ]
  return (
    <Panel className="overflow-hidden">
      <ul className="divide-y">
        {commands.map((cmd) => (
          <li key={cmd} className="flex items-center gap-3 px-4 py-3">
            <SquareTerminal className="size-4 shrink-0 text-muted-foreground" aria-hidden />
            <code className="block min-w-0 flex-1 overflow-x-auto rounded-md border bg-sunken px-2.5 py-1.5 font-mono text-[11.5px] leading-[18px] whitespace-nowrap text-foreground/90 scrollbar-thin">
              <span className="text-muted-foreground select-none">$ </span>{cmd}
            </code>
            <CopyButton text={cmd} />
          </li>
        ))}
      </ul>
    </Panel>
  )
}
