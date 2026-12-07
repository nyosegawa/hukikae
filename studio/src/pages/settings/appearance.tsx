import { Check } from "lucide-react"
import { useTheme } from "next-themes"
import type { ReactNode } from "react"
import { useLang, useT, type Lang } from "@/lib/i18n"
import { cn } from "@/lib/utils"

type Theme = "light" | "dark" | "system"

export function Appearance() {
  const t = useT()
  const { theme, setTheme } = useTheme()
  const { lang, setLang } = useLang()
  const current = (theme ?? "system") as Theme
  return (
    <div className="divide-y overflow-hidden rounded-xl border bg-panel shadow-xs">
      <Row title={t("theme.label")}>
        <div role="radiogroup" aria-label={t("theme.label")} className="grid grid-cols-3 gap-2.5">
          {(["light", "dark", "system"] as const).map((value) => (
            <Choice key={value} checked={current === value} onSelect={() => setTheme(value)} label={t(`theme.${value}`)}>
              <ThemePreview theme={value} />
            </Choice>
          ))}
        </div>
      </Row>
      <Row title={t("lang.label")}>
        <div role="radiogroup" aria-label={t("lang.label")} className="grid grid-cols-3 gap-2.5">
          {([["en", "English", "Aa"], ["ja", "日本語", "あ"]] as [Lang, string, string][]).map(([value, name, glyph]) => (
            <Choice key={value} checked={lang === value} onSelect={() => setLang(value)} label={name} lang={value}>
              <div className="grid h-16 place-items-center rounded-md bg-sunken text-2xl font-extrabold text-foreground/80" lang={value}>
                {glyph}
              </div>
            </Choice>
          ))}
        </div>
      </Row>
    </div>
  )
}

function Row({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="px-4 py-4">
      <p className="mb-3 text-[13px] font-bold">{title}</p>
      {children}
    </div>
  )
}

function Choice({ checked, onSelect, label, lang, children }: {
  checked: boolean; onSelect: () => void; label: string; lang?: string; children: ReactNode
}) {
  return (
    <button type="button" role="radio" aria-checked={checked} aria-label={label} onClick={onSelect}
      className={cn(
        "group flex flex-col gap-2 rounded-lg border p-1.5 pb-2 text-left outline-none transition-colors",
        "focus-visible:ring-3 focus-visible:ring-ring/40",
        checked ? "border-brand/70 ring-1 ring-brand/30" : "hover:border-foreground/25",
      )}>
      {children}
      <span className="flex items-center gap-1.5 px-1 text-[13px] font-semibold" lang={lang}>
        <span className={cn("grid size-3.5 place-items-center rounded-full border",
          checked ? "border-brand bg-brand text-brand-foreground" : "border-input")}>
          {checked && <Check className="size-2.5" strokeWidth={3.5} />}
        </span>
        {label}
      </span>
    </button>
  )
}

/** A small drawing of the studio in each theme; fixed colours, since it shows the other theme too. */
function ThemePreview({ theme }: { theme: Theme }) {
  if (theme === "system") {
    return (
      <div className="relative h-16 overflow-hidden rounded-md">
        <div className="absolute inset-0"><Mini dark={false} /></div>
        <div className="absolute inset-0 [clip-path:polygon(100%_0,100%_100%,0_100%)]"><Mini dark /></div>
      </div>
    )
  }
  return <div className="h-16 overflow-hidden rounded-md"><Mini dark={theme === "dark"} /></div>
}

function Mini({ dark }: { dark: boolean }) {
  const c = dark
    ? { bg: "#1b1a19", panel: "#252423", line: "#3a3836", text: "#a9a6a2" }
    : { bg: "#f8f7f5", panel: "#ffffff", line: "#e6e3df", text: "#a19d97" }
  return (
    <div className="flex size-full flex-col border" style={{ background: c.bg, borderColor: c.line }}>
      <div className="flex h-3 items-center gap-1 border-b px-1.5" style={{ background: c.panel, borderColor: c.line }}>
        <span className="size-1.5 rounded-full" style={{ background: "#e0603a" }} />
        <span className="h-0.5 w-5 rounded-full" style={{ background: c.text }} />
      </div>
      <div className="grid flex-1 grid-cols-3 gap-1 p-1.5">
        {[0, 1, 2].map((i) => (
          <div key={i} className="rounded-sm border" style={{ background: c.panel, borderColor: c.line }}>
            <div className="h-3/5 rounded-t-sm" style={{ background: c.line }} />
          </div>
        ))}
      </div>
    </div>
  )
}
