import type { Lang } from "./i18n"

/** 83.42 -> "1:23.4"; over an hour "1:02:03.4". */
export function clock(t: number, digits = 1): string {
  if (!Number.isFinite(t)) return "–"
  const neg = t < 0
  // rounded before it is split, so 299.97 s is 5:00, not 4:60
  t = Number(Math.abs(t).toFixed(digits))
  const h = Math.floor(t / 3600)
  const m = Math.floor((t % 3600) / 60)
  const s = (t % 60).toFixed(digits).padStart(digits ? digits + 3 : 2, "0")
  const body = h ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`
  return neg ? `-${body}` : body
}

/** Whole seconds: "1:23" or "1:02:03". */
export function clockShort(t: number): string {
  return clock(Math.round(t), 0)
}

export function seconds(t: number, digits = 1): string {
  return t.toFixed(digits)
}

export function bytes(n: number): string {
  if (n < 1024) return `${n} B`
  const units = ["KB", "MB", "GB", "TB"]
  let v = n / 1024
  let i = 0
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024
    i++
  }
  return `${v < 10 ? v.toFixed(1) : Math.round(v)} ${units[i]}`
}

export function usd(v: number): string {
  return `$${v < 10 ? v.toFixed(2) : v.toFixed(1)}`
}

export function duration(t: number, lang: Lang): string {
  const m = Math.floor(t / 60)
  const s = Math.round(t % 60)
  if (lang === "ja") return m ? `${m}分${s ? `${s}秒` : ""}` : `${s}秒`
  return m ? `${m} min${s ? ` ${s} s` : ""}` : `${s} s`
}

export function ago(ts: number, lang: Lang): string {
  const diff = ts * 1000 - Date.now()
  const rtf = new Intl.RelativeTimeFormat(lang, { numeric: "auto" })
  const abs = Math.abs(diff) / 1000
  if (abs < 60) return rtf.format(Math.round(diff / 1000), "second")
  if (abs < 3600) return rtf.format(Math.round(diff / 60000), "minute")
  if (abs < 86400) return rtf.format(Math.round(diff / 3600000), "hour")
  return rtf.format(Math.round(diff / 86400000), "day")
}

export function languageName(code: string | undefined | null, lang: Lang, names?: { code: string; name: string; name_ja: string }[]) {
  if (!code) return ""
  const base = code.split("-")[0]
  const found = names?.find((l) => l.code === base)
  if (found) return lang === "ja" ? found.name_ja : found.name
  try {
    return new Intl.DisplayNames([lang], { type: "language" }).of(base) ?? code
  } catch {
    return code
  }
}
