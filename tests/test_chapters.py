import numpy as np
import pytest

from hukikae.chapters import CUT_MARGIN, HI, LO, chapter_segments, plan_chapters

FPS = 24.0


def random_film(seed, minutes=40):
    """Dialogue with pauses of varying length and shots of a few seconds."""
    rng = np.random.default_rng(seed)
    segs, t, end = [], 0.0, minutes * 60
    while t < end:
        t += rng.uniform(0.2, 6.0)
        d = rng.uniform(0.5, 8.0)
        segs.append({"start": t, "end": min(t + d, end), "text": "x"})
        t += d
    shots = [0]
    while shots[-1] < end * FPS:
        shots.append(shots[-1] + int(rng.uniform(1, 12) * FPS))
    return [s for s in segs if s["start"] < end], shots[:-1], int(end * FPS)


@pytest.mark.parametrize("seed", range(8))
def test_chapters_cover_video_and_cut_only_in_silence(seed):
    segs, shots, n = random_film(seed)
    target = 300.0
    chapters = plan_chapters(segs, shots, FPS, n, target)
    assert chapters[0]["f0"] == 0 and chapters[-1]["f1"] == n
    assert all(a["f1"] == b["f0"] for a, b in zip(chapters, chapters[1:]))
    for c in chapters[1:]:
        if c["cut"] != "forced":
            t = c["f0"] / FPS
            assert all(s["end"] < t - CUT_MARGIN + 0.05 or s["start"] > t + CUT_MARGIN - 0.05 for s in segs), c
    assert all(c["t1"] - c["t0"] <= target * HI + 1 for c in chapters)


def test_every_segment_lands_in_exactly_one_chapter():
    segs, shots, n = random_film(3)
    chapters = plan_chapters(segs, shots, FPS, n, 300.0)
    placed = [s for c in chapters for s in chapter_segments(c, segs)]
    assert len(placed) == len(segs)
    for c in chapters:
        for s in chapter_segments(c, segs):
            assert 0 <= s["start"] < c["t1"] - c["t0"]


def test_short_video_is_one_chapter():
    segs, shots, n = random_film(1, minutes=4)
    assert len(plan_chapters(segs, shots, FPS, n, 300.0)) == 1


def test_the_silence_after_the_last_line_is_not_a_chapter_of_its_own():
    # talk with short pauses until 400 s, then nothing until the end at 481 s
    segs = [{"start": t, "end": t + 2.0, "text": "x"} for t in np.arange(0.0, 398.0, 3.0)]
    chapters = plan_chapters(segs, [], FPS, int(481 * FPS), 300.0)
    assert all(c["t1"] - c["t0"] >= LO * 300.0 for c in chapters)
