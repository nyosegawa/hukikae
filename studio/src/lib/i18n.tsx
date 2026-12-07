import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react"
import * as cast from "@/i18n/cast"
import * as common from "@/i18n/common"
import * as exportNs from "@/i18n/export"
import * as lipsync from "@/i18n/lipsync"
import * as overview from "@/i18n/overview"
import * as projects from "@/i18n/projects"
import * as review from "@/i18n/review"
import * as settings from "@/i18n/settings"

// Each screen keeps its strings in src/i18n/<screen>.ts; they are merged here into one table per language.
const tables = [common, projects, overview, review, cast, lipsync, exportNs, settings] as const
const EN = Object.assign({}, ...tables.map((t) => t.en)) as typeof common.en & typeof projects.en &
  typeof overview.en & typeof review.en & typeof cast.en & typeof lipsync.en & typeof exportNs.en &
  typeof settings.en
const JA = Object.assign({}, ...tables.map((t) => t.ja)) as Record<keyof typeof EN, string>

export type Lang = "en" | "ja"
export type Key = keyof typeof EN
export type Vars = Record<string, string | number>

const STORE = "hukikae.lang"

function initial(): Lang {
  const saved = localStorage.getItem(STORE)
  if (saved === "en" || saved === "ja") return saved
  return navigator.language.toLowerCase().startsWith("ja") ? "ja" : "en"
}

type LangState = { lang: Lang; setLang: (l: Lang) => void }

// Editing a string table during development re-runs this module; the context is carried over so the open page
// keeps working.
const Ctx: React.Context<LangState | null> = import.meta.hot?.data.ctx ?? createContext<LangState | null>(null)
if (import.meta.hot) import.meta.hot.data.ctx = Ctx

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, set] = useState<Lang>(initial)
  const setLang = useCallback((l: Lang) => {
    localStorage.setItem(STORE, l)
    document.documentElement.lang = l
    set(l)
  }, [])
  document.documentElement.lang = lang
  const value = useMemo(() => ({ lang, setLang }), [lang, setLang])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useLang() {
  const c = useContext(Ctx)
  if (!c) throw new Error("useLang outside I18nProvider")
  return c
}

export function translate(lang: Lang, key: Key, vars?: Vars): string {
  const table = (lang === "ja" ? JA : EN) as Record<string, string>
  let text = table[key] ?? (EN as Record<string, string>)[key] ?? key
  if (vars && (vars.n === 1 || vars.n === "1") && `${key}_one` in table) text = table[`${key}_one`]
  if (vars) text = text.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m))
  return text
}

/** t("nav.review"), t("common.lines", { n: 3 }). A key with an "_one" twin uses it when n is 1 (or "1"). */
export function useT() {
  const { lang } = useLang()
  return useCallback((key: Key, vars?: Vars) => translate(lang, key, vars), [lang])
}
