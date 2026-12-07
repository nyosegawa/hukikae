import os
import subprocess

import numpy as np
import soundfile as sf
from conftest import STEP, frame_level

from hukikae.util import (
    VideoInfo,
    extract_audio,
    frames,
    normalize_video,
    probe_video,
    stale,
)


def test_probe_counts_frames(index_video):
    info = probe_video(index_video(n=37, rate="24000/1001"))
    assert info.n_frames == 37 and info.rate == "24000/1001" and not info.needs_normalizing()


def test_odd_size_and_rotation_are_normalized(tmp_path, index_video):
    odd = index_video(n=20, size=(95, 63))
    rotated = tmp_path / "rotated.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-display_rotation", "90", "-i", str(index_video(n=20)),
                    "-c", "copy", str(rotated)], check=True)
    for src in (odd, rotated):
        info = probe_video(src)
        assert info.needs_normalizing()
        out = tmp_path / f"norm_{src.name}"
        normalize_video(src, out, info)
        fixed = probe_video(out)
        assert not fixed.needs_normalizing() and fixed.n_frames == 20


def test_frames_are_decoded_in_order(index_video):
    levels = [float(img.mean()) for _, img in frames(index_video(n=16))]
    assert len(levels) == 16
    assert all(abs(got - frame_level(i)) < STEP / 2 for i, got in enumerate(levels))


def test_an_output_is_stale_when_an_input_changed_after_it(tmp_path):
    script, manifest = tmp_path / "script.json", tmp_path / "manifest.json"
    assert stale(manifest, script)
    for path, t in ((script, 100), (manifest, 200)):
        path.write_text("{}")
        os.utime(path, (t, t))
    assert not stale(manifest, script, tmp_path / "not_made_yet.json")
    os.utime(script, (300, 300))
    assert stale(manifest, script)


def info(rate, avg, n_frames):
    return VideoInfo(width=96, height=64, rate=rate, avg_rate=avg, n_frames=n_frames, duration=0.0, rotation=0)


def test_a_rate_off_by_a_fraction_of_a_percent_is_normalized_in_a_long_video():
    assert info("30000/1001", "2990/100", 108000).needs_normalizing()  # an hour; frames drift by seconds
    assert not info("30000/1001", "2997/100", 108000).needs_normalizing()  # the same rate, rounded
    assert not info("30000/1001", "2990/100", 300).needs_normalizing()  # ten seconds drift by a frame at most


def test_audio_that_starts_after_the_picture_keeps_its_place(tmp_path):
    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=96x64:rate=25:duration=2",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=2:sample_rate=48000",
                    "-c:v", "libx264", "-c:a", "aac", "-shortest", str(clip)], check=True)
    late = tmp_path / "late.mkv"  # the same audio, its stream starting 0.5 s after the first frame
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(clip), "-itsoffset", "0.5", "-i", str(clip),
                    "-map", "0:v", "-map", "1:a", "-c", "copy", str(late)], check=True)
    extract_audio(late, tmp_path / "late.wav")
    y, sr = sf.read(tmp_path / "late.wav")
    onset = np.argmax(np.abs(y[:, 0]) > 0.05) / sr
    assert abs(onset - 0.5) < 0.05
