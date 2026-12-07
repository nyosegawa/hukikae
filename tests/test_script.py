import pytest

from hukikae import lang as L
from hukikae import script as S
from hukikae.script import (
    fix_voice_candidates,
    merge_known,
    number_segments,
    problems,
    write_script,
)


def line(ids, speaker="s1", dub="やあ"):
    return {"segment_ids": ids, "speaker_id": speaker, "dub": dub}


def test_problems_reports_lines_that_would_break_later_stages():
    script = {"characters": [{"speaker_id": "s1"}],
              "lines": [line([0, 1]), line([5]), line([2, 4]), line([1]), line([3], "ghost"), line([])]}
    bad = {i for i, _ in problems(script, n_segments=5)}
    assert bad == {1, 2, 3, 4, 5}


def test_problems_accepts_a_valid_script():
    script = {"characters": [{"speaker_id": "a"}, {"speaker_id": "b"}],
              "lines": [line([0], "a"), line([1, 2], "b"), line([4], "a")]}
    assert problems(script, n_segments=5) == []


def test_merge_known_keeps_earlier_chapters_settings():
    known = [{"speaker_id": "tom", "name": "Tom", "voice": "v1", "dub_persona": "俺", "base_style": "calm"},
             {"speaker_id": "celia", "name": "Celia", "voice": "v2"},
             {"speaker_id": "barley", "name": "Barley", "voice": "v3"}]
    script = {"characters": [{"speaker_id": "tom", "name": "Thomas", "dub_persona": "僕", "base_style": "loud"}],
              "lines": [line([0], "tom"), line([1], "celia")]}
    merge_known(script, known)
    chars = {c["speaker_id"]: c for c in script["characters"]}
    assert chars["tom"]["voice"] == "v1" and chars["tom"]["dub_persona"] == "俺" and chars["tom"]["name"] == "Tom"
    assert chars["celia"]["voice"] == "v2"
    assert "barley" not in chars  # known but silent in this chapter


def test_voice_candidates_are_real_voices():
    voices = [{"id": "m1", "gender": "male"}, {"id": "m2", "gender": "male"}, {"id": "f1", "gender": "female"}]
    script = {"characters": [{"speaker_id": "a", "gender": "female", "voice_candidates": ["nope", "f1"]},
                             {"speaker_id": "b", "gender": "male", "voice_candidates": ["made-up"], "voice": "gone"}]}
    fix_voice_candidates(script, voices)
    a, b = script["characters"]
    assert a["voice_candidates"] == ["f1"]
    assert b["voice_candidates"] == ["m1", "m2"] and "voice" not in b


def test_a_line_dropped_for_its_speaker_leaves_its_segments_to_another():
    script = {"characters": [{"speaker_id": "s1"}], "lines": [line([0], "ghost"), line([0]), line([1], dub=" ")]}
    assert {i for i, _ in problems(script, n_segments=2)} == {0, 2}


def test_a_word_said_in_a_moment_may_still_be_a_word():
    [seg] = number_segments([{"start": 1.0, "end": 1.1, "text": "Oh."}], L.get("ja"))
    assert seg["max_mora"] >= 2


@pytest.mark.parametrize("bad", [[2, 5, 5], [5, 2, 5]])
def test_the_script_attempt_with_the_fewest_broken_lines_is_kept(monkeypatch, tmp_path, bad):
    asr = {"segments": [{"start": k, "end": k + 0.8, "text": "Hi."} for k in range(30)]}

    def attempt(n_bad):
        return {"characters": [{"speaker_id": "s1", "gender": "male", "voice_candidates": ["v1"]}],
                "lines": [{**line([99] if k < n_bad else [k]), "style": ""} for k in range(30)]}

    answers = iter([attempt(n) for n in bad])
    monkeypatch.setattr(S.gemini, "upload", lambda *a: {})
    monkeypatch.setattr(S.gemini, "media_part", lambda f: {})
    monkeypatch.setattr(S.gemini, "ask_json", lambda *a, **k: next(answers))
    script = write_script(tmp_path / "v.mp4", asr, [{"id": "v1", "gender": "male"}])
    assert len(script["lines"]) == 28
