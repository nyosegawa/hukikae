import os
import time

import numpy as np
import soundfile as sf
from conftest import STEP, frame_level

from hukikae.lipsync import (MAX_JOB_SEC, OUT, OVERLAP, input_key, is_off, plan_jobs, render_crop, reuse_outputs,
                             source_frames, synced, write_crops)
from hukikae.util import frames

FPS = 24.0


def tracks_with(n, shots, yaw=lambda f: 0.0, size=(96, 64)):
    w, h = size
    face = lambda f: {"box": [w * 0.3, h * 0.2, w * 0.7, h * 0.8], "landmarks": True, "yaw": yaw(f)}
    return {"fps": FPS, "shots": shots,
            "frames": [{"f": f, "persons": [{"id": "p1", "face": face(f)}]} for f in range(n)]}


def manifest_line(tmp_path, start, seconds):
    sf.write(tmp_path / "l0.wav", np.random.default_rng(0).standard_normal(int(seconds * 24000)) * 0.1, 24000)
    return {0: {"i": 0, "start": start, "orig_dur": seconds, "final_dur": seconds, "path": str(tmp_path / "l0.wav")}}


def test_jobs_stay_in_the_shot_and_skip_turned_faces(tmp_path):
    tracks = tracks_with(480, [[0, 100], [100, 480]], yaw=lambda f: 80.0 if 200 <= f < 220 else 0.0)
    manifest = manifest_line(tmp_path, start=5.0, seconds=8.0)
    jobs = plan_jobs([{"line": 0, "shot": 1, "track": "p1", "mouth_visible": "yes"}], manifest, tracks)
    assert jobs and all(100 <= j["f0"] and j["f1"] <= 480 for j in jobs)
    covered = {f for j in jobs for f in range(j["f0"], j["f1"])}
    assert not covered & set(range(200, 220))
    assert jobs[0]["ramp_in"]  # starts inside the shot, so it fades in


def test_long_spans_are_split_with_overlap(tmp_path):
    n = int(100 * FPS)
    tracks = tracks_with(n, [[0, n]])
    jobs = plan_jobs([{"line": 0, "shot": 0, "track": "p1", "mouth_visible": "yes"}],
                     manifest_line(tmp_path, start=1.0, seconds=95.0), tracks)
    assert len(jobs) >= 3
    assert all((j["f1"] - j["f0"]) <= MAX_JOB_SEC * FPS + OVERLAP for j in jobs)
    for a, b in zip(jobs, jobs[1:]):
        assert b["f0"] == a["f1"] - OVERLAP


def test_crops_come_from_the_right_frames(tmp_path, index_video):
    n = 16
    video = index_video(n=n, rate="24")
    tracks = tracks_with(n, [[0, n]])
    jobs = [{"name": "a", "track": "p1", "f0": 1, "f1": 10, "faces": tracks["frames"][1:10]},
            {"name": "b", "track": "p1", "f0": 6, "f1": 15, "faces": tracks["frames"][6:15]}]
    for j in jobs:
        j["faces"] = [p["persons"][0]["face"] for p in j["faces"]]
        j["crop"] = [[48.0, 32.0, 60.0]] * (j["f1"] - j["f0"])
    write_crops(video, tracks, jobs, tmp_path)
    for j in jobs:
        got = [float(img[OUT // 4:-OUT // 4, OUT // 4:-OUT // 4].mean()) for _, img in
               frames(tmp_path / f"{j['name']}.mp4")]
        want = [frame_level(f) for f in source_frames(j, FPS)]
        assert len(got) == len(want)
        assert max(abs(g - w) for g, w in zip(got, want)) < STEP / 2


def test_the_speaker_under_another_track_id_is_not_blurred():
    """For a few frames the tracker gives the speaker's face another id, and the crop blurred it; a different person
    beside the speaker is still blurred."""
    rng = np.random.default_rng(0)
    img = (rng.random((200, 400, 3)) * 255).astype(np.uint8)
    job = {"track": "p1", "faces": [{"box": [100, 50, 180, 150]}], "crop": [[140.0, 100.0, 200.0]]}
    same = {"id": "p7", "face": {"box": [90, 40, 200, 170]}}      # the speaker's face, bigger box, other id
    other = {"id": "p2", "face": {"box": [190, 50, 238, 150]}}    # someone else, inside the crop
    crop = render_crop(img, [same, other], job, 0)
    plain = render_crop(img, [], job, 0)
    sc = OUT / 200
    to_crop = lambda x, y: (int(OUT / 2 + (y - 100) * sc), int(OUT / 2 + (x - 140) * sc))
    (a, b), (c, d) = to_crop(110, 60), to_crop(170, 140)
    assert np.array_equal(crop[a:c, b:d], plain[a:c, b:d])
    (a, b), (c, d) = to_crop(200, 60), to_crop(232, 140)
    assert np.abs(crop[a:c, b:d].astype(int) - plain[a:c, b:d]).mean() > 20


def test_an_output_made_from_older_audio_is_not_used(tmp_path):
    (tmp_path / "j000_p1.mp4").write_bytes(b"crop")
    (tmp_path / "j000_p1.wav").write_bytes(b"first voice")
    (tmp_path / "j000_p1_out.mp4").write_bytes(b"lip sync")
    (tmp_path / "j000_p1_out.key").write_text(input_key(tmp_path, "j000_p1"))
    assert synced(tmp_path, "j000_p1")
    (tmp_path / "j000_p1.wav").write_bytes(b"recast voice")
    assert not synced(tmp_path, "j000_p1")


def face_at(x):
    return {"box": [x, 10.0, x + 30, 40.0], "landmarks": True, "yaw": 0.0}


def test_the_speaker_keeps_one_job_when_the_tracker_changes_their_id(tmp_path):
    """In a close-up the tracker moves the speaker to a new id halfway through the line; the face is the same, so the
    lip sync goes on over the whole line."""
    n = 120
    tracks = {"fps": FPS, "shots": [[0, n]],
              "frames": [{"f": f, "persons": [{"id": "p1" if f < 60 else "p2", "face": face_at(20)}]} for f in range(n)]}
    jobs = plan_jobs([{"line": 0, "shot": 0, "track": "p1", "picks": [30], "mouth_visible": "yes"}],
                     manifest_line(tmp_path, start=0.5, seconds=3.5), tracks)
    assert len(jobs) == 1 and jobs[0]["f0"] < 30 and jobs[0]["f1"] > 90


def test_the_lip_sync_stays_on_the_speaker_when_the_tracker_swaps_two_people(tmp_path):
    """Two people side by side, and halfway through the line the tracker swaps their ids. Gemini saw the speaker,
    on the left, as p1 before the swap."""
    n, left, right = 120, face_at(5), face_at(60)
    tracks = {"fps": FPS, "shots": [[0, n]],
              "frames": [{"f": f, "persons": [{"id": "p1" if f < 60 else "p2", "face": left},
                                              {"id": "p2" if f < 60 else "p1", "face": right}]} for f in range(n)]}
    jobs = plan_jobs([{"line": 0, "shot": 0, "track": "p1", "picks": [20, 40], "mouth_visible": "yes"}],
                     manifest_line(tmp_path, start=0.5, seconds=3.5), tracks)
    assert max(j["f1"] for j in jobs) > 90
    assert all(face["box"] == left["box"] for j in jobs for face in j["faces"])


def test_a_job_that_only_changed_its_name_keeps_its_lip_sync(tmp_path):
    """Planned again, the old j003 is now j004, and j003 is a job with other audio; its crop and audio were
    written over j003's before the outputs are looked at."""
    (tmp_path / "j003_s1p2.mp4").write_bytes(b"crop")
    (tmp_path / "j003_s1p2.wav").write_bytes(b"voice")
    (tmp_path / "j003_s1p2_out.mp4").write_bytes(b"lip sync")
    (tmp_path / "j003_s1p2_out.key").write_text(input_key(tmp_path, "j003_s1p2"))
    (tmp_path / "j004_s1p2.mp4").write_bytes(b"crop")
    (tmp_path / "j004_s1p2.wav").write_bytes(b"voice")
    (tmp_path / "j003_s1p2.wav").write_bytes(b"other voice")
    assert reuse_outputs(tmp_path, ["j003_s1p2", "j004_s1p2"]) == 1
    assert synced(tmp_path, "j004_s1p2") and (tmp_path / "j004_s1p2_out.mp4").read_bytes() == b"lip sync"
    assert not synced(tmp_path, "j003_s1p2")


def test_a_job_does_not_run_over_frames_where_the_face_was_not_found(tmp_path):
    """The speaker's face is not found for 9 frames (looking down). TBDub gives up on a crop in which it cannot find
    the face for more than 10 frames, so no job runs over them."""
    n = 120
    tracks = {"fps": FPS, "shots": [[0, n]],
              "frames": [{"f": f, "persons": [{"id": "p1", "face": None if 50 <= f < 59 else face_at(20)}]}
                         for f in range(n)]}
    jobs = plan_jobs([{"line": 0, "shot": 0, "track": "p1", "picks": [30], "mouth_visible": "yes"}],
                     manifest_line(tmp_path, start=0.5, seconds=3.5), tracks)
    covered = {f for j in jobs for f in range(j["f0"], j["f1"])}
    assert covered and not covered & set(range(50, 59))


def test_two_people_under_one_id_each_mouth_only_their_own_line(tmp_path):
    """The tracker swaps two people's ids while their lines overlap, and Gemini found both speakers as p1: the
    left one at the picks of the first line, the right one at those of the second. Each face moves to its own
    line only, the first to its end."""
    n, left, right = 130, face_at(5), face_at(60)
    tracks = {"fps": FPS, "shots": [[0, n]],
              "frames": [{"f": f, "persons": [{"id": "p1" if f < 60 else "p2", "face": left},
                                              {"id": "p2" if f < 60 else "p1", "face": right}]} for f in range(n)]}
    rng = np.random.default_rng(0)
    manifest = {}
    for i, start in enumerate((0.5, 2.4)):
        sf.write(tmp_path / f"l{i}.wav", rng.standard_normal(int(2.5 * 24000)) * 0.1, 24000)
        manifest[i] = {"i": i, "start": start, "orig_dur": 2.5, "final_dur": 2.5, "path": str(tmp_path / f"l{i}.wav")}
    jobs = plan_jobs([{"line": 0, "shot": 0, "track": "p1", "picks": [20, 40], "mouth_visible": "yes"},
                      {"line": 1, "shot": 0, "track": "p1", "picks": [70, 90], "mouth_visible": "yes"}],
                     manifest, tracks)
    on = {tuple(j["lines"]): {tuple(f["box"]) for f in j["faces"]} for j in jobs}
    assert on == {(0,): {tuple(left["box"])}, (1,): {tuple(right["box"])}}
    assert max(j["f1"] for j in jobs if j["lines"] == [0]) >= 75


def test_a_line_whose_face_was_not_found_does_not_go_to_another_speakers_face(tmp_path):
    """Under one id: the first speaker, whose face is never found (turned away), and then the second, whose face
    is found from frame 64. The first line runs on past frame 64, and Gemini saw the second speaker under the id
    at the second line's picks: the first line moves no one's face."""
    n = 130
    tracks = {"fps": FPS, "shots": [[0, n]],
              "frames": [{"f": f, "persons": [{"id": "p1", "face": face_at(60) if f >= 64 else None}]}
                         for f in range(n)]}
    rng = np.random.default_rng(0)
    manifest = {}
    for i, start in enumerate((0.5, 2.8)):
        sf.write(tmp_path / f"l{i}.wav", rng.standard_normal(int(3.0 * 24000)) * 0.1, 24000)
        manifest[i] = {"i": i, "start": start, "orig_dur": 3.0, "final_dur": 3.0, "path": str(tmp_path / f"l{i}.wav")}
    jobs = plan_jobs([{"line": 0, "shot": 0, "track": "p1", "picks": [20, 40], "speaker_id": "a"},
                      {"line": 1, "shot": 0, "track": "p1", "picks": [80, 100], "speaker_id": "b"}],
                     manifest, tracks)
    assert jobs and all(j["lines"] == [1] for j in jobs)


def test_a_line_that_starts_before_a_cut_does_not_move_the_face_of_the_person_before_it(tmp_path):
    """One face in the shot, saying its line to near the cut; the next speaker's line starts 0.3 s before the cut,
    and Gemini saw the mouth of the face on screen move then. A face is one person, so it moves for its own line
    only."""
    n = 90
    tracks = {"fps": FPS, "shots": [[0, n]], "frames": [{"f": f, "persons": [{"id": "p1", "face": face_at(20)}]}
                                                       for f in range(n)]}
    rng = np.random.default_rng(0)
    manifest = {}
    for i, (start, sec) in enumerate(((0.5, 3.0), (3.45, 2.0))):
        sf.write(tmp_path / f"l{i}.wav", rng.standard_normal(int(sec * 24000)) * 0.1, 24000)
        manifest[i] = {"i": i, "start": start, "orig_dur": sec, "final_dur": sec, "path": str(tmp_path / f"l{i}.wav")}
    jobs = plan_jobs([{"line": 0, "shot": 0, "track": "p1", "picks": [20, 50], "speaker_id": "max"},
                      {"line": 1, "shot": 0, "track": "p1", "picks": [86], "speaker_id": "roger"}],
                     manifest, tracks)
    assert jobs and all(j["lines"] == [0] for j in jobs)


def test_a_line_the_script_gives_to_another_speaker_still_moves_the_mouth_gemini_saw_say_it(tmp_path):
    """Both lines are in the shot, and Gemini saw the one face on screen say both, though the script gives the
    second to someone else: the script is what is wrong, and the face moves for both."""
    n = 150
    tracks = {"fps": FPS, "shots": [[0, n]], "frames": [{"f": f, "persons": [{"id": "p1", "face": face_at(20)}]}
                                                       for f in range(n)]}
    rng = np.random.default_rng(0)
    manifest = {}
    for i, (start, sec) in enumerate(((0.5, 2.0), (3.5, 1.5))):
        sf.write(tmp_path / f"l{i}.wav", rng.standard_normal(int(sec * 24000)) * 0.1, 24000)
        manifest[i] = {"i": i, "start": start, "orig_dur": sec, "final_dur": sec, "path": str(tmp_path / f"l{i}.wav")}
    jobs = plan_jobs([{"line": 0, "shot": 0, "track": "p1", "picks": [20, 40], "speaker_id": "tom"},
                      {"line": 1, "shot": 0, "track": "p1", "picks": [90, 110], "speaker_id": "jon"}],
                     manifest, tracks)
    assert {ln for j in jobs for ln in j["lines"]} == {0, 1}


def test_a_crop_made_again_is_not_taken_for_the_one_the_output_was_made_from(tmp_path):
    (tmp_path / "j000_p1.mp4").write_bytes(b"crop")
    (tmp_path / "j000_p1.wav").write_bytes(b"voice")
    (tmp_path / "j000_p1_out.mp4").write_bytes(b"lip sync")
    (tmp_path / "j000_p1_out.key").write_text(input_key(tmp_path, "j000_p1"))
    assert synced(tmp_path, "j000_p1")
    (tmp_path / "j000_p1.wav").write_bytes(b"other")  # the same size, a moment later
    os.utime(tmp_path / "j000_p1.wav", ns=(time.time_ns() + 10**9, time.time_ns() + 10**9))
    assert not synced(tmp_path, "j000_p1")


def test_a_still_that_finds_the_line_on_another_face_on_screen_is_outvoted(tmp_path):
    """The tracker swaps two people's ids halfway through the line, and of Gemini's three stills of the speaker
    (p1) two are before the swap: the third, on the listener's face, is the tracker's mistake."""
    n, left, right = 120, face_at(5), face_at(60)
    tracks = {"fps": FPS, "shots": [[0, n]],
              "frames": [{"f": f, "persons": [{"id": "p1" if f < 60 else "p2", "face": left},
                                              {"id": "p2" if f < 60 else "p1", "face": right}]} for f in range(n)]}
    jobs = plan_jobs([{"line": 0, "shot": 0, "track": "p1", "picks": [20, 40, 80], "mouth_visible": "yes"}],
                     manifest_line(tmp_path, start=0.5, seconds=3.5), tracks)
    assert jobs and all(face["box"] == left["box"] for j in jobs for face in j["faces"])


def test_a_line_said_across_a_cut_moves_the_face_from_the_first_frame_of_the_shot(tmp_path):
    """The tracker names nobody on the first frame of a shot."""
    tracks = tracks_with(150, [[0, 50], [50, 150]])
    tracks["frames"][50]["persons"] = []
    jobs = plan_jobs([{"line": 0, "shot": 1, "track": "p1", "mouth_visible": "yes"}],
                     manifest_line(tmp_path, start=1.0, seconds=4.0), tracks)
    assert jobs[0]["f0"] == 50 and not jobs[0]["ramp_in"] and len(jobs[0]["faces"]) == jobs[0]["f1"] - jobs[0]["f0"]


def test_jobs_planned_for_another_turn_of_the_head_are_planned_again(tmp_path):
    from hukikae.lipsync import PLAN
    from hukikae.pipeline import jobs_current
    from hukikae.util import write_json
    manifest, assignments, jobs = tmp_path / "manifest.json", tmp_path / "assignments.json", tmp_path / "jobs.json"
    write_json(manifest, [])
    write_json(assignments, [])
    write_json(jobs, {"plan": PLAN, "yaw_max": 60.0, "jobs": [{"name": "j000_p1"}]})
    t = os.path.getmtime(jobs) + 5
    os.utime(jobs, (t, t))
    assert jobs_current(jobs, manifest, assignments, 60.0) and not jobs_current(jobs, manifest, assignments, 45.0)


def test_two_lines_of_a_speaker_the_tracker_gave_a_new_id_between_make_one_job(tmp_path):
    """One face, p1 until frame 70 and p2 after it; a line said as p1 and the next, right after it, as p2. Their
    frames overlap (each line's frames reach a little past it), and two jobs there would draw two faces over each
    other."""
    n = 150
    tracks = {"fps": FPS, "shots": [[0, n]],
              "frames": [{"f": f, "persons": [{"id": "p1" if f < 70 else "p2", "face": face_at(20)}]} for f in range(n)]}
    rng = np.random.default_rng(0)
    manifest = {}
    for i, start in enumerate((0.5, 2.6)):
        sf.write(tmp_path / f"l{i}.wav", rng.standard_normal(int(2.0 * 24000)) * 0.1, 24000)
        manifest[i] = {"i": i, "start": start, "orig_dur": 2.0, "final_dur": 2.0, "path": str(tmp_path / f"l{i}.wav")}
    jobs = plan_jobs([{"line": 0, "shot": 0, "track": "p1", "picks": [30], "mouth_visible": "yes"},
                      {"line": 1, "shot": 0, "track": "p2", "picks": [100], "mouth_visible": "yes"}], manifest, tracks)
    assert len(jobs) == 1 and jobs[0]["lines"] == [0, 1] and jobs[0]["tracks"] == ["p1", "p2"]


def test_a_face_turned_off_under_one_of_its_ids_stays_off():
    job = {"track": "p1", "tracks": ["p1", "p2"], "f0": 0, "f1": 100}
    assert is_off(job, [{"track": "p2", "f0": 0, "f1": 100}])
