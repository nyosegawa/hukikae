"""Write the dub script with Gemini Neon: characters, acoustics, dub lines and acting directions.

For a chapter of a long video, --context passes the story so far and the characters met so far; they keep
their speaker_id, persona, style and voice.

    python -m hukikae.script <video.mp4> <segments.json> <out.json> [--context context.json] [--voices voices.json]
                             [--source en] [--target ja]
segments.json is reconcile.py's output (or any {"segments": [{"start", "end", "text"}]}).
Each line has the original words (transcript), the dub line (dub) and its reading (reading), from which its length
is counted in the target language's unit (lang.length). Japanese gets the over-the-top style of a Japanese dub of
a foreign film; other languages the style that is usual in their own dubs.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import gemini
from . import lang as L
from .util import read_json, write_json

KEEP_FIELDS = ("name", "gender", "age_range", "personality", "original_voice", "dub_persona", "base_style",
               "voice_candidates", "voice", "casting_reason")
# names of fields before other languages than Japanese could be dubbed into, renamed when a script is read
MIN_SLOT = 0.4  # s: the shortest time synth.py gives a line, however short its original
OLD_FIELDS = {"transcript_en": "transcript", "ja": "dub", "ja_reading": "reading", "dub_persona_ja": "dub_persona"}

_str = {"type": "string"}
SCHEMA = {
    "type": "object",
    "properties": {
        "summary": _str,
        "scene_acoustics": {
            "type": "object",
            "properties": {"environment": _str, "reverb": {"type": "string", "enum": ["none", "light", "medium", "heavy"]},
                           "mic_distance": {"type": "string", "enum": ["close", "medium", "far"]}, "background": _str},
            "required": ["environment", "reverb", "mic_distance", "background"],
        },
        "characters": {"type": "array", "items": {
            "type": "object",
            "properties": {"speaker_id": _str, "name": _str, "gender": {"type": "string", "enum": ["male", "female", "neutral"]},
                           "age_range": _str, "personality": _str, "original_voice": _str, "dub_persona": _str,
                           "base_style": _str, "voice_candidates": {"type": "array", "items": _str}},
            "required": ["speaker_id", "name", "gender", "age_range", "personality", "original_voice",
                         "dub_persona", "base_style", "voice_candidates"]}},
        "lines": {"type": "array", "items": {
            "type": "object",
            "properties": {"segment_ids": {"type": "array", "items": {"type": "integer"}}, "speaker_id": _str,
                           "transcript": _str, "emotion": _str, "delivery": _str, "dub": _str, "reading": _str,
                           "style": _str},
            "required": ["segment_ids", "speaker_id", "transcript", "emotion", "delivery", "dub", "reading",
                         "style"]}},
    },
    "required": ["summary", "scene_acoustics", "characters", "lines"],
}

PROMPT = """{role}添付の動画を見て聞き、吹替の準備をしてください。

## 入力
下の segments は、元のセリフの区間です(秒)。音声認識の結果と、動画を聞いて書き起こした結果を突き合わせて作りました。
聞き間違いがあれば、動画の音声を聞いて直してください。
- {limit_key} は、その区間の長さに吹替のセリフを収めるための{unit}数の上限です。
- speaker_hint は、書き起こしのときに付けた話者の目安です(空のこともあります)。characters の speaker_id とは別のものです。
- loudness は、元の声の大きさです(whisper, quiet, normal, loud, shout)。

segments:
{segments}

## 作るもの
1. summary: 動画の内容を日本語で2〜3文で。
2. scene_acoustics: 収録場所の響き、マイクとの距離、セリフ以外の背景音(音楽や効果音の有無)。
3. characters: 話者ごとに、人物像と元の声の特徴(original_voice)、吹替でのキャラクター設定(dub_persona: {persona})、
   演技の基本方針(base_style: TTS に渡す英語の演技指示。{actor}の演技であることを必ず書く)、
   voice_candidates: 下の声の一覧から、この人物を吹き替える声優として合いそうな id を3つ。
   同じ声が2人の人物に付かないように、人物ごとにできるだけ違う id を選ぶ。
4. lines: 吹替のセリフ。原則として segments と1対1にし、1文が複数の区間に分かれているときだけ、連続する区間をまとめてよい。
   - transcript: 直した{source}のセリフ。
   - emotion / delivery: 元の話し方の感情、勢い、話速、抑揚を日本語で具体的に。
   - dub: {dub_line}
{dub_rules}
   - reading: {reading}
   - style: このセリフの TTS 向け演技指示(英語、1文)。base_style を前提に、このセリフの感情と話速を書く。
     話速は区間の長さに合わせて、"brisk", "fast", "rapid" などで明示する。
     声の強さ(ささやく、抑えた声、ふつう、張った声、叫ぶ)は loudness と元の演技に合わせて書く。
     同じ場面で同じ人物が続けて話すときは、元の声の強さが変わらないかぎり、声の強さや勢いを急に変えない。

## 声の一覧(id | 性別 | 年齢と特徴)
{voices}
"""

CONTEXT_PROMPT = """
## 長い動画の続き
この動画は長いので、章に分けて吹替を作っています。添付の動画は全{total}章のうち第{index}章で、元の動画の{t0:.1f}秒から{t1:.1f}秒までです。
segments の時刻は、この章の先頭からの秒数です。

これまでのあらすじ:
{story}

これまでの章に登場した人物:
{characters}

- この章にこれまでの人物が出てくるときは、同じ speaker_id を使い、name、dub_persona、base_style は上のものをそのまま使ってください。
  吹替の口調や語尾を章の途中で変えないでください。
- この章で初めて話す人物だけを、新しい speaker_id で追加してください。これまでの人物の speaker_id を別の人物に使わないでください。
- これまでの人物の voice に使った声は、新しい人物の voice_candidates に入れないでください。
- characters には、この章で話す人物だけを入れてください。
"""


TAGS = "     * 笑い、ため息などは、英語のタグで本文に入れてよい: <chuckle> <laugh> <sigh> <breath> <short pause> <long pause>。"
JA_RULES = """     * 洋画の日本語吹替らしい言い回しにする(「やあ」「〜なんだ」「〜さ」「〜だぜ」「〜だろ？」のような吹替調の語尾や、大げさでテンポのよい言い回し)。
       字幕のような直訳や、硬い書き言葉にはしない。
     * 長さを最優先する。まとめた区間の max_mora の合計を超えないこと。収まらないときは内容を削って言い換える。
     * 言い淀み(I'm trying to... I was trying to)は、吹替でも自然な範囲で残してよい。
     * TTS の読み間違いを防ぐため、読みにくい漢字や固有名詞はカタカナかひらがなで書く(例: タコマ・コミュニティ・カレッジ、コロラド)。
""" + TAGS
RULES = """     * {target}の映画やドラマの吹替で普通とされる、演技として自然な話し言葉にする。字幕のような直訳や、硬い書き言葉にはしない。
     * 長さを最優先する。まとめた区間の {limit_key} の合計を超えないこと。収まらないときは内容を削って言い換える。
     * 言い淀みは、吹替でも自然な範囲で残してよい。
     * TTS の読み間違いを防ぐため、略語、記号、数字は読むとおりに書く。
""" + TAGS
READINGS = {
    "mora": "dub をすべてひらがな(とカタカナ)で書いたもの。タグは除く。モーラ数の確認に使う。",
    "syllable": "dub を音節に分けて書いたもの。音節の間に「·」、単語の間に空白を入れる(例: wel·come to the ci·ty)。タグは除く。"
                "音節数の確認に使う。",
    "char": "dub からタグと記号を除いたもの。{unit}数の確認に使う。",
}


def prompt_parts(src: L.Language, dst: L.Language) -> dict:
    """The parts of PROMPT that depend on the languages. Japanese keeps the wording it was tuned with."""
    parts = {"limit_key": dst.limit_key, "unit": dst.unit_ja, "source": src.name_ja, "target": dst.name_ja,
             "reading": READINGS[dst.unit].format(unit=dst.unit_ja)}
    if dst.code == "ja":
        return {**parts, "role": "あなたは洋画の日本語吹替版を作る演出家兼翻訳家です。", "persona": "一人称、語尾、口調、決まり文句",
                "actor": "洋画吹替の声優", "dub_line": "吹替のセリフ。", "dub_rules": JA_RULES}
    return {**parts, "role": f"あなたは{src.name_ja}の映画やドラマの{dst.name_ja}吹替版を作る演出家兼翻訳家です。",
            "persona": "口調、言葉づかい、話し方の癖、決まり文句", "actor": f"{dst.name_ja}吹替の声優",
            "dub_line": f"{dst.name_ja}の吹替のセリフ。", "dub_rules": RULES.format(target=dst.name_ja, limit_key=dst.limit_key)}


def upgrade(script: dict) -> dict:
    """Rename the fields of a script written before other languages than Japanese (ja -> dub and so on)."""
    for item in script.get("lines", []) + script.get("characters", []):
        for old, new in OLD_FIELDS.items():
            if old in item and new not in item:
                item[new] = item.pop(old)
    return script


def load_script(path: Path) -> dict:
    return upgrade(read_json(path))


def languages_of(script: dict) -> tuple[L.Language, L.Language]:
    """The original's language and the dub's, as write_script recorded them (English and Japanese before)."""
    langs = script.get("languages", {})
    return L.get(langs.get("source", "en")), L.get(langs.get("target", "ja"))


def number_segments(segments: list[dict], dst: L.Language = L.get("ja")) -> list[dict]:
    """The segments with an id and a length limit in dst's unit; other fields (bed_voice, level_db) are kept for
    later stages. The limit is for the time the line gets: a word said in 0.1 s still gets MIN_SLOT, where a limit
    of 0 had Neon write a tag (<breath>) for it."""
    return [{**s, "id": i, "start": round(s["start"], 2), "end": round(s["end"], 2), "text": s["text"].strip(),
             dst.limit_key: int(max(s["end"] - s["start"], MIN_SLOT) * dst.rate)} for i, s in enumerate(segments)]


def merge_known(script: dict, known: list[dict]) -> None:
    """Restore the settings of characters from earlier chapters and add those that only appear in lines."""
    by_id = {c["speaker_id"]: c for c in script["characters"]}
    used = {ln["speaker_id"] for ln in script["lines"]}
    for k in known:
        if k["speaker_id"] in by_id:
            by_id[k["speaker_id"]].update({f: k[f] for f in KEEP_FIELDS if f in k})
        elif k["speaker_id"] in used:
            script["characters"].append(dict(k))


def problems(script: dict, n_segments: int) -> list[tuple[int, str]]:
    """(line index, reason) for lines that would break later stages."""
    errs, used = [], set()
    speakers = {c["speaker_id"] for c in script["characters"]}
    for i, ln in enumerate(script["lines"]):
        ids, before = ln["segment_ids"], len(errs)
        if ln["speaker_id"] not in speakers:
            errs.append((i, f"speaker {ln['speaker_id']!r} not in characters"))
        if not (ln.get("dub") or "").strip():
            errs.append((i, "empty dub"))
        if not ids or any(not 0 <= s < n_segments for s in ids):
            errs.append((i, f"segment_ids {ids} out of range"))
        elif ids != list(range(ids[0], ids[-1] + 1)):
            errs.append((i, f"segment_ids {ids} not consecutive"))
        elif used & set(ids):
            errs.append((i, f"segments {sorted(used & set(ids))} already used"))
        elif len(errs) == before:  # a line that is dropped leaves its segments to another
            used |= set(ids)
    return errs


def fix_voice_candidates(script: dict, voices: list[dict]) -> None:
    """Drop voice ids that do not exist; fall back to voices of the same gender."""
    ids = {v["id"] for v in voices}
    for c in script["characters"]:
        cands = list(dict.fromkeys(v for v in c.get("voice_candidates", []) if v in ids))  # Neon may list one twice
        if not cands:
            cands = [v["id"] for v in voices if c["gender"] == "neutral" or v.get("gender") == c["gender"]][:3]
        c["voice_candidates"] = cands
        if c.get("voice") and c["voice"] not in ids:
            c.pop("voice")


def write_script(video: Path, asr: dict, voices: list[dict], context: dict | None = None, attempts: int = 3,
                 src: L.Language = L.get("en"), dst: L.Language = L.get("ja")) -> dict:
    segments = number_segments(asr["segments"], dst)
    keys = ("id", "start", "end", "text", dst.limit_key, "speaker_hint", "loudness")
    shown = [{k: s[k] for k in keys if s.get(k) not in (None, "")} for s in segments]
    prompt = PROMPT.format(segments=json.dumps(shown, ensure_ascii=False, indent=0),
                           voices="\n".join(f"{v['id']} | {v.get('gender')} | {v.get('description', '')}"
                                            for v in voices), **prompt_parts(src, dst))
    known = [upgrade({"characters": [dict(c)]})["characters"][0] for c in (context or {}).get("characters", [])]
    if context:
        shown = [{k: c[k] for k in ("speaker_id", "name", "gender", "age_range", "personality", "dub_persona",
                                    "base_style", "voice") if k in c} for c in known]
        story = "\n".join(f"- 第{i + 1}章: {s}" for i, s in enumerate(context["story_so_far"])) or "(なし)"
        prompt += CONTEXT_PROMPT.format(total=context["total"], index=context["index"], t0=context["t0"],
                                        t1=context["t1"], story=story,
                                        characters=json.dumps(shown, ensure_ascii=False, indent=1))

    file = gemini.upload(video, "video/mp4")
    best = None  # the attempt with the fewest broken lines: a later one may have more
    for attempt in range(attempts):
        script = gemini.ask_json([gemini.media_part(file), {"type": "text", "text": prompt}], SCHEMA, thinking="high")
        merge_known(script, known)
        errs = problems(script, len(segments))
        if best is None or len({i for i, _ in errs}) < len({i for i, _ in best[1]}):
            best = script, errs
        if not errs:
            break
        print(f"attempt {attempt + 1}: " + "; ".join(f"line {i}: {m}" for i, m in errs[:5]), file=sys.stderr,
              flush=True)
    script, errs = best
    bad = {i for i, _ in errs}
    if len(bad) > max(1, len(script["lines"]) // 10):  # a short chapter may lose one line too
        raise RuntimeError(f"no usable script after {attempts} attempts: {errs[:5]}")
    script["lines"] = [ln for i, ln in enumerate(script["lines"]) if i not in bad]  # a few broken lines stay undubbed
    script["lines"].sort(key=lambda ln: ln["segment_ids"][0])
    fix_voice_candidates(script, voices)
    script["segments"] = segments
    script["languages"] = {"source": src.code, "target": dst.tts or dst.code}
    return script


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("video", type=Path)
    ap.add_argument("asr", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--context", type=Path)
    ap.add_argument("--voices", type=Path, help="cache file for the voice list")
    ap.add_argument("--source", default="en", help="language code of the original")
    ap.add_argument("--target", default="ja", help="language code of the dub, with a region for its voices (pt-PT)")
    args = ap.parse_args(argv)
    src, dst = L.get(args.source), L.get(args.target)
    context = json.loads(args.context.read_text()) if args.context else None
    script = write_script(args.video, json.loads(args.asr.read_text()), gemini.voices(dst.tts, args.voices), context,
                          src=src, dst=dst)
    write_json(args.out, script)
    for ln in script["lines"]:
        print(ln["segment_ids"], ln["speaker_id"], ln["dub"], "|", ln["style"])


if __name__ == "__main__":
    main()
