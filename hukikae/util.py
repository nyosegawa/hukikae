"""Shared helpers: subprocesses, JSON files, ffmpeg and video I/O."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path


class StepError(RuntimeError):
    pass


def run(cmd, log: Path | None = None, env: dict | None = None, cwd: Path | None = None) -> float:
    """Run a command, optionally logging its output, and return the elapsed seconds."""
    cmd = [str(c) for c in cmd]
    t0 = time.time()
    if log is None:
        r = subprocess.run(cmd, env=env, cwd=cwd)
    else:
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "w") as f:
            r = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, env=env, cwd=cwd)
    if r.returncode != 0:
        tail = "\n".join(log.read_text(errors="replace").splitlines()[-15:]) if log else ""
        raise StepError(f"exit {r.returncode}: {' '.join(cmd)}\n{tail}")
    return time.time() - t0


def ffmpeg(*args) -> None:
    run(["ffmpeg", "-v", "error", "-y", *args])


def write_json(path: Path, obj, indent: int | None = 1) -> None:
    """Write JSON atomically so an interrupted run never leaves a truncated file behind. Each writer has its own
    temporary file, so two writing at once (two edits in the studio) cannot mix theirs."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(obj, ensure_ascii=False, indent=indent, default=float))
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def read_json(path: Path):
    return json.loads(Path(path).read_text())


_shared: dict[str, tuple[tuple[int, int], object]] = {}


def read_json_shared(path: Path):
    """read_json for a large file that is only read, and read on every poll of the studio (a chapter's jobs.json):
    parsed again only once the file has changed. The object is shared between callers, so it must not be changed."""
    st = Path(path).stat()
    hit = _shared.get(str(path))
    if hit is None or hit[0] != (st.st_size, st.st_mtime_ns):
        if len(_shared) > 1000:
            _shared.clear()
        hit = _shared[str(path)] = ((st.st_size, st.st_mtime_ns), read_json(path))
    return hit[1]


def read_takes(manifest: Path) -> list[dict]:
    """A chapter's dub/manifest.json, each take's path pointing at the file next to the manifest. The manifest stores
    absolute paths, which go wrong once the work directory is moved or copied."""
    manifest = Path(manifest)
    return [{**m, "path": str(manifest.parent / Path(m["path"]).name)} for m in read_json(manifest)]


def stale(output: Path, *inputs: Path) -> bool:
    """True when the output is missing or older than one of the inputs that exist."""
    if not output.exists():
        return True
    made = output.stat().st_mtime
    return any(p.exists() and p.stat().st_mtime > made for p in inputs)


@dataclass
class VideoInfo:
    width: int
    height: int
    rate: str          # exact frame rate as "num/den", e.g. "24000/1001"
    avg_rate: str
    n_frames: int
    duration: float
    rotation: int

    @property
    def fps(self) -> float:
        return float(Fraction(self.rate))

    @property
    def variable_rate(self) -> bool:
        """The frames do not come at the nominal rate: counted at it, they would drift more than two frames from
        their times by the end of the video (a long video drifts by seconds at a rate off by a fraction of a
        percent). Rates that differ only in rounding, 2997/100 against 30000/1001, are the same rate."""
        r, avg = Fraction(self.rate), Fraction(self.avg_rate)
        if avg == 0:
            return False
        off = abs(float(r / avg) - 1)
        return off > 0.001 and off * self.n_frames > 2

    def needs_normalizing(self) -> bool:
        """Frame indices, sizes and yuv420p encoding all assume constant rate, even sizes and no rotation."""
        return self.variable_rate or self.rotation % 360 != 0 or self.width % 2 or self.height % 2


def probe_video(path: Path) -> VideoInfo:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
         "stream=width,height,r_frame_rate,avg_frame_rate,nb_read_packets:stream_side_data=rotation"
         ":stream_tags=rotate:format=duration", "-of", "json", str(path)],
        capture_output=True, text=True, check=True).stdout
    d = json.loads(out)
    s = d["streams"][0]
    rotation = next((int(sd["rotation"]) for sd in s.get("side_data_list", []) if "rotation" in sd),
                    int(s.get("tags", {}).get("rotate", 0)))
    avg = s.get("avg_frame_rate")
    return VideoInfo(width=int(s["width"]), height=int(s["height"]), rate=s["r_frame_rate"],
                     avg_rate=avg if avg and avg != "0/0" else s["r_frame_rate"], n_frames=int(s["nb_read_packets"]),
                     duration=float(d["format"]["duration"]), rotation=rotation)


def normalize_video(src: Path, dst: Path, info: VideoInfo) -> None:
    """Re-encode to constant frame rate, upright and even-sized, keeping the audio."""
    rate = Fraction(info.avg_rate).limit_denominator(1001)
    ffmpeg("-i", src, "-vf", f"fps={rate},scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-crf", 14,
           "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", partial(dst))
    os.replace(partial(dst), dst)


def first_frame(path: Path) -> float:
    """Seconds from the start of the file's earliest stream to its first video frame, on ffmpeg's output clock."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=start_time:format=start_time", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    d = json.loads(out)

    def num(x) -> float:
        try:
            return float(x)
        except (TypeError, ValueError):  # "N/A", or no such stream
            return 0.0
    streams = d.get("streams") or [{}]
    return max(0.0, num(streams[0].get("start_time")) - num(d.get("format", {}).get("start_time")))


def extract_audio(video: Path, wav: Path, sr: int = 48000, channels: int = 2) -> None:
    """The audio on the picture's clock, since the dub is laid against frame times: sample 0 is at the first
    frame. A stream that starts after the picture is padded with silence, one that starts before it is cut, and a
    gap in the stream is filled, so the audio does not slide against the picture."""
    wav.parent.mkdir(parents=True, exist_ok=True)
    first = round(first_frame(video) * sr)
    ffmpeg("-i", video, "-vn", "-af", f"aresample={sr}:async=1:first_pts={first}", "-ac", channels, "-ar", sr,
           partial(wav))
    os.replace(partial(wav), wav)


def partial(path: Path) -> Path:
    """A sibling path to write to before renaming into place, keeping the suffix for ffmpeg."""
    path = Path(path)
    return path.with_name(f"{path.stem}.partial{path.suffix}")


def mux(video: Path, audio: Path, out: Path, bitrate: str = "192k") -> None:
    """Take the video stream from one file and encode the audio from another, without re-encoding video."""
    tmp = partial(out)
    ffmpeg("-i", video, "-i", audio, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
           "-b:a", bitrate, "-shortest", tmp)
    os.replace(tmp, out)


class FrameWriter:
    """Encode BGR frames piped from Python with libx264."""

    def __init__(self, path: Path, width: int, height: int, rate: str, crf: int = 14, preset: str = "veryfast"):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.proc = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}",
             "-r", rate, "-i", "-", "-c:v", "libx264", "-crf", str(crf), "-preset", preset, "-pix_fmt", "yuv420p",
             str(path)], stdin=subprocess.PIPE)

    def write(self, frame) -> None:
        self.proc.stdin.write(frame.tobytes())

    def close(self) -> None:
        self.proc.stdin.close()
        if self.proc.wait() != 0:
            raise StepError(f"ffmpeg exited with {self.proc.returncode}")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def frames(video: Path):
    """Yield (index, BGR frame) for every decodable frame, in order."""
    import cv2

    cap = cv2.VideoCapture(str(video))
    try:
        i = 0
        while True:
            ok, img = cap.read()
            if not ok:
                return
            yield i, img
            i += 1
    finally:
        cap.release()


_log_file: Path | None = None


def log_to(path: Path | None) -> None:
    """Also append every log line to this file (the pipeline's logs/pipeline.log, which the studio shows)."""
    global _log_file
    _log_file = path
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)


def log(msg: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    if _log_file:
        with open(_log_file, "a") as f:
            f.write(line + "\n")
