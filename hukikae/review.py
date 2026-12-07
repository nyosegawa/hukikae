"""Have Gemini Neon compare a dubbed chapter with the original and list what a viewer would notice.

Neon gets the original chapter and the dubbed chapter (both small copies) and reports problems with the time in
the dub: the original language still audible, lines left undubbed, lines early or late, sudden changes in loudness or energy,
voices that do not fit, and the rest. It is a second opinion, not a measurement: check what it reports.

    python -m hukikae.review <work_dir> [--chapters 0,1]
Output: <work_dir>/review/cNN.json and a summary on stdout.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from . import gemini
from . import lang as L
from .util import StepError, ffmpeg, partial, read_json, stale, write_json

KINDS = ["original_left", "missing", "timing", "level_jump", "energy", "voice", "translation", "other"]
_str = {"type": "string"}
SCHEMA = {
    "type": "object",
    "properties": {
        "issues": {"type": "array", "items": {
            "type": "object",
            "properties": {"time": {"type": "number"}, "kind": {"type": "string", "enum": KINDS}, "detail": _str,
                           "severity": {"type": "integer", "enum": [1, 2, 3]}},
            "required": ["time", "kind", "detail", "severity"]}},
        "scores": {"type": "object", "properties": {k: {"type": "integer"} for k in ("sync", "mix", "acting")},
                   "required": ["sync", "mix", "acting"]},
        "overall": _str,
    },
    "required": ["issues", "scores", "overall"],
}
PROMPT = """1本目の動画は{source}の映画の一部、2本目はその{target}吹替版です。映像は同じで、音声だけが違います。
吹替版を最後まで見て聞き、元の映画と比べて、視聴者が気づく問題をすべて挙げてください。

kind の種類:
- original_left: 吹替版で{source}のセリフが聞き取れる(ため息、うめき声、言葉のない叫び声は問題にしない)
- missing: 元の映画で人が話しているのに、吹替版にその{target}のセリフがない
- timing: 吹替のセリフが、元のセリフや口の動きより明らかに早いか遅い
- level_jump: 前後のセリフと比べて、声の大きさが不自然に急に変わる(元の映画でも同じように変わるときは問題にしない)
- energy: 声の勢いや感情が元の演技と合わない、または同じ人物の声の調子が理由なく急に変わる
- voice: 声が人物に合わない、同じ人物の声が途中で別人になる
- translation: セリフの意味が元と違う、場面に合わない
- other: そのほか

time は吹替版の先頭からの秒数、detail は何が問題かを日本語で具体的に、severity は 1(気になる程度)から 3(明らかにおかしい)です。
{style}scores は sync(セリフの時刻と口の動き)、mix(声の大きさと音楽や効果音とのなじみ)、acting(演技)をそれぞれ 1〜10 で、
overall は全体の講評を日本語で2〜3文で書いてください。"""


def small_copy(src: Path, dst: Path, t0: float, t1: float) -> Path:
    """A small copy of a chapter for Gemini, made again when the video it was cut from is newer (a new dub)."""
    if not dst.exists() or stale(dst, src):
        ffmpeg("-ss", f"{t0:.3f}", "-to", f"{t1:.3f}", "-i", src, "-vf", "scale=-2:360", "-c:v", "libx264",
               "-crf", 30, "-preset", "veryfast", "-c:a", "aac", "-b:a", "96k", partial(dst))
        os.replace(partial(dst), dst)
    return dst


JA_STYLE = "この吹替は、洋画の日本語吹替らしい大げさな演技と言い回しを狙っています。大げさなこと自体は問題にしないでください。\n"


def review(original: Path, dubbed: Path, src: L.Language = L.get("en"), dst: L.Language = L.get("ja")) -> dict:
    parts = [gemini.media_part(gemini.upload(p, "video/mp4")) for p in (original, dubbed)]
    prompt = PROMPT.format(source=src.name_ja, target=dst.name_ja, style=JA_STYLE if dst.code == "ja" else "")
    res = gemini.ask_json([*parts, {"type": "text", "text": prompt}], SCHEMA, thinking="high")
    res["issues"].sort(key=lambda i: i["time"])
    return res


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("work_dir", type=Path)
    ap.add_argument("--chapters", help="comma-separated chapter indices (default: all)")
    ap.add_argument("--video", default="output/dubbed.mp4", help="dubbed video, relative to work_dir")
    args = ap.parse_args(argv)
    wd = args.work_dir
    if not (wd / args.video).exists():
        raise StepError(f"{wd / args.video} has not been made yet: dub at least to the audio first")
    os.environ.setdefault("GEMINI_USAGE_LOG", str((wd / "logs/gemini_usage.jsonl").resolve()))  # counted in the cost
    chapters = read_json(wd / "chapters.json")
    if args.chapters:
        chapters = [c for c in chapters if str(c["index"]) in args.chapters.split(",")]
    src = Path(read_json(wd / "source/video.json")["video"])
    langs = read_json(wd / "languages.json") if (wd / "languages.json").exists() else {}
    src_lang, dst_lang = L.get(langs.get("source", "en")), L.get(langs.get("target", "ja"))
    out = wd / "review"
    out.mkdir(exist_ok=True)
    tag = Path(args.video).stem
    for c in chapters:
        name = f"c{c['index']:02d}"
        orig = small_copy(src, out / f"{name}_original.mp4", c["t0"], c["t1"])
        dub = small_copy(wd / args.video, out / f"{name}_{tag}.mp4", c["t0"], c["t1"])
        res = review(orig, dub, src_lang, dst_lang)
        write_json(out / f"{name}_{tag}.json", res)
        print(f"== {name} ({c['t0']:.0f}-{c['t1']:.0f}s) scores {res['scores']}")
        for i in res["issues"]:
            t = round(i["time"] + c["t0"], 1)
            print(f"  {int(t // 60)}:{t % 60:04.1f} [{i['kind']}] sev{i['severity']} {i['detail']}")
        print(f"  {res['overall']}")


if __name__ == "__main__":
    main()
