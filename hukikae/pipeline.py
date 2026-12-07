"""Run the whole dub, from the input video to output/dubbed.mp4 and output/dubbed_lipsync.mp4.

1. Whole video: normalize if needed, extract audio, separate stems (Bandit), find the voices left in the music
   and effects (Demucs), tell the language of the dialogue (unless given), transcribe the dialogue stem, those
   voices and the original audio, detect shots. The languages are kept in languages.json.
2. Split into chapters at quiet shot boundaries (chapters.py).
3. Per chapter: Gemini Neon lists every voice (listen.py) and reconcile.py times each line on the audio. The
   script and casting run in chapter order, because each chapter inherits the story and the characters of the
   earlier ones. TTS, tracking, speaker assignment and lip-sync jobs run in parallel pools.
4. Whole video: mix all lines at their original times, send every lip-sync job to TBDub on Modal at once,
   and paste the results into the original video.

Each stage is skipped when its output exists, so the same command resumes after an interruption. TTS, the
mix, the lip-sync jobs and the paste also run again when their inputs have changed, so a voice changed in
cast.json or a line changed in a chapter's script.json (edit.py) reaches the output on the next run. Stages run
as subprocesses whose output goes to logs/; Bandit runs in its own Python environment or on Modal.

A run can stop at two points where a person may check the work before paying for the next part (until):
"script" after the script and casting of every chapter, before any TTS; "audio" after the dubbed audio, before
tracking and lip sync. The input and options are kept in project.json, so `hukikae resume` continues with them.

While a run goes it holds a lock on .run.lock, and run.json names its process. Edits (edit.py) hold .edit.lock
while they change the files, and are refused while a run holds its lock; a run waits for an edit that has begun
before it reads anything.
"""
from __future__ import annotations

import bisect
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

from . import gemini
from . import lang as L
from .chapters import chapter_segments, cut_chapters, plan_chapters
from .lipsync import synced, to_run
from .script import load_script
from .track import CUTS, detect_cuts, mark_shots, shot_id, shots_current, split_shots
from .util import (
    StepError,
    VideoInfo,
    extract_audio,
    ffmpeg,
    log,
    log_to,
    mux,
    normalize_video,
    partial,
    probe_video,
    read_json,
    read_json_shared,
    read_takes,
    run,
    stale,
    write_json,
)

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
NO_SPEECH = {"summary": "セリフのない場面。", "characters": [], "lines": [], "segments": [],
             "scene_acoustics": {"environment": "", "reverb": "none", "mic_distance": "medium", "background": ""}}
RUN_LOCK, EDIT_LOCK = ".run.lock", ".edit.lock"


def sync_voices(script: dict, cast: list[dict]) -> bool:
    """Give the script's characters the voices in cast.json, which holds the voices for all chapters. A voice
    deleted there is deleted here too, so the character is cast again. Returns whether anything changed."""
    known = {k["speaker_id"]: k for k in cast}
    changed = False
    for ch in script["characters"]:
        k = known.get(ch["speaker_id"])
        if k is None or ch.get("voice") == k.get("voice"):
            continue
        for field in ("voice", "casting_reason"):
            if k.get(field):
                ch[field] = k[field]
            else:
                ch.pop(field, None)
        changed = True
    return changed


MIN_VOICES = 6  # fewer voices than this in the dub's language and characters will share them


@dataclass
class Options:
    source: str = "auto"          # language code of the original, or auto to tell it from the dialogue
    target: str = "ja"            # language code of the dub, with a region for its voices (pt-PT)
    chapter_sec: float = 300.0
    remote: bool = False          # separation and tracking on Modal (TBDub always runs there)
    lipsync: bool = True
    yaw_max: float = 60.0
    gpus: int = 4                 # H100 containers for TBDub
    bandit_python: Path | None = None
    bandit_repo: Path | None = None
    bandit_ckpt: Path | None = None


UNTIL = ("script", "audio")  # where a run may stop, in order


def jobs_current(jobs: Path, manifest: Path, assignments: Path, yaw_max: float | None = None) -> bool:
    """The lip-sync jobs were prepared from the takes and speaker assignments the chapter has now, the way
    lipsync plans them now, and for the turn of the head it is given now (yaw_max; None: any)."""
    from .lipsync import PLAN, YAW_MAX

    if not jobs.exists() or stale(jobs, assignments):
        return False
    spec = read_json_shared(jobs)
    if spec.get("plan", 1) != PLAN and spec.get("jobs"):
        return False
    if yaw_max is not None and spec.get("yaw_max", YAW_MAX) != yaw_max and spec.get("jobs"):
        return False
    kept = spec.get("takes")
    return kept == takes_key(manifest) if kept else not stale(jobs, manifest)


def takes_key(manifest: Path) -> str | None:
    """What the lip-sync jobs of a chapter depend on in its takes: each line's start and its take's cache key."""
    if not manifest.exists():
        return None
    rows = [(m["i"], round(m["start"], 3), m.get("key"), round(m["final_dur"], 3)) for m in read_json(manifest)]
    return hashlib.sha1(json.dumps(rows).encode()).hexdigest()[:16]


def save_project(work_dir: Path, video: Path, opts: Options) -> None:
    write_json(Path(work_dir) / "project.json", {
        "input": str(Path(video).resolve()),
        "options": {k: str(v) if isinstance(v, Path) else v for k, v in asdict(opts).items()}})


def load_project(work_dir: Path) -> tuple[Path, Options]:
    """The input and options a work directory was dubbed with. A directory started before project.json existed
    gets its input from source/video.json and the default options."""
    wd = Path(work_dir)
    if (wd / "project.json").exists():
        p = read_json(wd / "project.json")
        known = {f for f in Options.__dataclass_fields__}
        opts = {k: v for k, v in p["options"].items() if k in known}
        for k in ("bandit_python", "bandit_repo", "bandit_ckpt"):  # set later in the environment, if not saved
            v = opts.get(k) or os.environ.get(f"HUKIKAE_{k.upper()}")
            opts[k] = Path(v).expanduser() if v else None
        return Path(p["input"]), Options(**opts)
    if (wd / "source/video.json").exists():
        langs = read_json(wd / "languages.json") if (wd / "languages.json").exists() else {}
        lips = (wd / "output/dubbed_lipsync.mp4").exists() or any(wd.glob("chapters/*/lipsync/jobs.json"))
        return Path(read_json(wd / "source/video.json")["video"]), Options(
            source=langs.get("source", "auto"), target=langs.get("target", "ja"), lipsync=lips or not
            (wd / "output/dubbed.mp4").exists())
    raise StepError(f"{wd} has not been dubbed yet: start it with `hukikae dub INPUT {wd}`")


def _held(path: Path) -> bool:
    """Whether a process holds the lock on path. A process that ends, however it ends, lets go of it, so a
    run.json left behind by a crash, or naming a pid that another process has since been given, means nothing."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except FileNotFoundError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(fd)


def running(work_dir: Path) -> dict | None:
    """The run dubbing the directory, if one is: run.json of its process (pid, started, until)."""
    wd = Path(work_dir)
    if not (wd / RUN_LOCK).exists():  # a run of a version from before the lock
        try:
            r = read_json(wd / "run.json")
            os.kill(r["pid"], 0)
            return r
        except (OSError, ValueError, KeyError):
            return None
    if not _held(wd / RUN_LOCK):
        return None
    try:
        r = read_json(wd / "run.json")
    except (OSError, ValueError):
        r = {}
    return {"pid": r.get("pid"), "started": r.get("started"), "until": r.get("until")}


def wait_for_run(work_dir: Path, seconds: float, poll: float = 5.0, start: float = 15.0) -> bool:
    """Wait up to seconds for the run dubbing the directory to end; whether no run is going when it returns. A run
    started a moment ago takes a few seconds to take its lock, so with none going yet, look for one for start
    seconds first."""
    t0 = time.monotonic()
    while not running(work_dir):
        if time.monotonic() - t0 >= min(start, seconds):
            return True
        time.sleep(min(poll, 1.0))
    while running(work_dir):
        if time.monotonic() - t0 >= seconds:
            return False
        time.sleep(poll)
    return True


def _run_lock(wd: Path) -> int:
    """Take the run lock of a work directory, or say which process has it."""
    fd = os.open(wd / RUN_LOCK, os.O_RDWR | os.O_CREAT, 0o644)
    for _ in range(10):  # someone checking whether it runs holds it for a moment
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            time.sleep(0.1)
    os.close(fd)
    pid = (running(wd) or {}).get("pid")
    raise StepError(f"{wd} is already being dubbed" + (f" by process {pid}" if pid else ""))


@contextlib.contextmanager
def edit_lock(work_dir: Path):
    """Held while an edit reads and writes a work directory's files, so edits made at once (two requests of the
    studio, or the studio and a terminal) do not overwrite each other, and a run starting waits for them."""
    wd = Path(work_dir)
    if not wd.is_dir():
        raise StepError(f"{wd} is not a work directory")
    fd = os.open(wd / EDIT_LOCK, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def assign_key(script: dict) -> str:
    """What speaker assignment depends on in a script: each line's speaker, words and span."""
    segs = script["segments"]
    rows = [(ln["speaker_id"], ln["transcript"], segs[ln["segment_ids"][0]]["start"],
             segs[ln["segment_ids"][-1]]["end"]) for ln in script["lines"]]
    return hashlib.sha1(json.dumps(rows).encode()).hexdigest()[:16]


def assign_current(d: Path) -> bool:
    """A chapter's speaker assignments were made from the lines its script has now (added and moved lines
    included) and the tracks it has now. Assignments made before the key was kept count as current when they
    cover the same lines, with the same words and speakers."""
    key, script, made = d / "vision/assign.key", d / "script.json", d / "vision/assignments.json"
    tracks = d / "vision/tracks.json"
    if not made.exists() or not script.exists():
        return False
    s = load_script(script)
    if key.exists():
        return key.read_text() == assign_key(s) and not stale(key, tracks)
    have = {(a["line"], a.get("text"), a.get("speaker_id")) for a in read_json(made)}
    return not stale(made, tracks) and have == {(i, ln["transcript"], ln["speaker_id"])
                                                for i, ln in enumerate(s["lines"])}


def split_tracks(d: Path) -> bool:
    """Split the shots of a chapter tracked before detect_cuts found the cuts it finds now (track.split_shots),
    and give the spans set to keep the original footage (lipsync/off.json) the ids their people have after it.
    Returns whether a shot was split."""
    v = d / "vision"
    if not (v / "tracks.json").exists() or shots_current(v):
        return False
    tracks = read_json(v / "tracks.json")
    split = tracks.get("cuts") != CUTS and split_shots(tracks, detect_cuts(d / "source/video.mp4"))
    if split:
        write_json(v / "tracks.json", tracks, indent=None)
        off = d / "lipsync/off.json"
        if off.exists():
            starts = [s for s, _ in tracks["shots"]]
            spans = []
            for sp in read_json(off):
                bounds = [sp["f0"], *(b for b in starts if sp["f0"] < b < sp["f1"]), sp["f1"]]
                spans += [{**sp, "track": shot_id(sp["track"], bisect.bisect_right(starts, a) - 1), "f0": a, "f1": b}
                          for a, b in zip(bounds, bounds[1:])]
            write_json(off, spans)
    mark_shots(v, tracks)
    return split


def chapter_speaks(d: Path, c: dict | None = None) -> bool:
    """Whether a chapter has anyone to track and lip-sync: speech was found in it, or its script has lines (one
    added by hand to a chapter where none was found, say)."""
    if c is not None and c.get("segments"):
        return True
    if (d / "segments.json").exists() and read_json(d / "segments.json")["segments"]:
        return True
    return (d / "script.json").exists() and bool(read_json(d / "script.json")["lines"])


class Pipeline:
    def __init__(self, video: Path, work_dir: Path, opts: Options):
        self.input, self.wd, self.opts = Path(video).resolve(), Path(work_dir).resolve(), opts
        self.wd.mkdir(parents=True, exist_ok=True)
        self.usage_log = self.wd / "logs/gemini_usage.jsonl"
        # unbuffered, so that a stage's log shows each step as it is done (`hukikae status` shows the newest line)
        self.env = {**os.environ, "GEMINI_USAGE_LOG": str(self.usage_log), "PYTHONUNBUFFERED": "1",
                    "PYTHONPATH": os.pathsep.join(filter(None, [str(PACKAGE_ROOT), os.environ.get("PYTHONPATH")]))}
        self.cast_path = self.wd / "cast.json"
        self.cast = read_json(self.cast_path) if self.cast_path.exists() else []
        self.story: dict[int, str] = {}
        self.stopping = threading.Event()  # set when the run is interrupted: queued stages do not start

    # ------------------------------------------------------------------ helpers

    def step(self, module: str, args: list, log_name: Path) -> float:
        return run([sys.executable, "-m", f"hukikae.{module}", *args], log_name, env=self.env)

    def modal(self, ref: str, args: list, log_name: Path) -> float:
        # --detach keeps the remote work alive when this machine loses Modal for a few minutes
        try:
            return run([sys.executable, "-m", "modal", "run", "--detach", "-m", f"hukikae.remote.{ref}", *args],
                       log_name, env=self.env)
        except KeyboardInterrupt:  # in the main thread (separation, TBDub) the interrupt comes here first
            stop_modal_app(log_name, self.env)
            raise
        except BaseException:
            # a detached app keeps its GPUs busy after its client is stopped: stop it too when the run was
            # interrupted (in a worker thread the interrupt reaches the child before the run hears of it)
            try:
                stopped = self.stopping.wait(3.0)
            except KeyboardInterrupt:
                stopped = True
            if stopped:
                stop_modal_app(log_name, self.env)
            raise

    # ------------------------------------------------------------------ whole video

    def ingest(self) -> None:
        src = self.wd / "source"
        src.mkdir(parents=True, exist_ok=True)
        info_path = src / "video.json"
        if not info_path.exists():
            info, video = probe_video(self.input), self.input
            if info.needs_normalizing():
                video = src / "video_cfr.mp4"
                log(f"normalizing the input (rate {info.rate} avg {info.avg_rate}, rotation {info.rotation}, "
                    f"{info.width}x{info.height})")
                normalize_video(self.input, video, info)
                info = probe_video(video)
            write_json(info_path, {"video": str(video), **asdict(info)})
        meta = read_json(info_path)
        self.video, self.info = Path(meta.pop("video")), VideoInfo(**meta)
        self.mix = src / "mix_48k.wav"
        if not self.mix.exists():
            extract_audio(self.video, self.mix)
            log(f"input: {self.info.duration:.1f}s, {self.info.width}x{self.info.height} @ {self.info.rate}")

    def separate(self) -> None:
        stems, part = self.wd / "stems", self.wd / "stems.partial"
        if stems.exists():
            return
        shutil.rmtree(part, ignore_errors=True)
        o = self.opts
        if o.remote:
            ckpt = ["--ckpt", o.bandit_ckpt] if o.bandit_ckpt and Path(o.bandit_ckpt).exists() else []
            sec = self.modal("steps::separate_main", ["--input", self.mix, "--out-dir", part, *ckpt],
                             self.wd / "logs/separate.log")
        else:
            if not (o.bandit_python and o.bandit_repo and o.bandit_ckpt):
                raise StepError("local separation needs --bandit-python, --bandit-repo and --bandit-ckpt "
                                "(or HUKIKAE_BANDIT_*); use --remote to separate on Modal")
            sec = run([o.bandit_python, "-m", "hukikae.separate", self.mix, part, "--repo", o.bandit_repo,
                       "--ckpt", o.bandit_ckpt], self.wd / "logs/separate.log",
                      env={**self.env, "PYTORCH_ENABLE_MPS_FALLBACK": "1"})
        os.replace(part, stems)
        log(f"separated stems in {sec:.0f}s")

    def bed_vocals(self) -> None:
        """Demucs finds the voices that separation left in the music and effects (stems/bed_vocals.wav). With
        --remote the separation job on Modal has already written them; here it runs on CUDA or the CPU."""
        if not (self.wd / "stems/bed_vocals.wav").exists():
            sec = self.step("bedvox", [self.wd / "stems"], self.wd / "logs/bedvox.log")
            log(f"found the voices in the music and effects in {sec:.0f}s")

    def languages(self) -> None:
        """The original's language (told from the dialogue stem unless given) and the dub's, in languages.json.
        A work directory keeps the languages it was started with."""
        path, o = self.wd / "languages.json", self.opts
        if path.exists():
            langs = read_json(path)
            asked = {"source": o.source, "target": o.target}
            for key in ("source", "target"):
                if asked[key] != "auto" and L.get(asked[key]) != L.get(langs[key]):
                    raise StepError(f"{self.wd} was started with {key} {langs[key]}, not {asked[key]}; "
                                    "use another work directory")
        else:
            source = o.source
            if source == "auto":
                found = self.wd / "language_detect.json"
                self.step("transcribe", [self.wd / "stems/speech.wav", found, "--detect"], self.wd / "logs/detect.log")
                source = read_json(found)["language"]
            src, dst = L.get(source), L.get(o.target)
            if src.code == dst.code:
                raise StepError(f"the original is already in {src.name}")
            if not dst.tts:
                raise StepError(f"Gemini TTS has no voices for {dst.name}")
            langs = {"source": src.code, "target": dst.tts}
            write_json(path, langs)
        self.src, self.dst = L.get(langs["source"]), L.get(langs["target"])
        self.voices_cache = self.wd / f"voices_{self.dst.tts}.json"
        n = len(gemini.voices(self.dst.tts, self.voices_cache))
        if n == 0:
            raise StepError(f"Gemini TTS lists no voices for {self.dst.tts}")
        how = "told from the dialogue" if o.source == "auto" else "given"
        log(f"dubbing {self.src.name} ({how}) into {self.dst.name} with {n} voices ({self.dst.tts})"
            + ("" if self.src.timed else "; its words get no times of their own, so line timing is rough")
            + ("" if n >= MIN_VOICES else "; characters will share voices"))

    def transcribe(self) -> list[dict]:
        """The dialogue stem (asr.json), the voices found in the music and effects (asr_bed.json) and the original
        audio (asr_mix.json). Returns the segments of all three, for chapter cuts."""
        names = ("asr.json", "asr_bed.json", "asr_mix.json")
        for audio, name in zip((self.wd / "stems/speech.wav", self.wd / "stems/bed_vocals.wav", self.mix), names):
            if not (self.wd / name).exists():
                opts = ["--language", self.src.code]
                opts += ["--no-vad"] if name == "asr_bed.json" else []  # Silero VAD misses shouts and radio there
                sec = self.step("transcribe", [audio, self.wd / name, *opts], self.wd / f"logs/{Path(name).stem}.log")
                log(f"transcribed {audio.name} in {sec:.0f}s: {len(read_json(self.wd / name)['segments'])} segments")
        return sorted((s for name in names for s in read_json(self.wd / name)["segments"]), key=lambda s: s["start"])

    def chapters(self, segments: list[dict]) -> list[dict]:
        from .track import detect_shots

        shots_path, plan = self.wd / "shots.json", self.wd / "chapters.json"
        if not shots_path.exists():
            t0 = time.time()
            write_json(shots_path, detect_shots(self.video, self.info.n_frames))
            log(f"detected {len(read_json(shots_path))} shots in {time.time() - t0:.0f}s")
        if not plan.exists():
            starts = [s for s, _ in read_json(shots_path)]
            chapters = plan_chapters(segments, starts, self.info.fps, self.info.n_frames, self.opts.chapter_sec)
            for c in chapters:
                c["dir"] = str(self.wd / f"chapters/c{c['index']:02d}")
            write_json(plan, chapters)
        chapters = read_json(plan)
        for c in chapters:  # inside this work directory, also when it was moved or copied since the plan was made
            c["dir"] = str(self.wd / f"chapters/c{c['index']:02d}")
        t0 = time.time()
        cut_chapters(self.video, self.mix, chapters, self.info.rate, self.info.width, self.info.height)
        for c in chapters:
            c["segments"] = chapter_segments(c, segments)
        log(f"chapters ready in {time.time() - t0:.0f}s: " + ", ".join(
            f"c{c['index']:02d} {c['t0']:.0f}-{c['t1']:.0f}s ({c['cut']}, {len(c['segments'])} segments)"
            for c in chapters))
        return chapters

    # ------------------------------------------------------------------ per chapter

    def hear(self, c: dict) -> None:
        """Neon lists every voice in the chapter (listen.json); reconcile.py times them on the audio
        (segments.json)."""
        d = Path(c["dir"])
        if not (d / "listen.json").exists():
            sec = self.step("listen", [d / "source/proxy.mp4", d / "listen.json"], d / "logs/listen.log")
            log(f"[c{c['index']:02d}] listened in {sec:.0f}s: {len(read_json(d / 'listen.json')['utterances'])} voices")
        if not (d / "segments.json").exists():
            sec = self.step("reconcile", [d / "listen.json", self.wd, d / "segments.json", "--t0", f"{c['t0']:.4f}",
                                          "--t1", f"{c['t1']:.4f}"], d / "logs/reconcile.log")
            res = read_json(d / "segments.json")
            log(f"[c{c['index']:02d}] timed the lines in {sec:.0f}s: {len(res['segments'])} lines, "
                f"{len(res['nonverbal'])} non-verbal voices kept, {len(res['dropped'])} dropped")

    def script(self, c: dict, total: int) -> None:
        d = Path(c["dir"])
        path = d / "script.json"
        if not path.exists():
            if not read_json(d / "segments.json")["segments"]:
                write_json(path, {**NO_SPEECH, "languages": {"source": self.src.code, "target": self.dst.tts or self.dst.code}})
            else:
                args = [d / "source/proxy.mp4", d / "segments.json", path, "--voices", self.voices_cache,
                        "--source", self.src.code, "--target", self.dst.tts]
                if total > 1:
                    write_json(d / "context.json", {
                        "index": c["index"] + 1, "total": total, "t0": c["t0"], "t1": c["t1"],
                        "story_so_far": [self.story[i] for i in range(c["index"])], "characters": self.cast})
                    args += ["--context", d / "context.json"]
                sec = self.step("script", args, d / "logs/script.log")
                log(f"[c{c['index']:02d}] script in {sec:.0f}s")
        s = load_script(path)
        if sync_voices(s, self.cast):
            write_json(path, s)
        speaking = {ln["speaker_id"] for ln in s["lines"]}
        if any(not ch.get("voice") for ch in s["characters"] if ch["speaker_id"] in speaking):
            sec = self.step("cast", [path, self.wd / "stems/speech.wav", d / "casting", "--offset", f"{c['t0']:.3f}",
                                     "--known", self.cast_path, "--voices", self.voices_cache],
                            d / "logs/cast.log")
            log(f"[c{c['index']:02d}] casting in {sec:.0f}s")
            s = load_script(path)
        self.story[c["index"]] = s["summary"]
        known = {k["speaker_id"]: k for k in self.cast}
        for ch in s["characters"]:
            k = known.get(ch["speaker_id"])
            if k is None:
                self.cast.append(ch)
                log(f"[c{c['index']:02d}] new character {ch['speaker_id']} ({ch['name']}) voice={ch.get('voice')}")
            elif not k.get("voice") and ch.get("voice"):  # silent in earlier chapters, or deleted to recast
                k.update(voice=ch["voice"], casting_reason=ch.get("casting_reason"))
                log(f"[c{c['index']:02d}] cast {ch['speaker_id']} ({ch['name']}) voice={ch['voice']}")
        write_json(self.cast_path, self.cast)

    def synth(self, c: dict, segments: list[dict]) -> None:
        d = Path(c["dir"])
        manifest = d / "dub/manifest.json"
        if not stale(manifest, d / "script.json"):  # unchanged lines come from the per-line cache
            return
        # the last line may run on until the next chapter's first line
        later = [s["start"] for s in segments if s["start"] >= c["t1"]]
        limit = (later[0] if later else c["t1"]) - c["t0"]
        sec = self.step("synth", [d / "script.json", f"{limit:.3f}", d / "dub"], d / "logs/synth.log")
        log(f"[c{c['index']:02d}] synthesized {len(read_json(manifest))} lines in {sec:.0f}s")

    def track(self, c: dict, force: bool = False) -> None:
        """Tracking starts before the script is written, on the chapters where speech was found; assign() asks for
        it (force) in a chapter that has lines only because one was added by hand."""
        d = Path(c["dir"])
        if not (d / "vision/tracks.json").exists():
            if not (force or c["segments"]):
                return
            if self.opts.remote:
                sec = self.modal("steps::track_main", ["--video", d / "source/video.mp4", "--out-dir", d / "vision"],
                                 d / "logs/track.log")
            else:
                sec = self.step("track", [d / "source/video.mp4", d / "vision"], d / "logs/track.log")
            log(f"[c{c['index']:02d}] tracked in {sec:.0f}s")
        if split_tracks(d):
            log(f"[c{c['index']:02d}] split the shots at the cuts tracking ran across")

    def assign(self, c: dict) -> None:
        """Made again when lines were added, moved or given to another speaker; assign.py asks Gemini only about
        the spans it has no answer for, and rewrites assignments.json only when an answer changed."""
        d = Path(c["dir"])
        script = load_script(d / "script.json")
        if not script["lines"] or assign_current(d):
            return
        self.track(c, force=True)
        sec = self.step("assign", [d / "source/video.mp4", d / "script.json", d / "vision"], d / "logs/assign.log")
        (d / "vision/assign.key").write_text(assign_key(script))
        log(f"[c{c['index']:02d}] assigned speakers in {sec:.0f}s")

    def prepare(self, c: dict) -> None:
        """The jobs are prepared again only when the takes they use changed: TTS rewrites the manifest whenever
        it runs, and writing every crop again takes minutes."""
        d = Path(c["dir"])
        jobs = d / "lipsync/jobs.json"
        key = takes_key(d / "dub/manifest.json")
        if jobs_current(jobs, d / "dub/manifest.json", d / "vision/assignments.json", self.opts.yaw_max):
            if read_json(jobs).get("takes") != key:  # jobs prepared before the key was kept
                write_json(jobs, {**read_json(jobs), "takes": key}, indent=None)
            return
        if not (d / "vision/assignments.json").exists():  # no lines, so nothing to lip-sync
            write_json(jobs, {"fps": self.info.fps, "out_fps": 25, "out_size": 512, "jobs": [], "takes": key})
            return
        sec = self.step("lipsync", [d / "source/video.mp4", d / "dub/manifest.json", d / "vision", d / "lipsync",
                                    "--yaw-max", self.opts.yaw_max], d / "logs/lipsync.log")
        write_json(jobs, {**read_json(jobs), "takes": key}, indent=None)
        log(f"[c{c['index']:02d}] prepared {len(read_json(jobs)['jobs'])} lip-sync jobs in {sec:.0f}s")

    def run_chapters(self, chapters: list[dict], segments: list[dict], until: str | None = None) -> None:
        scripted = [Future() for _ in chapters]
        workers = {"hear": 3, "synth": 1, "track": 4 if self.opts.remote else 1, "assign": 2, "prepare": 1}
        pools = {k: ThreadPoolExecutor(n) for k, n in workers.items()}
        speak, lips = until != "script", self.opts.lipsync and until is None

        def go(stage, *args):
            """A chapter stage, unless the run is being stopped."""
            if self.stopping.is_set():
                raise StepError("stopped")
            return stage(*args)

        heard = [pools["hear"].submit(go, self.hear, c) for c in chapters]

        def script_in_order():
            for i, c in enumerate(chapters):
                try:
                    heard[i].result()
                    go(self.script, c, len(chapters))
                    scripted[i].set_result(True)
                except BaseException as e:  # later chapters depend on this one
                    for f in scripted[i:]:
                        f.set_exception(e)
                    return

        threading.Thread(target=script_in_order, daemon=True).start()
        waits = list(heard)
        for i, c in enumerate(chapters):
            if not speak:
                waits.append(scripted[i])
                continue
            fs = pools["synth"].submit(lambda i=i, c=c: (scripted[i].result(), go(self.synth, c, segments)))
            waits.append(fs)
            if lips:
                ft = pools["track"].submit(go, self.track, c)
                fa = pools["assign"].submit(lambda i=i, c=c, ft=ft: (scripted[i].result(), ft.result(),
                                                                     go(self.assign, c)))
                waits.append(pools["prepare"].submit(lambda c=c, fa=fa, fs=fs: (fa.result(), fs.result(),
                                                                                go(self.prepare, c))))
        errors = []
        try:
            for f in waits:
                try:
                    f.result()
                except Exception as e:
                    errors.append(e)
        except BaseException:  # Ctrl-C or the studio's stop: start nothing more, and let what runs end
            self.stopping.set()
            for p in pools.values():
                p.shutdown(wait=False, cancel_futures=True)
            raise
        for p in pools.values():
            p.shutdown()
        if errors:
            for e in dict.fromkeys(map(str, errors)):
                log(e)
            raise StepError(f"{len(errors)} chapter steps failed; fix the cause and rerun to resume")

    # ------------------------------------------------------------------ whole video again

    def merge(self, chapters: list[dict]) -> Path:
        manifest, lines, summaries, keep = [], [], [], []
        for c in chapters:
            d = Path(c["dir"])
            s = load_script(d / "script.json")
            keep += [{**k, "start": k["start"] + c["t0"], "end": k["end"] + c["t0"]}
                     for k in read_json(d / "segments.json")["nonverbal"]]
            segs = s["segments"]  # lines set to keep their original voice
            keep += [{"start": segs[ln["segment_ids"][0]]["start"] + c["t0"],
                      "end": segs[ln["segment_ids"][-1]]["end"] + c["t0"], "text": ln["transcript"]}
                     for ln in s["lines"] if ln.get("original")]
            reverb = s["scene_acoustics"]["reverb"]
            manifest += [{**m, "chapter": c["index"], "start": m["start"] + c["t0"], "reverb": reverb}
                         for m in read_takes(d / "dub/manifest.json")]
            lines += [{**ln, "chapter": c["index"], "start": s["segments"][ln["segment_ids"][0]]["start"] + c["t0"]}
                      for ln in s["lines"]]
            summaries.append({**{k: c[k] for k in ("index", "t0", "t1", "cut")}, "summary": s["summary"],
                              "scene_acoustics": s["scene_acoustics"]})
        write_json(self.wd / "script_all.json", {"characters": self.cast, "chapters": summaries, "lines": lines})
        write_json(self.wd / "manifest_all.json", manifest)
        write_json(self.wd / "keep_all.json", keep)
        return self.wd / "manifest_all.json"

    def finish(self, chapters: list[dict], lips: bool = True) -> None:
        out = self.wd / "output"
        manifest = self.merge(chapters)
        if stale(out / "dubbed.mp4", *(Path(c["dir"]) / f for c in chapters
                                       for f in ("dub/manifest.json", "segments.json", "script.json"))):
            sec = self.step("mix", [manifest, self.wd / "stems", self.mix, out, "--video", self.video,
                                    "--keep", self.wd / "keep_all.json"], self.wd / "logs/mix.log")
            log(f"mixed {len(read_json(manifest))} lines in {sec:.0f}s -> {out / 'dubbed.mp4'}")
        if not lips:
            return

        dirs = [Path(c["dir"]) / "lipsync" for c in chapters]
        jobs = [(d, j["name"]) for d in dirs for j in read_json(d / "jobs.json")["jobs"]]
        todo = [d for d in dirs if to_run(d)]
        if todo:  # the folders go in a file: a path may hold any character, a comma included
            write_json(self.wd / "logs/tbdub_jobs.json", [str(d) for d in todo])
            sec = self.modal("tbdub::main", ["--jobs-list", self.wd / "logs/tbdub_jobs.json", "--gpus",
                                             self.opts.gpus], self.wd / "logs/tbdub.log")
            missing = [name for d in todo for name in (j["name"] for j in to_run(d))]
            failed = [name for d, name in jobs if (d / f"{name}_out.failed").exists() and not synced(d, name)]
            log(f"TBDub finished in {sec:.0f}s" + (f"; {len(failed)} jobs failed and keep the original footage "
                                                     "(delete their _out.failed to retry)" if failed else "")
                + (f"; {len(missing)} jobs got no answer (rerun to retry)" if missing else ""))
        final, picture = out / "dubbed_lipsync.mp4", out / "lipsync_picture.mp4"
        inputs = [*(d / "jobs.json" for d in dirs), *(d / "off.json" for d in dirs),
                  *(d / f"{name}_out.mp4" for d, name in jobs)]
        if not picture.exists() and final.exists() and not stale(final, *inputs):  # pasted before it was kept
            ffmpeg("-i", final, "-map", "0:v:0", "-c", "copy", partial(picture))
            os.replace(partial(picture), picture)
        if stale(picture, *inputs):
            spec = self.wd / "logs/paste_jobs.json"
            write_json(spec, [{"dir": str(d), "offset": c["f0"]} for c, d in zip(chapters, dirs)])
            sec = self.step("paste", [self.video, spec, out / "dub_mix.wav", final, "--picture", picture],
                            self.wd / "logs/paste.log")
            log(f"pasted lip sync in {sec:.0f}s -> {final}")
        elif stale(final, out / "dub_mix.wav", picture):  # only the audio changed
            mux(picture, out / "dub_mix.wav", final)
            log(f"put the new dub audio into {final}")

    def report_cost(self) -> None:
        if not self.usage_log.exists():
            return
        cost = gemini.usage_cost(self.usage_log)
        for model, m in cost.items():
            log(f"{model}: {m['calls']} calls, {m['input']:,} in / {m['output']:,} out tokens, ${m['usd']:.2f}")
        log(f"Gemini total ${sum(m['usd'] for m in cost.values()):.2f} (Modal is billed separately)")

    def run(self, until: str | None = None, save: bool = False) -> None:
        """Dub the whole video, or stop after the script ("script") or the dubbed audio ("audio"). save keeps the
        input and options in project.json, once the run has the directory to itself."""
        if until not in (None, *UNTIL):
            raise ValueError(f"until must be one of {UNTIL}, not {until!r}")
        lock = _run_lock(self.wd)
        with edit_lock(self.wd):  # an edit that has begun writes before anything is read
            write_json(self.wd / "run.json", {"pid": os.getpid(), "started": time.time(), "until": until})
        if save:
            save_project(self.wd, self.input, self.opts)
        log_to(self.wd / "logs/pipeline.log")
        ended = False
        try:
            t0 = time.time()
            log("dubbing " + {None: "to the end", "script": "until the script is ready",
                              "audio": "until the dubbed audio is ready"}[until])
            self.ingest()
            self.separate()
            self.bed_vocals()
            self.languages()
            segments = self.transcribe()
            chapters = self.chapters(segments)
            self.run_chapters(chapters, segments, until)
            if until != "script":
                self.finish(chapters, lips=self.opts.lipsync and until is None)
            self.report_cost()
            log(f"{'all done' if until is None else 'stopped after the ' + until} in "
                f"{(time.time() - t0) / 60:.1f} min")
            ended = True
        except Exception as e:
            # a stage's error holds its command and the end of its log: those first, so that the log ends with the
            # error line (status shows the newest line)
            first, _, rest = str(e).partition("\n")
            if rest:
                log(rest)
            log(f"error: {first}")
            ended = True
            raise
        except BaseException:
            self.stopping.set()
            log("stopped")
            raise
        finally:
            log_to(None)
            if ended:
                (self.wd / "run.json").unlink(missing_ok=True)
                os.close(lock)
            # stopped: the lock goes when the process ends, after the stages still running have, so the studio
            # does not let anyone edit or start a run while they finish


def stop_modal_app(log_file: Path, env: dict | None = None) -> None:
    """Stop the Modal app a `modal run --detach` started, found by its id in the run's log."""
    try:
        found = re.findall(r"\bap-[A-Za-z0-9]+", Path(log_file).read_text(errors="replace"))
    except OSError:
        return
    if found:
        # in a session of its own, so that ending the stopped run's processes does not end this one too
        subprocess.run([sys.executable, "-m", "modal", "app", "stop", "-y", found[-1]], env=env, timeout=60,
                       capture_output=True, check=False, start_new_session=True)
        log(f"stopped the Modal app {found[-1]}")
