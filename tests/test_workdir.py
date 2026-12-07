import os
import threading
import time

import numpy as np
import pytest
import soundfile as sf

from hukikae import synth
from hukikae.pipeline import _run_lock, wait_for_run
from hukikae.util import read_json, read_takes, write_json
from hukikae.workdir import STAGES, last_log, line_issues, lines, reached, status


def test_takes_are_found_next_to_their_manifest_after_the_work_directory_moved(tmp_path):
    manifest = tmp_path / "new/chapters/c00/dub/manifest.json"
    write_json(manifest, [{"i": 0, "path": "/old/work/chapters/c00/dub/000.wav"}])
    assert read_takes(manifest)[0]["path"] == str(tmp_path / "new/chapters/c00/dub/000.wav")


def test_cached_takes_are_reused_after_the_work_directory_moved(tmp_path, monkeypatch):
    def fit_line(*_, **__):
        raise AssertionError("synthesized a line that had a take")
    monkeypatch.setattr(synth, "fit_line", fit_line)
    ch = {"speaker_id": "a", "voice": "Kore", "base_style": "Calm."}
    script = {"languages": {"source": "en", "target": "ja"}, "characters": [ch],
              "segments": [{"start": 1.0, "end": 2.0}],
              "lines": [{"segment_ids": [0], "speaker_id": "a", "dub": "やあ", "reading": "やあ", "style": "Warm."}]}
    out = tmp_path / "moved/dub"
    out.mkdir(parents=True)
    sf.write(out / "000.wav", np.zeros(12000, np.float32), 24000)
    plan = synth.plan_slots(script, 10.0)[0]
    write_json(out / "000.json", {**plan, "key": synth.cache_key(script["lines"][0], ch), "text": "やあ",
                                  "path": "/old/work/dub/000.wav", "cer": 0.0, "take_db": -20.0, "final_dur": 0.5})
    assert synth.synthesize(script, 10.0, out)[0]["path"] == str(out / "000.wav")


def stages(**states):
    """Every stage done, except the ones given."""
    return [{"id": n, "state": states.get(n, "done")} for n, _ in STAGES]


@pytest.mark.parametrize("states, point", [
    ({}, "end"),
    ({"prepare": "skip", "lipsync": "skip", "paste": "skip"}, "end"),
    ({"track": "todo", "assign": "todo", "prepare": "todo", "lipsync": "todo", "paste": "todo"}, "audio"),
    ({"paste": "stale"}, "audio"),
    ({"synth": "stale"}, "script"),
    ({"mix": "todo", "paste": "todo"}, "script"),
    ({"cast": "todo"}, None),
])
def test_a_dub_has_reached_the_last_stopping_point_whose_stages_are_all_done(states, point):
    assert reached(stages(**states)) == point


def take(dur=1.0, cer=0.0, stretch=None, attempts=()):
    return {"final_dur": dur, "cer": cer, "stretch": stretch, "attempts": list(attempts)}


LINE = {"start": 10.0, "end": 11.0}


def kinds(issues):
    return {i["kind"]: i["level"] for i in issues}


def test_a_line_kept_in_the_original_voice_has_nothing_to_check_about_its_take():
    bad = take(dur=3.0, cer=0.9, stretch=1.6)
    assert line_issues({**LINE, "original": True}, bad, [], None, True, True) == []
    assert line_issues({**LINE, "mute": True}, None, [], None, True, True) == []


def test_a_take_running_over_a_cut_is_a_warning_only_while_the_speaker_is_on_screen():
    long = take(dur=2.0)
    assert kinds(line_issues(LINE, long, [11.5], None, True, True)) == {"long": "warn"}
    assert kinds(line_issues(LINE, long, [11.5], None, False, True)) == {"long": "info"}
    assert kinds(line_issues(LINE, long, [], None, True, True)) == {"long": "info"}


def test_a_missing_take_is_a_warning_only_when_the_chapter_has_takes():
    assert kinds(line_issues(LINE, None, [], None, True, True)) == {"no_take": "warn"}
    assert line_issues(LINE, None, [], None, True, False) == []


def test_an_energy_warning_is_about_the_take_that_was_kept():
    rejected = {"accepted": False, "before_db": 12.0, "after_db": 3.0}  # the retake was closer but not by enough
    accepted = {"accepted": True, "before_db": 12.0, "after_db": 3.0}
    assert [i.get("db") for i in line_issues(LINE, take(), [], rejected, True, True)] == [12.0]
    assert line_issues(LINE, take(), [], accepted, True, True) == []


def synthesized(tmp_path, monkeypatch, cached: dict, next_start: float):
    """synthesize() over a cached take of line 0 made for a 2.88 s slot, with the next line now at next_start.
    Returns the lines it made again."""
    made = []

    def fit_line(line, ch, plan, out_dir, name=None, langs=None):
        made.append(plan["i"])
        sf.write(out_dir / f"{plan['i']:03d}.wav", np.zeros(2400, np.float32), 24000)
        return {**plan, "made_slot": plan["slot"], "attempts": [], "text": line["dub"], "reading": line["reading"],
                "style": line["style"], "final_dur": 0.1, "path": str(out_dir / f"{plan['i']:03d}.wav"),
                "take_db": -20.0, "cer": 0.0}
    monkeypatch.setattr(synth, "fit_line", fit_line)
    ch = {"speaker_id": "a", "voice": "Kore", "base_style": "Calm."}
    script = {"languages": {"source": "en", "target": "ja"}, "characters": [ch],
              "segments": [{"start": 1.0, "end": 2.0}, {"start": next_start, "end": next_start + 1.0}],
              "lines": [{"segment_ids": [0], "speaker_id": "a", "dub": "やあ", "reading": "やあ", "style": "Warm."},
                        {"segment_ids": [1], "speaker_id": "a", "dub": "よう", "reading": "よう", "style": "Warm."}]}
    out = tmp_path / "dub"
    out.mkdir(parents=True)
    sf.write(out / "000.wav", np.zeros(24000, np.float32), 24000)
    write_json(out / "000.json", {"i": 0, "start": 1.0, "orig_dur": 1.0, "slot": 2.88, "made_slot": 2.88,
                                  "key": synth.cache_key(script["lines"][0], ch), "text": "やあ",
                                  "path": str(out / "000.wav"), "cer": 0.0, "take_db": -20.0, **cached})
    synth.synthesize(script, 10.0, out)
    return sorted(made)


def test_moving_the_next_line_keeps_a_take_that_still_fits(tmp_path, monkeypatch):
    natural = {"final_dur": 1.5, "attempts": [{"style": "base"}]}
    assert synthesized(tmp_path, monkeypatch, natural, next_start=3.5) == [1]  # a shorter slot, still 1.5 s or more
    assert synthesized(tmp_path / "b", monkeypatch, natural, next_start=2.6) == [0, 1]  # no longer fits


def test_a_take_squeezed_into_its_slot_is_made_again_for_a_new_one(tmp_path, monkeypatch):
    squeezed = {"final_dur": 2.88, "stretch": 1.2, "attempts": [{"style": "base"}, {"style": "rapid"}]}
    assert synthesized(tmp_path, monkeypatch, squeezed, next_start=6.0) == [0, 1]
    assert synthesized(tmp_path / "b", monkeypatch, squeezed, next_start=4.0) == [1]  # the same slot


@pytest.fixture
def wd(tmp_path):
    """A work directory with one chapter at 100-160 s of the video and one line at 101-102 s."""
    wd = tmp_path / "wd"
    write_json(wd / "chapters.json", [{"index": 0, "t0": 100.0, "t1": 160.0}])
    write_json(wd / "cast.json", [{"speaker_id": "a", "voice": "Kore"}])
    write_json(wd / "chapters/c00/script.json", {
        "languages": {"source": "en", "target": "ja"}, "characters": [{"speaker_id": "a", "voice": "Kore"}],
        "segments": [{"id": 0, "start": 1.0, "end": 2.0, "text": "Hello."},
                     {"id": 1, "start": 8.0, "end": 9.0, "text": "Hm.", "source": "asr"}],
        "lines": [{"segment_ids": [0], "speaker_id": "a", "transcript": "Hello.", "dub": "やあ", "reading": "やあ",
                   "style": "Warm."}]})
    return wd


def review_note_at(wd, t):
    write_json(wd / "review/c00_dubbed.json", {"scores": {}, "overall": "", "issues": [
        {"time": t, "kind": "translation", "detail": "意味が違う", "severity": 3}]})


def test_a_review_note_on_a_line_changed_since_is_no_longer_an_issue(wd):
    review_note_at(wd, 1.5)
    assert [i["kind"] for i in lines(wd)["lines"][0]["issues"]] == ["review"]
    s = read_json(wd / "chapters/c00/script.json")
    s["lines"][0]["edited_at"] = time.time() + 5
    write_json(wd / "chapters/c00/script.json", s)
    data = lines(wd)
    assert data["lines"][0]["issues"] == [] and data["review"][0]["outdated"]


def test_speech_the_script_left_without_a_line_is_listed_as_dropped(wd):
    assert [(d["start"], d["text"]) for d in lines(wd)["dropped"]] == [(108.0, "Hm.")]


def test_a_stopped_separation_is_not_shown_as_running(wd):
    (wd / "stems.partial").mkdir()
    assert next(s["state"] for s in status(wd)["stages"] if s["id"] == "separate") == "todo"


def test_waiting_for_a_run_returns_when_it_ends_and_not_before(wd):
    lock = _run_lock(wd)
    threading.Timer(0.3, os.close, (lock,)).start()
    t0 = time.monotonic()
    assert wait_for_run(wd, 5, poll=0.02)
    assert time.monotonic() - t0 >= 0.3


def test_waiting_gives_up_after_the_time_given_while_the_run_goes_on(wd):
    lock = _run_lock(wd)
    try:
        assert not wait_for_run(wd, 0.2, poll=0.02)
    finally:
        os.close(lock)


def test_waiting_right_after_a_dub_was_started_waits_for_that_run(tmp_path):
    wd = tmp_path / "new"  # the dub has not even made its folder yet
    locks = []

    def begin():
        wd.mkdir()
        locks.append(_run_lock(wd))
        threading.Timer(0.3, os.close, (locks[0],)).start()

    threading.Timer(0.2, begin).start()
    t0 = time.monotonic()
    assert wait_for_run(wd, 5, poll=0.02, start=2)
    assert time.monotonic() - t0 >= 0.5


def test_while_a_run_goes_the_log_line_tells_how_far_its_stage_has_come(tmp_path):
    (tmp_path / "logs").mkdir()
    (tmp_path / "chapters/c00/logs").mkdir(parents=True)
    (tmp_path / "logs/pipeline.log").write_text("21:15:35 chapters ready in 0s\n")
    (tmp_path / "chapters/c00/logs/listen.log").write_text("listened\n")
    track = tmp_path / "chapters/c00/logs/track.log"
    track.write_text("Loading 10%\rLoading 100%\nframe 240/8992\nframe 480/8992\n")
    old = (tmp_path / "logs/pipeline.log").stat().st_mtime
    os.utime(tmp_path / "chapters/c00/logs/listen.log", (old - 60, old - 60))  # from the run before
    os.utime(track, (old + 5, old + 5))
    assert last_log(tmp_path, running=True) == "c00 track: frame 480/8992"
    assert last_log(tmp_path) == "21:15:35 chapters ready in 0s"  # once it ended, how the run ended


def test_a_chapter_with_only_an_added_line_is_tracked_and_assigned(wd):
    write_json(wd / "chapters/c00/segments.json", {"segments": []})  # no speech was found in it
    st = status(wd)["chapters"][0]["stages"]
    assert (st["track"], st["assign"]) == ("todo", "todo")
