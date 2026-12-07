"""Split a long video into chapters at points where nobody speaks.

A chapter ends about every target seconds at a shot boundary with no speech within CUT_MARGIN; when there is
none, at the middle of a pause, and only as a last resort at the target time. No line ever spans two chapters.
Chapter videos keep the frame indices of the original, so results map back by adding the first frame.
"""
from __future__ import annotations

import os
from pathlib import Path

import soundfile as sf

from .util import FrameWriter, ffmpeg, frames, mux, partial

CUT_MARGIN = 0.6
LO, HI = 0.6, 1.6        # chapter length limits, as fractions of the target
PROXY_HEIGHT = 540


def speech_gaps(speech: list[list[float]], duration: float) -> list[tuple[float, float]]:
    """Pauses of at least 2 * CUT_MARGIN between speech segments, including before the first and after the last."""
    gaps, prev = [], 0.0
    for s, e in sorted(speech):
        if s - prev >= 2 * CUT_MARGIN:
            gaps.append((prev, s))
        prev = max(prev, e)
    if duration - prev >= 2 * CUT_MARGIN:
        gaps.append((prev, duration))
    return gaps


def plan_chapters(segments: list[dict], shot_starts: list[int], fps: float, n_frames: int,
                  target: float) -> list[dict]:
    """Chapters as {index, f0, f1, t0, t1, cut}; cut says how the chapter's start was chosen."""
    duration = n_frames / fps
    speech = [[s["start"], s["end"]] for s in segments]

    def free(t):
        return all(e < t - CUT_MARGIN or s > t + CUT_MARGIN for s, e in speech)

    shot_cuts = [s / fps for s in shot_starts if s > 0]
    gaps = speech_gaps(speech, duration)
    cuts, cur = [], 0.0
    while duration - cur > target * HI:
        # the chapter after the cut is not shorter than LO either (a cut in the silence after the last line made a
        # chapter of a second, or one without speech)
        lo, hi, want = cur + target * LO, min(cur + target * HI, duration - target * LO), cur + target
        cands = [t for t in shot_cuts if lo <= t <= hi and free(t)]
        if cands:
            t, why = min(cands, key=lambda t: abs(t - want)), "shot"
        else:
            mids = [((a + b) / 2, b - a) for a, b in gaps if lo <= (a + b) / 2 <= hi]
            if mids:
                t, why = min([m for m in mids if m[1] >= 1.5] or mids, key=lambda m: abs(m[0] - want))[0], "pause"
            else:
                t, why = want, "forced"
        cuts.append((t, why))
        cur = t
    bounds = [0, *(int(round(t * fps)) for t, _ in cuts), n_frames]
    whys = ["start", *(w for _, w in cuts)]
    return [{"index": i, "f0": a, "f1": b, "t0": a / fps, "t1": b / fps, "cut": w}
            for i, (a, b, w) in enumerate(zip(bounds, bounds[1:], whys))]


def chapter_segments(chapter: dict, segments: list[dict]) -> list[dict]:
    """The segments that start in the chapter, with times relative to its start."""
    return [{"start": round(s["start"] - chapter["t0"], 3), "end": round(s["end"] - chapter["t0"], 3),
             "text": s["text"]} for s in segments if chapter["t0"] <= s["start"] < chapter["t1"]]


def cut_chapters(video: Path, audio: Path, chapters: list[dict], rate: str, width: int, height: int) -> None:
    """Write <dir>/source/{video,proxy}.mp4 for every chapter that lacks them, reading the video once.

    video.mp4 has the same frames as the original (re-encoded at high quality) and the original audio;
    proxy.mp4 is a small copy for Gemini.
    """
    todo = [c for c in chapters if not (Path(c["dir"]) / "source/proxy.mp4").exists()]
    if not todo:
        return
    for c in todo:
        (Path(c["dir"]) / "source").mkdir(parents=True, exist_ok=True)
    if len(chapters) == 1:
        src = Path(chapters[0]["dir"]) / "source/video.mp4"
        src.unlink(missing_ok=True)
        src.symlink_to(Path(video).resolve())
    else:
        wanted = {c["index"] for c in todo}
        writer, cur = None, None
        for fi, img in frames(video):
            c = next((c for c in chapters if c["f0"] <= fi < c["f1"]), chapters[-1])
            if c is not cur:
                if writer:
                    writer.close()
                writer, cur = None, c
                if c["index"] in wanted:
                    writer = FrameWriter(Path(c["dir"]) / "source/video_only.mp4", width, height, rate)
            if writer:
                writer.write(img)
        if writer:
            writer.close()
        with sf.SoundFile(audio) as mix:
            for c in todo:
                d = Path(c["dir"]) / "source"
                a, b = int(round(c["t0"] * mix.samplerate)), int(round(c["t1"] * mix.samplerate))
                mix.seek(a)
                sf.write(d / "audio.wav", mix.read(b - a, dtype="float32", always_2d=True), mix.samplerate)
                mux(d / "video_only.mp4", d / "audio.wav", d / "video.mp4")
                (d / "video_only.mp4").unlink()
                (d / "audio.wav").unlink()
    for c in todo:  # proxy.mp4 is written last, so its presence means the chapter is complete
        d = Path(c["dir"]) / "source"
        ffmpeg("-i", d / "video.mp4", "-vf", f"scale=-2:'min({PROXY_HEIGHT},ih)'", "-c:v", "libx264", "-crf", 26,
               "-preset", "veryfast", "-c:a", "aac", "-b:a", "96k", partial(d / "proxy.mp4"))
        os.replace(partial(d / "proxy.mp4"), d / "proxy.mp4")
