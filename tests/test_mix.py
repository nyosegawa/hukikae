import numpy as np
import soundfile as sf

from hukikae.mix import (CEILING, DUCK_BELOW_DB, DUCK_RANGE_DB, MAX_DEV_DB, SR, VOICE_LIFT_DB, mix,
                         reference_levels)


def make_inputs(tmp_path, seconds=12.0):
    rng = np.random.default_rng(1)
    n = int(seconds * SR)
    stems = tmp_path / "stems"
    stems.mkdir()
    speech = np.zeros((n, 2), np.float32)
    speech[int(2 * SR):int(5 * SR)] = rng.standard_normal((3 * SR, 2)) * 0.1
    music = (np.sin(2 * np.pi * 220 * np.arange(n) / SR)[:, None] * 0.05).repeat(2, axis=1).astype(np.float32)
    sf.write(stems / "speech.wav", speech, SR, subtype="FLOAT")
    sf.write(stems / "music.wav", music, SR, subtype="FLOAT")
    sf.write(stems / "sfx.wav", np.zeros((n, 2), np.float32), SR, subtype="FLOAT")
    sf.write(tmp_path / "original.wav", speech + music, SR, subtype="FLOAT")
    manifest = []
    for i, (start, reverb) in enumerate([(2.0, "medium"), (6.5, "none"), (9.97, "heavy")]):
        line = (rng.standard_normal(int(1.5 * 24000)) * 0.2).astype(np.float32)
        sf.write(tmp_path / f"{i}.wav", line, 24000)
        manifest.append({"i": i, "start": start, "orig_dur": 1.5, "path": str(tmp_path / f"{i}.wav"),
                         "reverb": reverb})
    return manifest, stems, tmp_path / "original.wav"


def test_result_does_not_depend_on_block_size(tmp_path):
    manifest, stems, original = make_inputs(tmp_path)
    a = sf.read(mix([dict(m) for m in manifest], stems, original, tmp_path / "a", block_sec=0.7), dtype="float32")[0]
    b = sf.read(mix([dict(m) for m in manifest], stems, original, tmp_path / "b", block_sec=30.0), dtype="float32")[0]
    assert a.shape == b.shape
    np.testing.assert_allclose(a, b, atol=2 / 32768)


def test_line_starts_at_its_time(tmp_path):
    manifest, stems, original = make_inputs(tmp_path)
    for name in ("music.wav", "speech.wav"):  # silence everything but the dub
        sf.write(stems / name, np.zeros((int(12 * SR), 2), np.float32), SR, subtype="FLOAT")
    out = sf.read(mix(manifest[1:2], stems, original, tmp_path / "out"), dtype="float32")[0][:, 0]
    onset = np.argmax(np.abs(out) > 1e-3) / SR
    assert abs(onset - 6.5) < 0.002


def rms_db(x):
    return 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12)


def test_reference_levels_keep_a_speaker_near_their_usual_level(tmp_path):
    rng = np.random.default_rng(2)
    n = int(20 * SR)
    speech = np.zeros((n, 2), np.float32)
    amps = {1: 0.1, 4: 0.1, 7: 0.1, 10: 0.1, 13: 0.0002, 16: 0.56}  # 13: the voice is not in the stem; 16: +15 dB
    for t, amp in amps.items():
        speech[t * SR:(t + 1) * SR] = rng.standard_normal((SR, 2)) * amp
    sf.write(tmp_path / "speech.wav", speech, SR, subtype="FLOAT")
    manifest = [{"start": float(t), "orig_dur": 1.0, "speaker_id": "a"} for t in amps]
    with sf.SoundFile(tmp_path / "speech.wav") as f:
        refs = dict(zip(amps, reference_levels(manifest, f)))
    usual = refs[1]
    assert abs(refs[13] - usual) < 1.0
    assert usual < refs[16] <= usual + MAX_DEV_DB + 0.5


def test_music_is_lowered_under_lines_whose_voice_is_in_it_until_it_sits_below_the_line(tmp_path):
    manifest, stems, original = make_inputs(tmp_path)
    n = int(12 * SR)
    sf.write(stems / "speech.wav", np.zeros((n, 2), np.float32), SR, subtype="FLOAT")
    silent = tmp_path / "silent.wav"
    sf.write(silent, np.zeros(int(2 * 24000), np.float32), 24000)
    lo, hi = DUCK_RANGE_DB
    for amp in (0.05, 0.5):  # a quiet bed is lowered by the least amount, a loud one further
        music = (np.sin(2 * np.pi * 220 * np.arange(n) / SR)[:, None] * amp).repeat(2, axis=1).astype(np.float32)
        sf.write(stems / "music.wav", music, SR, subtype="FLOAT")
        line = {"i": 0, "start": 4.0, "orig_dur": 2.0, "path": str(silent), "reverb": "none", "bed_voice": True}
        out = sf.read(mix([line], stems, original, tmp_path / f"out{amp}"), dtype="float32")[0][:, 0]
        drop = rms_db(out[int(4.5 * SR):int(5.5 * SR)]) - rms_db(out[int(8 * SR):int(9 * SR)])
        # no dialogue to measure, so the line sits at -20 dBFS plus the lift; the bed should end up DUCK_BELOW_DB
        # under it
        bed = rms_db(music[:, 0])
        assert abs(drop - np.clip(-20 + VOICE_LIFT_DB - DUCK_BELOW_DB - bed, lo, hi)) < 0.5
        assert drop < -5
        # when only a rise of the bed suggests a voice, a bed already well under the line stays as it is, and a
        # loud one is lowered no further than any other
        out = sf.read(mix([{**line, "bed_why": ["rise"]}], stems, original, tmp_path / f"rise{amp}"),
                      dtype="float32")[0][:, 0]
        drop = rms_db(out[int(4.5 * SR):int(5.5 * SR)]) - rms_db(out[int(8 * SR):int(9 * SR)])
        assert abs(drop - np.clip(-20 + VOICE_LIFT_DB - DUCK_BELOW_DB - bed, lo, 0.0)) < 0.5


def test_limiter_keeps_peaks_under_the_ceiling_without_delaying_the_audio(tmp_path):
    manifest, stems, original = make_inputs(tmp_path)
    n = int(12 * SR)
    for name in ("music.wav", "speech.wav"):
        sf.write(stems / name, np.zeros((n, 2), np.float32), SR, subtype="FLOAT")
    clicks = np.zeros((n, 2), np.float32)  # sparse spikes: loudness matching pushes them far past full scale
    clicks[int(3.0 * SR)::SR // 2] = 1.0
    sf.write(stems / "sfx.wav", clicks, SR, subtype="FLOAT")
    sf.write(original, np.random.default_rng(3).standard_normal((n, 2)).astype(np.float32) * 0.3, SR,
             subtype="FLOAT")
    out = sf.read(mix([], stems, original, tmp_path / "out"), dtype="float32")[0][:, 0]
    assert np.abs(out).max() <= CEILING * 1.02
    assert abs(np.argmax(np.abs(out) > 0.05) / SR - 3.0) < 0.002


def test_voices_in_the_bed_are_taken_out_under_a_line_to_the_end_of_the_voice_and_nowhere_else(tmp_path):
    manifest, stems, original = make_inputs(tmp_path)
    n = int(12 * SR)
    rng = np.random.default_rng(5)
    vocals = np.zeros((n, 2), np.float32)
    for a, b in ((4.0, 6.8), (9.0, 10.0)):  # a shout running 1.3 s past its line, and a voice with no line
        vocals[int(a * SR):int(b * SR)] = rng.standard_normal((int(b * SR) - int(a * SR), 2)) * 0.1
    music = (np.sin(2 * np.pi * 220 * np.arange(n) / SR)[:, None] * 0.05).repeat(2, axis=1).astype(np.float32)
    sf.write(stems / "speech.wav", np.zeros((n, 2), np.float32), SR, subtype="FLOAT")
    sf.write(stems / "music.wav", music + vocals, SR, subtype="FLOAT")
    sf.write(stems / "bed_vocals.wav", vocals, SR, subtype="FLOAT")
    silent = tmp_path / "silent.wav"
    sf.write(silent, np.zeros(int(1.5 * 24000), np.float32), 24000)
    line = {"i": 0, "start": 4.0, "orig_dur": 1.5, "path": str(silent), "reverb": "none"}
    out = sf.read(mix([line], stems, original, tmp_path / "out"), dtype="float32")[0][:, 0]
    seg = lambda a, b: out[int(a * SR):int(b * SR)]
    music_only = rms_db(seg(1.0, 3.0))
    assert abs(rms_db(seg(4.2, 6.6)) - music_only) < 1.0
    assert rms_db(seg(9.1, 9.9)) - music_only > 6


def test_kept_spans_bring_back_the_dialogue_stem(tmp_path):
    manifest, stems, original = make_inputs(tmp_path)  # the dialogue stem holds noise from 2 s to 5 s
    sf.write(stems / "music.wav", np.zeros((int(12 * SR), 2), np.float32), SR, subtype="FLOAT")
    out = sf.read(mix([], stems, original, tmp_path / "out", keep=[{"start": 2.5, "end": 3.5}]),
                  dtype="float32")[0][:, 0]
    kept, dropped = out[int(2.6 * SR):int(3.4 * SR)], out[int(4.0 * SR):int(4.8 * SR)]
    assert rms_db(kept) - rms_db(dropped) > 60
