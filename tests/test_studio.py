import os
import subprocess

import numpy as np
import pytest
from fastapi.testclient import TestClient

from hukikae.pipeline import Options, _run_lock, save_project
from hukikae.studio.server import Runner, create_app
from hukikae.util import write_json

from conftest import STEP, frame_level

LOCAL = "http://127.0.0.1:8765"


@pytest.fixture
def root(tmp_path):
    """A studio root with one project, 日本語版, of one chapter at 100-160 s with one line."""
    wd = tmp_path / "日本語版"
    write_json(wd / "source/video.json", {"video": str(tmp_path / "in.mp4")})
    write_json(wd / "chapters.json", [{"index": 0, "t0": 100.0, "t1": 160.0}])
    write_json(wd / "chapters/c00/script.json", {
        "languages": {"source": "en", "target": "ja"}, "characters": [{"speaker_id": "a"}],
        "segments": [{"id": 0, "start": 1.0, "end": 2.0, "text": "Hello."}],
        "lines": [{"segment_ids": [0], "speaker_id": "a", "transcript": "Hello.", "dub": "やあ", "reading": "やあ",
                   "style": "Warm."}]})
    write_json(wd / "chapters/c00/dub/manifest.json", [{"i": 0, "start": 1.0, "final_dur": 1.6, "text": "やあ",
                                                        "path": "000.wav"}])  # the take runs 0.6 s past the line
    return tmp_path


def client(root, base=LOCAL):
    return TestClient(create_app(root), base_url=base)


def test_a_page_of_another_site_cannot_reach_the_studio(root):
    assert client(root, "http://attacker.example").get("/api/env").status_code == 403  # DNS rebinding
    c = client(root)
    assert c.get("/api/env").status_code == 200
    stop = "/api/projects/%E6%97%A5%E6%9C%AC%E8%AA%9E%E7%89%88/stop"
    assert c.post(stop, headers={"Origin": "https://attacker.example"}).status_code == 403
    assert c.post(stop, headers={"Origin": "http://127.0.0.1:5173"}).status_code == 200  # the dev server
    assert c.post(stop).status_code == 200  # programs on this machine send no Origin


def test_subtitles_of_a_project_with_a_japanese_name_download(root):
    r = client(root).get("/api/projects/日本語版/subtitles.srt", params={"original": "true"})
    assert r.status_code == 200
    assert "filename*=UTF-8''%E6%97%A5%E6%9C%AC%E8%AA%9E%E7%89%88_original.srt" in r.headers["content-disposition"]


def test_original_subtitles_end_with_the_original_line_and_dub_subtitles_with_the_take(root):
    c = client(root)
    original = c.get("/api/projects/日本語版/subtitles.srt", params={"original": "true"}).text
    dub = c.get("/api/projects/日本語版/subtitles.srt").text
    assert "00:01:41,000 --> 00:01:42,000\nHello." in original
    assert "00:01:41,000 --> 00:01:42,600\nやあ" in dub


def test_the_log_of_a_run_comes_in_whole_lines_without_repeats(root):
    wd = root / "日本語版"
    log = wd / "logs/pipeline.log"
    log.parent.mkdir(parents=True)
    log.write_bytes("一行目\n二行".encode())  # the run is writing its second line
    lock = _run_lock(wd)
    try:
        c = client(root)
        first = c.get("/api/projects/日本語版/log", params={"since": 0}).json()
        with open(log, "ab") as f:
            f.write("目\n".encode())
        second = c.get("/api/projects/日本語版/log", params={"since": first["next"]}).json()
    finally:
        os.close(lock)
    assert (first["text"], second["text"]) == ("一行目\n", "二行目\n")


def test_an_upload_a_project_uses_is_kept_and_one_given_up_is_deleted(root):
    c = client(root)
    used = c.post("/api/upload", files={"file": ("clip.mp4", b"video")}).json()["path"]
    unused = c.post("/api/upload", files={"file": ("clip.mp4", b"other")}).json()["path"]
    assert used != unused
    save_project(root / "日本語版", used, Options())
    assert c.delete("/api/upload", params={"path": used}).status_code == 400
    assert c.delete("/api/upload", params={"path": unused}).status_code == 200
    assert os.path.exists(used) and not os.path.exists(unused)
    assert c.delete("/api/upload", params={"path": str(root / "日本語版/project.json")}).status_code == 404


def test_the_clip_of_a_lip_sync_shot_starts_on_the_shot_s_first_frame(root, index_video):
    wd = root / "日本語版"
    video = index_video(n=16, size=(96, 64))
    write_json(wd / "source/video.json", {"video": str(video), "width": 96, "height": 64, "rate": "24", "n_frames": 16})
    # the chapter starts at frame 4 and the shot 3 frames into it: frame 7, at 0.2917 s
    write_json(wd / "chapters.json", [{"index": 0, "t0": 4 / 24, "t1": 16 / 24}])
    write_json(wd / "chapters/c00/lipsync/jobs.json", {"fps": 24, "jobs": [
        {"name": "j000_s1p0", "track": "s1p0", "lines": [], "f0": 3, "f1": 8, "faces": [], "crop": [[48, 32, 40]] * 5}]})
    (wd / "chapters/c00/lipsync/j000_s1p0.mp4").write_bytes(b"crop")
    levels = clip_levels(root, client(root).get("/api/projects/日本語版/job/c00/j000_s1p0/clip/source"))
    assert abs(levels[0] - frame_level(7)) < STEP / 2


def clip_levels(root, r) -> list[float]:
    """The mean grey of every frame of a clip the studio sent."""
    assert r.status_code == 200
    clip = root / "clip.mp4"
    clip.write_bytes(r.content)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(clip), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True).stdout
    return [float(f.mean()) for f in np.frombuffer(raw, np.uint8).reshape(-1, 384 * 384)]


def test_the_clip_of_a_lip_sync_shot_plays_its_line_whole_within_the_shot(root, index_video):
    """The face was found only in frames 5-7 of a line that runs over chapter frames 0-9, and a shot starts at
    frame 2: the clip plays the line from the shot's start to its end, to be checked against the dub."""
    wd = root / "日本語版"
    video = index_video(n=16, size=(96, 64))
    write_json(wd / "source/video.json", {"video": str(video), "width": 96, "height": 64, "rate": "24", "n_frames": 16})
    write_json(wd / "chapters.json", [{"index": 0, "t0": 4 / 24, "t1": 16 / 24}])
    write_json(wd / "chapters/c00/script.json", {"segments": [{"start": 0.0, "end": 10 / 24, "text": "Hi."}],
                                                 "lines": [{"segment_ids": [0], "speaker_id": "a"}]})
    write_json(wd / "chapters/c00/dub/manifest.json", [{"i": 0, "start": 0.0, "final_dur": 8 / 24, "path": "000.wav"}])
    write_json(wd / "chapters/c00/vision/cuts.json", {"version": 2, "cuts": [2]})
    write_json(wd / "chapters/c00/lipsync/jobs.json", {"fps": 24, "jobs": [
        {"name": "j000_s1p0", "track": "s1p0", "lines": [0], "f0": 5, "f1": 8, "faces": [],
         "crop": [[48, 32, 40]] * 3}]})
    (wd / "chapters/c00/lipsync/j000_s1p0.mp4").write_bytes(b"crop")
    levels = clip_levels(root, client(root).get("/api/projects/日本語版/job/c00/j000_s1p0/clip/source"))
    # video frames 6 (the shot's start) to 13 (the line's end), give or take the last
    assert 7 <= len(levels) <= 8
    assert all(abs(v - frame_level(6 + k)) < STEP / 2 for k, v in enumerate(levels))


def test_a_run_started_elsewhere_after_the_studio_s_own_is_not_shown_as_the_studio_s(tmp_path):
    wd = tmp_path / "p"
    runner = Runner()
    runner.start(wd, "dub", ["--version"])  # a run of the studio's that ends at once
    runner.procs[str(wd)]["proc"].wait()
    assert runner.state(wd)["running"] is False
    log = wd / "logs/pipeline.log"
    log.write_text("all done\n")  # a run in a terminal, later
    t = os.path.getmtime(log) + 5
    os.utime(log, (t, t))
    assert runner.state(wd) is None
