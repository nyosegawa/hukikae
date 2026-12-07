import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { api, keys, media } from "@/lib/api"
import type { Character, Line, Voice } from "@/lib/types"

export type CharacterEdit = Partial<Pick<Character, "name" | "voice" | "dub_persona" | "base_style">>

/** Change a character, then refresh the lines (their speaker names and edit marks) and the project (what is out of date). */
export function useEditCharacter(project: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ sid, body }: { sid: string; body: CharacterEdit }) => api.editCharacter(project, sid, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.lines(project) })
      qc.invalidateQueries({ queryKey: keys.project(project) })
    },
    onError: (e: Error) => toast.error(e.message),
  })
}

// Voice samples made in this session, by project, voice, text and direction, so a voice played twice is read once.
const made = new Map<string, string>()

/** A play source that has TTS read the text in the voice the first time, and plays the same file after that. */
export function sampleSource(project: string, voice: string, text: string, style: string) {
  const key = [project, voice, text, style].join("\u0000")
  return async () => {
    const hit = made.get(key)
    if (hit) return hit
    const { file } = await api.sample(project, voice, text, style)
    const url = media.sample(project, file)
    made.set(key, url)
    return url
  }
}

/** The sample casting kept for this character in this voice (or "original"), if there is one. */
export function castingUrl(project: string, c: Character, voice: string) {
  const { chapter, original, voices } = c.samples
  if (chapter == null) return null
  if (voice === "original") return original ? media.casting(project, chapter, `${c.speaker_id}_original.wav`) : null
  return voices.includes(voice) ? media.casting(project, chapter, `${c.speaker_id}_${voice}.wav`) : null
}

// Read when the character has no dubbed line yet. These are TTS input in the dub's language, not interface text.
const GREETING: Record<string, string> = {
  ja: "こんにちは。この声で、私の台詞を読んでみます。",
  en: "Hello. This is how my lines would sound in this voice.",
  ko: "안녕하세요. 이 목소리로 제 대사를 읽어 보겠습니다.",
  zh: "你好。我用这个声音来读我的台词。",
  es: "Hola. Así sonarían mis frases con esta voz.",
  fr: "Bonjour. Voici mes répliques avec cette voix.",
  de: "Hallo. So klingen meine Sätze mit dieser Stimme.",
}

/** A line of the character to have a voice read: its first dubbed line of a fair length. */
export function sampleText(lines: Line[], sid: string, target?: string | null) {
  const own = lines.filter((l) => l.speaker_id === sid && !l.original && !l.mute && l.dub.trim())
  const line = own.find((l) => Array.from(l.dub).length >= 10) ?? own[0]
  if (line) return line.dub.trim()
  const code = (target ?? "en").split("-")[0]
  return GREETING[code] ?? GREETING.en
}

/** Which characters use each voice. */
export function voiceUsage(characters: Character[]) {
  const m = new Map<string, Character[]>()
  for (const c of characters) {
    if (!c.voice) continue
    m.set(c.voice, [...(m.get(c.voice) ?? []), c])
  }
  return m
}

export function voiceName(voices: Map<string, Voice>, id: string | null | undefined) {
  if (!id) return ""
  return voices.get(id)?.display_name || id
}

export type Gender = "male" | "female" | "neutral"

export function asGender(g: string | null | undefined): Gender | null {
  return g === "male" || g === "female" || g === "neutral" ? g : null
}

export function asPitch(p: string | null | undefined): "low" | "medium" | "high" | null {
  return p === "low" || p === "medium" || p === "high" ? p : null
}

/** "Authoritative Advisor 10" sorts after "Authoritative Advisor 9". */
export const byName = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" })
