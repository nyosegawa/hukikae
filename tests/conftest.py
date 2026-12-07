import subprocess

import numpy as np
import pytest


STEP = 16  # colour conversions in re-encoding shift a grey level by up to about 4


def frame_level(i: int) -> int:
    return (STEP * i) % 256


@pytest.fixture
def index_video(tmp_path):
    """A video whose frame i is a flat grey of frame_level(i), so a decoded frame tells its index (up to 16)."""
    def make(n=16, size=(96, 64), rate="24", extra=()):
        w, h = size
        path = tmp_path / f"index_{n}_{w}x{h}.mp4"
        raw = b"".join(np.full((h, w, 3), frame_level(i), np.uint8).tobytes() for i in range(n))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}",
                        "-r", rate, "-i", "-", *extra, "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv444p",
                        str(path)], input=raw, check=True)
        return path

    return make
