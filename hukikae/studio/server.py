"""The studio: a local web app to start dubs, follow them, and check and fix them line by line.

    hukikae studio [ROOT] [--port 8765]

ROOT is a folder of work directories (or one work directory). The server reads and changes them only through
workdir.py and edit.py, the same code the command line uses, and runs the pipeline as `hukikae dub` and
`hukikae resume` child processes, so a run started here and one started in a terminal look the same. The
browser app is built from studio/ in the repository into hukikae/studio/web/.
"""
from __future__ import annotations

import ipaddress
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Annotated

import numpy as np
import soundfile as sf
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel

from .. import edit, gemini, workdir
from .. import lang as L
from ..pipeline import UNTIL, running
from ..util import StepError, ffmpeg, partial, read_json

WEB = Path(__file__).with_name("web")
SOURCE = Path(__file__).resolve().parents[2] / "studio"   # the app's source, in a clone of the repository
PEAKS_PER_SEC = 100
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".m4v", ".webm", ".avi"}
NAME = re.compile(r"^[^/\\._][^/\\]{0,79}$")  # not hidden, and not _inputs, where uploads are kept
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
STOP_GRACE = 20.0  # seconds a stopped run has to stop its Modal apps before its processes are ended


class Runner:
    """The child processes the studio started, per work directory: a dub run or a review."""

    def __init__(self):
        self.procs: dict[str, dict] = {}
        self.lock = threading.Lock()

    def start(self, wd: Path, kind: str, cmd: list, env: dict | None = None) -> dict:
        with self.lock:
            cur = self.procs.get(str(wd))
            if cur and cur["proc"].poll() is None:
                raise StepError(f"{wd.name} is busy with a {cur['kind']}")
            if kind == "dub" and running(wd):
                raise StepError(f"{wd.name} is already being dubbed")
            (wd / "logs").mkdir(parents=True, exist_ok=True)
            with open(wd / "logs" / f"studio_{kind}.log", "w") as out:  # the child keeps its own handle
                proc = subprocess.Popen([sys.executable, "-m", "hukikae", *map(str, cmd)], stdout=out,
                                        stderr=subprocess.STDOUT, start_new_session=True,
                                        env={**os.environ, **(env or {})})
            self.procs[str(wd)] = {"proc": proc, "kind": kind, "started": time.time(), "cmd": [str(c) for c in cmd]}
            return self.state(wd)

    def state(self, wd: Path) -> dict | None:
        p = self.procs.get(str(wd))
        if not p:
            return None
        code = p["proc"].poll()
        if code is not None:
            ended = p.setdefault("ended", time.time())
            other, log = running(wd), wd / "logs/pipeline.log"
            # a run started since in a terminal or by an agent: its outcome is the one to show, not this one's
            if (other and other.get("pid") != p["proc"].pid) or (log.exists() and log.stat().st_mtime > ended + 1):
                self.procs.pop(str(wd), None)
                return None
        return {"kind": p["kind"], "started": p["started"], "running": code is None, "exit": code,
                "until": next((p["cmd"][i + 1] for i, c in enumerate(p["cmd"]) if c == "--until"), None)}

    def stop(self, wd: Path) -> None:
        p = self.procs.get(str(wd))
        pid = p["proc"].pid if p and p["proc"].poll() is None else (running(wd) or {}).get("pid")
        if not pid:
            return
        try:
            group = os.getpgid(pid)
        except ProcessLookupError:
            return
        # an interrupt lets the run clean up; its stages are children in its process group. A run in a group of
        # its own (the studio's, a terminal's job) is stopped with them; one in the group of whatever started it
        # (a script, an agent) is stopped alone, so the interrupt does not reach those
        send = (lambda sig: os.killpg(group, sig)) if group == pid else (lambda sig: os.kill(pid, sig))
        try:
            send(signal.SIGINT)
        except ProcessLookupError:
            return

        def finish():
            time.sleep(STOP_GRACE)
            try:  # the group as found before: the run may be gone and a stage of it still going
                send(signal.SIGTERM)
            except ProcessLookupError:
                pass
        threading.Thread(target=finish, daemon=True).start()


# ---------------------------------------------------------------------------------------------------- bodies

class NewProject(BaseModel):
    name: str
    input: str
    source: str = "auto"
    target: str = "ja"
    remote: bool = True
    lipsync: bool = True
    chapter_sec: float = 300.0
    yaw_max: float = 60.0
    gpus: int = 4
    until: str | None = None


class RunBody(BaseModel):
    until: str | None = None


class LineEdit(BaseModel):
    dub: str | None = None
    reading: str | None = None
    say: str | None = None
    style: str | None = None
    speaker_id: str | None = None
    start: float | None = None
    end: float | None = None
    mode: str | None = None
    retake: bool = False


class NewLine(BaseModel):
    start: float
    end: float
    speaker_id: str
    transcript: str
    dub: str
    reading: str | None = None
    style: str | None = None


class SuggestBody(BaseModel):
    hint: str = ""
    fit: bool = False


class CharacterEdit(BaseModel):
    name: str | None = None
    voice: str | None = None
    dub_persona: str | None = None
    base_style: str | None = None


class SampleBody(BaseModel):
    voice: str
    text: str
    style: str = ""


class JobBody(BaseModel):
    on: bool | None = None
    retry: bool = False


class ReviewBody(BaseModel):
    chapters: list[int] | None = None


class KeyBody(BaseModel):
    key: str


# ---------------------------------------------------------------------------------------------------- app

def loopback(host: str | None) -> bool:
    """Whether a host name (from a Host or Origin header, without the port) is this machine."""
    if not host:
        return False
    host = host.strip("[]").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def create_app(root: Path, host: str = "127.0.0.1") -> FastAPI:
    root = Path(root).resolve()
    app = FastAPI(title="hukikae studio")
    runner = Runner()
    local = loopback(host)

    @app.middleware("http")
    async def same_machine(request: Request, call_next):
        """A page of another site must not reach the studio through the browser: a server on this machine answers
        only requests addressed to this machine (a name that points here, DNS rebinding, is refused), and takes
        changes only from its own pages or from programs that send no Origin."""
        if local and not loopback(urllib.parse.urlsplit(f"//{request.headers.get('host', '')}").hostname):
            return PlainTextResponse("unknown host", status_code=403)
        origin = request.headers.get("origin")
        if request.method in UNSAFE and origin is not None:
            o = urllib.parse.urlsplit(origin)
            if not (loopback(o.hostname) or o.netloc == request.headers.get("host")):
                return PlainTextResponse("cross-site request refused", status_code=403)
        return await call_next(request)

    @app.exception_handler(StepError)
    async def step_error(_: Request, e: StepError):
        return JSONResponse({"error": str(e)}, status_code=400)

    def idle(wd: Path) -> Path:
        """A project no run started here is dubbing: one that was just started may not have taken its lock yet."""
        task = runner.state(wd)
        if task and task["running"] and task["kind"] == "dub":
            raise StepError(f"{wd.name} is being dubbed; edit it when the run has stopped")
        return wd

    def project(name: str) -> Path:
        if not NAME.match(name):
            raise HTTPException(404, "no such project")
        if name == root.name and ((root / "project.json").exists() or (root / "source/video.json").exists()):
            return root
        wd = root / name
        if not wd.is_dir():
            raise HTTPException(404, "no such project")
        return wd

    def inside(wd: Path, p: Path) -> Path:
        p = Path(p).resolve()
        if not p.exists():
            raise HTTPException(404, "not made yet")
        return p

    # ------------------------------------------------------------------ environment

    def key_source() -> str | None:
        """Where the Gemini key comes from: GEMINI_API_KEY, which comes first, or the file."""
        if os.environ.get("GEMINI_API_KEY"):
            return "env"
        return "file" if Path("~/.config/gemini/api_key").expanduser().exists() else None

    @app.get("/api/env")
    def env():
        return {"root": str(root), "platform": sys.platform, "key_source": key_source(),
                "checks": [{k: c[k] for k in ("id", "ok", "required")} for c in workdir.environment()]}

    @app.post("/api/env/gemini-key")
    def set_key(body: KeyBody):
        key = body.key.strip()
        if not re.fullmatch(r"[A-Za-z0-9_\-]{20,200}", key):
            raise StepError("that does not look like a Gemini API key")
        path = Path("~/.config/gemini/api_key").expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # never readable by others, even briefly
        with os.fdopen(fd, "w") as f:
            f.write(key)
        path.chmod(0o600)
        if os.environ.get("GEMINI_API_KEY"):  # it would hide the new key from this server and the runs it starts
            os.environ["GEMINI_API_KEY"] = key
        gemini._key = None  # read again on the next call
        return {"ok": True, "key_source": key_source()}

    @app.get("/api/languages")
    def languages():
        return [{"code": g.code, "name": g.name, "name_ja": g.name_ja, "tts": g.tts, "timed": g.timed}
                for g in sorted(L.LANGUAGES.values(), key=lambda g: g.name)]

    @app.get("/api/browse")
    def browse(path: str = ""):
        """Folders and videos of a folder on this machine, for choosing an input without uploading it."""
        p = Path(path).expanduser() if path else Path.home()
        if not p.is_dir():
            p = p.parent if p.parent.is_dir() else Path.home()
        entries = []
        try:
            for e in sorted(p.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower())):
                if e.name.startswith("."):
                    continue
                try:
                    if e.is_dir():
                        entries.append({"name": e.name, "path": str(e), "dir": True})
                    elif e.suffix.lower() in VIDEO_EXT:
                        entries.append({"name": e.name, "path": str(e), "dir": False, "size": e.stat().st_size})
                except OSError:  # a link to something that is gone, or a file that went away while listing
                    continue
        except PermissionError:
            pass
        places = [{"name": n, "path": str(Path(f"~/{n}").expanduser())} for n in ("Downloads", "Movies", "Desktop")
                  if Path(f"~/{n}").expanduser().is_dir()]
        return {"path": str(p), "parent": str(p.parent) if p.parent != p else None, "entries": entries,
                "places": [{"name": "~", "path": str(Path.home())}, *places]}

    @app.post("/api/upload")
    def upload(file: Annotated[UploadFile, File()]):
        """A video dropped on the page is copied under ROOT/_inputs/ (a local copy: the server runs here). A plain
        function, so FastAPI runs the copy in a worker thread."""
        name = Path(file.filename or "video.mp4").name
        if Path(name).suffix.lower() not in VIDEO_EXT:
            raise StepError(f"{name} is not a video file")
        inputs = root / "_inputs"
        inputs.mkdir(parents=True, exist_ok=True)
        dest, n = inputs / name, 1
        while True:  # the name is taken by creating the file, so two uploads of one name get two names
            try:
                os.close(os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
                break
            except FileExistsError:  # a project made earlier may still use a video of the same name
                dest, n = inputs / f"{Path(name).stem}-{n}{Path(name).suffix}", n + 1
        fd, part = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".partial", dir=inputs)
        try:
            with os.fdopen(fd, "wb") as f:
                shutil.copyfileobj(file.file, f, 8 << 20)
            os.chmod(part, 0o644)
            os.replace(part, dest)
        except BaseException:
            Path(part).unlink(missing_ok=True)
            dest.unlink(missing_ok=True)
            raise
        return {"path": str(dest), "size": dest.stat().st_size}

    @app.delete("/api/upload")
    def discard_upload(path: str):
        """An uploaded video no project was made from, given up in the new dub dialog."""
        p = Path(path).resolve()
        if p.parent != (root / "_inputs").resolve() or not p.is_file():
            raise HTTPException(404, "no such upload")
        for wd in workdir.list_projects(root):
            if (wd / "project.json").exists() and Path(read_json(wd / "project.json")["input"]).resolve() == p:
                raise StepError(f"{wd.name} was made from {p.name}")
        p.unlink()
        return {"ok": True}

    # ------------------------------------------------------------------ projects

    def summary(wd: Path) -> dict:
        st = workdir.status(wd)
        st["task"] = runner.state(wd)
        return st

    @app.get("/api/projects")
    def projects():
        out = []
        for wd in workdir.list_projects(root):
            try:
                st = summary(wd)
            except Exception as e:  # noqa: BLE001 - a broken directory should not hide the others
                st = {"name": wd.name, "dir": str(wd), "error": str(e)}
            st["modified"] = changed(wd)
            out.append(st)
        return out

    @app.post("/api/projects")
    def create(body: NewProject):
        name = body.name.strip()
        if not NAME.match(name):
            raise StepError("a project name cannot contain / or \\, or start with a dot or an underscore")
        wd = root / name
        if wd.exists() and any(wd.iterdir()):
            raise StepError(f"{name} already exists")
        src = Path(body.input).expanduser()
        if not src.is_file():
            raise StepError(f"{src} is not a file")
        if body.until not in (None, *UNTIL):
            raise StepError(f"until must be one of {UNTIL}")
        for code in (body.target, *([] if body.source == "auto" else [body.source])):
            try:
                L.get(code)
            except ValueError as e:
                raise StepError(str(e)) from None
        if body.source != "auto" and L.get(body.source).code == L.get(body.target).code:
            raise StepError("the original and the dub are in the same language")
        if not body.remote and not next(c["ok"] for c in workdir.environment() if c["id"] == "bandit"):
            raise StepError("separating on this computer needs Bandit (HUKIKAE_BANDIT_PYTHON, HUKIKAE_BANDIT_REPO "
                            "and HUKIKAE_BANDIT_CKPT); separate on Modal instead")
        wd.mkdir(parents=True, exist_ok=True)
        cmd = ["dub", src, wd, "--from", body.source, "--to", body.target, "--chapter-sec", body.chapter_sec,
               "--yaw-max", body.yaw_max, "--gpus", body.gpus]
        cmd += (["--remote"] if body.remote else []) + ([] if body.lipsync else ["--no-lipsync"])
        cmd += ["--until", body.until] if body.until else []
        runner.start(wd, "dub", cmd)
        return {"name": name}

    @app.get("/api/projects/{name}")
    def get_project(name: str):
        return summary(project(name))

    @app.post("/api/projects/{name}/run")
    def run(name: str, body: RunBody):
        wd = project(name)
        if body.until not in (None, *UNTIL):
            raise StepError(f"until must be one of {UNTIL}")
        return runner.start(wd, "dub", ["resume", wd, *(["--until", body.until] if body.until else [])])

    @app.post("/api/projects/{name}/stop")
    def stop(name: str):
        runner.stop(project(name))
        return {"ok": True}

    @app.get("/api/projects/{name}/log")
    def log(name: str, since: int = 0):
        wd = project(name)
        path = wd / "logs/pipeline.log"
        text, size = "", 0
        task = runner.state(wd)
        if path.exists():
            size = path.stat().st_size
            if since > size:  # a new run started the log again
                since = 0
            start = max(since, size - 200_000)
            with open(path, "rb") as f:
                f.seek(start)
                chunk = f.read(size - start)  # up to the size returned, which the next read starts from
            if running(wd) or (task and task["running"]):  # whole lines only: the last one may be half written
                chunk = chunk[:chunk.rfind(b"\n") + 1]
                size = start + len(chunk)
            text = chunk.decode("utf-8", "replace")
        tail = ""
        if task and not task["running"] and task["exit"]:
            p = wd / "logs" / f"studio_{task['kind']}.log"
            if p.exists():
                tail = "\n".join(p.read_text(errors="replace").splitlines()[-30:])
        return {"text": text, "next": size, "task": task, "failure": tail}

    @app.post("/api/projects/{name}/reveal")
    def reveal(name: str, what: str = ""):
        wd = project(name)
        target = {"lipsync": wd / "output/dubbed_lipsync.mp4", "dubbed": wd / "output/dubbed.mp4",
                  "mix": wd / "output/dub_mix.wav"}.get(what, wd)
        if not target.exists():
            target = wd
        if sys.platform == "darwin":
            subprocess.run(["open", "-R", str(target)], check=False)
        else:
            subprocess.run(["xdg-open", str(target if target.is_dir() else target.parent)], check=False)
        return {"ok": True}

    # ------------------------------------------------------------------ lines and characters

    @app.get("/api/projects/{name}/lines")
    def get_lines(name: str):
        return workdir.lines(project(name))

    @app.patch("/api/projects/{name}/lines/{lid}")
    def patch_line(name: str, lid: str, body: LineEdit):
        edit.edit_line(idle(project(name)), lid, **body.model_dump())
        return {"ok": True}

    @app.post("/api/projects/{name}/lines/{lid}/checked")
    def post_checked(name: str, lid: str, body: dict):
        edit.set_checked(project(name), lid, bool(body.get("checked", True)))
        return {"ok": True}

    @app.post("/api/projects/{name}/lines")
    def post_line(name: str, body: NewLine):
        return {"id": edit.add_line(idle(project(name)), **body.model_dump())}

    @app.post("/api/projects/{name}/lines/{lid}/suggest")
    def post_suggest(name: str, lid: str, body: SuggestBody):
        return {"options": edit.suggest(project(name), lid, body.hint, body.fit)}

    @app.post("/api/projects/{name}/reading")
    def post_reading(name: str, body: dict):
        return {"reading": edit.make_reading(project(name), str(body.get("text", "")))}

    @app.patch("/api/projects/{name}/characters/{sid}")
    def patch_character(name: str, sid: str, body: CharacterEdit):
        return edit.edit_character(idle(project(name)), sid, **body.model_dump())

    @app.get("/api/projects/{name}/voices")
    def voices(name: str):
        wd = project(name)
        tts = L.get(workdir.languages(wd)["target"]).tts  # the voices the run cast from
        return gemini.voices(tts, wd / f"voices_{tts}.json")

    @app.post("/api/projects/{name}/voices/sample")
    def sample(name: str, body: SampleBody):
        p = edit.voice_sample(project(name), body.voice, body.text, body.style)
        return {"file": p.name}

    @app.post("/api/projects/{name}/lipsync/{chapter}/{job}")
    def lipsync(name: str, chapter: str, job: str, body: JobBody):
        wd = idle(project(name))
        if body.retry:
            edit.retry_lipsync(wd, f"{chapter}/{job}")
        elif body.on is not None:
            edit.set_lipsync(wd, f"{chapter}/{job}", body.on)
        return {"ok": True}

    @app.post("/api/projects/{name}/review")
    def review(name: str, body: ReviewBody):
        wd = project(name)
        if not (wd / "output/dubbed.mp4").exists():
            raise StepError("there is no dubbed video to review yet")
        cmd = ["review", wd, *(["--chapters", ",".join(map(str, body.chapters))] if body.chapters else [])]
        return runner.start(wd, "review", cmd, env={"GEMINI_USAGE_LOG": str(wd / "logs/gemini_usage.jsonl")})

    # ------------------------------------------------------------------ media

    def media(path: Path, mime: str) -> FileResponse:
        return FileResponse(path, media_type=mime, headers={"Cache-Control": "no-cache"})

    @app.get("/api/projects/{name}/video/{kind}")
    def video(name: str, kind: str):
        """source, dubbed or lipsync. The review screen plays the picture muted and the audio on its own."""
        wd = project(name)
        if kind == "source":
            info = workdir.video_info(wd)
            if not info:
                raise HTTPException(404, "not ingested yet")
            return media(inside(wd, Path(info["video"])), "video/mp4")
        path = {"dubbed": wd / "output/dubbed.mp4", "lipsync": wd / "output/dubbed_lipsync.mp4"}.get(kind)
        if path is None:
            raise HTTPException(404)
        return media(inside(wd, path), "video/mp4")

    @app.get("/api/projects/{name}/audio/{kind}")
    def audio(name: str, kind: str):
        wd = project(name)
        path = {"original": wd / "source/mix_48k.wav", "dub": wd / "output/dub_mix.wav",
                "speech": wd / "stems/speech.wav"}.get(kind)
        if path is None:
            raise HTTPException(404)
        return media(inside(wd, path), "audio/wav")

    @app.get("/api/projects/{name}/take/{lid}")
    def take(name: str, lid: str):
        wd = project(name)
        c, _, _, i = workdir.find_line(wd, lid)
        manifest = Path(c["dir"]) / "dub/manifest.json"
        entry = next((m for m in read_json(manifest) if m["i"] == i), None) if manifest.exists() else None
        if entry is None:
            raise HTTPException(404, "no take yet")
        path = Path(c["dir"]) / "dub" / Path(entry["path"]).name
        return media(inside(wd, path), "audio/wav")

    @app.get("/api/projects/{name}/casting/{chapter}/{file}")
    def casting(name: str, chapter: int, file: str):
        wd = project(name)
        if "/" in file or not file.endswith(".wav"):
            raise HTTPException(404)
        return media(inside(wd, wd / "chapters" / f"c{chapter:02d}" / "casting" / file), "audio/wav")

    @app.get("/api/projects/{name}/sample/{file}")
    def sample_file(name: str, file: str):
        wd = project(name)
        if "/" in file:
            raise HTTPException(404)
        return media(inside(wd, wd / "studio/samples" / file), "audio/wav")

    @app.get("/api/projects/{name}/job/{chapter}/{job}/{which}")
    def job_video(name: str, chapter: str, job: str, which: str):
        wd = project(name)
        if not re.fullmatch(r"c\d+", chapter) or not re.fullmatch(r"j\d+_[\w]+", job) or which not in ("in", "out"):
            raise HTTPException(404)
        d = wd / "chapters" / chapter / "lipsync"
        return media(inside(wd, d / (f"{job}.mp4" if which == "in" else f"{job}_out.mp4")), "video/mp4")

    clip_slots = threading.Semaphore(2)  # ffmpeg runs at once
    clip_locks: dict[str, threading.Lock] = {}

    @app.get("/api/projects/{name}/job/{chapter}/{job}/clip/{which}")
    def job_clip(name: str, chapter: str, job: str, which: str):
        """The piece of a lip-sync job (workdir._pieces: its lines whole, as far as the shot goes) cut from the source
        (with the original audio) or from the lip-synced video (with the dub): a square around the face, like the
        crop TBDub was given but without the other faces blurred, so the lines are seen as they will be watched.
        Made once for each version of the video and of the jobs, then kept in studio/clips."""
        wd = project(name)
        if not re.fullmatch(r"c\d+", chapter) or not re.fullmatch(r"j\d+_[\w]+", job) or which not in ("source", "final"):
            raise HTTPException(404)
        c = next((c for c in workdir.chapters_of(wd) if f"c{c['index']:02d}" == chapter), None)
        info = workdir.video_info(wd)
        if c is None or info is None:
            raise HTTPException(404)
        rows = workdir.job_states(wd, [c])
        row = next((r for r in rows if r["name"] == job), None)
        if row is None:
            raise HTTPException(404)
        members = {r["name"] for r in rows if r["piece"] == row["piece"]}
        spec = read_json(inside(wd, Path(c["dir"]) / "lipsync/jobs.json"))
        crops = [x for j in spec["jobs"] if j["name"] in members for x in j["crop"]]
        piece = row["piece"].split("/")[1]
        video = inside(wd, Path(info["video"]) if which == "source" else wd / "output/dubbed_lipsync.mp4")
        out = wd / "studio/clips" / f"{chapter}_{piece}_{which}_{int(video.stat().st_mtime)}_{row['planned']}.mp4"
        if not out.exists():
            with clip_locks.setdefault(str(out), threading.Lock()), clip_slots:
                if not out.exists():
                    out.parent.mkdir(parents=True, exist_ok=True)
                    for old in out.parent.glob(f"{chapter}_*_{which}_*.mp4"):
                        if ".partial" in old.name:  # another piece's clip being made right now
                            continue
                        if old.name.startswith(f"{chapter}_{piece}_") or not old.name.endswith(f"_{row['planned']}.mp4"):
                            old.unlink(missing_ok=True)
                    # the crop's centre and size over the piece's jobs, held still: the middle of where it went,
                    # and its largest size, inside the picture
                    W, H = int(info["width"]), int(info["height"])
                    xs, ys, ss = zip(*crops)
                    s = int(min(max(ss), W, H)) // 2 * 2
                    x = int(min(max(0, float(np.median(xs)) - s / 2), W - s)) // 2 * 2
                    y = int(min(max(0, float(np.median(ys)) - s / 2), H - s)) // 2 * 2
                    fps = spec["fps"]
                    tmp = partial(out)
                    # half a frame early: rounded up, the start would fall after the first frame's time and lose it
                    start = max(0.0, row["piece_start"] - 0.5 / fps)
                    ffmpeg("-ss", f"{start:.3f}", "-i", video, "-t", f"{row['piece_end'] - row['piece_start']:.3f}",
                           "-map", "0:v:0", "-map", "0:a:0?", "-vf", f"crop={s}:{s}:{x}:{y},scale=384:384:flags=lanczos",
                           "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                           "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", tmp)
                    os.replace(tmp, out)
        return media(out, "video/mp4")

    @app.get("/api/projects/{name}/peaks/{kind}")
    def peaks(name: str, kind: str):
        """The loudest sample of every 10 ms, 0-255 on a dB scale from -60 dBFS, for drawing waveforms."""
        wd = project(name)
        src = {"original": wd / "source/mix_48k.wav", "dub": wd / "output/dub_mix.wav"}.get(kind)
        if src is None or not src.exists():
            raise HTTPException(404, "not made yet")
        cache = wd / "studio" / f"peaks_{kind}.bin"
        if not cache.exists() or cache.stat().st_mtime < src.stat().st_mtime:
            cache.parent.mkdir(parents=True, exist_ok=True)
            info = sf.info(src)
            hop = int(info.samplerate / PEAKS_PER_SEC)
            out = []
            for block in sf.blocks(src, blocksize=hop * PEAKS_PER_SEC * 30, dtype="float32", always_2d=True):
                n = len(block) // hop
                if n == 0:
                    continue
                peak = np.abs(block[:n * hop]).max(axis=1).reshape(n, hop).max(axis=1)
                db = 20 * np.log10(np.maximum(peak, 1e-6))
                out.append(np.clip((db + 60) / 60 * 255, 0, 255).astype(np.uint8))
            tmp = cache.with_suffix(".partial")
            tmp.write_bytes(np.concatenate(out).tobytes() if out else b"")
            os.replace(tmp, cache)
        return Response(cache.read_bytes(), media_type="application/octet-stream",
                        headers={"X-Peaks-Per-Second": str(PEAKS_PER_SEC), "Cache-Control": "no-cache"})

    @app.get("/api/projects/{name}/poster")
    def poster(name: str):
        wd = project(name)
        out = wd / "studio/poster.jpg"
        if not out.exists():
            info = workdir.video_info(wd)
            if not info or not Path(info["video"]).exists():
                raise HTTPException(404)
            out.parent.mkdir(parents=True, exist_ok=True)
            t = min(info["duration"] * 0.3, 120.0)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", info["video"], "-frames:v", "1",
                            "-vf", "scale=640:-2", "-q:v", "4", str(out)], check=False)
            if not out.exists():
                raise HTTPException(404)
        return FileResponse(out, media_type="image/jpeg")

    @app.get("/api/projects/{name}/face/{sid}")
    def face(name: str, sid: str):
        wd = project(name)
        out = wd / "studio/faces" / f"{sid}.jpg"
        # made again once the lines are given to other people or the people are tracked again
        made = out.stat().st_mtime if out.exists() else 0.0
        if any(f.stat().st_mtime > made for c in workdir.chapters_of(wd)
               for f in (Path(c["dir"]) / "vision/assignments.json", Path(c["dir"]) / "vision/tracks.json")
               if f.exists()):
            out.unlink(missing_ok=True)
            if not face_image(wd, sid, out):
                raise HTTPException(404, "no face found")
        elif not made:
            raise HTTPException(404, "no face found")
        return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})

    @app.get("/api/projects/{name}/subtitles.srt")
    def subtitles(name: str, original: bool = False):
        data = workdir.lines(project(name))
        out = []
        for r in data["lines"]:
            if r["mute"]:
                continue
            text = r["transcript"] if original or r["original"] else (r["take"] or {}).get("text") or r["dub"]
            # the original words are on screen while they are said; a dub line while its take plays
            end = r["end"] if original or r["original"] else \
                r["start"] + ((r["take"] or {}).get("final_dur") or (r["end"] - r["start"]))
            text = re.sub(r"<[^>]+>", "", text).strip()
            if text:
                out.append(f"{len(out) + 1}\n{srt_time(r['start'])} --> {srt_time(max(end, r['start'] + 0.5))}\n"
                           f"{text}\n")
        file = f"{name}{'_original' if original else ''}.srt"
        plain = re.sub(r"[^A-Za-z0-9._-]+", "_", file)  # for browsers that do not read filename*
        return PlainTextResponse("\n".join(out), media_type="application/x-subrip", headers={
            "Content-Disposition": f"attachment; filename=\"{plain}\"; "
                                   f"filename*=UTF-8''{urllib.parse.quote(file, safe='')}"})

    # ------------------------------------------------------------------ the browser app

    @app.get("/{path:path}")
    def web(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        f = (WEB / path).resolve()
        if path and f.is_file() and WEB.resolve() in f.parents:
            return FileResponse(f, headers={"Cache-Control": "max-age=31536000, immutable"}
                                if "/assets/" in f"/{path}" else None)
        if not (WEB / "index.html").exists():
            return PlainTextResponse("The studio app is not built: run `npm install && npm run build` in studio/.",
                                     status_code=503)
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    return app


def changed(wd: Path) -> float:
    """When the dub last changed: the newest entry at the top of its work directory, leaving out the studio's own
    files (posters, peaks, checked lines), which change when the project is only looked at."""
    times = []
    for e in wd.iterdir():
        if e.name == "studio" or e.name.startswith("."):
            continue
        try:
            times.append(e.stat().st_mtime)
        except OSError:  # a link to a file that is gone
            continue
    return max(times, default=wd.stat().st_mtime)


def srt_time(t: float) -> str:
    ms = round(t * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def face_image(wd: Path, sid: str, out: Path) -> bool:
    """A still of a character's face: the largest frontal face of its track in the lines it was seen saying."""
    best = None
    for c in workdir.chapters_of(wd):
        d = Path(c["dir"])
        a, t = d / "vision/assignments.json", d / "vision/tracks.json"
        if not (a.exists() and t.exists()):
            continue
        spans = [x for x in read_json(a) if x.get("speaker_id") == sid and x.get("track")]
        if not spans:
            continue
        tracks = read_json(t)
        frames = tracks["frames"]
        for x in spans:
            for f in range(x["f0"], min(x["f1"] + 1, len(frames))):
                for p in frames[f]["persons"]:
                    if p["id"] != x["track"] or not p.get("face"):
                        continue
                    b = p["face"]["box"]
                    yaw = abs(p["face"].get("yaw") or 0)
                    score = (b[2] - b[0]) * (b[3] - b[1]) * (1.0 if yaw < 25 else 0.3) * \
                        (1.5 if x.get("speaker_visible") else 1.0)
                    if best is None or score > best[0]:
                        best = (score, d / "source/video.mp4", f / tracks["fps"], b, tracks["width"], tracks["height"])
        if best and best[0] > 120 * 120:
            break
    if best is None:
        return False
    _, video, t, b, W, H = best
    size = max(b[2] - b[0], b[3] - b[1]) * 1.9
    size = min(size, W, H)
    x = min(max((b[0] + b[2]) / 2 - size / 2, 0), W - size)
    y = min(max((b[1] + b[3]) / 2 - size / 2 - 0.08 * size, 0), H - size)
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1", "-vf",
                    f"crop={int(size)}:{int(size)}:{int(x)}:{int(y)},scale=256:256", "-q:v", "3", str(out)],
                   check=False)
    return out.exists()


def _newest(paths) -> float:
    return max((p.stat().st_mtime for p in paths if p.is_file()), default=0.0)


def ensure_built() -> None:
    """Build the browser app from the repository's studio/ when it has not been built, or when its source changed
    since (after a pull, say). Needs Node.js; without it a built app is served as it is."""
    if not (SOURCE / "package.json").exists():
        return
    index = WEB / "index.html"
    lock = SOURCE / "package-lock.json"
    source = [*(SOURCE / "src").rglob("*"), *(SOURCE / "public").rglob("*"),
              *(SOURCE / n for n in ("index.html", "package.json", "vite.config.ts", "tsconfig.app.json")), lock]
    built = index.stat().st_mtime if index.exists() else 0.0
    if built >= _newest(source):
        return
    npm = shutil.which("npm")
    if not npm:
        if not built:
            print("The studio app is not built and npm is not installed; install Node.js 22.22 or later, or run "
                  "`npm install && npm run build` in studio/.", flush=True)
        return
    print("building the studio app...", flush=True)
    if _newest([lock]) > _newest([SOURCE / "node_modules/.package-lock.json"]):
        subprocess.run([npm, "install", "--no-audit", "--no-fund"], cwd=SOURCE, check=True)
    subprocess.run([npm, "run", "build"], cwd=SOURCE, check=True)


def serve(root: Path, host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    import uvicorn

    root = Path(root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    ensure_built()
    url = f"http://{host}:{port}/"
    print(f"hukikae studio: {url} (work directories in {root})", flush=True)
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    uvicorn.run(create_app(root, host), host=host, port=port, log_level="warning")
