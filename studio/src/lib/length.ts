// How long a dub line is in its language's unit, counted from its reading as hukikae/lang.py counts it:
// Japanese counts the morae of the kana reading (each kana but the small ones that join the kana before them,
// without punctuation and tags), syllable languages count the pieces written apart with "·" and spaces, Chinese
// and Korean count characters.
const TAG = /<[^>]+>/g
const LETTER = /[\p{L}\p{N}]/u
const SMALL_KANA = new Set("ぁぃぅぇぉゃゅょゎゕゖァィゥェォャュョヮヵヶㇰㇱㇲㇳㇴㇵㇶㇷㇸㇹㇺㇻㇼㇽㇾㇿ")

function letters(s: string) {
  return Array.from(s.replace(TAG, "").toLowerCase()).filter((c) => LETTER.test(c)).join("")
}

export function lineLength(reading: string, unit: "mora" | "syllable" | "char"): number {
  if (unit === "mora") return Array.from(reading.replace(TAG, "")).filter((c) => !SMALL_KANA.has(c) && LETTER.test(c)).length
  if (unit === "char") return Array.from(letters(reading)).length
  return reading.replace(TAG, "").split(/[\s·・‧-]+/).filter((p) => letters(p)).length
}
