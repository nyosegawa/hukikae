import { useQueryClient } from "@tanstack/react-query"
import {
  CircleAlert, CircleCheck, CircleMinus, CircleX, ExternalLink, Eye, EyeOff, Info, RotateCw, TriangleAlert,
} from "lucide-react"
import { useState, type FormEvent, type ReactNode } from "react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import { api, keys, useEnv } from "@/lib/api"
import { useT } from "@/lib/i18n"
import type { EnvCheck } from "@/lib/types"
import { cn } from "@/lib/utils"
import { CommandLine } from "./command-line"

const ORDER: EnvCheck["id"][] = ["ffmpeg", "speech", "gemini", "modal", "bandit"]
const GUIDE = "https://github.com/nyosegawa/hukikae#separating-locally"
const AI_STUDIO = "https://aistudio.google.com/apikey"
const SPEECH_RELEASES = "https://github.com/nyosegawa/speech.cpp/releases"
/** The server accepts the same shape (POST /api/env/gemini-key); checking here gives a message in the UI language. */
const KEY_RE = /^[A-Za-z0-9_-]{20,200}$/

/** What the pipeline needs on this machine, each with its state and how to set it up. */
export function Environment() {
  const t = useT()
  const env = useEnv()
  const checks = [...(env.data?.checks ?? [])].sort((a, b) => ORDER.indexOf(a.id) - ORDER.indexOf(b.id))
  const missing = checks.filter((c) => c.required && !c.ok).length

  return (
    <div className="overflow-hidden rounded-xl border bg-panel shadow-xs">
      <div className={cn(
        "flex items-center gap-3 border-b px-4 py-3",
        env.data && (missing ? "bg-bad-soft" : "bg-good-soft"),
      )}>
        {env.isPending ? (
          <Spinner className="size-4 text-muted-foreground" />
        ) : env.isError ? (
          <TriangleAlert className="size-4 text-bad" />
        ) : missing ? (
          <CircleAlert className="size-4 text-bad" />
        ) : (
          <CircleCheck className="size-4 text-good-ink" />
        )}
        <p className="min-w-0 flex-1 text-[13px] font-semibold">
          {env.isPending ? t("settings.checking")
            : env.isError ? `${t("settings.envError")}: ${env.error.message}`
            : missing ? t("settings.missing", { n: missing })
            : t("settings.allReady")}
        </p>
        <Button variant="outline" size="sm" onClick={() => env.refetch()} disabled={env.isFetching} className="bg-panel">
          <RotateCw className={cn(env.isFetching && "animate-spin")} />
          {env.isFetching ? t("settings.checking") : t("settings.recheck")}
        </Button>
      </div>

      {env.isPending ? (
        <div className="divide-y">
          {ORDER.map((id) => (
            <div key={id} className="flex items-center gap-3 px-4 py-4">
              <div className="size-5 animate-pulse rounded-full bg-muted" />
              <div className="h-3.5 w-40 animate-pulse rounded bg-muted" />
            </div>
          ))}
        </div>
      ) : (
        <ul className="divide-y">
          {checks.map((c) => (
            <CheckRow key={c.id} check={c} platform={env.data?.platform ?? ""} keySource={env.data?.key_source} />
          ))}
        </ul>
      )}
    </div>
  )
}

function CheckRow({ check: c, platform, keySource }: {
  check: EnvCheck; platform: string; keySource?: "env" | "file" | null
}) {
  const t = useT()
  const status = c.ok ? "ok" : c.id === "ffmpeg" || c.id === "speech" ? "notFound" : "notSet"
  const Icon = c.ok ? CircleCheck : c.required ? CircleX : CircleMinus
  const tone = c.ok ? "text-good-ink" : c.required ? "text-bad" : "text-muted-foreground"

  let fix: ReactNode = null
  if (c.id === "gemini") fix = <GeminiKey ok={c.ok} fromEnv={keySource === "env"} />
  else if (!c.ok) {
    if (c.id === "ffmpeg") {
      fix = platform === "darwin"
        ? <Fix text={t("settings.ffmpeg.fixMac")} command="brew install ffmpeg" />
        : <Fix text={t("settings.ffmpeg.fixOther")} />
    } else if (c.id === "speech") {
      fix = <Fix text={t("settings.speech.fix")} link={{ href: SPEECH_RELEASES, label: t("settings.speech.get") }} />
    }
    else if (c.id === "modal") fix = <Fix text={t("settings.modal.fix")} command="uv run modal setup" />
    else if (c.id === "bandit") fix = <Fix text={t("settings.bandit.fix")} link={{ href: GUIDE, label: t("settings.readme") }} />
  }

  return (
    <li className="flex gap-3 px-4 py-3.5">
      <Icon className={cn("mt-0.5 size-5 shrink-0", tone)} strokeWidth={2} aria-hidden />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="text-[14px] font-bold">{t(`settings.${c.id}.name`)}</span>
          <span className="rounded-md border px-1.5 py-px text-[11px] font-medium text-muted-foreground">
            {t(c.required ? "settings.required" : "settings.optional")}
          </span>
          <span className={cn("ml-auto text-xs font-semibold", tone)}>{t(`settings.${status}`)}</span>
        </div>
        {fix}
      </div>
    </li>
  )
}

function Fix({ text, command, link }: { text: string; command?: string; link?: { href: string; label: string } }) {
  return (
    <div className="mt-2.5 space-y-2 rounded-lg bg-sunken px-3 py-2.5">
      <p className="text-xs leading-relaxed">{text}</p>
      {command && <CommandLine command={command} />}
      {link && <ExternalAnchor href={link.href}>{link.label}</ExternalAnchor>}
    </div>
  )
}

export function ExternalAnchor({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noreferrer"
      className="inline-flex items-center gap-1 text-xs font-medium text-info underline-offset-3 hover:underline">
      {children}
      <ExternalLink className="size-3" />
    </a>
  )
}

/** The key goes to the server, which keeps it in ~/.config/gemini/api_key; it is never read back. GEMINI_API_KEY
 *  comes before the file, so a key from it is pointed out. */
function GeminiKey({ ok, fromEnv }: { ok: boolean; fromEnv: boolean }) {
  const t = useT()
  const qc = useQueryClient()
  const [key, setKey] = useState("")
  const [show, setShow] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const save = async (e: FormEvent) => {
    e.preventDefault()
    const value = key.trim()
    if (!value || saving) return
    if (!KEY_RE.test(value)) {
      setError(t("settings.gemini.invalid"))
      return
    }
    setSaving(true)
    setError(null)
    try {
      await api.setGeminiKey(value)
      setKey("")
      setShow(false)
      toast.success(t("settings.gemini.saved"))
      qc.invalidateQueries({ queryKey: keys.env })
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={save} className={cn("mt-2.5 space-y-2 rounded-lg px-3 py-2.5", ok ? "border border-dashed" : "bg-sunken")}>
      <p className="text-xs leading-relaxed">{ok ? t("settings.gemini.replace") : t("settings.gemini.fix")}</p>
      {fromEnv && (
        <p className="flex gap-1.5 text-xs leading-relaxed text-muted-foreground">
          <Info className="mt-px size-3.5 shrink-0" />
          {t("settings.gemini.fromEnv")}
        </p>
      )}
      <div className="flex items-center gap-2">
        <div className="relative min-w-0 flex-1">
          <Input type={show ? "text" : "password"} value={key} onChange={(e) => { setKey(e.target.value); setError(null) }}
            placeholder={t("settings.gemini.placeholder")} aria-label={t("settings.gemini.name")}
            autoComplete="off" spellCheck={false} data-1p-ignore data-lpignore="true" aria-invalid={Boolean(error)}
            className={cn("h-8 bg-panel pr-9 text-xs", key && "font-mono")} />
          <button type="button" onClick={() => setShow((s) => !s)} disabled={!key}
            aria-label={show ? t("settings.gemini.hide") : t("settings.gemini.show")}
            className="absolute inset-y-0 right-0 grid w-8 place-items-center text-muted-foreground hover:text-foreground disabled:opacity-40">
            {show ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
          </button>
        </div>
        <Button type="submit" size="sm" disabled={!key.trim() || saving} className="h-8 min-w-16">
          {saving ? <Spinner className="size-3.5" /> : t("common.save")}
        </Button>
      </div>
      {error && (
        <p className="flex items-center gap-1.5 text-xs text-bad">
          <CircleAlert className="size-3.5 shrink-0" />
          {error}
        </p>
      )}
      <ExternalAnchor href={AI_STUDIO}>{t("settings.gemini.get")}</ExternalAnchor>
    </form>
  )
}
