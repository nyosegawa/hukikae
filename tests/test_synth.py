import numpy as np
import soundfile as sf

from hukikae import lang as L
from hukikae import synth as S
from hukikae.synth import (
    CER_RETRY,
    GAP,
    MIN_SLOT,
    SR,
    cer,
    energy_mismatch,
    fit_line,
    plan_slots,
    synthesize,
)


def script_with(spans):
    segs = [{"start": s, "end": e} for s, e in spans]
    return {"segments": segs, "lines": [{"segment_ids": [i]} for i in range(len(segs))]}


def test_slots_end_before_the_next_line():
    plans = plan_slots(script_with([(1.0, 2.0), (4.0, 5.5), (9.0, 9.5)]), duration=12.0)
    assert [round(p["slot"], 3) for p in plans] == [round(3.0 - GAP, 3), round(5.0 - GAP, 3), round(3.0 - GAP, 3)]


def test_overlapping_lines_keep_at_least_their_original_length():
    plans = plan_slots(script_with([(1.0, 4.0), (1.5, 2.5), (1.5, 1.6)]), duration=10.0)
    assert all(p["slot"] >= max(p["orig_dur"], MIN_SLOT) for p in plans)


def test_cer_ignores_tags_and_punctuation():
    assert cer("<laugh>やあ、元気？", "やあ元気") == 0.0
    assert cer("あいうえお", "あいうえか") == 0.2


def test_a_drawn_out_vowel_heard_once_is_not_a_misreading():
    assert cer("오오.", "오.") <= CER_RETRY and cer("いやだあああ！", "いやだ。") <= CER_RETRY
    assert cer("艦長。", "康照。") > CER_RETRY  # another word is still one


def test_a_line_with_a_voice_in_the_music_is_marked_for_the_mix():
    script = script_with([(1.0, 2.0), (3.0, 4.0), (5.0, 6.0)])
    script["segments"][2]["bed_voice"] = True
    script["lines"] = [{"segment_ids": [0]}, {"segment_ids": [1, 2]}]
    assert [p["bed_voice"] for p in plan_slots(script, duration=8.0)] == [False, True]


def test_energy_mismatch_compares_each_take_with_the_original_against_the_speaker():
    segments = [{"level_db": v} for v in (-20, -20, -20, -30, -20, -20)]
    lines = [{"segment_ids": [i], "speaker_id": "a" if i < 4 else "b"} for i in range(6)]
    results = [{"i": i, "take_db": -15.0} for i in range(6)]
    off = energy_mismatch(results, lines, segments)
    assert set(off) == {0, 1, 2, 3}  # b has too few lines to have a usual level
    assert off[3] == 10.0 and off[0] == 0.0


def test_a_muted_line_leaves_its_time_to_the_line_before():
    script = script_with([(1.0, 2.0), (2.5, 3.0), (6.0, 7.0)])
    script["lines"][1]["mute"] = True
    assert round(plan_slots(script, duration=10.0)[0]["slot"], 3) == round(5.0 - GAP, 3)


def test_of_the_takes_made_to_fit_a_slot_the_shortest_is_kept(monkeypatch, tmp_path):
    durs = iter([1.41, 0.66, 1.24, 0.92])  # as said, rapidly, then shortened twice but read slower
    monkeypatch.setattr(S, "synth", lambda text, voice, style: np.full(int(next(durs) * SR), 0.1, np.float32))
    monkeypatch.setattr(S, "shorten", lambda *a: {"dub": "短く", "reading": "みじかく"})
    monkeypatch.setattr(S, "stretch", lambda y, ratio, tmp: y[:round(len(y) / ratio)])
    line = {"dub": "元のセリフだよ", "reading": "もとのせりふだよ", "style": "", "speaker_id": "a", "transcript": "x"}
    ch = {"voice": "v", "base_style": "", "dub_persona": ""}
    take = fit_line(line, ch, {"i": 0, "slot": 0.48}, tmp_path, langs=(L.get("en"), L.get("ja")))
    assert take["text"] == "元のセリフだよ" and take["final_dur"] <= 0.48 + 1e-3


def one_line_script():
    return {"languages": {"source": "en", "target": "ja"},
            "characters": [{"speaker_id": "a", "voice": "v", "base_style": "", "dub_persona": ""}],
            "segments": [{"start": 0.0, "end": 1.0}],
            "lines": [{"segment_ids": [0], "speaker_id": "a", "dub": "あいうえお", "reading": "あいうえお", "style": "",
                       "transcript": "x"}]}


def test_a_retake_for_a_misreading_is_kept_only_if_it_reads_better(monkeypatch, tmp_path):
    for retake_heard, kept in (("かきくけこ", 0.1), ("あいうえお", 0.2)):
        takes = iter([0.1, 0.2])  # the first take, then the retake
        heard = iter(["あいかきく", retake_heard])
        monkeypatch.setattr(S, "synth", lambda text, voice, style, takes=takes: np.full(int(0.3 * SR), next(takes),
                                                                                        np.float32))
        monkeypatch.setattr(S, "speech_asr", lambda model, paths, *o, heard=heard: {p: {"text": next(heard)}
                                                                                   for p in paths})
        out = tmp_path / retake_heard
        [r] = synthesize(one_line_script(), 5.0, out)
        assert abs(sf.read(r["path"], dtype="float32")[0][0] - kept) < 1e-3
        assert r["cer"] == min(cer("あいうえお", "あいかきく"), cer("あいうえお", retake_heard))
        assert [p.name for p in out.glob("*.wav")] == ["000.wav"]
