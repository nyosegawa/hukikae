import {
  AudioLines, Ban, Bot, Gauge, Languages, MicVocal, Music2, Scissors, SpellCheck2, TimerReset, VideoOff,
} from "lucide-react"
import type { Key, Vars } from "@/lib/i18n"
import type { Issue, IssueKind } from "@/lib/types"
import { cn } from "@/lib/utils"

export const ISSUE_ICON: Record<IssueKind, typeof Gauge> = {
  misread: SpellCheck2,
  fast: Gauge,
  long: TimerReset,
  shortened: Scissors,
  energy: MicVocal,
  music_rise: Music2,
  music_lowered: AudioLines,
  no_take: Ban,
  lipsync_failed: VideoOff,
  review: Bot,
}

export function issueTitle(t: (k: Key, v?: Vars) => string, i: Issue): string {
  if (i.kind === "review" && i.review) return `${t("issue.review")} · ${t(`review.${i.review}`)}`
  return t(`issue.${i.kind}`)
}

/** The measured value an issue is about, short enough to sit beside its title; null for issues without one. */
export function issueValue(t: (k: Key, v?: Vars) => string, i: Issue): string | null {
  switch (i.kind) {
    case "misread": return t("issueValue.misread", { heard: i.heard ?? "" })
    case "fast": return t("issueValue.fast", { ratio: (i.ratio ?? 1).toFixed(2) })
    case "long": return t(i.cut ? "issueValue.longCut" : "issueValue.long", { over: (i.over ?? 0).toFixed(1) })
    // the take against the original, each against the speaker's other lines: above zero is the take louder
    case "energy": return t((i.db ?? 0) > 0 ? "issueValue.louder" : "issueValue.softer", { db: Math.abs(i.db ?? 0).toFixed(1) })
    default: return null
  }
}

/** Why an issue without a value of its own was raised, for its tooltip. */
export function issueReason(t: (k: Key, v?: Vars) => string, i: Issue): string | null {
  switch (i.kind) {
    case "shortened": case "music_rise": case "music_lowered": case "lipsync_failed": return t(`issueInfo.${i.kind}`)
    default: return null
  }
}

/** An issue's icon in its level's colour: amber for what is likely wrong, blue for what is worth a listen. */
export function IssueIcon({ issue, className }: { issue: Issue; className?: string }) {
  const Icon = issue.kind === "review" && issue.review === "translation" ? Languages : ISSUE_ICON[issue.kind]
  return <Icon className={cn("size-3.5 shrink-0", issue.level === "warn" ? "text-warn-ink" : "text-info", className)} aria-hidden />
}
