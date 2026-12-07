"""Transcribe word by word, recognizing each region where Silero VAD finds speech on its own.

Parakeet (speech.cpp) gives each word its time: Parakeet TDT 0.6B v3 for English and 24 other European
languages, its Japanese model for Japanese. Other languages are transcribed with Qwen3-ASR, which gives no times;
Qwen3-ForcedAligner then times the words, and in languages it does not know the words are spread evenly over their
region. Words of languages written without spaces (Japanese, Chinese, Thai) are single characters.

Given minutes of audio at once, Parakeet drops short lines: on Tears of Steel it lost "I heard you guys talking
last night" even in a 35 s piece, and found it with VAD.

    python -m hukikae.transcribe <audio> <out.json> [--no-vad] [--language en]
    python -m hukikae.transcribe <audio> <out.json> --detect
Output: {"segments": [{"start", "end", "text"}], "words": [{"start", "end", "text"}]}; with --detect,
{"language": code, "votes": {code: regions}}: the language spoken in the audio, by Qwen3-ASR.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

import numpy as np
import soundfile as sf

from . import lang as L
from .util import ffmpeg, write_json

VAD = "silero-vad"
PIECE_SEC = 15.0  # without VAD: the longest piece recognized at once
WORD_PAUSE = 0.5  # s between two tokens: a word does not run across it
DETECT_MODEL = "qwen3-asr-0.6b"
DETECT_REGIONS = 24  # the longest regions of speech that decide the language
ALIGNER = "Qwen/Qwen3-ForcedAligner-0.6B-hf"
SR = 16000


def speech_asr(model: str, paths: list[Path], *options: str) -> dict[str, dict]:
    """Run speech.cpp once over many files; it prints one JSON object per file."""
    out = subprocess.run(["speech", "asr", model, *options, "--format", "json", *map(str, paths)],
                         capture_output=True, text=True, check=True).stdout.strip()
    res, dec, i = {}, json.JSONDecoder(), 0
    while i < len(out):
        obj, i = dec.raw_decode(out, i)
        res[obj["file"]] = obj
        while i < len(out) and out[i].isspace():
            i += 1
    return res


def words_from_tokens(tokens: list[dict], spaced: bool = True) -> list[dict]:
    """Join sub-word tokens into words: a token that starts with a space starts a word, and so does one after a
    pause (Parakeet may leave out the space at the start of a stretch of speech, which glued "37" to the "too."
    said 13 s before), and so does a number after a letter ("over" "2" "50" is over 250). In a language written
    without spaces every character is a word, timed by spreading its
    token's span over its characters."""
    words = []
    for t in tokens:
        text = t["text"]
        if not text.strip():
            continue
        if not spaced:
            chars = [c for c in text if c.isalnum()]
            step = (t["end"] - t["start"]) / max(1, len(chars))
            words += [{"start": t["start"] + k * step, "end": t["start"] + (k + 1) * step, "text": c}
                      for k, c in enumerate(chars)]
        elif (not words or (text.startswith(" ") and any(c.isalnum() for c in text))
              or t["start"] - words[-1]["end"] > WORD_PAUSE
              or (text[0].isdigit() and words[-1]["text"][-1:].isalpha())):  # "over" "2" "50": over 250
            words.append({"start": t["start"], "end": t["end"], "text": text.strip()})
        else:
            words[-1]["text"] += text.strip()
            words[-1]["end"] = t["end"]
    return [{**w, "start": round(w["start"], 3), "end": round(w["end"], 3)} for w in words
            if any(c.isalnum() for c in w["text"])]


def spread_words(text: str, start: float, end: float, spaced: bool = True) -> list[dict]:
    """Words of text with times spread over [start, end] by their number of letters, for text without word times."""
    pieces = [w for w in text.split() if any(c.isalnum() for c in w)] if spaced else [c for c in text if c.isalnum()]
    sizes = [len(L.letters(w)) or 1 for w in pieces]
    total, at, out = sum(sizes), start, []
    for w, n in zip(pieces, sizes):
        dur = (end - start) * n / total
        out.append({"start": round(at, 3), "end": round(at + dur, 3), "text": w})
        at += dur
    return out


_aligner = None


def force_align(audio: np.ndarray, text: str, lang: L.Language) -> list[dict] | None:
    """Word times of text in audio (16 kHz) with Qwen3-ForcedAligner; None for a language it does not know.
    A language written without spaces is aligned character by character. The aligner's own word splitting for
    Japanese and Korean needs nagisa and soynlp (GPL), so it is not used: the model does not depend on it."""
    global _aligner
    if not lang.aligner or not L.letters(text):
        return None
    if not lang.spaced:
        text = " ".join(c for c in text if c.isalnum())
    import torch
    from transformers import AutoModelForTokenClassification, AutoProcessor

    if _aligner is None:
        _aligner = (AutoProcessor.from_pretrained(ALIGNER),
                    AutoModelForTokenClassification.from_pretrained(ALIGNER, dtype=torch.float32).eval())
    proc, model = _aligner
    inputs, words = proc.prepare_forced_aligner_inputs(audio=audio, transcript=text, language=None)
    with torch.inference_mode():
        logits = model(**inputs).logits
    items = proc.decode_forced_alignment(logits=logits, input_ids=inputs["input_ids"], word_lists=words,
                                        timestamp_token_id=model.config.timestamp_token_id)[0]
    return [{"text": it["text"], "start": it["start_time"], "end": it["end_time"]} for it in items]


def vad_regions(paths: list[Path], max_sec: float = PIECE_SEC) -> dict[str, list[tuple[float, float]]]:
    out = subprocess.run(["speech", "vad", VAD, "--format", "json", "--max-speech-duration-s", str(max_sec),
                          *map(str, paths)], capture_output=True, text=True, check=True).stdout
    found = {}
    for line in out.splitlines():
        if line.strip():
            obj = json.loads(line)
            found[obj["file"]] = [(r["start"], r["end"]) for r in obj["regions"]]
    return {str(p): found.get(str(p), []) for p in paths}


def recognize_untimed(paths: list[Path], vad: bool, lang: L.Language) -> dict[str, dict]:
    """Qwen3-ASR on each region of speech (or each whole file), then word times from the aligner, or spread over
    the region where the aligner does not know the language."""
    regions = vad_regions(paths) if vad else {str(p): [(0.0, sf.info(p).duration)] for p in paths}
    out = {str(p): {"segments": [], "words": []} for p in paths}
    with tempfile.TemporaryDirectory() as td:
        pieces = []
        for k, p in enumerate(paths):
            y, sr = sf.read(p, dtype="float32")
            for q, (a, b) in enumerate(regions[str(p)]):
                piece = Path(td) / f"{k:04d}_{q:04d}.wav"
                audio = y[int(a * sr):int(b * sr)]
                sf.write(piece, audio, sr)
                pieces.append((str(p), a, b, piece, audio))
        heard = speech_asr(lang.asr, [x[3] for x in pieces], "--language", lang.code) if pieces else {}
    for src, a, b, piece, audio in pieces:
        text = heard.get(str(piece), {}).get("text", "").strip()
        if not L.letters(text):
            continue
        items = force_align(audio, text, lang) if len(audio) else None
        if items:
            words = [w for it in items if L.letters(it["text"])
                     for w in spread_words(it["text"], a + it["start"], a + it["end"], lang.spaced)]
        else:
            words = spread_words(text, a, b, lang.spaced)
        out[src]["segments"].append({"start": round(a, 3), "end": round(b, 3), "text": text})
        out[src]["words"] += words
    return out


def recognize(paths: list[Path], vad: bool = True, lang: L.Language | None = None) -> dict[str, dict]:
    """Segments and words of each 16 kHz mono file, keyed by path. lang defaults to English."""
    lang = lang or L.get("en")
    if lang.asr == L.QWEN_ASR:
        return recognize_untimed(paths, vad, lang)
    res = speech_asr(lang.asr, paths, "--timestamps", *(["--vad", VAD] if vad else []))
    out = {}
    for p in paths:
        r = res[str(p)]
        out[str(p)] = {"segments": [{"start": round(s["start"], 3), "end": round(s["end"], 3), "text": s["text"].strip()}
                                    for s in r.get("segments", []) if s["text"].strip()],
                       "words": words_from_tokens(r.get("tokens", []), lang.spaced)}
    return out


def detect_language(audio: Path) -> dict:
    """The language spoken in audio: Qwen3-ASR's language on the longest regions of speech, by majority."""
    with tempfile.TemporaryDirectory() as td:
        mono = Path(td) / "speech_16k.wav"
        ffmpeg("-i", audio, "-ac", 1, "-ar", SR, "-c:a", "pcm_s16le", mono)
        regions = sorted(vad_regions([mono])[str(mono)], key=lambda r: r[0] - r[1])[:DETECT_REGIONS]
        y, _ = sf.read(mono, dtype="float32")
        paths = []
        for k, (a, b) in enumerate(regions):
            paths.append(Path(td) / f"r{k:03d}.wav")
            sf.write(paths[-1], y[int(a * SR):int(b * SR)], SR)
        heard = speech_asr(DETECT_MODEL, paths) if paths else {}
    votes = Counter(code for r in heard.values() for code in r.get("languages", [])[:1])
    if not votes:
        raise RuntimeError(f"no speech found in {audio} to tell its language; pass the language instead")
    return {"language": votes.most_common(1)[0][0], "votes": dict(votes)}


def cut_points(y: np.ndarray, sr: int, max_sec: float = PIECE_SEC, search_sec: float = 5.0) -> list[int]:
    """Sample positions that split y into pieces of at most max_sec, each at the quietest 20 ms frame of the
    last search_sec of a piece, so a cut rarely falls inside a word."""
    hop, cuts, s = int(0.02 * sr), [0], 0
    while len(y) - s > max_sec * sr:
        a, b = s + int((max_sec - search_sec) * sr), s + int(max_sec * sr)
        n = (b - a) // hop
        energy = np.mean(y[a:a + n * hop].reshape(n, hop) ** 2, axis=1)
        s = a + int(np.argmin(energy)) * hop + hop // 2
        cuts.append(s)
    return cuts + [len(y)]


def transcribe(audio: Path, out: Path, vad: bool = True, lang: L.Language | None = None) -> dict:
    """vad=False recognizes short pieces cut at quiet moments instead: Silero VAD misses most shouts and radio
    voices that Demucs found in the music and effects."""
    with tempfile.TemporaryDirectory() as td:
        mono = Path(td) / "speech_16k.wav"
        ffmpeg("-i", audio, "-ac", 1, "-ar", SR, "-c:a", "pcm_s16le", mono)
        if vad:
            result = recognize([mono], lang=lang)[str(mono)]
        else:
            y, sr = sf.read(mono, dtype="float32")
            cuts = cut_points(y, sr)
            paths = [Path(td) / f"piece{k:04d}.wav" for k in range(len(cuts) - 1)]
            for p, a, b in zip(paths, cuts, cuts[1:]):
                sf.write(p, y[a:b], sr)
            heard = recognize(paths, vad=False, lang=lang)
            result = {"segments": [], "words": []}
            for p, a in zip(paths, cuts):
                for key in result:
                    result[key] += [{**x, "start": round(x["start"] + a / sr, 3), "end": round(x["end"] + a / sr, 3)}
                                    for x in heard[str(p)][key]]
    write_json(out, result)
    return result


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("audio", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--no-vad", action="store_true", help="recognize short pieces cut at quiet moments instead")
    ap.add_argument("--language", default="en", help="language code of the speech")
    ap.add_argument("--detect", action="store_true", help="only tell which language is spoken")
    args = ap.parse_args(argv)
    if args.detect:
        res = detect_language(args.audio)
        write_json(args.out, res)
        print(f"language {res['language']} (votes {res['votes']})")
        return
    lang = L.get(args.language)
    r = transcribe(args.audio, args.out, vad=not args.no_vad, lang=lang)
    print(f"{len(r['segments'])} segments, {len(r['words'])} words ({lang.name}, {lang.asr}) -> {args.out}")


if __name__ == "__main__":
    main()
