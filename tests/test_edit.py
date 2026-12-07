import json
import os
import threading
import time
from pathlib import Path

import pytest

from hukikae import edit, workdir
from hukikae.lipsync import is_off
from hukikae.pipeline import _run_lock, assign_current, assign_key
from hukikae.synth import cache_key
from hukikae.util import StepError, read_json, write_json
from hukikae.workdir import find_line


def character(sid, voice):
    return {"speaker_id": sid, "name": sid, "voice": voice, "base_style": "Calm.", "dub_persona": ""}


@pytest.fixture
def wd(tmp_path):
    """A work directory with one chapter from 100 s to 160 s of the video and two lines. chapters.json names the
    directory the plan was made in, as it does after a work directory is copied."""
    wd = tmp_path / "copy"
    write_json(wd / "chapters.json", [{"index": 0, "t0": 100.0, "t1": 160.0, "dir": "/elsewhere/chapters/c00"}])
    write_json(wd / "cast.json", [character("a", "Kore"), character("b", "Puck")])
    write_json(wd / "chapters/c00/script.json", {
        "languages": {"source": "en", "target": "ja"},
        "characters": [character("a", "Kore")],
        "segments": [{"id": 0, "start": 1.0, "end": 2.0, "text": "Hello."},
                     {"id": 1, "start": 5.0, "end": 6.5, "text": "Go now."}],
        "lines": [{"segment_ids": [0], "speaker_id": "a", "transcript": "Hello.", "dub": "やあ", "reading": "やあ",
                   "style": "Warm."},
                  {"segment_ids": [1], "speaker_id": "a", "transcript": "Go now.", "dub": "行け", "reading": "いけ",
                   "style": "Urgent."}],
    })
    return wd


def script(wd: Path) -> dict:
    return read_json(wd / "chapters/c00/script.json")


@pytest.fixture
def no_gemini(monkeypatch):
    def ask(*_):
        raise AssertionError("asked Gemini for a reading")
    monkeypatch.setattr(edit, "make_reading", ask)


def test_line_times_are_seconds_of_the_whole_video(wd, no_gemini):
    edit.edit_line(wd, "c00-001", start=104.5, end=107.0)
    seg = script(wd)["segments"][1]
    assert (seg["start"], seg["end"]) == (4.5, 7.0)


def test_a_span_outside_its_chapter_is_refused_and_nothing_is_written(wd, no_gemini):
    before = (wd / "chapters/c00/script.json").read_bytes()
    with pytest.raises(StepError):
        edit.edit_line(wd, "c00-000", start=99.0)
    assert (wd / "chapters/c00/script.json").read_bytes() == before


def test_a_new_dub_gets_its_reading_from_gemini_unless_one_is_given(wd, monkeypatch):
    asked = []
    monkeypatch.setattr(edit, "make_reading", lambda _wd, dub: asked.append(dub) or "べつ")
    edit.edit_line(wd, "c00-000", dub="新しい", reading="あたらしい")
    edit.edit_line(wd, "c00-001", dub="別")
    lines = script(wd)["lines"]
    assert asked == ["別"]
    assert [ln["reading"] for ln in lines] == ["あたらしい", "べつ"]


def test_a_spelling_for_tts_makes_a_new_take_and_clearing_it_brings_the_old_one_back(wd, no_gemini):
    ch = character("a", "Kore")
    key = lambda: cache_key(script(wd)["lines"][0], ch)  # noqa: E731
    old = key()
    edit.edit_line(wd, "c00-000", say="やーあ")
    assert key() != old
    edit.edit_line(wd, "c00-000", say="")
    assert key() == old


def test_a_mode_replaces_the_one_before(wd, no_gemini):
    def modes():
        ln = script(wd)["lines"][0]
        return [m for m in ("original", "mute") if ln.get(m)]
    edit.edit_line(wd, "c00-000", mode="original")
    assert modes() == ["original"]
    edit.edit_line(wd, "c00-000", mode="mute")
    assert modes() == ["mute"]
    edit.edit_line(wd, "c00-000", mode="dub")
    assert modes() == []


def test_an_added_line_leaves_the_other_ids_and_brings_its_character(wd, no_gemini):
    lid = edit.add_line(wd, 101.5, 103.0, "b", "Wait.", "待て", reading="まて")
    assert lid == "c00-002"
    assert [find_line(wd, f"c00-00{i}")[2]["lines"][i]["dub"] for i in range(3)] == ["やあ", "行け", "待て"]
    s = script(wd)
    assert s["segments"][2]["start"] == 1.5
    assert next(c for c in s["characters"] if c["speaker_id"] == "b")["voice"] == "Puck"


def test_edits_wait_while_the_directory_is_being_dubbed(wd, no_gemini):
    write_json(wd / "run.json", {"pid": os.getpid(), "started": 0, "until": None})
    before = (wd / "chapters/c00/script.json").read_bytes()
    with pytest.raises(StepError):
        edit.edit_line(wd, "c00-000", style="Angry.")
    assert (wd / "chapters/c00/script.json").read_bytes() == before


def test_marking_a_line_checked_leaves_the_script_alone(wd):
    path = wd / "chapters/c00/script.json"
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    edit.set_checked(wd, "c00-001", True)
    assert list(json.loads((wd / "studio/checked.json").read_text())) == ["c00-001"]
    edit.set_checked(wd, "c00-001", False)
    assert json.loads((wd / "studio/checked.json").read_text()) == {}
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


def test_edits_made_at_the_same_time_are_all_kept(wd, monkeypatch):
    # each edit reads the script, waits, and writes it back: without the lock the second write loses the first
    slow_read = edit.find_line

    def find_line(*a):
        found = slow_read(*a)
        time.sleep(0.2)
        return found
    monkeypatch.setattr(edit, "find_line", find_line)
    threads = [threading.Thread(target=edit.edit_line, args=(wd, f"c00-00{i}"), kwargs={"style": style})
               for i, style in enumerate(["Angry.", "Quiet."])]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert [ln["style"] for ln in script(wd)["lines"]] == ["Angry.", "Quiet."]


def test_edits_are_refused_while_a_run_holds_the_directory(wd, no_gemini):
    lock = _run_lock(wd)
    try:
        with pytest.raises(StepError):
            edit.edit_line(wd, "c00-000", style="Angry.")
    finally:
        os.close(lock)
    edit.edit_line(wd, "c00-000", style="Angry.")  # a run that has ended, however it ended, no longer counts
    assert script(wd)["lines"][0]["style"] == "Angry."


def test_a_run_json_left_by_a_crashed_run_does_not_block_edits(wd, no_gemini):
    os.close(_run_lock(wd))  # the lock file of a run that ended
    write_json(wd / "run.json", {"pid": os.getpid(), "started": 0, "until": None})  # a pid that is alive again
    edit.edit_line(wd, "c00-000", style="Angry.")
    assert script(wd)["lines"][0]["style"] == "Angry."


def test_a_line_id_written_without_padding_marks_the_same_line(wd):
    edit.set_checked(wd, "c0-1", True)
    assert [r["id"] for r in workdir.lines(wd)["lines"] if r["checked"]] == ["c00-001"]


def test_a_check_mark_does_not_survive_a_later_edit_of_the_line(wd, no_gemini):
    edit.set_checked(wd, "c00-000", True)
    edit.edit_line(wd, "c00-000", style="Angry.")
    assert not workdir.lines(wd)["lines"][0]["checked"]


def test_a_new_dub_drops_the_spelling_written_for_the_old_one(wd, no_gemini):
    edit.edit_line(wd, "c00-000", say="やーあ")
    edit.edit_line(wd, "c00-000", dub="よう", reading="よう")
    assert "say" not in script(wd)["lines"][0]
    edit.edit_line(wd, "c00-000", dub="おう", reading="おう", say="おーう")
    assert script(wd)["lines"][0]["say"] == "おーう"


def test_an_added_line_may_not_reach_into_the_next_chapter(wd, no_gemini):
    before = (wd / "chapters/c00/script.json").read_bytes()
    with pytest.raises(StepError):
        edit.add_line(wd, 158.0, 175.0, "b", "Wait.", "待て", reading="まて")
    assert (wd / "chapters/c00/script.json").read_bytes() == before


def test_a_line_added_to_a_chapter_without_speech_counts_in_the_dub_language(tmp_path, no_gemini):
    wd = tmp_path / "wd"
    write_json(wd / "chapters.json", [{"index": 0, "t0": 0.0, "t1": 60.0}])
    write_json(wd / "languages.json", {"source": "ja", "target": "en-US"})
    write_json(wd / "cast.json", [character("a", "Kore")])
    write_json(wd / "chapters/c00/script.json", {"characters": [], "segments": [], "lines": []})  # older runs
    edit.add_line(wd, 1.0, 3.0, "a", "待て", "Wait!", reading="wait")
    s = script(wd)
    assert s["languages"]["target"] == "en-US" and "max_syllables" in s["segments"][0]


def test_adding_a_line_asks_for_the_speakers_again(wd, no_gemini):
    d = wd / "chapters/c00"
    write_json(d / "vision/assignments.json", [])
    (d / "vision/assign.key").write_text(assign_key(script(wd)))
    assert assign_current(d)
    edit.add_line(wd, 103.0, 104.0, "a", "Wait.", "待て", reading="まて")
    assert not assign_current(d)


def test_a_suggestion_is_told_the_lines_around_it_in_time(wd, no_gemini, monkeypatch):
    edit.add_line(wd, 103.0, 104.0, "b", "Wait.", "待て", reading="まて")  # appended, but said before line 1
    prompts = []
    monkeypatch.setattr(edit, "_ask", lambda _wd, parts, _schema: prompts.append(parts[0]["text"]) or {"options": []})
    edit.suggest(wd, "c00-000")
    assert "次のセリフ: Wait." in prompts[0]


def job(name, f0, f1, track="p1"):
    return {"name": name, "track": track, "f0": f0, "f1": f1}


@pytest.fixture
def jobs_dir(wd):
    d = wd / "chapters/c00/lipsync"
    write_json(d / "jobs.json", {"fps": 24, "jobs": [job("j000_a", 0, 100), job("j001_a", 100, 200)]})
    return d


def test_turning_one_job_back_on_leaves_its_neighbour_off(wd, jobs_dir):
    write_json(jobs_dir / "off.json", [{"track": "p1", "f0": 0, "f1": 200}])  # turned off before a new plan
    edit.set_lipsync(wd, "c00/j000_a", True)
    spans = read_json(jobs_dir / "off.json")
    assert not is_off(job("j000_a", 0, 100), spans)
    assert is_off(job("j001_a", 100, 200), spans)


def test_a_job_that_only_reaches_into_an_off_span_keeps_its_lip_sync():
    spans = [{"track": "p1", "f0": 90, "f1": 300}]
    assert not is_off(job("j", 0, 100), spans)
    assert is_off(job("j", 0, 200), spans)
    assert not is_off(job("j", 0, 200, track="p2"), spans)


def test_the_same_voice_sample_asked_for_twice_at_once_is_made_for_both(tmp_path, monkeypatch):
    import io

    import numpy as np
    import soundfile as sf
    buf = io.BytesIO()
    sf.write(buf, np.zeros(2400, np.float32), 24000, format="WAV")
    monkeypatch.setattr(edit.gemini, "tts", lambda *a, **k: buf.getvalue())
    both = threading.Barrier(2)
    write = sf.write

    def write_then_wait(path, *a, **k):  # both requests have written before either moves its file in place
        write(path, *a, **k)
        both.wait(timeout=5)

    monkeypatch.setattr(edit.sf, "write", write_then_wait)
    got, errors = [], []

    def ask():
        try:
            got.append(edit.voice_sample(tmp_path, "Kore", "こんにちは"))
        except OSError as e:
            errors.append(e)

    threads = [threading.Thread(target=ask) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and len(got) == 2 and got[0].is_file()
    assert sorted(p.name for p in got[0].parent.iterdir()) == [got[0].name]
