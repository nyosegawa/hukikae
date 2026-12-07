from hukikae import cast as cast_module
from hukikae.cast import pick_candidates
from hukikae.util import read_json, write_json

VOICES = [{"id": f"m{i}", "gender": "male"} for i in range(1, 5)] + [{"id": "f1", "gender": "female"}]


def character(speaker_id, candidates, gender="male", **extra):
    return {"speaker_id": speaker_id, "gender": gender, "voice_candidates": candidates, **extra}


def test_candidates_skip_voices_that_others_have():
    assert pick_candidates(character("a", ["m1", "m2"]), {"m1"}, VOICES) == ["m2"]


def test_when_every_candidate_is_taken_free_voices_of_the_same_gender_are_tried():
    assert pick_candidates(character("a", ["m1", "m2"]), {"m1", "m2"}, VOICES) == ["m3", "m4"]


def test_a_shared_voice_is_used_only_when_no_voice_of_the_gender_is_free():
    assert pick_candidates(character("a", ["m1"]), {"m1", "m2", "m3", "m4"}, VOICES) == ["m1"]


def test_characters_with_the_same_candidates_get_different_voices(tmp_path, monkeypatch):
    def first_candidate(script, ch, candidates, *args):
        ch["voice"], ch["casting_reason"] = candidates[0], ""

    monkeypatch.setattr(cast_module, "cast_character", first_candidate)
    path = tmp_path / "script.json"
    write_json(path, {"characters": [character("announcer", ["m1", "m2"]), character("scientist", ["m1", "m2"]),
                                     character("leader", ["m2", "m1"])],
                      "lines": [{"speaker_id": s} for s in ("announcer", "scientist", "leader")]})
    known = [character("tom", ["m1"], voice="m1")]  # cast in an earlier chapter
    cast_module.cast(path, tmp_path / "speech.wav", tmp_path / "casting", known=known, voices=VOICES)
    voices = [ch["voice"] for ch in read_json(path)["characters"]]
    assert len(set(voices)) == 3 and "m1" not in voices
