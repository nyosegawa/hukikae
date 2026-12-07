"""Change a dub by hand: the edits the studio and `hukikae edit` make, and the Gemini helpers they offer.

Lines live in each chapter's script.json, characters and voices in cast.json (and in the scripts' characters,
which TTS reads). An edit only changes those files and stamps the lines it touched with edited_at; running the
pipeline again (`hukikae resume`) makes the takes, the mix and the lip sync of what changed, and nothing else.
Edits are refused while a run is dubbing the directory, since the run reads the same files.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import tempfile
import threading
import time
from pathlib import Path

import soundfile as sf

from . import gemini
from . import lang as L
from .lipsync import job_tracks, off_spans
from .pipeline import edit_lock, running
from .script import KEEP_FIELDS, READINGS, languages_of, load_script
from .util import StepError, read_json, write_json
from .workdir import cast_of, chapters_of, find_line, languages, line_id, parse_line_id

MODES = ("dub", "original", "mute")
MIN_LINE = 0.1
_usage = threading.Lock()


def _idle(wd: Path) -> None:
    if r := running(wd):
        raise StepError(f"{wd.name} is being dubbed (process {r['pid']}); edit it when the run has stopped")


@contextlib.contextmanager
def _editing(wd: Path, idle: bool = True):
    """Read, change and write the files of a work directory with no other edit in between, and (with idle) only
    while no run is dubbing it. A run that starts waits for the edit to be written."""
    with edit_lock(wd):
        if idle:
            _idle(wd)
        yield


def _ask(wd: Path, parts: list, schema: dict) -> dict:
    """A Gemini call whose cost is counted in the work directory's usage log."""
    with _usage:
        old = os.environ.get("GEMINI_USAGE_LOG")
        os.environ["GEMINI_USAGE_LOG"] = str(wd / "logs/gemini_usage.jsonl")
        try:
            return gemini.ask_json(parts, schema, thinking="low")
        finally:
            if old is None:
                os.environ.pop("GEMINI_USAGE_LOG", None)
            else:
                os.environ["GEMINI_USAGE_LOG"] = old


def _languages(wd: Path) -> tuple[L.Language, L.Language]:
    langs = languages(wd)
    return L.get(langs["source"]), L.get(langs["target"])


# ---------------------------------------------------------------------------------------------------- lines

def edit_line(wd: Path, lid: str, *, dub: str | None = None, reading: str | None = None, say: str | None = None,
              style: str | None = None, speaker_id: str | None = None, start: float | None = None,
              end: float | None = None, mode: str | None = None, retake: bool = False) -> dict:
    """Change one line. Times are seconds of the whole video. A new dub without a reading gets one from Gemini,
    since TTS shortens lines by the length of the reading, and loses the spelling for TTS (say) written for the
    old one unless a new one is given. mode: dub, original (keep the original voice) or mute. retake asks for
    another take of the same text. Returns the changed line of script.json."""
    wd = Path(wd).resolve()
    _idle(wd)
    if mode is not None and mode not in MODES:
        raise StepError(f"mode must be one of {MODES}")
    if dub is not None:
        dub = dub.strip()
        if not dub:
            raise StepError("a dub line cannot be empty; set the mode to mute or original instead")
    if style is not None and not style.strip():
        raise StepError("the acting direction cannot be empty")
    asked = None  # the reading is asked for before the files are locked, since Gemini takes seconds
    if dub is not None and reading is None:
        _, _, s, i = find_line(wd, lid)
        if dub != s["lines"][i]["dub"]:
            asked = (dub, make_reading(wd, dub))
    with _editing(wd):
        c, path, s, i = find_line(wd, lid)
        ln, segs = s["lines"][i], s["segments"]
        if dub is not None and dub != ln["dub"]:
            if reading is None:
                reading = asked[1] if asked and asked[0] == dub else make_reading(wd, dub)
            if say is None:
                ln.pop("say", None)
            ln["dub"] = dub
        if reading is not None:
            ln["reading"] = reading.strip()
        if say is not None:
            if say.strip():
                ln["say"] = say.strip()
            else:
                ln.pop("say", None)
        if style is not None:
            ln["style"] = style.strip()
        if speaker_id is not None and speaker_id != ln["speaker_id"]:
            _bring_character(wd, s, speaker_id)
            ln["speaker_id"] = speaker_id
        if start is not None or end is not None:
            first, last = segs[ln["segment_ids"][0]], segs[ln["segment_ids"][-1]]
            a = first["start"] if start is None else start - c["t0"]
            b = last["end"] if end is None else end - c["t0"]
            if a < 0 or b - a < MIN_LINE or b > c["t1"] - c["t0"] + 5.0:
                raise StepError(f"{lid}: {a + c['t0']:.2f}-{b + c['t0']:.2f}s is not a span inside chapter {c['index']}")
            first["start"], last["end"] = round(a, 3), round(b, 3)
        if mode is not None:
            for k in ("original", "mute"):
                ln.pop(k, None)
            if mode != "dub":
                ln[mode] = True
        if retake:
            ln["take"] = ln.get("take", 0) + 1
        ln["edited_at"] = time.time()
        write_json(path, s)
    return ln


def add_line(wd: Path, start: float, end: float, speaker_id: str, transcript: str, dub: str,
             reading: str | None = None, style: str | None = None) -> str:
    """Add a line the dub left out, at seconds of the whole video. It is appended to its chapter's script, so
    the other lines keep their ids and takes. Returns the new line's id."""
    wd = Path(wd).resolve()
    _idle(wd)
    if not dub.strip():
        raise StepError("give the dub line")
    c = next((c for c in chapters_of(wd) if c["t0"] <= start < c["t1"]), None)
    # a line may run a little past its chapter's end, as an edited one may, but not into the next chapter's lines
    if c is None or end - start < MIN_LINE or end > c["t1"] + 5.0:
        raise StepError(f"{start:.2f}-{end:.2f}s is not a span of the video")
    reading = reading.strip() if reading and reading.strip() else make_reading(wd, dub.strip())
    with _editing(wd):
        path = Path(c["dir"]) / "script.json"
        if not path.exists():
            raise StepError(f"chapter {c['index']} has no script yet")
        s = load_script(path)
        if "languages" not in s:  # a chapter without speech, written before scripts kept their languages
            langs = languages(wd)
            s["languages"] = {"source": langs["source"], "target": langs["target"]}
        _, dst = languages_of(s)
        _bring_character(wd, s, speaker_id)
        a, b = start - c["t0"], end - c["t0"]
        seg = {"start": round(a, 3), "end": round(b, 3), "text": transcript.strip(), "source": "added",
               "loudness": "normal", "id": len(s["segments"]), dst.limit_key: int((b - a) * dst.rate)}
        s["segments"].append(seg)
        s["lines"].append({"segment_ids": [seg["id"]], "speaker_id": speaker_id, "transcript": transcript.strip(),
                           "emotion": "", "delivery": "", "dub": dub.strip(), "reading": reading,
                           "style": (style or "Natural delivery at a normal pace with a normal voice.").strip(),
                           "added": True, "edited_at": time.time()})
        write_json(path, s)
        return line_id(c["index"], len(s["lines"]) - 1)


def _bring_character(wd: Path, script: dict, speaker_id: str) -> None:
    """A line may go to any character of the dub; one that has not spoken in this chapter is copied in."""
    if any(ch["speaker_id"] == speaker_id for ch in script["characters"]):
        return
    known = {c["speaker_id"]: c for c in cast_of(wd)}
    if speaker_id not in known:
        raise StepError(f"no character {speaker_id!r} in cast.json")
    script["characters"].append({"speaker_id": speaker_id, **{f: known[speaker_id][f] for f in KEEP_FIELDS
                                                              if f in known[speaker_id]}})


def set_checked(wd: Path, lid: str, checked: bool) -> None:
    """Mark a line as checked by a person. Kept in studio/checked.json, apart from the script, so that marking
    lines makes nothing again."""
    wd = Path(wd).resolve()
    lid = line_id(*parse_line_id(lid))  # c1-5 and c01-005 are the same line
    find_line(wd, lid)
    with _editing(wd, idle=False):
        path = wd / "studio/checked.json"
        done = read_json(path) if path.exists() else {}
        if checked:
            done[lid] = time.time()
        else:
            done.pop(lid, None)
        write_json(path, done)


# ---------------------------------------------------------------------------------------------------- characters

CHARACTER_FIELDS = ("name", "voice", "dub_persona", "base_style")


def edit_character(wd: Path, speaker_id: str, **fields) -> dict:
    """Change a character's name, voice, dub persona or base acting direction, in cast.json and in every
    chapter's script, and mark the character's lines so that they are read again."""
    wd = Path(wd).resolve()
    _idle(wd)
    fields = {k: v.strip() for k, v in fields.items() if v is not None and k in CHARACTER_FIELDS}
    if not fields:
        return {}
    if "voice" in fields:
        _, dst = _languages(wd)
        known = {v["id"] for v in gemini.voices(dst.tts, wd / f"voices_{dst.tts}.json")}
        if fields["voice"] not in known:
            raise StepError(f"{fields['voice']!r} is not a {dst.name} voice")
    with _editing(wd):
        cast_path = wd / "cast.json"
        cast = read_json(cast_path)
        entry = next((c for c in cast if c["speaker_id"] == speaker_id), None)
        if entry is None:
            raise StepError(f"no character {speaker_id!r} in cast.json")
        for old in ("dub_persona_ja",):  # written before other languages than Japanese
            if old in entry and "dub_persona" not in entry:
                entry["dub_persona"] = entry.pop(old)
        entry.update(fields)
        if "voice" in fields:
            entry["casting_reason"] = "chosen by hand"
        write_json(cast_path, cast)
        now = time.time()
        for c in chapters_of(wd):
            path = Path(c["dir"]) / "script.json"
            if not path.exists():
                continue
            s = load_script(path)
            touched = False
            for ch in s["characters"]:
                if ch["speaker_id"] == speaker_id:
                    ch.update(fields)
                    if "voice" in fields:
                        ch["casting_reason"] = "chosen by hand"
                    touched = True
            if touched:
                for ln in s["lines"]:
                    if ln["speaker_id"] == speaker_id and set(fields) & {"voice", "base_style"}:
                        ln["edited_at"] = now
                write_json(path, s)
    return entry


# ---------------------------------------------------------------------------------------------------- lip sync

def _job(wd: Path, job_id: str) -> tuple[Path, dict]:
    chapter, _, name = job_id.partition("/")
    d = Path(wd).resolve() / "chapters" / chapter / "lipsync"
    if not (d / "jobs.json").exists():
        raise StepError(f"no lip-sync jobs in {chapter}")
    job = next((j for j in read_json(d / "jobs.json")["jobs"] if j["name"] == name), None)
    if job is None:
        raise StepError(f"no lip-sync job {job_id}")
    return d, job


def set_lipsync(wd: Path, job_id: str, on: bool) -> None:
    """Turn a job's lip sync off (that stretch keeps the original footage) or back on. The span is kept by
    person and frames in off.json, not by job name, so it survives the jobs being planned again."""
    wd = Path(wd).resolve()
    with _editing(wd):
        d, job = _job(wd, job_id)
        spans = []
        for s in off_spans(d):  # the job's frames are taken out of the spans; their other frames stay as they were
            if s["track"] not in job_tracks(job) or s["f1"] <= job["f0"] or job["f1"] <= s["f0"]:
                spans.append(s)
                continue
            if s["f0"] < job["f0"]:
                spans.append({**s, "f1": job["f0"]})
            if job["f1"] < s["f1"]:
                spans.append({**s, "f0": job["f1"]})
        if not on:
            spans.append({"track": job["track"], "f0": job["f0"], "f1": job["f1"]})
        write_json(d / "off.json", spans)  # an empty list rather than no file, so the paste sees the change


def retry_lipsync(wd: Path, job_id: str) -> None:
    """Let a job that failed be sent to TBDub again on the next run."""
    wd = Path(wd).resolve()
    with _editing(wd):
        d, job = _job(wd, job_id)
        (d / f"{job['name']}_out.failed").unlink(missing_ok=True)


# ---------------------------------------------------------------------------------------------------- Gemini

READING_SCHEMA = {"type": "object", "properties": {"reading": {"type": "string"}}, "required": ["reading"]}
SUGGEST_SCHEMA = {"type": "object", "properties": {"options": {"type": "array", "items": {
    "type": "object", "properties": {"dub": {"type": "string"}, "reading": {"type": "string"},
                                     "style": {"type": "string"}, "note": {"type": "string"}},
    "required": ["dub", "reading", "style", "note"]}}}, "required": ["options"]}


def make_reading(wd: Path, dub: str) -> str:
    """The reading of a dub line, from which its length is counted (kana for Japanese)."""
    _, dst = _languages(Path(wd))
    prompt = (f"次の{dst.name_ja}吹替のセリフの reading を書いてください。reading は "
              + READINGS[dst.unit].format(unit=dst.unit_ja) + f"\nセリフ: {dub}")
    return _ask(Path(wd), [{"type": "text", "text": prompt}], READING_SCHEMA)["reading"].strip()


SUGGEST_PROMPT = """{role}今の吹替のセリフを直す案を3つ出してください。

場面: {summary}
話者: {name}。吹替でのキャラクター設定: {persona}
前のセリフ: {before}
このセリフ(元の{source}): {transcript}
今の吹替: {dub}
次のセリフ: {after}

条件:
- 長さは{limit}{unit}以内(元のセリフは{orig:.1f}秒)。{fit}
- 吹替らしい口調と語尾を保つ。字幕のような直訳や硬い書き言葉にしない。
{hint}- reading は {reading}
- style は、このセリフの TTS 向け演技指示(英語、1文)。感情、話速、声の強さを書く。
- note は、その案が今の吹替とどう違うかを日本語で短く。
- 3つの案は、言い回しや解釈がはっきり違うものにする。"""


def suggest(wd: Path, lid: str, hint: str = "", fit: bool = False) -> list[dict]:
    """Three rewrites of a line from Gemini, each with its reading, an acting direction and a note. fit asks for
    lines no longer than the original; hint is a direction from the person (more polite, angrier, ...)."""
    wd = Path(wd).resolve()
    _, _, s, i = find_line(wd, lid)
    src, dst = languages_of(s)
    ln, segs = s["lines"][i], s["segments"]
    orig = segs[ln["segment_ids"][-1]]["end"] - segs[ln["segment_ids"][0]]["start"]
    ch = next((x for x in s["characters"] if x["speaker_id"] == ln["speaker_id"]), {})
    # the lines said before and after it; added lines sit at the end of the script, so the order is by time
    order = sorted(range(len(s["lines"])), key=lambda k: segs[s["lines"][k]["segment_ids"][0]]["start"])
    at = order.index(i)
    before = s["lines"][order[at - 1]] if at > 0 else None
    after = s["lines"][order[at + 1]] if at + 1 < len(order) else None
    role = ("あなたは洋画の日本語吹替版を作る演出家兼翻訳家です。" if dst.code == "ja" else
            f"あなたは{src.name_ja}の映画やドラマの{dst.name_ja}吹替版を作る演出家兼翻訳家です。")
    prompt = SUGGEST_PROMPT.format(
        role=role, summary=s.get("summary", ""), name=ch.get("name", ln["speaker_id"]),
        persona=ch.get("dub_persona", ""), source=src.name_ja, transcript=ln["transcript"], dub=ln["dub"] or "(まだない)",
        before=f"{before['transcript']} → {before['dub']}" if before else "(なし)",
        after=f"{after['transcript']} → {after['dub']}" if after else "(なし)",
        limit=max(2, int(orig * dst.rate * (0.85 if fit else 1.0))), unit=dst.unit_ja, orig=orig,
        fit="元のセリフより短く収め、早口にならずに言えるようにする。" if fit else "",
        hint=f"- 演出の指示: {hint.strip()}\n" if hint.strip() else "",
        reading=READINGS[dst.unit].format(unit=dst.unit_ja))
    return _ask(wd, [{"type": "text", "text": prompt}], SUGGEST_SCHEMA)["options"][:3]


def voice_sample(wd: Path, voice: str, text: str, style: str = "") -> Path:
    """A reading of text in a voice, cached in studio/samples/, to compare voices before casting one."""
    wd = Path(wd).resolve()
    key = hashlib.sha1(json.dumps([voice, text, style]).encode()).hexdigest()[:12]
    path = wd / "studio/samples" / f"{voice}_{key}.wav"
    if path.exists():
        return path
    with _usage:
        old = os.environ.get("GEMINI_USAGE_LOG")
        os.environ["GEMINI_USAGE_LOG"] = str(wd / "logs/gemini_usage.jsonl")
        try:
            audio = gemini.tts(text, voice, style=style or None)
        finally:
            if old is None:
                os.environ.pop("GEMINI_USAGE_LOG", None)
            else:
                os.environ["GEMINI_USAGE_LOG"] = old
    y, sr = sf.read(io.BytesIO(audio), dtype="float32")
    path.parent.mkdir(parents=True, exist_ok=True)
    # a temporary file of its own: the same sample may be asked for twice at once
    fd, tmp = tempfile.mkstemp(prefix=f".{path.stem}.", suffix=".wav", dir=path.parent)
    os.close(fd)
    try:
        sf.write(tmp, y, sr)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return path
