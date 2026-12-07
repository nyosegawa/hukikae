import subprocess

import cv2
import numpy as np

from hukikae import pipeline
from hukikae.lipsync import is_off, off_spans
from hukikae.pipeline import split_tracks
from hukikae.track import detect_cuts, shots_current
from hukikae.util import read_json, write_json


def test_a_cut_between_two_dim_shots_of_like_colour_is_found(tmp_path):
    """Two dim shots of nearly the same colour, as when a scene in a dark room cuts from one person to the other.
    The picture changes by about 12 at the cut, under ContentDetector's threshold and AdaptiveDetector's default
    floor."""
    rng = np.random.default_rng(0)
    w, h, n, cut = 160, 96, 60, 30
    textures = []
    for _ in range(2):
        t = cv2.GaussianBlur(rng.random((h, w)), (0, 0), 2)
        textures.append((t - t.min()) / (t.max() - t.min()))
    raw = b""
    for f in range(n):
        t, colour = (textures[0], (30, 45, 80)) if f < cut else (textures[1], (33, 49, 72))
        img = np.array(colour, float) * (0.6 + 0.8 * t[..., None]) + rng.normal(0, 0.8, (h, w, 3))
        raw += np.clip(img, 0, 255).astype(np.uint8).tobytes()
    video = tmp_path / "dim.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", "24",
                    "-i", "-", "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv444p", str(video)], input=raw, check=True)
    assert detect_cuts(video) == [cut]


def test_a_stretch_kept_on_the_original_footage_stays_so_after_the_shots_are_split(tmp_path, monkeypatch):
    """A chapter tracked before its cut at frame 30 was found: one shot, in which the tracker's id s0p1 goes on
    from one person to the next. The lip sync of the person after the cut was turned off."""
    d = tmp_path / "c00"
    (d / "vision").mkdir(parents=True)
    (d / "lipsync").mkdir()
    face = {"box": [10, 10, 40, 40], "landmarks": True, "yaw": 0.0}
    write_json(d / "vision/tracks.json", {"fps": 24.0, "shots": [[0, 60]], "frames": [
        {"f": f, "shot": 0, "persons": [{"id": "s0p1", "box": [0, 0, 50, 50], "face": face}]} for f in range(60)]})
    write_json(d / "lipsync/off.json", [{"track": "s0p1", "f0": 36, "f1": 50}])
    monkeypatch.setattr(pipeline, "detect_cuts", lambda video: [30])
    assert split_tracks(d)
    frames = read_json(d / "vision/tracks.json")["frames"]
    before, after = frames[10]["persons"][0]["id"], frames[40]["persons"][0]["id"]
    assert before != after
    assert is_off({"track": after, "f0": 36, "f1": 50}, off_spans(d / "lipsync"))
    assert shots_current(d / "vision") and not split_tracks(d)
