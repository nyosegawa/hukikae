"""Paste the lip-synced face crops back into the original video and add the dub audio.

- Crops are 25 fps, so each original frame takes the crop frame nearest in time.
- Only a feathered ellipse slightly larger than the face is blended, and never the other faces the crop blurred:
  their boxes (from the chapter's vision/tracks.json, as lipsync.blurred_boxes gives them), widened for movement
  between frames, keep the original pixels exactly.
- Where a job starts or ends inside a shot, it fades in or out over RAMP frames.
- The video is read once from the start; a job's output is opened when its first frame comes and read along,
  so memory holds one frame per active job however long the video is.

    python -m hukikae.paste <video.mp4> <jobs.json | jobs_dir[@<frame_offset>][,...]> <audio.wav> <out.mp4>
                            [--picture p.mp4] [--debug]
The jobs are a JSON file, [{"dir": jobs_dir, "offset": frame_offset}], or (for folders without a comma in their
path) the folders separated by commas. Later jobs_dirs are drawn on top. The offset is the first frame of a
chapter in the original video. --picture
keeps the pasted video without audio, so a changed dub needs only a new mux (util.mux), not a new paste.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

import numpy as np

from .lipsync import blurred_boxes, is_off, off_spans, source_frames, synced
from .util import FrameWriter, frames, mux, probe_video, read_json

RAMP = 5
MASK_SCALE = 1.35
BLUR_MARGIN = 0.12   # of a blurred face's width, at least 6 px: kept out beyond the box, for movement and resampling


class JobOutput:
    """Frames of one job's lip-sync output, read forward on demand."""

    def __init__(self, job: dict, path: Path, spec: dict, offset: int, layer: int,
                 tracks: list[dict] | None = None):
        self.job, self.path, self.layer = job, path, layer
        self.fps, self.out_fps, self.out_size = spec["fps"], spec["out_fps"], spec["out_size"]
        self.f0, self.f1 = job["f0"] + offset, job["f1"] + offset
        self.cap, self.j_read, self.frame = None, -1, None
        # the chapter's tracked frames, for the faces the crop blurred; the source frame of each crop frame
        self.tracks, self.src = tracks, source_frames(job, self.fps)

    def frame_at(self, k: int):
        import cv2

        if self.cap is None:
            self.cap = cv2.VideoCapture(str(self.path))
        j = int(round(k * self.out_fps / self.fps))
        while self.j_read < j:
            ok, img = self.cap.read()
            if not ok:  # a slightly short output keeps its last frame
                break
            self.frame, self.j_read = img, self.j_read + 1
        return self.frame

    def close(self) -> None:
        if self.cap is not None:
            self.cap.release()
            self.cap = None


def job_dirs(spec_arg: str) -> list[tuple[str, int]]:
    """The folders of jobs and their frame offsets: from a JSON file, or from 'dir@offset,dir,...'."""
    if spec_arg.endswith(".json") and Path(spec_arg).is_file():
        return [(x["dir"], int(x.get("offset") or 0)) for x in read_json(Path(spec_arg))]
    out = []
    for item in spec_arg.split(","):
        d, at, off = item.rpartition("@")  # the last @, since a folder's name may have one
        out.append((d, int(off)) if at and off.isdigit() else (item, 0))
    return out


def load_jobs(spec_arg: str) -> tuple[list[JobOutput], list[str]]:
    """Job outputs sorted by first frame, and the jobs without a current output."""
    outs, missing = [], []
    for layer, (d, off) in enumerate(job_dirs(spec_arg)):
        spec, spans = read_json(Path(d) / "jobs.json"), off_spans(Path(d))
        if spec["jobs"] and not (Path(d).parent / "vision/tracks.json").exists():
            raise FileNotFoundError(f"{Path(d).parent / 'vision/tracks.json'} is needed to keep blurred faces out")
        tracks = read_json(Path(d).parent / "vision/tracks.json")["frames"] if spec["jobs"] else []
        for job in spec["jobs"]:
            if is_off(job, spans):  # keeps the original footage
                continue
            if synced(Path(d), job["name"]):
                outs.append(JobOutput(job, Path(d) / f"{job['name']}_out.mp4", spec, off, layer, tracks))
            else:
                missing.append(f"{d}/{job['name']}")
    return sorted(outs, key=lambda o: o.f0), missing


def blurred_area(out: JobOutput, k: int, region: tuple[int, int, int, int], size: tuple[int, int]) -> np.ndarray | None:
    """Over the region, 1 where the crop had another face blurred and 0 elsewhere, fading to 0 just outside; None
    when no blurred face reaches the region. The faces are those of the source frame the crop frame was made from
    and of the frames on either side of frame k, each widened by BLUR_MARGIN, and the inside is exactly 1, so not
    one blurred pixel is blended back."""
    import cv2

    if out.tracks is None:
        return None
    job, (rx0, ry0, rx1, ry1), (W, H) = out.job, region, size
    j = min(len(out.src) - 1, int(round(k * out.out_fps / out.fps)))
    near = {out.src[j]} | {job["f0"] + k + d for d in (-1, 0, 1)}
    boxes = [b for f in sorted(near) if 0 <= f < len(out.tracks) and job["f0"] <= f < job["f1"]
             for b in blurred_boxes(out.tracks[f]["persons"], job, f - job["f0"], W, H)]
    hard = np.zeros((ry1 - ry0, rx1 - rx0), np.float32)
    soft = np.zeros_like(hard)
    feather = 0.0
    for x1, y1, x2, y2 in boxes:
        m = max(6, int(BLUR_MARGIN * (x2 - x1)))
        feather = max(feather, m / 2)
        for arr, grow in ((hard, m), (soft, 2 * m)):
            a0, b0 = max(0, x1 - grow - rx0), max(0, y1 - grow - ry0)
            a1, b1 = min(rx1 - rx0, x2 + grow - rx0), min(ry1 - ry0, y2 + grow - ry0)
            if a1 > a0 and b1 > b0:
                arr[b0:b1, a0:a1] = 1.0
    if not soft.any():
        return None
    return np.maximum(hard, cv2.GaussianBlur(soft, (0, 0), feather))


def blend(img: np.ndarray, out: JobOutput, k: int, debug: bool = False) -> None:
    """Blend frame k of the job into img in place, around the face only."""
    import cv2

    job, (H, W) = out.job, img.shape[:2]
    n = out.f1 - out.f0
    alpha = 1.0
    if job["ramp_in"]:
        alpha = min(alpha, (k + 1) / (RAMP + 1))
    if job["ramp_out"]:
        alpha = min(alpha, (n - k) / (RAMP + 1))
    crop = out.frame_at(k)
    if crop is None:
        return

    x1, y1, x2, y2 = job["faces"][k]["box"]
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2 + 0.05 * (y2 - y1)
    ax, ay = (x2 - x1) / 2 * MASK_SCALE, (y2 - y1) / 2 * MASK_SCALE
    sigma = max(2.0, 0.12 * (x2 - x1))
    rx0, ry0 = max(0, int(cx - ax - 3 * sigma)), max(0, int(cy - ay - 3 * sigma))
    rx1, ry1 = min(W, int(cx + ax + 3 * sigma) + 1), min(H, int(cy + ay + 3 * sigma) + 1)
    if rx1 <= rx0 or ry1 <= ry0:
        return

    x, y, sz = job["crop"][k]
    s = sz / out.out_size
    Minv = np.array([[s, 0, x - sz / 2 - rx0], [0, s, y - sz / 2 - ry0]])
    back = cv2.warpAffine(crop, Minv, (rx1 - rx0, ry1 - ry0), flags=cv2.INTER_CUBIC,
                          borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    mask = np.zeros((ry1 - ry0, rx1 - rx0), np.float32)
    cv2.ellipse(mask, (int(round(cx - rx0)), int(round(cy - ry0))), (int(ax), int(ay)), 0, 0, 360, 1.0, -1)
    mask = cv2.GaussianBlur(mask, (0, 0), sigma)
    away = blurred_area(out, k, (rx0, ry0, rx1, ry1), (W, H))
    if away is not None:
        mask *= 1.0 - away
    mask = mask[..., None] * alpha
    roi = img[ry0:ry1, rx0:rx1].astype(np.float32)
    img[ry0:ry1, rx0:rx1] = (back * mask + roi * (1 - mask) + 0.5).astype(np.uint8)
    if debug:
        cv2.ellipse(img, (int(cx), int(cy)), (int(ax), int(ay)), 0, 0, 360, (0, 255, 255), 1)
        cv2.putText(img, job["name"], (int(x1), int(y1) - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)


def paste(video: Path, spec_arg: str, audio: Path, out_path: Path, debug: bool = False,
          picture: Path | None = None) -> list[str]:
    info = probe_video(video)
    pending, missing = load_jobs(spec_arg)
    if pending and abs(pending[0].fps - info.fps) > 1e-3:
        raise ValueError(f"frame rate of the jobs ({pending[0].fps}) differs from the video ({info.fps})")
    tmp = out_path.with_suffix(".video.mp4")
    active, nxt = [], 0
    with FrameWriter(tmp, info.width, info.height, info.rate, crf=16, preset="medium") as writer:
        for fi, img in frames(video):
            while nxt < len(pending) and pending[nxt].f0 <= fi:
                active.append(pending[nxt])
                nxt += 1
            active.sort(key=lambda o: o.layer)
            for out in active:
                if out.f0 <= fi < out.f1:
                    blend(img, out, fi - out.f0, debug)
            for out in [o for o in active if o.f1 <= fi + 1]:
                out.close()
                active.remove(out)
            writer.write(img)
            if fi % 2400 == 0:
                print(f"frame {fi}/{info.n_frames}", flush=True)
    for out in active:
        out.close()
    mux(tmp, audio, out_path)
    if picture:
        os.replace(tmp, picture)
    else:
        tmp.unlink()
    return missing


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("video", type=Path)
    ap.add_argument("jobs", help="a JSON file of [{dir, offset}], or jobs_dir[@frame_offset][,...]")
    ap.add_argument("audio", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--picture", type=Path, help="keep the pasted video, without audio, here")
    args = ap.parse_args(argv)
    missing = paste(args.video, args.jobs, args.audio, args.out, args.debug, args.picture)
    if missing:
        print(f"{len(missing)} jobs had no current output and keep the original footage: {', '.join(missing)}")
    print("wrote", args.out)


if __name__ == "__main__":
    main()
