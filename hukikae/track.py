"""Track people through the video and record where each face is and which way it points.

1. Split the video into shots with PySceneDetect (detect_cuts).
2. Detect people with D-FINE and track them within each shot with ByteTrack, so a person who turns away keeps
   the same id.
3. Look for a face in the head region of each person with MediaPipe and compute yaw and pitch from its
   landmarks. TBDub preprocesses with the same landmarker, so a face with landmarks here is usable there.

    python -m hukikae.track <video.mp4> <out_dir> [--device cuda|mps|cpu] [--landmarker face_landmarker.task]
Output: <out_dir>/tracks.json
"""
from __future__ import annotations

import argparse
import bisect
import hashlib
import math
import os
import time
import urllib.request
from pathlib import Path

import numpy as np

from .util import probe_video, read_json, stale, write_json

CUTS = 2         # how detect_cuts finds cuts; shots split at cuts found another way are split again (split_shots)
DETECTOR = "ustc-community/dfine-small-coco"
PERSON_THRESH = 0.4
BATCH = 8
HEAD_CROP = 384
FACE_CROP = 256
LANDMARKER_URL = ("https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/"
                  "face_landmarker.task")
LANDMARKER_SHA256 = "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"


def cache_dir() -> Path:
    return Path(os.environ.get("HUKIKAE_CACHE", Path.home() / ".cache" / "hukikae"))


def landmarker_path() -> Path:
    """The MediaPipe face landmarker, downloaded once and checked against its known hash."""
    path = cache_dir() / "face_landmarker.task"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        data = urllib.request.urlopen(LANDMARKER_URL, timeout=120).read()
        if hashlib.sha256(data).hexdigest() != LANDMARKER_SHA256:
            raise RuntimeError(f"unexpected sha256 for {LANDMARKER_URL}")
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
    return path


def head_region(box, W: int, H: int) -> list[float]:
    """A square at the top of the person box: head and shoulders for a full body, nearly all of a close-up."""
    x1, y1, x2, y2 = (float(v) for v in box)
    w, h = x2 - x1, y2 - y1
    side = min(max(w, 0.45 * h), h) * 1.1
    cx, top = (x1 + x2) / 2, y1 - 0.05 * side
    return [max(0, cx - side / 2), max(0, top), min(W, cx + side / 2), min(H, top + side)]


def euler_from_matrix(m) -> tuple[float, float, float]:
    """Yaw, pitch and roll in degrees from MediaPipe's facial transformation matrix."""
    r = np.asarray(m)[:3, :3]
    yaw = math.degrees(math.atan2(r[0, 2], r[2, 2]))
    pitch = math.degrees(math.atan2(-r[1, 2], math.hypot(r[0, 2], r[2, 2])))
    roll = math.degrees(math.atan2(r[1, 0], r[1, 1]))
    return yaw, pitch, roll


class FaceFinder:
    def __init__(self, landmarker: Path):
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions
        from mediapipe.tasks.python import vision as mpv

        self.mp = mp
        self.det = mp.solutions.face_detection.FaceDetection(model_selection=1, min_detection_confidence=0.5)
        opts = mpv.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=str(landmarker)), num_faces=1,
                                         output_facial_transformation_matrixes=True)
        self.lm = mpv.FaceLandmarker.create_from_options(opts)

    def find(self, rgb: np.ndarray, region) -> dict | None:
        """The most confident face in region, with landmarks and pose when the landmarker finds them."""
        import cv2

        x1, y1, x2, y2 = (int(round(v)) for v in region)
        if x2 - x1 < 8 or y2 - y1 < 8:
            return None
        crop = rgb[y1:y2, x1:x2]
        sc = HEAD_CROP / max(crop.shape[:2])
        crop = cv2.resize(crop, (max(1, int(crop.shape[1] * sc)), max(1, int(crop.shape[0] * sc))))
        res = self.det.process(crop)
        if not res.detections:
            return None
        d = max(res.detections, key=lambda d: d.score[0])
        rb = d.location_data.relative_bounding_box
        ch, cw = crop.shape[:2]
        fx1, fy1 = x1 + rb.xmin * cw / sc, y1 + rb.ymin * ch / sc
        fx2, fy2 = fx1 + rb.width * cw / sc, fy1 + rb.height * ch / sc
        face = {"box": [fx1, fy1, fx2, fy2], "score": round(float(d.score[0]), 2), "landmarks": False,
                "yaw": None, "pitch": None, "roll": None}

        side = max(fx2 - fx1, fy2 - fy1) * 2.0
        s = FACE_CROP / side
        M = np.array([[s, 0, FACE_CROP / 2 - (fx1 + fx2) / 2 * s], [0, s, FACE_CROP / 2 - (fy1 + fy2) / 2 * s]],
                     dtype=np.float32)
        fc = cv2.warpAffine(rgb, M, (FACE_CROP, FACE_CROP), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        r = self.lm.detect(self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=np.ascontiguousarray(fc)))
        if r.face_landmarks:
            pts = (np.array([(p.x * FACE_CROP, p.y * FACE_CROP) for p in r.face_landmarks[0]]) - M[:, 2]) / s
            face["box"] = [float(pts[:, 0].min()), float(pts[:, 1].min()), float(pts[:, 0].max()),
                           float(pts[:, 1].max())]
            face["landmarks"] = True
            if r.facial_transformation_matrixes:
                face["yaw"], face["pitch"], face["roll"] = (round(v, 1) for v in
                                                            euler_from_matrix(r.facial_transformation_matrixes[0]))
        face["box"] = [round(v, 1) for v in face["box"]]
        return face


def dedupe_faces(persons: list[dict]) -> None:
    """When overlapping people pick up the same face, keep it on the one whose head region it is centred in."""
    def offset(p):
        hx1, hy1, hx2, hy2 = p["head"]
        f = p["face"]["box"]
        return math.hypot((f[0] + f[2] - hx1 - hx2) / 2, (f[1] + f[3] - hy1 - hy2) / 2) / max(1, hx2 - hx1)

    with_face = [p for p in persons if p["face"]]
    for i, a in enumerate(with_face):
        for b in with_face[i + 1:]:
            if not a["face"] or not b["face"]:
                continue
            fa, fb = a["face"]["box"], b["face"]["box"]
            inter = (max(0, min(fa[2], fb[2]) - max(fa[0], fb[0])) * max(0, min(fa[3], fb[3]) - max(fa[1], fb[1])))
            area = min((fa[2] - fa[0]) * (fa[3] - fa[1]), (fb[2] - fb[0]) * (fb[3] - fb[1]))
            if area > 0 and inter / area > 0.5:
                (a if offset(a) > offset(b) else b)["face"] = None


def detect_cuts(video: Path) -> list[int]:
    """The frames that start a new shot, from two detectors in one pass. ContentDetector alone misses a cut between
    two dark shots of similar colour (a change of 10-25 against its threshold of 27), and AdaptiveDetector, which
    compares a frame's change with the frames around it, misses cuts that come fast after one another; each finds
    most of what the other misses. AdaptiveDetector by default passes over any change under 15, and a cut back and
    forth between two people in a dark room changes 10-15, so its floor is 10. A flash or a whip pan is sometimes
    taken for a cut, which only splits a shot."""
    from scenedetect import AdaptiveDetector, ContentDetector, SceneManager, open_video

    sm = SceneManager()
    sm.add_detector(ContentDetector(threshold=27.0))
    sm.add_detector(AdaptiveDetector(min_content_val=10.0))
    sm.detect_scenes(open_video(str(video)))
    cuts: list[int] = []
    for f in sorted({start.frame_num for start, _ in sm.get_scene_list()}):
        if f > 0 and (not cuts or f - cuts[-1] > 2):  # the same cut, found a frame apart by the two
            cuts.append(f)
    return cuts


def detect_shots(video: Path, n_frames: int) -> list[list[int]]:
    """Shot boundaries as [start, end) frame ranges covering [0, n_frames)."""
    starts = [0, *(f for f in detect_cuts(video) if f < n_frames)]
    return [[s, e] for s, e in zip(starts, starts[1:] + [n_frames])]


def shot_id(pid: str, shot: int) -> str:
    """A track id moved to another shot: s<shot>p<n> keeps the n tracking gave."""
    return f"s{shot}p{pid.split('p', 1)[1]}"


def split_shots(tracks: dict, cuts: list[int]) -> bool:
    """Split the shots of tracks.json at the cuts they run across, as tracking does when it knows them. Within a
    shot ByteTrack gives an id to whatever box goes on from it, so across a cut it was not told about one id can
    pass from one person to another; after the split the person on each side has an id of their own. Returns
    whether a shot was split."""
    old = [s for s, _ in tracks["shots"]]
    starts = sorted({*old, *(c for c in cuts if 0 < c < len(tracks["frames"]) and all(abs(c - s) > 2 for s in old))})
    tracks["cuts"] = CUTS
    if len(starts) == len(old):
        return False
    tracks["shots"] = [[s, e] for s, e in zip(starts, starts[1:] + [tracks["shots"][-1][1]])]
    for f, fr in enumerate(tracks["frames"]):
        fr["shot"] = bisect.bisect_right(starts, f) - 1
        for p in fr["persons"]:
            p["id"] = shot_id(p["id"], fr["shot"])
    return True


def mark_shots(vision_dir: Path, tracks: dict) -> None:
    """Note in cuts.json, written after tracks.json, that its shots are split at the cuts detect_cuts finds now."""
    write_json(vision_dir / "cuts.json", {"version": CUTS, "cuts": [s for s, _ in tracks["shots"][1:]]})


def shots_current(vision_dir: Path) -> bool:
    """tracks.json has its shots split at the cuts detect_cuts finds now (mark_shots)."""
    mark, tracks = vision_dir / "cuts.json", vision_dir / "tracks.json"
    if not tracks.exists() or stale(mark, tracks):
        return False
    kept = read_json(mark)
    return isinstance(kept, dict) and kept.get("version") == CUTS


def pick_device(name: str | None) -> str:
    import torch

    if name:
        return name
    return "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"


def track(video: Path, out_dir: Path, device: str | None = None, landmarker: Path | None = None) -> dict:
    import cv2
    import supervision as sv
    import torch
    from trackers import ByteTrackTracker
    from transformers import AutoImageProcessor, DFineForObjectDetection

    out_dir.mkdir(parents=True, exist_ok=True)
    device = pick_device(device)
    info = probe_video(video)
    W, H, fps = info.width, info.height, info.fps
    shots = detect_shots(video, info.n_frames)
    shot_starts = [s for s, _ in shots]
    print(f"{info.n_frames} frames @ {fps:.3f} fps, {W}x{H}, {len(shots)} shots, device={device}", flush=True)

    proc = AutoImageProcessor.from_pretrained(DETECTOR)
    model = DFineForObjectDetection.from_pretrained(DETECTOR).to(device).eval()
    person_label = model.config.label2id["person"]
    faces = FaceFinder(landmarker or landmarker_path())

    cap = cv2.VideoCapture(str(video))
    frames_out, tracker, cur_shot, fi, t0 = [], None, -1, 0, time.time()
    while True:
        batch = []
        while len(batch) < BATCH and (ok_img := cap.read())[0]:
            batch.append(cv2.cvtColor(ok_img[1], cv2.COLOR_BGR2RGB))
        if not batch:
            break
        with torch.no_grad():
            out = model(**proc(images=batch, return_tensors="pt").to(device))
        dets = proc.post_process_object_detection(out, target_sizes=[(H, W)] * len(batch), threshold=PERSON_THRESH)
        for rgb, d in zip(batch, dets):
            si = bisect.bisect_right(shot_starts, fi) - 1
            if si != cur_shot:
                tracker = ByteTrackTracker(frame_rate=fps, lost_track_buffer=int(fps * 1.5),
                                           track_activation_threshold=0.5, high_conf_det_threshold=0.5)
                cur_shot = si
            keep = (d["labels"] == person_label).cpu().numpy()
            conf = d["scores"].cpu().numpy()[keep]
            tracked = tracker.update(sv.Detections(xyxy=d["boxes"].cpu().numpy()[keep].reshape(-1, 4),
                                                   confidence=conf, class_id=np.zeros(len(conf), int)))
            persons = []
            for box, c, tid in zip(tracked.xyxy, tracked.confidence, tracked.tracker_id):
                if tid is None or tid < 0:  # tracks that are not confirmed yet
                    continue
                head = head_region(box, W, H)
                persons.append({"id": f"s{si}p{int(tid)}", "box": [round(float(v), 1) for v in box],
                                "conf": round(float(c), 3), "head": [round(v, 1) for v in head],
                                "face": faces.find(rgb, head)})
            dedupe_faces(persons)
            frames_out.append({"f": fi, "shot": si, "persons": persons})
            if fi % 240 == 0:
                print(f"frame {fi}/{info.n_frames} shot {si} persons={len(persons)} "
                      f"faces={sum(1 for p in persons if p['face'])} {time.time() - t0:.0f}s", flush=True)
            fi += 1
    cap.release()

    shots[-1][1] = max(shots[-1][1], len(frames_out))
    result = {"video": str(video), "fps": fps, "width": W, "height": H, "n_frames": len(frames_out),
              "detector": DETECTOR, "cuts": CUTS, "shots": shots, "frames": frames_out}
    write_json(out_dir / "tracks.json", result, indent=None)
    mark_shots(out_dir, result)
    print(f"tracked {len(frames_out)} frames in {time.time() - t0:.0f}s", flush=True)
    return result


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("video", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--device")
    ap.add_argument("--landmarker", type=Path)
    args = ap.parse_args(argv)
    track(args.video, args.out_dir, args.device, args.landmarker)


if __name__ == "__main__":
    main()
