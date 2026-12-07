"""Cast a voice for each character: candidates read the same dub lines and Gemini Neon compares them with
the original voice.

Characters that already have a voice (cast in an earlier chapter) or have no lines are skipped. A voice that
another character already has, in this script or in --known, is never a candidate, so no two characters share
a voice while free voices of their gender remain. The script is saved after every character, so a rerun only
casts the characters that are still missing a voice.

    python -m hukikae.cast <script.json> <speech.wav> <work_dir> [--offset seconds] [--known cast.json]
                           [--voices voices.json]
--offset is where the script's time 0 lies in speech.wav (the start of a chapter).
"""
from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import gemini
from . import lang as L
from .script import languages_of, load_script
from .util import ffmpeg, read_json, write_json

REF_MAX_SEC = 12.0
SCHEMA = {
    "type": "object",
    "properties": {"choice": {"type": "string"}, "reason": {"type": "string"},
                   "ranking": {"type": "array", "items": {"type": "string"}}},
    "required": ["choice", "reason", "ranking"],
}
PROMPT = ("あなたは{work}のキャスティング担当です。人物: {name}({age_range}、{personality})。"
          "吹替でのキャラクター設定: {dub_persona}。"
          "候補の声は、どれも同じ吹替のセリフを読んでいます。元の声の年齢感、明るさ、エネルギーに合い、"
          "{actor}らしく聞こえ、{target}の発音が自然な候補を1つ選んでください。"
          "choice には候補の id をそのまま書いてください。")


def prompt_parts(dst: L.Language) -> dict:
    if dst.code == "ja":
        return {"work": "洋画吹替", "actor": "日本の洋画吹替の声優", "target": "日本語"}
    return {"work": f"{dst.name_ja}吹替", "actor": f"{dst.name_ja}吹替の声優", "target": dst.name_ja}


def line_span(script: dict, line: dict) -> tuple[float, float]:
    segs = script["segments"]
    return segs[line["segment_ids"][0]]["start"], segs[line["segment_ids"][-1]]["end"]


def audition_lines(lines: list[dict], dst: L.Language = L.get("ja")) -> list[dict]:
    """The first line and the longest other line, so the audition hears more than one emotion."""
    return [lines[0], *sorted(lines[1:], key=lambda ln: -L.length(ln["reading"], dst))[:1]]


def reference_span(script: dict, lines: list[dict]) -> tuple[float, float]:
    """The longest original line of the character, which tells the most about the voice."""
    t0, t1 = max((line_span(script, ln) for ln in lines), key=lambda s: s[1] - s[0])
    return max(0.0, t0 - 0.2), min(t1 + 0.3, t0 + REF_MAX_SEC)


def taken_voices(characters: list[dict], speaker_id: str) -> set[str]:
    return {c["voice"] for c in characters if c.get("voice") and c["speaker_id"] != speaker_id}


def pick_candidates(ch: dict, taken: set[str], voices: list[dict], n: int = 3) -> list[str]:
    """Neon's candidates that nobody has yet; failing that, free voices of the same gender; failing that,
    Neon's candidates as they are."""
    free = list(dict.fromkeys(v for v in ch["voice_candidates"] if v not in taken))  # one voice listed twice
    if not free:
        free = [v["id"] for v in voices if v["id"] not in taken
                and (ch["gender"] == "neutral" or v.get("gender") == ch["gender"])][:n]
    return free or list(dict.fromkeys(ch["voice_candidates"]))


def audition(ch: dict, voice: str, lines: list[dict], work: Path) -> Path:
    wavs = []
    for k, ln in enumerate(lines):
        wavs.append(work / f"{ch['speaker_id']}_{voice}_{k}.wav")
        wavs[-1].write_bytes(gemini.tts(ln["dub"], voice, style=f"{ch['base_style']} {ln['style']}"))
    joined = work / f"{ch['speaker_id']}_{voice}.wav"
    inputs = [a for w in wavs for a in ("-i", w)]
    ffmpeg(*inputs, "-filter_complex", f"concat=n={len(wavs)}:v=0:a=1", joined)
    return joined


def cast_character(script: dict, ch: dict, candidates: list[str], speech: Path, work: Path,
                   offset: float = 0.0, dst: L.Language = L.get("ja")) -> None:
    lines = [ln for ln in script["lines"] if ln["speaker_id"] == ch["speaker_id"]]
    t0, t1 = reference_span(script, lines)
    ref = work / f"{ch['speaker_id']}_original.wav"
    ffmpeg("-ss", t0 + offset, "-to", t1 + offset, "-i", speech, "-vn", "-ac", 1, "-ar", 24000, ref)
    samples = audition_lines(lines, dst)

    def try_voice(voice):
        try:
            return voice, audition(ch, voice, samples, work)
        except gemini.GeminiError as e:
            print(f"{ch['speaker_id']}: {voice} failed: {e}", file=sys.stderr, flush=True)
            return voice, None

    with ThreadPoolExecutor(max_workers=max(1, len(candidates))) as ex:
        heard = [(v, p) for v, p in ex.map(try_voice, candidates) if p]
    if not heard:
        raise gemini.GeminiError(f"no candidate voice could be synthesized for {ch['speaker_id']}")
    if len(heard) == 1:
        ch["voice"], ch["casting_reason"] = heard[0][0], "only candidate that synthesized"
        return

    parts = [{"type": "text", "text": f"元の声({ch['name']})の抜粋:"}, gemini.media_part(gemini.upload(ref, "audio/wav"))]
    for voice, path in heard:
        parts += [{"type": "text", "text": f"候補 {voice}:"}, gemini.media_part(gemini.upload(path, "audio/wav"))]
    parts.append({"type": "text", "text": PROMPT.format(**ch, **prompt_parts(dst))})
    res = gemini.ask_json(parts, SCHEMA)
    names = [v for v, _ in heard]
    ch["voice"] = next((v for v in [res["choice"], *res["ranking"]] if v in names), names[0])
    ch["casting_reason"] = res["reason"]


def cast(script_path: Path, speech: Path, work: Path, offset: float = 0.0, known: list[dict] = (),
         voices: list[dict] = (), dst: L.Language = L.get("ja")) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    script = load_script(script_path)
    speakers = {ln["speaker_id"] for ln in script["lines"]}
    for ch in script["characters"]:
        if ch.get("voice") or ch["speaker_id"] not in speakers:
            continue
        taken = taken_voices([*known, *script["characters"]], ch["speaker_id"])
        cast_character(script, ch, pick_candidates(ch, taken, voices), speech, work, offset, dst)
        print(ch["speaker_id"], "->", ch["voice"], "|", ch["casting_reason"], flush=True)
        write_json(script_path, script)
    return script


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("script", type=Path)
    ap.add_argument("speech", type=Path, help="dialogue stem or any file with the original voices")
    ap.add_argument("work_dir", type=Path)
    ap.add_argument("--offset", type=float, default=0.0)
    ap.add_argument("--known", type=Path, help="characters cast in earlier chapters")
    ap.add_argument("--voices", type=Path, help="cache file for the voice list")
    args = ap.parse_args(argv)
    dst = languages_of(load_script(args.script))[1]
    known = read_json(args.known) if args.known and args.known.exists() else []
    cast(args.script, args.speech, args.work_dir, args.offset, known, gemini.voices(dst.tts, args.voices), dst)


if __name__ == "__main__":
    main()
