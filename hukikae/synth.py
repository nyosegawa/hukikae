"""Synthesize every dub line with Gemini Flash TTS and fit it into its slot.

1. Synthesize and trim the silence around the speech.
2. If it runs past the next line, ask for faster delivery; if still too long, have Gemini Neon shorten the
   line and synthesize again.
3. Squeeze what is left with pitch-preserving time stretch (ffmpeg atempo).
4. Transcribe the result with Qwen3-ASR (Parakeet for the European languages it does not know) and synthesize
   lines again whose reading differs from the script, by the share of letters that differ; the take that reads
   better is kept.
5. Compare each take's level with the original line's level (the segment's level_db), both against the
   speaker's median line. The mix sets every line to the original's level, so a take shouted where the original
   is quiet comes out as a shout turned down; such lines, and the opposite, are synthesized again with a
   softer or louder direction, and the new take is kept if it is closer to the original.

Each finished line is cached in <out_dir>/NNN.json and the energy directions tried in energy.json, so a rerun
only synthesizes what is missing. A take is kept when its line moves and its slot changes, as long as it was not
fitted (no faster delivery, shortening or stretch) and still fits; a fitted take is made again for the new slot.

Edits made by hand (edit.py) add these fields to a line: say, a spelling TTS reads instead of dub (kana for a
word it misreads); take, a number raised to ask for another take; original, to keep the original voice, so the
line gets no take and the mix keeps the dialogue stem there; mute, for a line nobody should say.

    python -m hukikae.synth <script.json> <duration_sec> <out_dir>
The languages are those the script records (script.py).
Output: <out_dir>/manifest.json with one entry per line: {i, start, orig_dur, slot, final_dur, text, path, ...}
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise
from pathlib import Path

import numpy as np
import soundfile as sf

from . import gemini
from . import lang as L
from .script import MIN_SLOT, READINGS, languages_of, load_script
from .transcribe import speech_asr
from .util import ffmpeg, read_json, write_json

SR = 24000
GAP = 0.12           # minimum silence before the next line
MAX_STRETCH = 1.25   # shorten the text only when the audio is longer than this times the slot
MAX_RATIO = 1.6      # the most atempo may speed a line up
CER_RETRY = 0.30
WORKERS = 4
RAPID = " Speak rapidly with tight, energetic pacing and no pauses."
ENERGY_DB = 8.0      # a take this much hotter or colder than the original, against the speaker's other lines
SOFTER = " Keep the voice down: low vocal effort, as if close to the microphone, never raising the voice."
LOUDER = " Raise the voice: strong, projected vocal effort, as loud as the moment demands."
SHORTEN_SCHEMA = {"type": "object", "properties": {"dub": {"type": "string"}, "reading": {"type": "string"}},
                  "required": ["dub", "reading"]}
SHORTEN_PROMPT_JA = """洋画の日本語吹替のセリフを、尺に収まるよう短く言い換えてください。
元の{source}: {original}
今の吹替: {dub}
キャラクター設定: {persona}
条件: ひらがなで {limit} モーラ以内。吹替らしい口調と語尾は保つ。意味の中心は残し、枝葉を削る。
タグ(<chuckle> など)は必要なものだけ残す。reading は dub をすべてひらがなで書いたもの(タグは除く)。"""
SHORTEN_PROMPT = """{target}吹替のセリフを、尺に収まるよう短く言い換えてください。
元の{source}: {original}
今の吹替: {dub}
キャラクター設定: {persona}
条件: {limit} {unit}以内。吹替らしい口調は保つ。意味の中心は残し、枝葉を削る。
タグ(<chuckle> など)は必要なものだけ残す。reading は {reading}"""


def trim_silence(y: np.ndarray, thresh_db: float = -40.0, pad: float = 0.03) -> np.ndarray:
    frame = int(0.01 * SR)
    n = len(y) // frame
    if n == 0:
        return y
    rms = np.sqrt(np.mean(y[: n * frame].reshape(n, frame) ** 2, axis=1) + 1e-12)
    loud = np.where(20 * np.log10(rms / (np.max(np.abs(y)) + 1e-9)) > thresh_db)[0]
    if len(loud) == 0:
        return y
    return y[max(0, loud[0] * frame - int(pad * SR)):min(len(y), (loud[-1] + 1) * frame + int(pad * SR))]


def synth(text: str, voice: str, style: str) -> np.ndarray:
    y, sr = sf.read(io.BytesIO(gemini.tts(text, voice, style=style, sample_rate=SR)), dtype="float32")
    if sr != SR:
        raise gemini.GeminiError(f"TTS returned {sr} Hz instead of {SR} Hz")
    return trim_silence(y.mean(axis=1) if y.ndim > 1 else y)


def stretch(y: np.ndarray, ratio: float, tmp: Path) -> np.ndarray:
    """Speed up by ratio (> 1) without changing pitch."""
    src, dst = tmp.with_suffix(".src.wav"), tmp.with_suffix(".dst.wav")
    sf.write(src, y, SR)
    ffmpeg("-i", src, "-filter:a", f"atempo={ratio:.4f}", dst)
    out, _ = sf.read(dst, dtype="float32")
    src.unlink()
    dst.unlink()
    return out


def shorten(line: dict, text: str, persona: str, limit: int, src: L.Language = L.get("en"),
            dst: L.Language = L.get("ja")) -> dict:
    fields = {"source": src.name_ja, "original": line["transcript"], "dub": text, "persona": persona, "limit": limit}
    if dst.code == "ja":
        prompt = SHORTEN_PROMPT_JA.format(**fields)
    else:
        prompt = SHORTEN_PROMPT.format(**fields, target=dst.name_ja, unit=dst.unit_ja,
                                       reading=READINGS[dst.unit].format(unit=dst.unit_ja))
    return gemini.ask_json([{"type": "text", "text": prompt}], SHORTEN_SCHEMA, thinking="low")


def cer(ref: str, hyp: str) -> float:
    """Character error rate over the letters and digits, in lower case, without the long-vowel mark, and with a
    letter said several times in a row counted once: speech recognition writes a drawn-out ああ or 오오 as one."""
    def norm(s):
        return re.sub(r"(.)\1+", r"\1", re.sub(r"[ー〜]", "", L.letters(s)))
    ref, hyp = norm(ref), norm(hyp)
    if not ref:
        return 0.0
    prev = list(range(len(hyp) + 1))
    for i, rc in enumerate(ref, 1):
        cur = [i]
        for j, hc in enumerate(hyp, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (rc != hc)))
        prev = cur
    return prev[-1] / len(ref)


def plan_slots(script: dict, duration: float) -> list[dict]:
    """Start, original length and available slot of every line. A line added later (edit.py) is appended to the
    list, so the next line is the next one in time, not in the list. A muted line is said by nobody, so the line
    before it may run into its time."""
    segs = script["segments"]
    spans = [(segs[ln["segment_ids"][0]]["start"], segs[ln["segment_ids"][-1]]["end"]) for ln in script["lines"]]
    order = sorted((i for i, ln in enumerate(script["lines"]) if not ln.get("mute")), key=lambda i: spans[i][0])
    nxt = [duration] * len(spans)
    for a, b in pairwise(order):
        nxt[a] = spans[b][0]
    # the mix lowers the music and effects under a line whose original voice is in them
    bed = [any(segs[k].get("bed_voice") for k in ln["segment_ids"]) for ln in script["lines"]]
    why = [sorted({r for k in ln["segment_ids"] for r in segs[k].get("bed_why", [])}) for ln in script["lines"]]
    # overlapping speakers keep at least their original length
    return [{"i": i, "start": s, "orig_dur": e - s, "slot": max(n - s - GAP, e - s, MIN_SLOT), "bed_voice": b,
             "bed_why": w} for i, ((s, e), n, b, w) in enumerate(zip(spans, nxt, bed, why))]


def voice_level(y: np.ndarray, sr: int = SR) -> float:
    """The 90th percentile of the 20 ms frame levels in dBFS, the measure reconcile.py gives the original lines."""
    hop = int(0.02 * sr)
    n = len(y) // hop
    if n == 0:
        return -120.0
    return float(np.percentile(20 * np.log10(np.sqrt(np.mean(y[:n * hop].reshape(n, hop) ** 2, axis=1)) + 1e-9), 90))


def energy_mismatch(results: list[dict], lines: list[dict], segments: list[dict]) -> dict[int, float]:
    """Line index -> how many dB hotter the take is than the original line, each measured against the median of
    the speaker's lines. Only speakers with at least three lines whose original level is known."""
    by: dict[str, list[tuple[int, float, float]]] = {}
    for r in results:
        ln = lines[r["i"]]
        orig = [segments[k]["level_db"] for k in ln["segment_ids"] if segments[k].get("level_db") is not None]
        if orig:
            by.setdefault(ln["speaker_id"], []).append((r["i"], max(orig), r["take_db"]))
    out = {}
    for rows in by.values():
        if len(rows) >= 3:
            mo, mt = np.median([o for _, o, _ in rows]), np.median([t for _, _, t in rows])
            out.update({i: float((t - mt) - (o - mo)) for i, o, t in rows})
    return out


def fit_line(line: dict, ch: dict, plan: dict, out_dir: Path, name: str | None = None,
             langs: tuple[L.Language, L.Language] = (L.get("en"), L.get("ja"))) -> dict:
    name = name or f"{plan['i']:03d}"
    slot = plan["slot"]
    style = f"{ch['base_style']} {line['style']}"
    text, reading = line["dub"], line["reading"]
    said = line.get("say") or text  # what TTS reads: the line, or a spelling of it that TTS reads right
    y = synth(said, ch["voice"], style)
    attempts = [{"text": said, "style": "base", "dur": len(y) / SR}]

    if len(y) / SR > slot:
        y2 = synth(said, ch["voice"], style + RAPID)
        attempts.append({"text": said, "style": "rapid", "dur": len(y2) / SR})
        if len(y2) < len(y):
            y, style = y2, style + RAPID

    for _ in range(2):
        dur = len(y) / SR
        if dur <= slot * MAX_STRETCH:
            break
        limit = max(4, int(L.length(reading, langs[1]) * slot / dur * 0.92))
        new = shorten(line, text, ch["dub_persona"], limit, *langs)
        y2 = synth(new["dub"], ch["voice"], style)
        attempts.append({"text": new["dub"], "style": "shortened", "target_length": limit, "dur": len(y2) / SR})
        if len(y2) < len(y):  # read slower, a shorter text can take longer than the take before it
            y, text, reading, said = y2, new["dub"], new["reading"], new["dub"]

    out = {**plan, "made_slot": slot, "speaker_id": line["speaker_id"], "attempts": attempts,
           "take_id": os.urandom(4).hex()}
    if len(y) / SR > slot:
        out["stretch"] = min(len(y) / SR / slot, MAX_RATIO)
        y = stretch(y, out["stretch"], out_dir / name)
    path = out_dir / f"{name}.wav"
    sf.write(path, y, SR)
    if said != text:
        out["said"] = said
    # text is the line as written, also when TTS read another spelling of it, so the check compares the reading
    # with what the line means
    return {**out, "text": text, "reading": reading, "style": style, "final_dur": len(y) / SR, "path": str(path),
            "take_db": round(voice_level(y), 2)}


def cache_key(line: dict, ch: dict, slot: float | None = None) -> str:
    """What a take is made from: the words, the acting direction and the voice. Takes made before the slot was
    left out of the key have keys with their slot (made_slot) in them."""
    parts = [line["dub"], line["style"], ch["voice"], ch["base_style"]]
    if slot is not None:
        parts.append(round(slot, 3))
    extra = {k: line[k] for k in ("say", "take") if line.get(k)}  # a spelling for TTS, or a request for a new take
    if extra:  # lines without them keep the keys of earlier runs
        parts.append(extra)
    return hashlib.sha1(json.dumps(parts).encode()).hexdigest()[:16]


def fits(take: dict, slot: float) -> bool:
    """Whether a take made for one slot serves in another: the slot is the same, or the take was said as it came
    (not faster, shortened or stretched) and is no longer than the new slot. A fitted take is made again, since
    the new slot may need more fitting or allow less."""
    made = take.get("made_slot", take.get("slot"))
    if made is not None and abs(made - slot) < 5e-4:
        return True
    natural = not take.get("stretch") and len(take.get("attempts") or []) <= 1
    return natural and take["final_dur"] <= slot


def synthesize(script: dict, duration: float, out_dir: Path) -> list[dict]:
    out_dir = out_dir.resolve()  # the manifest is read from other directories
    out_dir.mkdir(parents=True, exist_ok=True)
    langs = languages_of(script)
    chars = {c["speaker_id"]: c for c in script["characters"]}
    plans = plan_slots(script, duration)
    energy_path = out_dir / "energy.json"
    energy = read_json(energy_path) if energy_path.exists() else {}

    def directed(i: int) -> dict:
        """The line with the energy direction an earlier run accepted for it, if its style is unchanged."""
        ln, e = script["lines"][i], energy.get(str(i))
        if e and e["accepted"] and e["style"] == ln["style"]:
            return {**ln, "style": ln["style"] + e["suffix"]}
        return ln

    lines = [directed(i) for i in range(len(script["lines"]))]

    def run(i: int) -> dict:
        ch = chars[lines[i]["speaker_id"]]
        key, cache = cache_key(lines[i], ch), out_dir / f"{i:03d}.json"
        if cache.exists():
            done = read_json(cache)
            path = out_dir / Path(done.get("path", "")).name  # next to its cache, also in a moved work directory
            made = done.get("made_slot", done.get("slot", 0.0))
            if done.get("key") in (key, cache_key(lines[i], ch, made)) and path.is_file() and fits(done, plans[i]["slot"]):
                done["path"] = str(path)
                if "take_db" not in done:
                    done["take_db"] = round(voice_level(sf.read(done["path"], dtype="float32")[0]), 2)
                return {**done, **plans[i]}  # the line may have moved without its audio changing
        res = {**fit_line(lines[i], chars[lines[i]["speaker_id"]], plans[i], out_dir, langs=langs), "key": key}
        write_json(cache, res)
        return res

    model = langs[1].check_asr
    options = ("--language", langs[1].code) if model == L.QWEN_ASR else ()

    def check(results: list[dict], save: bool = True) -> None:
        """Without a model for the language, takes count as read right."""
        heard = speech_asr(model, [r["path"] for r in results], *options) if model else {}
        for r in results:
            r["asr"] = heard.get(r["path"], {}).get("text", "")
            r["cer"] = cer(r["text"], r["asr"]) if model else 0.0
            if save:
                write_json(out_dir / f"{r['i']:03d}.json", r)

    # the rest keep the original voice, or nobody's (a line that should not have been there)
    dubbed = [i for i, ln in enumerate(lines) if not ln.get("original") and not ln.get("mute")]
    with ThreadPoolExecutor(WORKERS) as ex:
        results = dict(zip(dubbed, ex.map(run, dubbed)))
    if not results:
        write_json(out_dir / "manifest.json", [])
        return []
    unchecked = [r for r in results.values() if "cer" not in r]
    if unchecked:
        check(unchecked)
    redo = [i for i, r in results.items() if r["cer"] > CER_RETRY and not r.get("resynth")]
    if redo:
        print("synthesizing again (CER):", redo, flush=True)

        def retake(i: int) -> dict:
            ch = chars[lines[i]["speaker_id"]]
            return {**fit_line(lines[i], ch, plans[i], out_dir, name=f"{i:03d}_retake", langs=langs),
                    "key": cache_key(lines[i], ch)}

        with ThreadPoolExecutor(WORKERS) as ex:
            again = list(ex.map(retake, redo))
        check(again, save=False)
        for t in again:
            i, old = t["i"], results[t["i"]]
            # the retake is kept only if it reads better: the recognizer often writes a line right but another
            # way (二十 for 20, 本当 for ほんと), and a retake may be shortened into other words
            if t["cer"] < old["cer"]:
                os.replace(t["path"], old["path"])
                results[i] = {**t, "path": old["path"], "resynth": True}
            else:
                Path(t["path"]).unlink()
                results[i] = {**old, "resynth": True}
            write_json(out_dir / f"{i:03d}.json", results[i])

    off = energy_mismatch(list(results.values()), script["lines"], script["segments"])
    # a direction is tried once per acting direction; a rejected one is tried again when the take it was tried on
    # has been made again (a new dub, a new slot), since the new take may be off by another amount. kept names
    # that take (by its key in entries written before takes had an id)
    tried = {int(k) for k, e in energy.items() if int(k) in results and e["style"] == script["lines"][int(k)]["style"]
             and (e["accepted"] or e.get("kept") in (None, results[int(k)]["key"], results[int(k)].get("take_id")))}
    todo = {i: d for i, d in off.items() if abs(d) > ENERGY_DB and i not in tried}
    if todo:
        print("synthesizing again (energy):", {i: round(d, 1) for i, d in todo.items()}, flush=True)

        def retry(i: int) -> dict:
            suffix = SOFTER if todo[i] > 0 else LOUDER
            ln = {**lines[i], "style": lines[i]["style"] + suffix}
            return {**fit_line(ln, chars[ln["speaker_id"]], plans[i], out_dir, name=f"{i:03d}_energy", langs=langs),
                    "key": cache_key(ln, chars[ln["speaker_id"]]), "suffix": suffix}

        with ThreadPoolExecutor(WORKERS) as ex:
            takes = list(ex.map(retry, todo))
        check(takes, save=False)
        for t in takes:
            i, old = t["i"], results[t["i"]]
            after = todo[i] + t["take_db"] - old["take_db"]  # the speaker's medians stay as they were
            ok = abs(after) < abs(todo[i]) - 2 and t["cer"] <= max(CER_RETRY, old["cer"])
            # kept: the take the line has now, so that the entry is known to be about it
            energy[str(i)] = {"style": script["lines"][i]["style"], "suffix": t.pop("suffix"), "accepted": ok,
                              "before_db": round(todo[i], 1), "after_db": round(after, 1),
                              "kept": t["take_id"] if ok else old.get("take_id", old["key"])}
            # written before the take: stopped in between, the next run makes the take again with the direction,
            # where the other way round it would find a take whose key has a direction it does not know
            write_json(energy_path, energy)
            if ok:
                os.replace(t["path"], old["path"])
                results[i] = {**t, "path": old["path"]}
                write_json(out_dir / f"{i:03d}.json", results[i])
            else:
                Path(t["path"]).unlink()
    manifest = [results[i] for i in sorted(results)]
    write_json(out_dir / "manifest.json", manifest)
    return manifest


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("script", type=Path)
    ap.add_argument("duration", type=float)
    ap.add_argument("out_dir", type=Path)
    args = ap.parse_args(argv)
    for r in synthesize(load_script(args.script), args.duration, args.out_dir):
        print(f"{r['i']:3d} {r['start']:7.2f}s slot={r['slot']:5.2f} orig={r['orig_dur']:5.2f} "
              f"final={r['final_dur']:5.2f} tries={len(r['attempts'])} stretch={r.get('stretch', 1):.2f} "
              f"cer={r['cer']:.2f} | {r['text']}")


if __name__ == "__main__":
    main()
