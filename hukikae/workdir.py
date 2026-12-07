"""Read a work directory for the command line and the studio: how far the dub has come, every line with its
take and what a person should check, the characters and the lip-sync jobs. Nothing here writes; edit.py
changes the work directory and the pipeline makes the rest again.

A line is named by its chapter and its index in that chapter's script.json: c01-012.
"""
from __future__ import annotations

import bisect
import os
import re
import shutil
from pathlib import Path

from . import gemini
from .lipsync import failed, is_off, off_spans, synced
from .pipeline import (
    UNTIL,
    assign_current,
    chapter_speaks,
    jobs_current,
    load_project,
    running,
)
from .script import KEEP_FIELDS, load_script, upgrade
from .synth import CER_RETRY, ENERGY_DB
from .track import shots_current
from .util import StepError, read_json, read_json_shared, stale

FAST = 1.3            # a take sped up this much sounds hurried
LONG_SEC, LONG_SHARE = 0.3, 0.2   # a take this much longer than the original line runs on past it
REVIEW_NEAR = 1.5     # a review comment this close to a line is about that line

# The stages, in the order a run goes through them. "chapter" stages run once per chapter.
STAGES = [
    ("ingest", "video"), ("separate", "video"), ("bedvox", "video"), ("languages", "video"),
    ("transcribe", "video"), ("chapters", "video"),
    ("listen", "chapter"), ("timing", "chapter"), ("script", "chapter"), ("cast", "chapter"),
    ("synth", "chapter"), ("mix", "video"),
    ("track", "chapter"), ("assign", "chapter"), ("prepare", "chapter"), ("lipsync", "video"), ("paste", "video"),
]
LIP_STAGES = {"track", "assign", "prepare", "lipsync", "paste"}
STOP_AFTER = {"script": "cast", "audio": "mix"}   # the last stage of each stopping point

LINE_ID = re.compile(r"^c(\d+)-(\d+)$")


def line_id(chapter: int, i: int) -> str:
    return f"c{chapter:02d}-{i:03d}"


def parse_line_id(text: str) -> tuple[int, int]:
    m = LINE_ID.match(text.strip())
    if not m:
        raise StepError(f"{text!r} is not a line id like c01-012")
    return int(m[1]), int(m[2])


def chapters_of(wd: Path) -> list[dict]:
    """chapters.json, with each chapter's directory resolved inside this work directory (a copied work directory
    keeps working although chapters.json names the old one)."""
    path = wd / "chapters.json"
    if not path.exists():
        return []
    chapters = read_json(path)
    for c in chapters:
        c["dir"] = str(wd / "chapters" / f"c{c['index']:02d}")
    return chapters


def environment() -> list[dict]:
    """What a dub needs on this computer, and how to get what is missing."""
    key = bool(os.environ.get("GEMINI_API_KEY")) or Path("~/.config/gemini/api_key").expanduser().exists()
    modal = bool(os.environ.get("MODAL_TOKEN_ID")) or Path("~/.modal.toml").expanduser().exists()
    bandit = all(os.environ.get(f"HUKIKAE_BANDIT_{k}") for k in ("PYTHON", "REPO", "CKPT"))
    return [
        {"id": "ffmpeg", "ok": bool(shutil.which("ffmpeg")), "required": True,
         "fix": "install ffmpeg 6 or later (brew install ffmpeg on macOS, the distribution's package on Linux)"},
        {"id": "speech", "ok": bool(shutil.which("speech")), "required": True,
         "fix": "install speech.cpp 0.11 or later (https://github.com/nyosegawa/speech.cpp/releases) so that "
                "`speech` is on PATH"},
        {"id": "gemini", "ok": key, "required": True,
         "fix": "put a Gemini API key in ~/.config/gemini/api_key or GEMINI_API_KEY"},
        {"id": "modal", "ok": modal, "required": True, "fix": "run `uv run modal setup`"},
        {"id": "bandit", "ok": bandit, "required": False,
         "fix": "only for separating without --remote: see 'Separating locally' in README.md"},
    ]


def video_info(wd: Path) -> dict | None:
    path = wd / "source/video.json"
    if not path.exists():
        return None
    info = read_json(path)
    fps = eval_rate(info.get("rate", "0"))
    return {**info, "fps": fps, "duration": info.get("duration") or (info["n_frames"] / fps if fps else 0.0)}


def eval_rate(rate: str) -> float:
    num, _, den = str(rate).partition("/")
    return float(num) / float(den or 1) if float(den or 1) else 0.0


def languages(wd: Path) -> dict:
    """languages.json; runs made before it existed were English into Japanese."""
    path = Path(wd) / "languages.json"
    return read_json(path) if path.exists() else {"source": "en", "target": "ja"}


def cast_of(wd: Path) -> list[dict]:
    path = wd / "cast.json"
    return [upgrade({"characters": [c]})["characters"][0] for c in read_json(path)] if path.exists() else []


# ---------------------------------------------------------------------------------------------------- status

def _state(done: bool, old: bool = False) -> str:
    return "stale" if done and old else "done" if done else "todo"


def chapter_status(wd: Path, c: dict, cast: dict[str, dict], lips: bool, yaw_max: float | None = None) -> dict[str, str]:
    d = Path(c["dir"])
    st: dict[str, str] = {}
    st["listen"] = _state((d / "listen.json").exists())
    st["timing"] = _state((d / "segments.json").exists())
    script = d / "script.json"
    st["script"] = _state(script.exists())
    if script.exists():
        s = load_script(script)
        speaking = {ln["speaker_id"] for ln in s["lines"]}
        st["cast"] = "done" if all(cast.get(sid, {}).get("voice") for sid in speaking) else "todo"
        no_lines = not s["lines"]
    else:
        st["cast"], no_lines = "todo", False
    manifest = d / "dub/manifest.json"
    st["synth"] = _state(manifest.exists(), stale(manifest, script))
    if not lips:
        st.update(track="skip", assign="skip", prepare="skip")
        return st
    # the same rules as the run's: a chapter is tracked when speech was found in it or a line was added to it, and
    # its speakers are assigned again when its lines changed
    st["track"] = _state((d / "vision/tracks.json").exists(), not shots_current(d / "vision")) \
        if chapter_speaks(d, c) else "skip"
    st["assign"] = "skip" if no_lines else \
        _state((d / "vision/assignments.json").exists(), not assign_current(d) or st["track"] == "stale")
    jobs = d / "lipsync/jobs.json"
    st["prepare"] = _state(jobs.exists(), not jobs_current(jobs, manifest, d / "vision/assignments.json", yaw_max)
                           or st["assign"] == "stale")
    return st


def job_states(wd: Path, chapters: list[dict]) -> list[dict]:
    """Every lip-sync job with its state: done, failed, todo (no current output) or off (original footage)."""
    out = []
    for c in chapters:
        d = Path(c["dir"]) / "lipsync"
        if not (d / "jobs.json").exists():
            continue
        spec, spans = read_json_shared(d / "jobs.json"), off_spans(d)
        fps = spec["fps"]
        assigns = _assignments(Path(c["dir"]))
        rows = []
        for j in spec["jobs"]:
            name = j["name"]
            if not (d / f"{name}.mp4").exists():
                continue
            if is_off(j, spans):
                state = "off"
            elif synced(d, name):
                state = "done"
            elif failed(d, name):
                state = "failed"
            else:
                state = "todo"
            error = None
            if state == "failed":
                error = (d / f"{name}_out.failed").read_text().split("\n", 1)[-1].strip()[:400]
            speakers = sorted({a.get("speaker_id") for a in assigns.values()
                               if a.get("line") in j["lines"] and a.get("speaker_id")})
            yaws = [f["yaw"] for f in j["faces"] if f and f.get("yaw") is not None]
            rows.append(({"id": f"c{c['index']:02d}/{name}", "chapter": c["index"], "name": name, "track": j["track"],
                          "f0": j["f0"], "f1": j["f1"], "start": c["t0"] + j["f0"] / fps, "end": c["t0"] + j["f1"] / fps,
                          "lines": [line_id(c["index"], i) for i in j["lines"]], "speakers": speakers, "state": state,
                          "error": error, "yaw": max((abs(y) for y in yaws), default=None),
                          "has_output": (d / f"{name}_out.mp4").exists(),
                          "planned": int((d / "jobs.json").stat().st_mtime)}, j))
        _pieces(rows, c, fps)
        out += [row for row, _ in rows]
    return out


def _pieces(rows: list[tuple[dict, dict]], c: dict, fps: float) -> None:
    """Group a chapter's jobs into the pieces the lip-sync screen shows, each played over the whole of its lines:
    the jobs in one shot that share a line, from the first line's start to the last one's end (the original
    speech or the dub, whichever is longer), as far as the shot goes. A job covers only the frames in which the
    face was found, and a line is to be seen and heard whole beside the parts of it that were lip-synced. Each
    row gets the piece (its first job's id) and when it starts and ends."""
    d = Path(c["dir"])
    reach: dict[int, list[float]] = {}  # each line's start and end in the chapter, in seconds
    if (d / "script.json").exists():
        s = load_script(d / "script.json")
        segs = s["segments"]
        reach = {i: [segs[ln["segment_ids"][0]]["start"], segs[ln["segment_ids"][-1]]["end"]]
                 for i, ln in enumerate(s["lines"])}
    if (d / "dub/manifest.json").exists():
        for m in read_json(d / "dub/manifest.json"):
            if m["i"] in reach:
                r = reach[m["i"]]
                r[:] = [min(r[0], m["start"]), max(r[1], m["start"] + m["final_dur"])]
    kept = read_json(d / "vision/cuts.json") if (d / "vision/cuts.json").exists() else {}
    cuts = kept.get("cuts", []) if isinstance(kept, dict) else []

    def shot(f: int) -> tuple[int, int | None]:
        i = bisect.bisect_right(cuts, f)
        return (cuts[i - 1] if i else 0, cuts[i] if i < len(cuts) else None)

    group = list(range(len(rows)))  # union-find over the jobs

    def root(i: int) -> int:
        while group[i] != i:
            group[i] = group[group[i]]
            i = group[i]
        return i

    first: dict[tuple, int] = {}
    for k, (_, j) in enumerate(rows):
        for li in j["lines"]:
            key = (shot(j["f0"]), li)
            if key in first:
                group[root(k)] = root(first[key])
            else:
                first[key] = k
    pieces: dict[int, list[int]] = {}
    for k in range(len(rows)):
        pieces.setdefault(root(k), []).append(k)
    for ks in pieces.values():
        ks.sort(key=lambda k: rows[k][1]["f0"])
        jobs = [rows[k][1] for k in ks]
        s0, s1 = shot(jobs[0]["f0"])
        lo = min([j["f0"] / fps for j in jobs] + [reach[li][0] for j in jobs for li in j["lines"] if li in reach])
        hi = max([j["f1"] / fps for j in jobs] + [reach[li][1] for j in jobs for li in j["lines"] if li in reach])
        lo, hi = max(lo, s0 / fps), hi if s1 is None else min(hi, s1 / fps)
        for k in ks:
            rows[k][0].update(piece=rows[ks[0]][0]["id"], piece_start=c["t0"] + lo, piece_end=c["t0"] + hi)


def status(wd: Path) -> dict:
    """How far the dub has come: every stage, per chapter where it runs per chapter, and the outputs."""
    wd = Path(wd).resolve()
    try:
        video, opts = load_project(wd)
    except StepError:
        video, opts = None, None
    project = read_json(wd / "project.json") if (wd / "project.json").exists() else {}
    lips = bool(opts.lipsync) if opts else True
    info = video_info(wd)
    chapters = chapters_of(wd)
    cast = {c["speaker_id"]: c for c in cast_of(wd)}
    run = running(wd)
    whole: dict[str, str] = {}
    whole["ingest"] = _state(info is not None and (wd / "source/mix_48k.wav").exists())
    # stems.partial is also what a stopped run leaves behind
    whole["separate"] = "running" if run and (wd / "stems.partial").exists() and not (wd / "stems").exists() else \
        _state((wd / "stems").exists())
    whole["bedvox"] = _state((wd / "stems/bed_vocals.wav").exists())
    # runs made before languages.json existed were English into Japanese
    whole["languages"] = _state((wd / "languages.json").exists() or (wd / "asr.json").exists())
    asr = [(wd / n).exists() for n in ("asr.json", "asr_bed.json", "asr_mix.json")]
    whole["transcribe"] = "done" if all(asr) else "partial" if any(asr) else "todo"
    whole["chapters"] = _state(bool(chapters) and (wd / "shots.json").exists())

    per = [{"index": c["index"], "t0": c["t0"], "t1": c["t1"], "stages": chapter_status(wd, c, cast, lips, opts.yaw_max if opts else None)}
           for c in chapters]
    for name, scope in STAGES:
        if scope != "chapter":
            continue
        states = [p["stages"][name] for p in per]
        if not states:
            whole[name] = "todo"
        elif all(s in ("done", "skip") for s in states):
            whole[name] = "skip" if all(s == "skip" for s in states) else "done"
        elif any(s == "stale" for s in states):
            whole[name] = "stale"
        elif any(s == "done" for s in states):
            whole[name] = "partial"
        else:
            whole[name] = "todo"

    out = wd / "output"
    dubbed, final = out / "dubbed.mp4", out / "dubbed_lipsync.mp4"
    mix_inputs = [Path(c["dir"]) / f for c in chapters for f in ("dub/manifest.json", "segments.json", "script.json")]
    whole["mix"] = _state(dubbed.exists(), stale(dubbed, *mix_inputs))
    jobs = job_states(wd, chapters) if lips else []
    if not lips:
        whole["lipsync"] = whole["paste"] = "skip"
    else:
        live = [j for j in jobs if j["state"] != "off"]
        settled = [j for j in live if j["state"] in ("done", "failed")]
        whole["lipsync"] = "todo" if not jobs and whole["prepare"] != "done" else \
            "done" if len(settled) == len(live) else "partial" if settled else "todo"
        if whole["lipsync"] == "done" and whole["prepare"] == "stale":  # the jobs will be prepared again
            whole["lipsync"] = "stale"
        dirs = [Path(c["dir"]) / "lipsync" for c in chapters]
        picture = out / "lipsync_picture.mp4"
        made = [d / f"{j['name']}_out.mp4" for d in dirs if (d / "jobs.json").exists()
                for j in read_json_shared(d / "jobs.json")["jobs"]]
        pasted = picture if picture.exists() else final
        whole["paste"] = _state(final.exists(), stale(pasted, *(d / "jobs.json" for d in dirs),
                                                      *(d / "off.json" for d in dirs), *made)
                                or stale(final, out / "dub_mix.wav"))

    edited = pending_lines(wd, chapters)
    cost = gemini.usage_cost(wd / "logs/gemini_usage.jsonl") if (wd / "logs/gemini_usage.jsonl").exists() else {}
    langs = languages(wd) if whole["languages"] == "done" else None
    stages = [{"id": name, "scope": scope, "state": whole[name]} for name, scope in STAGES]
    return {
        "name": wd.name, "dir": str(wd), "input": str(video) if video else None,
        "options": project.get("options") or ({k: (str(v) if isinstance(v, Path) else v)
                                                for k, v in vars(opts).items()} if opts else None),
        "languages": langs, "video": info, "stages": stages, "chapters": per,
        "running": run, "reached": reached(stages), "log": last_log(wd, bool(run)),
        "outputs": {k: _file(p) for k, p in (("dubbed", dubbed), ("lipsync", final), ("mix", out / "dub_mix.wav"))},
        "jobs": {s: sum(j["state"] == s for j in jobs) for s in ("done", "failed", "todo", "off")},
        "edited": len(edited), "lines": count_lines(chapters),
        "cost": {"gemini": round(sum(m["usd"] for m in cost.values()), 3),
                 "models": {k: {**v, "usd": round(v["usd"], 3)} for k, v in cost.items()}},
    }


def reached(stages: list[dict]) -> str | None:
    """The furthest stopping point whose stages are all done: script, audio or end (None before the script)."""
    state = {s["id"]: s["state"] for s in stages}
    order = [n for n, _ in STAGES]
    best = None
    for point in (*UNTIL, None):
        last = STOP_AFTER.get(point, order[-1])
        if all(state[n] in ("done", "skip") for n in order[:order.index(last) + 1]):
            best = point or "end"
        else:
            break
    return best


def _tail(path: Path) -> str | None:
    """The last line of a log; a progress bar redraws its line with carriage returns."""
    try:
        with open(path, "rb") as f:
            f.seek(max(0, f.seek(0, os.SEEK_END) - 4096))
            text = f.read().decode(errors="replace")
    except OSError:
        return None
    return next((x.strip() for x in reversed(re.split(r"[\r\n]", text)) if x.strip()), None)


def last_log(wd: Path, running: bool = False) -> str | None:
    """The last line of the run log: how the last run ended ("all done", "error: ..."). While a run goes, the stage
    it is in writes to a log of its own, so the newest line of that log when it is newer ("c00 track: frame
    7920/8992 ..."), to tell how far the stage has come."""
    main = wd / "logs/pipeline.log"
    line = _tail(main)
    if not running:
        return line
    newest, when = None, main.stat().st_mtime if main.exists() else 0.0
    for p in [*(wd / "logs").glob("*.log"), *wd.glob("chapters/c*/logs/*.log")]:
        if p.name == main.name or p.name.startswith("studio_"):  # studio_*.log: what the studio's run printed
            continue
        try:
            t = p.stat().st_mtime
        except OSError:
            continue
        if t > when:
            newest, when = p, t
    last = _tail(newest) if newest else None
    if last:
        chapter = newest.parent.parent.name if newest.parent.parent.parent.name == "chapters" else ""
        line = f"{chapter} {newest.stem}: {last}".strip()
    return line


def _file(p: Path) -> dict | None:
    if not p.exists():
        return None
    s = p.stat()
    return {"path": str(p), "size": s.st_size, "mtime": s.st_mtime}


def count_lines(chapters: list[dict]) -> int:
    n = 0
    for c in chapters:
        p = Path(c["dir"]) / "script.json"
        if p.exists():
            n += len(read_json(p)["lines"])
    return n


def pending_lines(wd: Path, chapters: list[dict] | None = None) -> list[str]:
    """Lines changed by hand since their chapter's takes were made."""
    out = []
    for c in chapters if chapters is not None else chapters_of(wd):
        d = Path(c["dir"])
        if not (d / "script.json").exists():
            continue
        made = (d / "dub/manifest.json").stat().st_mtime if (d / "dub/manifest.json").exists() else 0.0
        for i, ln in enumerate(read_json(d / "script.json")["lines"]):
            if ln.get("edited_at", 0) > made:
                out.append(line_id(c["index"], i))
    return out


# ---------------------------------------------------------------------------------------------------- lines

def _assignments(d: Path) -> dict[int, dict]:
    p = d / "vision/assignments.json"
    return {a["line"]: a for a in read_json(p)} if p.exists() else {}


def cut_times(wd: Path, info: dict | None) -> list[float]:
    p = wd / "shots.json"
    if not p.exists() or not info or not info.get("fps"):
        return []
    return [s / info["fps"] for s, _ in read_json(p)[1:]]


def review_notes(wd: Path, chapters: list[dict]) -> tuple[list[dict], list[dict]]:
    """The latest Gemini review of each chapter: its comments at times of the whole video, and its scores."""
    notes, scores = [], []
    rd = wd / "review"
    for c in chapters:
        found = sorted(rd.glob(f"c{c['index']:02d}_*.json"), key=lambda p: p.stat().st_mtime) if rd.exists() else []
        if not found:
            continue
        r = read_json(found[-1])
        of = found[-1].stem.split("_", 1)[1]
        made = found[-1].stat().st_mtime
        scores.append({"chapter": c["index"], "of": of, "scores": r.get("scores", {}), "overall": r.get("overall", ""),
                       "made": made})
        notes += [{"chapter": c["index"], "time": c["t0"] + i["time"], "kind": i["kind"], "detail": i["detail"],
                   "severity": i["severity"], "of": of, "made": made} for i in r.get("issues", [])]
    return notes, scores


def line_issues(ln: dict, take: dict | None, cuts: list[float], energy: dict | None, visible: bool | None,
                speaks: bool) -> list[dict]:
    """What a person should check on a line. level is "warn" (likely wrong) or "info" (worth a listen)."""
    out = []
    seg_reasons = ln.get("bed_why") or []
    if ln.get("bed_voice") and not ln.get("original"):
        if seg_reasons == ["rise"]:
            out.append({"kind": "music_rise", "level": "warn"})
        else:
            out.append({"kind": "music_lowered", "level": "info", "reasons": seg_reasons})
    if ln.get("original") or ln.get("mute"):
        return out
    if take is None:
        if speaks:
            out.append({"kind": "no_take", "level": "warn"})
        return out
    if (take.get("cer") or 0) > CER_RETRY:
        out.append({"kind": "misread", "level": "warn", "heard": take.get("asr", ""), "cer": round(take["cer"], 2)})
    if (take.get("stretch") or 1.0) >= FAST:
        out.append({"kind": "fast", "level": "warn", "ratio": round(take["stretch"], 2)})
    orig = ln["end"] - ln["start"]
    over = take["final_dur"] - orig
    if over > max(LONG_SEC, LONG_SHARE * orig):
        crossed = [t for t in cuts if ln["start"] + orig < t <= ln["start"] + take["final_dur"]]
        out.append({"kind": "long", "level": "warn" if crossed and visible is not False else "info",
                    "over": round(over, 2), "cut": bool(crossed)})
    if any(a.get("style") == "shortened" for a in take.get("attempts") or []):
        out.append({"kind": "shortened", "level": "info"})
    if energy:  # the take kept: the retake when it was accepted, the first take when it was not
        db = energy.get("after_db", 0) if energy.get("accepted") else energy.get("before_db", 0)
        if abs(db) > ENERGY_DB:
            out.append({"kind": "energy", "level": "warn", "db": db})
    return out


def lines(wd: Path) -> dict:
    """Everything the review screen and `hukikae lines` show."""
    wd = Path(wd).resolve()
    info = video_info(wd)
    chapters = chapters_of(wd)
    cuts = cut_times(wd, info)
    cast = cast_of(wd)
    notes, scores = review_notes(wd, chapters)
    jobs = job_states(wd, chapters)
    jobs_of: dict[str, list[dict]] = {}
    for j in jobs:
        for lid in j["lines"]:
            jobs_of.setdefault(lid, []).append(j)
    out_lines, dropped, summaries = [], [], []
    changed: dict[str, float] = {}  # when each line or its take last changed
    checked = read_json(wd / "studio/checked.json") if (wd / "studio/checked.json").exists() else {}
    for c in chapters:
        d = Path(c["dir"])
        if not (d / "script.json").exists():
            continue
        s = load_script(d / "script.json")
        segs = s["segments"]
        manifest_path = d / "dub/manifest.json"
        made = manifest_path.stat().st_mtime if manifest_path.exists() else 0.0
        takes = {m["i"]: m for m in read_json(manifest_path)} if manifest_path.exists() else {}
        energy = read_json(d / "dub/energy.json") if (d / "dub/energy.json").exists() else {}
        assigns = _assignments(d)
        summaries.append({"index": c["index"], "t0": c["t0"], "t1": c["t1"], "summary": s.get("summary", ""),
                          "acoustics": s.get("scene_acoustics", {})})
        if (d / "segments.json").exists():
            dropped += [{"chapter": c["index"], "start": c["t0"] + x["start"], "end": c["t0"] + x["end"],
                         "text": x.get("text", ""), "speaker": x.get("speaker") or x.get("speaker_hint"),
                         "reason": x.get("reason") or x.get("kind")}
                        for x in read_json(d / "segments.json").get("dropped", [])]
        # speech that the script left without a line has no take and no place on the screen otherwise
        scripted = {k for ln in s["lines"] for k in ln["segment_ids"]}
        dropped += [{"chapter": c["index"], "start": c["t0"] + x["start"], "end": c["t0"] + x["end"],
                     "text": x.get("text", ""), "speaker": x.get("speaker") or x.get("speaker_hint"),
                     "reason": "not in the script"}
                    for k, x in enumerate(segs) if k not in scripted and x.get("source") != "added"]
        for i, ln in enumerate(s["lines"]):
            first, last = segs[ln["segment_ids"][0]], segs[ln["segment_ids"][-1]]
            levels = [segs[k]["level_db"] for k in ln["segment_ids"] if segs[k].get("level_db") is not None]
            e = energy.get(str(i))
            row = {
                "id": line_id(c["index"], i), "chapter": c["index"], "i": i,
                "start": c["t0"] + first["start"], "end": c["t0"] + last["end"],
                "speaker_id": ln["speaker_id"], "transcript": ln["transcript"], "dub": ln["dub"],
                "reading": ln.get("reading", ""), "say": ln.get("say", ""), "style": ln.get("style", ""),
                "emotion": ln.get("emotion", ""), "delivery": ln.get("delivery", ""),
                "original": bool(ln.get("original")), "mute": bool(ln.get("mute")), "added": bool(ln.get("added")),
                "take_no": ln.get("take", 0),
                "loudness": first.get("loudness"), "level_db": max(levels) if levels else None,
                "bed_voice": any(segs[k].get("bed_voice") for k in ln["segment_ids"]),
                "bed_why": sorted({r for k in ln["segment_ids"] for r in segs[k].get("bed_why", [])}),
                # a mark made before the line was last changed is about another version of it
                "edited": ln.get("edited_at", 0) > made,
                "checked": checked.get(line_id(c["index"], i), -1.0) >= ln.get("edited_at", 0),
            }
            a = assigns.get(i, {})
            row["visible"] = a.get("speaker_visible") if a else None
            row["track"] = a.get("track")
            t = takes.get(i)
            row["take"] = None if t is None else {
                k: t.get(k) for k in ("text", "said", "reading", "final_dur", "slot", "stretch", "cer", "asr",
                                      "attempts", "take_db", "resynth")}
            if t is not None:  # when the take file was made, so the screen loads a new take and not a cached one
                f = d / "dub" / Path(t["path"]).name
                row["take"]["made"] = f.stat().st_mtime if f.exists() else 0.0
            # an energy entry is about the take it judged: the line's direction then, and (when kept) that take
            if e and (e.get("style") != ln.get("style") or (e.get("kept") and (t or {}).get("key") != e["kept"])):
                e = None
            changed[row["id"]] = max(ln.get("edited_at", 0), row["take"]["made"] if row["take"] else 0)
            row["energy"] = e
            row["issues"] = line_issues(row, row["take"], cuts, e, row["visible"], bool(takes))
            row["jobs"] = [j["id"] for j in jobs_of.get(row["id"], [])]
            if any(j["state"] == "failed" for j in jobs_of.get(row["id"], [])):
                row["issues"].append({"kind": "lipsync_failed", "level": "warn"})
            out_lines.append(row)
    out_lines.sort(key=lambda r: (r["start"], r["id"]))
    for n in notes:  # a review comment goes to the line it is nearest to, if one is close
        near = [r for r in out_lines if r["start"] - REVIEW_NEAR <= n["time"] <= r["end"] + REVIEW_NEAR]
        if near:
            r = min(near, key=lambda r: abs((r["start"] + r["end"]) / 2 - n["time"]))
            n["line"] = r["id"]
            # a comment on a line changed since the review is about what it was then, so it is no longer an issue
            n["outdated"] = changed.get(r["id"], 0) > n["made"]
            if not n["outdated"]:
                r["issues"].append({"kind": "review", "level": "warn" if n["severity"] >= 2 else "info",
                                    "review": n["kind"], "detail": n["detail"], "severity": n["severity"]})
    counts: dict[str, int] = {}
    for r in out_lines:
        counts[r["speaker_id"]] = counts.get(r["speaker_id"], 0) + 1
    characters = [{**{k: ch.get(k) for k in ("speaker_id", *KEEP_FIELDS)}, "lines": counts.get(ch["speaker_id"], 0),
                   "samples": casting_samples(wd, chapters, ch["speaker_id"])} for ch in cast]
    from . import lang as L
    target = L.get(languages(wd)["target"])
    return {"duration": info["duration"] if info else 0.0, "fps": info["fps"] if info else 0.0,
            "target": {"code": target.code, "unit": target.unit, "rate": target.rate},
            "chapters": summaries, "characters": characters, "lines": out_lines, "dropped": dropped, "cuts": cuts,
            "review": notes, "scores": scores, "jobs": jobs}


def casting_samples(wd: Path, chapters: list[dict], speaker_id: str) -> dict:
    """The casting readings of a character: its original voice and each candidate voice reading its lines
    (chapters/cNN/casting/<speaker>_original.wav and <speaker>_<voice>.wav), from the chapter it was cast in."""
    for c in chapters:
        d = Path(c["dir"]) / "casting"
        orig = d / f"{speaker_id}_original.wav"
        if orig.exists():
            # voice names have no underscore, so a file of a speaker whose id starts with this one's is left out
            rest = (p.stem[len(speaker_id) + 1:] for p in d.glob(f"{speaker_id}_*.wav"))
            voices = sorted({v for v in rest if v and "_" not in v and v != "original"})
            return {"chapter": c["index"], "original": True, "voices": voices}
    return {"chapter": None, "original": False, "voices": []}


def find_line(wd: Path, lid: str) -> tuple[dict, Path, dict, int]:
    """The chapter, script path, script and index of a line id."""
    ci, i = parse_line_id(lid)
    for c in chapters_of(Path(wd)):
        if c["index"] == ci:
            path = Path(c["dir"]) / "script.json"
            if not path.exists():
                break
            s = load_script(path)
            if not 0 <= i < len(s["lines"]):
                raise StepError(f"chapter {ci} has no line {i}")
            return c, path, s, i
    raise StepError(f"no chapter {ci} with a script in {wd}")


def list_projects(root: Path) -> list[Path]:
    """Work directories under root (and root itself if it is one): folders with project.json or source/."""
    root = Path(root).resolve()
    found = []
    if (root / "project.json").exists() or (root / "source/video.json").exists():
        found.append(root)
    if root.is_dir():
        for p in sorted(root.iterdir()):
            if p.is_dir() and not p.name.startswith((".", "_")) and \
                    ((p / "project.json").exists() or (p / "source/video.json").exists()):
                found.append(p)
    return sorted(found, key=lambda p: os.path.getmtime(p), reverse=True)
