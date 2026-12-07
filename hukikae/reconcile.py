"""Build a chapter's line segments: the words and speakers come from Neon (listen.py), the times from the audio.

1. Neon reads its lines beside Parakeet's transcript of the dialogue stem, of the voices Demucs found in the music
   and effects (bedvox.py), and of the original audio, and copies the part of the transcript that says each line;
   it finds a line however each of them wrote it (家事万歳 and カジバンザイ) or Parakeet misheard it. A line with
   enough of it heard takes its times from the words copied.
2. The remaining lines (mostly short replies said over another voice, which Parakeet does not write down) are
   asked about up to WINDOW seconds of audio at a time: Neon listens to the original audio around them, with
   Parakeet's words and times as a guide, says whether and where each line is said, and Qwen3-ForcedAligner
   refines that time on the voices. Lines Neon does not hear again are dropped, since a dub line over silence is
   worse than a missing one.
3. Lines Parakeet heard in the dialogue stem that Neon left out are added.
4. Non-verbal voices (sighs, groans, screams) become spans of the dialogue stem that the mix keeps.
A line whose voice is wholly or partly in the music or effects stem (the bed) is marked bed_voice, so the mix lowers
the bed under it. The evidence (bed_why): the dialogue stem far below the original ("level"), the bed rising during
the line to near the stem's level ("rise"), or Parakeet hearing the line's words in the voices found in the bed
(or, without them, in the bed itself: "asr").
Lines whose voice is clearly in the dialogue stem get their level there (level_db, the 90th percentile of 20 ms
frames) and a word for it against the chapter's median line (loudness), which the script writer and the TTS energy
check use; the others get None and "".

Lengths per word (EDGE_WORD, SHORT_WORD, LONG_WORD) are for English words; a language written without spaces
(Japanese, Chinese) scales them by its word_sec (lang.py).

    python -m hukikae.reconcile <listen.json> <work_dir> <out.json> --t0 <s> --t1 <s> [--language en]
reads asr.json, asr_mix.json, stems/speech.wav and source/mix_48k.wav in work_dir, and stems/bed_vocals.wav with
asr_bed.json when they exist. The language comes from --language, else work_dir/languages.json, else English.
Output: {"language", "segments": [{"start", "end", "text", "speaker_hint", "source", "bed_voice", "level_db",
         "loudness"}], "nonverbal": [{"start", "end", "text"}], "dropped": [...]}, times from the chapter start.
"""
from __future__ import annotations

import argparse
import math
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from . import gemini
from . import lang as L
from .transcribe import force_align, recognize
from .util import read_json, write_json

EN = L.get("en")

MAX_SHIFT = 4.0      # s between where Neon placed a line and the words quoted for it
MIN_MATCHED = 0.4    # share of a line's words that Parakeet must have heard for its times to come from Parakeet
EDGE_WORD = 0.3      # s added for each word Parakeet did not hear at either end of a line
STRETCH_GAP = 0.5    # s of pause that starts a new stretch of Parakeet's transcript
PART_GAP = 2.0       # s between two parts quoted for one line beyond which they are not one line
EDGE_APART = 1.0     # s between the first (or last) word quoted for a line and the next, outside Neon's times: not
                     # part of the line
PHRASE = 3.0         # s: the longest piece of Parakeet's transcript shown with its times when Neon listens
CLIP_PAD = 2.0       # s of audio around the lines Neon is asked about
WINDOW = 30.0        # s: the most audio Neon is asked about at once
BED_DB = 18.0        # the stem this much quieter than the original: the voice is in the music or effects
LEVEL_DB = 12.0      # the stem this much quieter: part of the voice may be there, so its level is not given
RISE_DB = 6.0        # the bed this much louder during a line than in the 3 s around it,
NEAR_STEM_DB = 6.0   # and at most this much quieter than the stem: part of the voice went into the bed
ALIGN_PAD = 0.75     # s of audio on either side of Neon's times that the aligner hears
PINNED = 0.05        # s: a word the aligner puts this near the edge of its audio was not found there
REFINE_MAX = 0.5     # s: the most the aligner or the voice may move a time Neon heard
SHORT_WORD = 0.3     # s per word: an aligned line shorter than this was squeezed
LONG_WORD = 1.2      # s per word: the most a line placed by its voice may take
HOP = 0.02
SR = 16000
NEON_WORKERS = 6     # stretches of audio asked about at once

MATCH_PROMPT = """次の A と B は、同じ動画の同じ音声の書き起こしです。
A は話者ごとの行の一覧で、番号があります。言葉と話者は確かですが、時刻はおおよそです。
B は音声認識の結果で、区切りごとに番号があります。時刻は正確ですが、話者の区別がなく、聞き間違いや書き方の違い(漢字とかな、数字など)があり、重なった声や小さな声は抜けていることがあります。

A の各行について、B の中でその行が話されている部分を、B に書かれているとおり 1 字も変えずに parts に抜き出してください。
- 行が B の 2 つ以上の区切りにまたがるときは、区切りごとに分けて書いてください。
- B の同じ部分を 2 つの行に使わないでください。
- 行の初めや終わりが B に見当たらないときは、その部分を A の言葉で missing_start と missing_end に書いてください。
- B のどこにもその行が見当たらないときは parts を空にしてください。

{body}
"""
MATCH_SCHEMA = {"type": "object", "properties": {"lines": {"type": "array", "items": {
    "type": "object", "properties": {
        "line": {"type": "integer"},
        "parts": {"type": "array", "items": {"type": "object", "properties": {
            "segment": {"type": "integer"}, "text": {"type": "string"}}, "required": ["segment", "text"]}},
        "missing_start": {"type": "string"}, "missing_end": {"type": "string"}},
    "required": ["line", "parts", "missing_start", "missing_end"]}}}, "required": ["lines"]}

LISTEN_SCHEMA = {"type": "object", "properties": {"lines": {"type": "array", "items": {
    "type": "object", "properties": {"line": {"type": "integer"}, "heard": {"type": "boolean"},
                                     "words_heard": {"type": "string"}, "start": {"type": "number"},
                                     "end": {"type": "number"}},
    "required": ["line", "heard", "words_heard", "start", "end"]}}}, "required": ["lines"]}
LISTEN_PROMPT = """この音声は動画の一部です。次の行は、この音声の中で話されているはずの台詞です。[ ] の中は、おおよその時刻(この音声の先頭からの秒数)と話者です。
{lines}

参考に、音声認識が聞き取れた言葉と、その正確な時刻を示します。話者の区別はなく、重なった声や小さな声は抜けています。
{heard}

各行について、実際に話されている言葉を聞き取ってください。聞こえた言葉が行と違っていてもかまいません。話されていれば heard を true にし、words_heard に聞こえた言葉をそのまま書き、start と end にその言葉が始まる時刻と終わる時刻(この音声の先頭からの秒数)を書いてください。参考の言葉と同じところで話されているときは、その時刻に合わせてください。その行がどこでも話されていないときは heard を false にしてください。
"""


# ------------------------------------------------------------------ matching lines to Parakeet's words

def norm(word: str) -> str:
    return "".join(c for c in word.lower() if c.isalnum())


def split_words(text: str, lang: L.Language = EN) -> list[str]:
    """Words of a text; text of a language written without spaces (Japanese, Chinese) in characters."""
    if not lang.spaced:
        return list(norm(text))
    return [p for p in (norm(w) for w in text.split()) if p]


def shared_letters(a: str, b: str) -> int:
    """How many characters of a appear in b in the same order."""
    return sum(m.size for m in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks())


def same_words(a: str, b: str, lang: L.Language = EN) -> bool:
    """Whether two transcriptions of a line share a word; without spaces, half the characters of the shorter."""
    if lang.spaced:
        return any(similar(x, y) for x in split_words(a, lang) for y in split_words(b, lang))
    x, y = norm(a), norm(b)
    return shared_letters(x, y) >= max(2, 0.5 * min(len(x), len(y)))


def similar(a: str, b: str) -> bool:
    """Equal, or spelled alike: Thom/Tom, know/no, overwrite/override. In a short word a letter more or less is
    often the same word spelled another way, while a letter replaced makes another word (two/top)."""
    if a == b or min(len(a), len(b)) < 2:
        return a == b
    need = 0.66 if max(len(a), len(b)) <= 4 and len(a) != len(b) else 0.75
    return SequenceMatcher(None, a, b).ratio() >= need


def merge_word_lists(*lists: tuple[str, list[dict]]) -> list[dict]:
    """The words of each (source, words) in turn that overlap no word of the earlier lists: the dialogue stem
    first, then the voices Demucs found in the music and effects, then the original audio."""
    out: list[dict] = []
    for source, words in lists:
        taken = list(out)
        out += [{**w, "source": source} for w in words
                if not any(s["start"] < w["end"] and w["start"] < s["end"] for s in taken)]
    return sorted(out, key=lambda w: w["start"])


def stretches(words: list[dict], picks: list[int], longest: float = math.inf) -> list[list[int]]:
    """The words picked (indices into words, in time order) in stretches of speech: a pause, another track or
    reaching `longest` seconds starts a new one."""
    out: list[list[int]] = []
    for j in picks:
        if (not out or words[j]["start"] - words[out[-1][-1]]["end"] > STRETCH_GAP
                or words[j]["source"] != words[out[-1][-1]]["source"]
                or words[j]["end"] - words[out[-1][0]]["start"] > longest):
            out.append([])
        out[-1].append(j)
    return out


def written(words: list[dict], stretch: list[int], lang: L.Language) -> tuple[str, list[int]]:
    """The text of a stretch as Parakeet wrote it, and for each of its characters the word it is part of."""
    text, pos = "", []
    for n, j in enumerate(stretch):
        piece = (" " if lang.spaced and n else "") + words[j]["text"]
        text += piece
        pos += [j] * len(piece)
    return text, pos


def quoted(text: str, pos: list[int], quote: str, rank=None, spaced: bool = False) -> tuple[int, int] | None:
    """The first and last word of a quote from a stretch: where it is written as quoted (of two or more places, the
    one rank puts first, else the first; with spaces, only whole words: "No" is not the start of "know"), else the
    stretch of about its length that is most like it (Neon may add a comma or change a letter)."""
    q = quote.strip()
    if not q:
        return None
    whole = lambda i: not spaced or ((i == 0 or not text[i - 1].isalnum())
                                     and (i + len(q) == len(text) or not text[i + len(q)].isalnum()))
    found, i = [], text.find(q)
    while i >= 0:
        if whole(i):
            found.append((pos[i], pos[i + len(q) - 1]))
        i = text.find(q, i + 1)
    if found:
        return min(found, key=rank) if rank else found[0]
    starts = [i for i in range(len(text)) if i == 0 or pos[i] != pos[i - 1]]
    best, where = 0.0, (0, 0)
    for i in starts:
        for n in {round(len(q) * f) for f in (0.8, 1.0, 1.25)}:
            r = SequenceMatcher(None, text[i:i + n], q, autojunk=False).ratio()
            if r > best:
                best, where = r, (i, min(len(text), i + n))
    if best < 0.6:
        return None
    a, b = where
    blocks = [m for m in SequenceMatcher(None, text[a:b], q, autojunk=False).get_matching_blocks() if m.size]
    return pos[a + blocks[0].a], pos[a + blocks[-1].a + blocks[-1].size - 1]


def ask_matches(prompt: str) -> list[dict]:
    """Neon's answer to MATCH_PROMPT: for each line, the parts of Parakeet's transcript that say it."""
    return gemini.ask_json([{"type": "text", "text": prompt}], MATCH_SCHEMA, thinking="low")["lines"]


def match_lines(lines: list[dict], words: list[dict], lang: L.Language = EN) -> tuple[list[dict | None], set[int]]:
    """Times for each of Neon's lines from Parakeet's words (None where it did not hear the line), and the words
    used. Neon reads both transcripts and copies the part of Parakeet's that says each line, which finds a line
    whichever way each wrote it (家事万歳 and カジバンザイ, "George!" heard as "Yours.")."""
    flat = stretches(words, list(range(len(words))))
    if not flat or not lines:
        return [None] * len(lines), set()
    texts = [written(words, st, lang) for st in flat]
    body = ("A:\n" + "\n".join(f"L{k} [{u['start']:.1f}s {u['speaker']}] {u['text']}" for k, u in enumerate(lines))
            + "\n\nB:\n" + "\n".join(f"S{i} [{words[st[0]]['start']:.1f}-{words[st[-1]]['end']:.1f}s] {texts[i][0]}"
                                     for i, st in enumerate(flat)))
    answer = {a["line"]: a for a in ask_matches(MATCH_PROMPT.format(body=body)) if isinstance(a.get("line"), int)}
    times: list[dict | None] = []
    used: set[int] = set()
    for k, u in enumerate(lines):
        a = answer.get(k, {})
        spans: list[tuple[int, int]] = []
        mine: set[int] = set()  # the words of this line's parts found so far ("そうです、そうです" quoted twice)

        def rank(sp: tuple[int, int], u=u, used=used, mine=mine) -> tuple:
            """Of a quote said twice in a stretch ("二十歳二十歳" by two people), the place no line took, then the
            one nearest where Neon placed the line."""
            first, last = words[sp[0]], words[sp[1]]
            return (any(j in used or j in mine for j in range(sp[0], sp[1] + 1)),
                    max(0.0, first["start"] - u["end"], u["start"] - last["end"]), abs(first["start"] - u["start"]))

        for p in a.get("parts", []):
            i = p.get("segment")
            sp = quoted(*texts[i], p.get("text", ""), rank, lang.spaced) if isinstance(i, int) and 0 <= i < len(flat) \
                else None
            if sp:
                spans.append(sp)
                mine.update(range(sp[0], sp[1] + 1))
        spans.sort()
        t = line_times(u, spans, words, a.get("missing_start", ""), a.get("missing_end", ""), lang)
        if t and t["words"] <= used:
            t = None  # the same words were already given to a line before it
        if t:
            used |= t.pop("words")
        times.append(t)
    return times, used


def line_times(u: dict, spans: list[tuple[int, int]], words: list[dict], missing_start: str, missing_end: str,
               lang: L.Language) -> dict | None:
    """The times of line u from the spans of words quoted for it (first and last word of each, in order).

    A span far from where Neon placed the line, or apart from the others, is a mistaken quote; a line with too
    little of it heard is not placed, and the words Parakeet did not hear at either end widen it by EDGE_WORD each."""
    spans = [s for s in spans if words[s[0]]["start"] <= u["end"] + MAX_SHIFT
             and words[s[1]]["end"] >= u["start"] - MAX_SHIFT]
    runs: list[list[tuple[int, int]]] = []
    for s in spans:
        if runs and words[s[0]]["start"] - words[runs[-1][-1][1]]["end"] <= PART_GAP:
            runs[-1].append(s)
        else:
            runs.append([s])
    if not runs:
        return None
    mid = (u["start"] + u["end"]) / 2
    run = min(runs, key=lambda r: max(0.0, words[r[0][0]]["start"] - mid, mid - words[r[-1][1]]["end"]))
    ids = [j for a, b in run for j in range(a, b + 1)]
    # a word at either end, apart from the rest and outside where Neon heard the line, is one Parakeet wrote for
    # other speech (何 for 全体の運勢です, 2 s before 何となく)
    while len(ids) >= 2 and words[ids[1]]["start"] - words[ids[0]]["end"] > EDGE_APART \
            and words[ids[0]]["start"] < u["start"] - 0.5:
        ids.pop(0)
    while len(ids) >= 2 and words[ids[-1]]["start"] - words[ids[-2]]["end"] > EDGE_APART \
            and words[ids[-1]]["end"] > u["end"] + 0.5:
        ids.pop()
    heard = [w for j in ids for w in split_words(words[j]["text"], lang)]
    lead, trail = len(split_words(missing_start, lang)), len(split_words(missing_end, lang))
    # "I" alone says little about where a line is, nor does one character of Japanese
    content = any(len(w) >= 3 for w in heard) if lang.spaced else len(heard) >= 2
    if not heard or len(heard) < MIN_MATCHED * (len(heard) + lead + trail) or not (content or lead + trail == 0):
        return None
    edge = EDGE_WORD * lang.word_sec
    src = [words[j]["source"] for j in ids]
    return {"start": words[ids[0]]["start"] - edge * lead, "end": words[ids[-1]]["end"] + edge * trail,
            "source": max(set(src), key=src.count), "words": set(ids)}


# ------------------------------------------------------------------ audio

def mono16k(y: np.ndarray, sr: int) -> np.ndarray:
    y = y.mean(axis=1) if y.ndim > 1 else y
    g = math.gcd(sr, SR)
    return resample_poly(y, SR // g, sr // g).astype(np.float32)


def frame_db(y: np.ndarray) -> np.ndarray:
    hop = int(HOP * SR)
    n = len(y) // hop
    return 20 * np.log10(np.sqrt(np.mean(y[:n * hop].reshape(n, hop) ** 2, axis=1)) + 1e-9)


def loud_db(db: np.ndarray, t0: float, t1: float) -> float:
    """Level of the louder part of a span: the 90th percentile of its frames."""
    a, b = max(0, int(t0 / HOP)), min(len(db), max(int(t0 / HOP) + 1, int(t1 / HOP)))  # a span may run past the end
    return float(np.percentile(db[a:b], 90)) if b > a else -120.0


def loudness(rel_db: float) -> str:
    """A word for how loud a line is against the chapter's typical line, for the script writer."""
    for limit, word in ((-12, "whisper"), (-5, "quiet"), (4, "normal"), (9, "loud")):
        if rel_db < limit:
            return word
    return "shout"


def voice_span(db: np.ndarray, t0: float, t1: float, near: float, floor_db: float = -48.0) -> tuple[float, float] | None:
    """The run of loud frames in [t0, t1] closest to `near`, or None if the span holds no voice."""
    a, b = max(0, int(t0 / HOP)), min(len(db), int(t1 / HOP))
    if b <= a or db[a:b].max() < floor_db:
        return None
    on = db[a:b] > max(floor_db, db[a:b].max() - 20)
    runs, k = [], 0
    while k < len(on):
        if on[k]:
            e = k
            while e < len(on) and on[e]:
                e += 1
            runs.append(((a + k) * HOP, (a + e) * HOP))
            k = e
        k += 1
    runs = [r for r in runs if r[1] - r[0] >= 0.1] or runs
    return min(runs, key=lambda r: 0 if r[0] <= near <= r[1] else min(abs(r[0] - near), abs(r[1] - near)))


def voice_phrases(db: np.ndarray, t0: float, t1: float, gap: float = 0.12,
                  floor_db: float = -40.0) -> list[tuple[float, float]]:
    """Runs of loud frames in [t0, t1] (within 20 dB of the loudest), joined across pauses shorter than gap."""
    a, b = max(0, int(t0 / HOP)), min(len(db), int(t1 / HOP))
    if b <= a or db[a:b].max() < floor_db:
        return []
    on = db[a:b] > max(floor_db, db[a:b].max() - 20)
    out: list[tuple[float, float]] = []
    k = 0
    while k < len(on):
        if on[k]:
            e = k
            while e < len(on) and on[e]:
                e += 1
            s, f = (a + k) * HOP, (a + e) * HOP
            if out and s - out[-1][1] < gap:
                out[-1] = (out[-1][0], f)
            else:
                out.append((s, f))
            k = e
        k += 1
    return [r for r in out if r[1] - r[0] >= 0.1]


# ------------------------------------------------------------------ looking up a line on its own

def plausible(items: list[dict] | None, n_words: int, lang: L.Language = EN) -> bool:
    """Forced alignment squeezes text that is not in the audio into a few frames or stretches one word."""
    if not items:
        return False
    durs = [it["end"] - it["start"] for it in items]
    return (items[-1]["end"] - items[0]["start"] >= 0.12 * n_words * lang.word_sec and max(durs) <= 1.5
            and sum(d <= 0.0 for d in durs) <= 0.3 * len(durs))


def says(text: str, heard: list[str], lang: L.Language = EN) -> bool:
    """Whether recognized words hold the line: two of its words, one of four letters or more, or a one-word line.
    Without spaces: at least half of its characters, in order, and two or more."""
    if not lang.spaced:
        want = norm(text)
        return bool(want) and shared_letters(want, norm("".join(heard))) >= max(2, 0.5 * len(want))
    want = split_words(text, lang)
    hit = [w for w in want if any(similar(w, norm(h)) for h in heard)]
    return len(hit) >= 2 or any(len(w) >= 4 for w in hit) or (len(want) == 1 and hit == want)


def after(prev: dict, u: dict) -> float:
    """Earliest start for line u after line prev: one person says one thing at a time; others may overlap."""
    return prev["end"] - 0.05 if prev["speaker"] == u["speaker"] else prev["start"] + 0.1


class Lookup:
    """Find the lines Parakeet did not hear by asking Neon, a stretch of audio at a time, and refine their times
    with the forced aligner. Neon hears the original audio; the aligner hears `voice` (the dialogue stem plus the
    voices Demucs found in the music and effects) when it is given. Also tells which words Parakeet hears in `bed`
    under each line: those voices, or else the music and effects themselves."""

    def __init__(self, mix: np.ndarray, lang: L.Language, workdir: Path, bed: np.ndarray | None = None,
                 voice: np.ndarray | None = None):
        self.mix, self.lang, self.dir = mix, lang, workdir
        self.bed, self.voice = bed, (mix if voice is None else voice)
        self.voice_db: np.ndarray | None = None

    def clip(self, t0: float, t1: float, name: str, audio: np.ndarray | None = None) -> Path:
        path = self.dir / f"{name}.wav"
        sf.write(path, (self.mix if audio is None else audio)[max(0, int(t0 * SR)):int(t1 * SR)], SR)
        return path

    def bed_words(self, spans: list[tuple[float, float]]) -> list[list[str]]:
        if self.bed is None or not spans:
            return [[] for _ in spans]
        paths = [self.clip(a - 0.3, b + 0.5, f"bed{k:03d}", self.bed) for k, (a, b) in enumerate(spans)]
        heard = recognize(paths, vad=False, lang=self.lang)
        return [[w["text"] for w in heard[str(p)]["words"]] for p in paths]

    def __call__(self, todo: list[tuple[dict, float, float]], words: list[dict] | None = None) -> list[dict | None]:
        """todo: (line, earliest, latest), in order. Returns times, or None for lines nobody hears. words: what
        Parakeet heard, shown to Neon for the times."""
        answers: dict[int, tuple[dict, float]] = {}
        windows = self.windows(todo)
        with ThreadPoolExecutor(NEON_WORKERS) as ex:
            asked = [ex.submit(self.ask_window, [todo[k][0] for k in ks], a, b, words or [], f"window{n:03d}")
                     for n, (a, b, ks) in enumerate(windows)]
            for (a, _, ks), f in zip(windows, asked):
                for k, res in zip(ks, f.result()):
                    answers[k] = (res, a)
        out, last = [], None
        for k, (u, lo, hi) in enumerate(todo):
            if last:
                lo = max(lo, after(last, u))
                hi = max(hi, lo + 0.5)
            res, a = answers[k]
            found = self.place(u, res, a, lo, hi)
            out.append(found)
            if found:
                last = {**found, "speaker": u["speaker"]}
        return out

    @staticmethod
    def windows(todo: list[tuple[dict, float, float]]) -> list[tuple[float, float, list[int]]]:
        """The lines in stretches of audio of at most WINDOW seconds (one line's own span may be longer):
        (start, end, line indices)."""
        out: list[tuple[float, float, list[int]]] = []
        for k, (_, lo, hi) in enumerate(todo):
            # a line may start before the one ahead of it (another speaker, said over the end of a long line)
            a, b = max(0.0, lo - CLIP_PAD), hi + CLIP_PAD
            if out and max(out[-1][1], b) - min(out[-1][0], a) <= WINDOW:
                out[-1] = (min(out[-1][0], a), max(out[-1][1], b), out[-1][2] + [k])
            else:
                out.append((a, b, [k]))
        return out

    def ask_window(self, lines: list[dict], a: float, b: float, words: list[dict], name: str = "window") -> list[dict]:
        """What Neon hears of each line in the original audio from a to b: {heard, words_heard, start, end}, the
        times from a. name: the clip's file name, one per window asked about at the same time."""
        clip = self.clip(a, b, name)
        here = [j for j, w in enumerate(words) if a <= w["start"] < b]
        heard = "\n".join(f"[{words[st[0]]['start'] - a:.2f}-{words[st[-1]]['end'] - a:.2f}] "
                          f"{written(words, st, self.lang)[0]}" for st in stretches(words, here, PHRASE)) or "(なし)"
        prompt = LISTEN_PROMPT.format(heard=heard, lines="\n".join(
            f"L{k} [{u['start'] - a:.1f}s {u['speaker']}] {u['text']}" for k, u in enumerate(lines)))
        res = gemini.ask_json([gemini.media_part(gemini.upload(clip, "audio/wav")), {"type": "text", "text": prompt}],
                              LISTEN_SCHEMA)
        got = {r["line"]: r for r in res["lines"] if isinstance(r.get("line"), int)}
        return [got.get(k, {"heard": False, "words_heard": "", "start": 0.0, "end": 0.0}) for k in range(len(lines))]

    def fit_to_voice(self, t0: float, t1: float, lo: float, hi: float, n_words: int,
                     aligned: bool) -> tuple[float, float]:
        """Fit a line Neon placed to the voice under it. The aligner squeezes a drawn-out shout ("Whoa!") into a
        few frames, so an aligned line that short keeps its start and ends where its phrase ends. A line the aligner
        could not place starts where the phrase it overlaps most starts (place() keeps that within REFINE_MAX of a
        time Neon heard).
        Neither may grow far past a usual length for its words, since in a crowd the phrase runs on into the next
        line."""
        if self.voice is self.mix:  # without the voices alone, music would read as voice
            return t0, t1
        if self.voice_db is None:
            self.voice_db = frame_db(self.voice)
        found = voice_phrases(self.voice_db, lo, hi)
        short, long = SHORT_WORD * self.lang.word_sec * n_words, LONG_WORD * self.lang.word_sec * n_words
        if aligned:
            run = next((r for r in found if r[0] - 0.2 <= t0 < r[1]), None)
            if run and t1 - t0 < short:
                t1 = min(max(t1, run[1]), t0 + long)
            return t0, t1
        overlap = lambda r: min(r[1], t1) - max(r[0], t0)
        best = max(found, key=overlap, default=None)
        if not best or overlap(best) <= -0.5:
            return t0, t1
        return best[0], min(best[1], best[0] + max(t1 - t0, short) + 0.5)

    def place(self, u: dict, res: dict, a: float, lo: float, hi: float) -> dict | None:
        """The times of line u from what Neon heard (res), between lo and hi, fitted by the aligner."""
        if not res["heard"] or not split_words(res["words_heard"], self.lang):
            return None
        t0, t1 = a + res["start"], a + res["end"]
        heard_there = lo - 0.1 <= t0 < t1 <= hi + 0.5
        if not heard_there:
            t0 = min(max(u["start"], lo), hi - 0.3)
            t1 = max(t0 + 0.3, min(u["end"], hi))
        n0, n1 = t0, t1
        # the chapter-long listen knows the scene ("Cut!" on a film set); a short stretch corrects only a line it got
        # wrong
        text = u["text"] if same_words(u["text"], res["words_heard"], self.lang) else res["words_heard"].strip()
        w0 = max(0.0, t0 - ALIGN_PAD)
        audio = self.voice[int(w0 * SR):int((t1 + ALIGN_PAD) * SR)]
        n_words = len(split_words(text, self.lang))
        items = force_align(audio, text, self.lang)
        aligned = plausible(items, n_words, self.lang)
        if aligned:
            # a first or last word the aligner does not find, it puts at the edge of the audio it was given: there
            # Neon's own time is nearer (it was 0.75 s early for one line in three)
            if items[0]["start"] > PINNED:
                t0 = w0 + items[0]["start"]
            if items[-1]["end"] < len(audio) / SR - PINNED:
                t1 = w0 + items[-1]["end"]
        t0, t1 = self.fit_to_voice(t0, t1, lo - 0.1, hi + 0.5, n_words, aligned)
        # Neon's own times are within about 0.1 s; moved further, the aligner or the voice found someone else's
        # speech next to the line (the end of the line before it, in a talk that never pauses)
        if heard_there and (abs(t0 - n0) > REFINE_MAX or abs(t1 - n1) > REFINE_MAX):
            t0, t1 = (t0 if abs(t0 - n0) <= REFINE_MAX else n0), (t1 if abs(t1 - n1) <= REFINE_MAX else n1)
        # one end moved and the other kept (a first word found late, the last at the edge of the audio) may have
        # crossed
        if t1 - t0 < 0.1:
            t0, t1 = n0, n1
        return {"start": t0, "end": t1, "source": "neon", "text": text}


# ------------------------------------------------------------------ the chapter

def mark_levels(segments: list[dict], stem: np.ndarray, mix: np.ndarray, lookup) -> None:
    """Set bed_voice, bed_why, level_db and loudness of each segment (see the module docstring)."""
    stem_db, mix_db = frame_db(stem), frame_db(mix)
    bed_db = frame_db(mix - stem)  # the music and effects stems add up to the original minus the dialogue

    def rises(s: dict) -> bool:
        a, b, k = int(s["start"] / HOP), int(s["end"] / HOP), int(3.0 / HOP)
        around = np.concatenate([bed_db[max(0, a - k):a], bed_db[b:b + k]])
        inside = loud_db(bed_db, s["start"], s["end"])
        return (len(around) > 0 and inside - float(np.median(around)) >= RISE_DB
                and inside >= loud_db(stem_db, s["start"], s["end"]) - NEAR_STEM_DB)

    in_music = lookup.bed_words([(s["start"], s["end"]) for s in segments])
    for s, heard in zip(segments, in_music):
        stem_level, mix_level = loud_db(stem_db, s["start"], s["end"]), loud_db(mix_db, s["start"], s["end"])
        why = [k for k, ok in (("level", stem_level < mix_level - BED_DB), ("rise", rises(s)),
                               ("asr", says(s["text"], heard, lookup.lang))) if ok]
        s["bed_voice"], s["bed_why"] = bool(why), why
        # the level of a voice that is partly in the bed is not known
        s["level_db"] = round(stem_level, 1) if stem_level >= mix_level - LEVEL_DB else None
    levels = [s["level_db"] for s in segments if s["level_db"] is not None]
    for s in segments:
        s["loudness"] = "" if s["level_db"] is None else loudness(s["level_db"] - float(np.median(levels)))


def build(listen: dict, stem_asr: dict, mix_asr: dict, stem: np.ndarray, mix: np.ndarray, lookup,
          bed_asr: dict | None = None) -> dict:
    """Segments, non-verbal spans and dropped lines of a chapter; audio is 16 kHz mono from the chapter start.
    bed_asr: Parakeet's words of the voices Demucs found in the music and effects, if any."""
    lang = lookup.lang
    utts = sorted(listen["utterances"], key=lambda u: u["start"])
    speech = [u for u in utts if u["kind"] == "speech" and split_words(u["text"], lang)]
    words = merge_word_lists(("stem", stem_asr["words"]), ("bed", (bed_asr or {}).get("words", [])),
                             ("mix", mix_asr["words"]))
    times, used = match_lines(speech, words, lang)
    shifts = [t["start"] - u["start"] for u, t in zip(speech, times) if t]
    bias = float(np.median(shifts)) if len(shifts) >= 3 else 0.0

    todo = []
    for k, (u, t) in enumerate(zip(speech, times)):
        if t is None:
            p = max((i for i in range(k) if times[i]), default=None)
            q = min((i for i in range(k + 1, len(speech)) if times[i]), default=None)
            lo = max(after({**times[p], "speaker": speech[p]["speaker"]}, u) if p is not None else 0.0,
                     u["start"] + bias - 1.5)
            hi = min(times[q]["start"] + 0.3 if q is not None else len(mix) / SR, u["end"] + bias + 1.5)
            todo.append((k, (u, lo, max(hi, lo + 0.5))))
    found = lookup([x for _, x in todo], words)
    dropped = []
    for (k, (u, _, _)), f in zip(todo, found):
        times[k] = f
        if f is None:
            dropped.append(u)

    segments = []
    for u, t in zip(speech, times):
        if t and t["end"] > max(0.0, t["start"]):  # not a line said before the chapter starts
            segments.append({"start": round(max(0.0, t["start"]), 3), "end": round(t["end"], 3),
                             "text": t.get("text", u["text"]), "speaker_hint": u["speaker"], "source": t["source"]})
    heard = [s for s in segments if s["source"] in ("stem", "bed", "mix")]
    for s in [s for s in segments if s["source"] == "neon"]:
        # an interjection placed inside a line the same person says ("Mm" in "Be honest") is part of that line
        if any(g["speaker_hint"] == s["speaker_hint"] and min(s["end"], g["end"]) - max(s["start"], g["start"])
               > 0.5 * (s["end"] - s["start"]) for g in heard):
            segments.remove(s)
            dropped.append({**s, "reason": "inside another line of the same speaker"})
    stem_db, mix_db = frame_db(stem), frame_db(mix)
    in_bed = lambda s: loud_db(stem_db, s["start"], s["end"]) < loud_db(mix_db, s["start"], s["end"]) - BED_DB
    found = list(segments)  # the lines Neon heard; two lines in a row that it left out are both kept
    for s in stem_asr["segments"]:  # lines Neon left out; a faint stem under loud music is a song leaking in
        inside = [j for j, w in enumerate(words) if w["source"] == "stem" and s["start"] - 0.05 <= w["start"] <= s["end"]]
        near = any(g["start"] - 0.8 < s["end"] and s["start"] < g["end"] + 0.8 for g in found)
        if len(inside) >= (2 if lang.spaced else 4) and not used & set(inside) and not near and not in_bed(s):
            segments.append({**s, "speaker_hint": "", "source": "asr"})
    segments.sort(key=lambda s: s["start"])
    mark_levels(segments, stem, mix, lookup)

    nonverbal = []
    for u in (u for u in utts if u["kind"] == "nonverbal"):
        near = (u["start"] + u["end"]) / 2 + bias
        span = voice_span(stem_db, u["start"] + bias - 0.7, u["end"] + bias + 0.7, near)
        if span and not any(g["start"] - 0.1 < span[1] and span[0] < g["end"] + 0.1 for g in segments):
            nonverbal.append({"start": round(span[0] - 0.08, 3), "end": round(span[1] + 0.08, 3), "text": u["text"]})
    return {"language": listen.get("language", ""), "bias": round(bias, 3), "segments": segments,
            "nonverbal": nonverbal, "dropped": dropped}


def chapter_words(asr: dict, t0: float, t1: float) -> dict:
    """The words and segments of a chapter, times from its start. A word belongs to the chapter its middle is in and
    a segment to the one it starts in (as in chapters.py), so none is said in two chapters: a cut forced into speech
    falls between words."""
    shift = lambda items: [{**x, "start": x["start"] - t0, "end": x["end"] - t0} for x in items]
    return {"segments": shift(s for s in asr["segments"] if t0 <= s["start"] < t1),
            "words": shift(w for w in asr["words"] if t0 <= (w["start"] + w["end"]) / 2 < t1)}


def chapter_audio(path: Path, t0: float, t1: float) -> np.ndarray:
    info = sf.info(path)
    y, sr = sf.read(path, start=int(t0 * info.samplerate), stop=int(t1 * info.samplerate), dtype="float32")
    return mono16k(y, sr)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("listen", type=Path)
    ap.add_argument("work_dir", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--t0", type=float, required=True)
    ap.add_argument("--t1", type=float, required=True)
    ap.add_argument("--language", help="language code of the original (default: work_dir/languages.json)")
    args = ap.parse_args(argv)
    wd, t0, t1 = args.work_dir, args.t0, args.t1
    listen = read_json(args.listen)
    langs = wd / "languages.json"
    lang = L.get(args.language or (read_json(langs)["source"] if langs.exists() else "en"))
    stem = chapter_audio(wd / "stems/speech.wav", t0, t1)
    mix = chapter_audio(wd / "source/mix_48k.wav", t0, t1)
    vox, bed_asr = None, None
    if (wd / "stems/bed_vocals.wav").exists() and (wd / "asr_bed.json").exists():
        vox = chapter_audio(wd / "stems/bed_vocals.wav", t0, t1)
        bed_asr = chapter_words(read_json(wd / "asr_bed.json"), t0, t1)
    with tempfile.TemporaryDirectory() as td:
        lookup = Lookup(mix, lang, Path(td), bed=mix - stem if vox is None else vox,
                        voice=None if vox is None else stem + vox)
        res = build(listen, chapter_words(read_json(wd / "asr.json"), t0, t1),
                    chapter_words(read_json(wd / "asr_mix.json"), t0, t1), stem, mix, lookup, bed_asr)
    write_json(args.out, res)
    for s in res["segments"]:
        print(f"{s['start']:7.2f}-{s['end']:7.2f} {s['source']:5} {'BED ' if s['bed_voice'] else ''}"
              f"{s['speaker_hint']}: {s['text']}")
    for n in res["nonverbal"]:
        print(f"{n['start']:7.2f}-{n['end']:7.2f} keep  {n['text']}")
    for d in res["dropped"]:
        print(f"dropped: {d['start']:.2f} {d['text']}", file=sys.stderr)
    print(f"{len(res['segments'])} segments, {len(res['nonverbal'])} non-verbal, {len(res['dropped'])} dropped; "
          f"Neon's times shifted by {res['bias']:+.2f}s")


if __name__ == "__main__":
    main()
