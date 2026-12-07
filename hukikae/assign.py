"""Ask Gemini Neon which tracked person speaks each line.

For every part of a line that falls in one shot, Neon gets a clip with the original audio and three stills
in which the tracked people are boxed and labelled A, B, ...; it answers with a label, or none when the speaker
is off screen. Answers are kept per span, so a rerun only asks what is missing.

    python -m hukikae.assign <video.mp4> <script.json> <vision_dir>
Output: <vision_dir>/assignments.json
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import gemini
from .script import languages_of, load_script
from .util import ffmpeg, frames, read_json, write_json

MIN_SPAN = 4         # frames
PICKS = (0.15, 0.5, 0.85)
CLIP_PAD = 0.4       # s of video shown on either side of a span
TILE_W = 960
WORKERS = 8          # clips asked about at once; each takes about 20 s, and at 4 a 5-minute chapter of 217 shots took 25 min
COLORS = [(0, 220, 255), (255, 120, 0), (0, 255, 0), (255, 0, 255), (0, 0, 255), (255, 255, 0)]
SCHEMA = {
    "type": "object",
    "properties": {"label": {"type": "string"}, "speaker_visible": {"type": "boolean"},
                   "mouth_visible": {"type": "string", "enum": ["yes", "partly", "no"]},
                   "confidence": {"type": "number"}, "reason": {"type": "string"}},
    "required": ["label", "speaker_visible", "mouth_visible", "confidence", "reason"],
}
PROMPT = """これは映画の一場面です。添付の動画(元の{source}音声つき。区間の前後を少し含む)と、区間内の3枚の静止画を見てください。
静止画では、映っている人物に枠と記号({labels})を描いてあります。3枚とも同じ人物には同じ記号を付けています。

登場人物:
{characters}

この区間({t0:.2f}〜{t1:.2f}秒)で話されているセリフ:
話者(台本上): {speaker} / {source}: "{text}"

質問: このセリフを話しているのは、静止画の記号でどの人物ですか。
- 口の動きと声のタイミング、声の性別や年齢、文脈から判断してください。台本上の話者が誤っている可能性もあります。
- 話者が後ろを向いていて口が見えなくても、体が映っていればその記号を答えてください。
- 話者がこのカットに映っていない(画面外の声、ナレーション、無線の声など)なら label は none にしてください。
mouth_visible: この区間で話者の口が見えているか(yes / partly / no)。confidence: 0〜1。reason: 判断の根拠を日本語で1文。"""


def line_spans(script: dict, tracks: dict) -> list[dict]:
    """The parts of each line that fall inside one shot, in frames."""
    fps, segs = tracks["fps"], script["segments"]
    n = len(tracks["frames"])
    spans = []
    for li, ln in enumerate(script["lines"]):
        f0 = int(round(segs[ln["segment_ids"][0]]["start"] * fps))
        f1 = min(n, int(round(segs[ln["segment_ids"][-1]]["end"] * fps)))
        for si, (s, e) in enumerate(tracks["shots"]):
            a, b = max(s, f0), min(e, f1)
            if b - a >= MIN_SPAN:
                spans.append({"line": li, "shot": si, "f0": a, "f1": b,
                              "picks": [a + int((b - a - 1) * r) for r in PICKS]})
    return spans


def clip_start(span: dict, fps: float) -> float:
    """Where the clip Gemini is shown of a span starts in the chapter, CLIP_PAD before the span: the prompt and the
    stills give times from there, the clip's own times."""
    return max(0.0, span["f0"] / fps - CLIP_PAD)


def labels_for(span: dict, tracks: dict) -> dict[str, str]:
    """Label the people seen in the stills A, B, ... from left to right."""
    first_x = {}
    for fi in span["picks"]:
        for p in tracks["frames"][fi]["persons"]:
            first_x.setdefault(p["id"], (p["box"][0] + p["box"][2]) / 2)
    return {pid: chr(ord("A") + i) for i, pid in enumerate(sorted(first_x, key=first_x.get))}


def draw(img: np.ndarray, persons: list[dict], labels: dict, t: float) -> np.ndarray:
    import cv2

    for p in persons:
        lab = labels[p["id"]]
        col = COLORS[(ord(lab) - ord("A")) % len(COLORS)]
        x1, y1, x2, y2 = map(int, p["box"])
        cv2.rectangle(img, (x1, y1), (x2, y2), col, 3)
        cv2.rectangle(img, (x1, max(0, y1 - 44)), (x1 + 44, max(44, y1)), col, -1)
        cv2.putText(img, lab, (x1 + 8, max(36, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (0, 0, 0), 3)
    cv2.putText(img, f"t={t:.2f}s", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
    h, w = img.shape[:2]
    return cv2.resize(img, (TILE_W, int(h * TILE_W / w)))


def write_stills(video: Path, tracks: dict, spans: list[dict], out_dir: Path) -> None:
    """Draw the stills of every span in one sequential pass over the video (seeking is not frame-exact)."""
    import cv2

    wanted: dict[int, list[int]] = {}
    for k, sp in enumerate(spans):
        if sp["labels"]:
            for fi in sp["picks"]:
                wanted.setdefault(fi, []).append(k)
    tiles: dict[int, dict[int, np.ndarray]] = {}
    last = max(wanted, default=-1)
    for fi, img in frames(video):
        if fi > last:
            break
        for k in wanted.get(fi, []):
            sp = spans[k]
            tiles.setdefault(k, {})[fi] = draw(img.copy(), tracks["frames"][fi]["persons"], sp["labels"],
                                               fi / tracks["fps"] - clip_start(sp, tracks["fps"]))
            if len(tiles[k]) == len(set(sp["picks"])):
                cv2.imwrite(str(out_dir / f"{sp['tag']}.jpg"), np.hstack([tiles[k][f] for f in sorted(tiles[k])]),
                            [cv2.IMWRITE_JPEG_QUALITY, 88])
                del tiles[k]
    for k, got in tiles.items():  # frames missing at the end of the video
        cv2.imwrite(str(out_dir / f"{spans[k]['tag']}.jpg"), np.hstack([got[f] for f in sorted(got)]))


def by_number(labels: dict[str, str]) -> dict[str, str]:
    """A span's letters by the number tracking gave each person, which stays when a shot is split
    (track.shot_id)."""
    return {pid.split("p", 1)[1]: v for pid, v in labels.items()}


def earlier_answers(out_dir: Path) -> dict[tuple, list[dict]]:
    """The answers kept from earlier runs, by line, frames and words."""
    found: dict[tuple, list[dict]] = {}
    for p in sorted(out_dir.glob("l*_s*.json")):
        a = read_json(p)
        found.setdefault((a["line"], a["f0"], a["f1"], a.get("text")), []).append(a)
    return found


def cached(span: dict, earlier: dict[tuple, list[dict]]) -> dict | None:
    """An earlier answer about the same frames of the same line, with the same people in view. Splitting a shot
    (track.split_shots) numbers the shots after it anew, and the ids in them, so an answer is found by its frames
    and its person gets the id they have now."""
    for old in earlier.get((span["line"], span["f0"], span["f1"], span["text"]), []):
        if by_number(old.get("labels") or {}) == by_number(span["labels"]):
            track = {v: k for k, v in span["labels"].items()}.get(old["label"].strip().upper())
            return {**old, **{k: span[k] for k in ("shot", "tag", "labels", "picks")}, "track": track}
    return None


def ask(video: Path, script: dict, tracks: dict, span: dict, out_dir: Path) -> dict:
    img = out_dir / f"{span['tag']}.jpg"
    if not span["labels"] or not img.exists():
        span.update(label="none", track=None, speaker_visible=False, mouth_visible="no", confidence=1.0,
                    reason="no tracked person in this span")
        return span
    fps, ln = tracks["fps"], script["lines"][span["line"]]
    c0 = clip_start(span, fps)
    t0, t1 = span["f0"] / fps - c0, span["f1"] / fps - c0  # in the clip's own times, which Gemini sees
    clip = out_dir / f"{span['tag']}.mp4"
    ffmpeg("-ss", f"{c0:.3f}", "-t", f"{t1 + CLIP_PAD:.3f}", "-i", video, "-vf", "scale=854:-2",
           "-c:v", "libx264", "-crf", 23, "-c:a", "aac", clip)
    chars = "\n".join(f"- {c['speaker_id']}: {c['name']}({c['gender']}、{c['age_range']}、{c['personality']})"
                      for c in script["characters"])
    prompt = PROMPT.format(labels=", ".join(sorted(span["labels"].values())), characters=chars, t0=t0, t1=t1,
                           speaker=ln["speaker_id"], text=ln["transcript"], source=languages_of(script)[0].name_ja)
    try:
        res = gemini.ask_json([gemini.media_part(gemini.upload(clip, "video/mp4")),
                               gemini.media_part(gemini.upload(img, "image/jpeg")),
                               {"type": "text", "text": prompt}], SCHEMA)
    except gemini.GeminiError as e:
        if "prohibited_content" not in str(e):
            raise
        # Gemini refuses some pictures (a screen of photos, say) and always will: the line keeps the original
        # picture, and the other lines go on
        print(f"{span['tag']}: Gemini refused the clip; the line is not lip-synced", flush=True)
        res = {"label": "none", "speaker_visible": False, "mouth_visible": "no", "confidence": 0.0,
               "reason": "Gemini refused the clip"}
    span.update(res)
    span["track"] = {v: k for k, v in span["labels"].items()}.get(res["label"].strip().upper())
    write_json(out_dir / f"{span['tag']}.json", span)
    return span


def assign(video: Path, script: dict, vision_dir: Path) -> list[dict]:
    tracks = read_json(vision_dir / "tracks.json")
    out_dir = vision_dir / "assign"
    out_dir.mkdir(parents=True, exist_ok=True)
    spans = line_spans(script, tracks)
    for sp in spans:
        sp["tag"] = f"l{sp['line']:03d}_s{sp['shot']:03d}"
        sp["text"] = script["lines"][sp["line"]]["transcript"]
        sp["labels"] = labels_for(sp, tracks)
    earlier = earlier_answers(out_dir)
    done = {k: c for k, sp in enumerate(spans) if (c := cached(sp, earlier))}
    for c in done.values():  # under the span's name now, which may have held another span's answer
        if not (out_dir / f"{c['tag']}.json").exists() or read_json(out_dir / f"{c['tag']}.json") != c:
            write_json(out_dir / f"{c['tag']}.json", c)
    todo = [sp for k, sp in enumerate(spans) if k not in done]
    write_stills(video, tracks, todo, out_dir)
    with ThreadPoolExecutor(WORKERS) as ex:
        answered = iter(list(ex.map(lambda s: ask(video, script, tracks, s, out_dir), todo)))
    spans = [done[k] if k in done else next(answered) for k in range(len(spans))]
    for s in spans:
        s["speaker_id"] = script["lines"][s["line"]]["speaker_id"]
    path = vision_dir / "assignments.json"
    if not path.exists() or read_json(path) != spans:  # the same answers leave the lip-sync jobs as they are
        write_json(path, spans)
    return spans


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("video", type=Path)
    ap.add_argument("script", type=Path)
    ap.add_argument("vision_dir", type=Path)
    args = ap.parse_args(argv)
    for s in assign(args.video, load_script(args.script), args.vision_dir):
        print(f"{s['line']:4d} {s['shot']:4d}  {s['speaker_id']:<12} {s['label']:<5} {str(s['track']):<12} "
              f"{s['mouth_visible']:<6} {s['confidence']:.2f}  {s['reason']}")


if __name__ == "__main__":
    main()
