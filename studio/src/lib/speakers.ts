import type { Character } from "./types"

// Speaker colours follow the character, never its rank: the first eight characters of cast.json (the order
// they were met in) get the eight palette slots, the rest a neutral grey. Colour never carries identity alone:
// names, faces and text labels always go with it.
export const SLOTS = 8

export function speakerColors(characters: Character[]): Map<string, string> {
  const m = new Map<string, string>()
  characters.forEach((c, i) => m.set(c.speaker_id, i < SLOTS ? `var(--spk-${i + 1})` : "var(--spk-other)"))
  return m
}

export function displayName(c: Pick<Character, "name" | "speaker_id"> | undefined, fallback = "") {
  return c?.name || c?.speaker_id || fallback
}

export function initials(name: string) {
  const parts = name.replace(/[・·].*$/, "").trim()
  return Array.from(parts).slice(0, parts.match(/^[\x00-\x7f]/) ? 2 : 1).join("").toUpperCase()
}
