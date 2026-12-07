import { Code, FileText, FolderOpen, Scale, Type } from "lucide-react"
import type { ReactNode } from "react"
import { Page, PageHeader, Section } from "@/components/app/page"
import { AppShell } from "@/components/app/shell"
import { Logo } from "@/components/app/logo"
import { useEnv } from "@/lib/api"
import { useT } from "@/lib/i18n"
import { Appearance } from "./settings/appearance"
import { CommandLine, CopyButton } from "./settings/command-line"
import { Environment, ExternalAnchor } from "./settings/environment"

const REPO = "https://github.com/nyosegawa/hukikae"

export function SettingsPage() {
  const t = useT()
  return (
    <AppShell>
      <Page className="max-w-3xl">
        <PageHeader title={t("settings.title")} />

        <Section title={t("settings.env")}>
          <Environment />
        </Section>

        <Section title={t("settings.root")}>
          <WorkFolder />
        </Section>

        <Section title={t("settings.appearance")}>
          <Appearance />
        </Section>

        <Section title={t("settings.about")}>
          <About />
        </Section>
      </Page>
    </AppShell>
  )
}

function WorkFolder() {
  const t = useT()
  const env = useEnv()
  const root = env.data?.root
  return (
    <div className="space-y-3 rounded-xl border bg-panel p-4 shadow-xs">
      <div className="flex items-center gap-3">
        <div className="grid size-9 shrink-0 place-items-center rounded-lg bg-sunken text-muted-foreground">
          <FolderOpen className="size-4" />
        </div>
        {root ? (
          <code className="min-w-0 flex-1 truncate font-mono text-[13px]" title={root}>{root}</code>
        ) : (
          <div className="h-4 w-72 animate-pulse rounded bg-muted" />
        )}
        {root && <CopyButton text={root} />}
      </div>
      <CommandLine command={`uv run hukikae studio ${t("settings.folderArg")}`} />
    </div>
  )
}

function About() {
  const t = useT()
  return (
    <div className="overflow-hidden rounded-xl border bg-panel shadow-xs">
      <div className="flex items-center gap-3 border-b px-4 py-4">
        <Logo className="size-10" />
        <div className="min-w-0 flex-1">
          <p className="text-[16px] font-extrabold tracking-tight">{t("app.name")}</p>
          <p className="text-xs text-muted-foreground">{t("app.tagline")}</p>
        </div>
        <ExternalAnchor href={REPO}><Code className="size-3.5" />{t("settings.source")}</ExternalAnchor>
      </div>
      <ul className="divide-y text-[13px]">
        <AboutLine icon={<Scale />}>{t("settings.license")}</AboutLine>
        <AboutLine icon={<Type />}>{t("settings.font")}</AboutLine>
        <AboutLine icon={<FileText />}>
          <span>{t("settings.models")}</span>{" "}
          <ExternalAnchor href={`${REPO}#license`}>{t("settings.licenses")}</ExternalAnchor>
        </AboutLine>
      </ul>
    </div>
  )
}

function AboutLine({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return (
    <li className="flex items-start gap-3 px-4 py-3">
      <span className="mt-0.5 text-muted-foreground [&_svg]:size-4">{icon}</span>
      <span className="min-w-0 flex-1 leading-relaxed">{children}</span>
    </li>
  )
}
