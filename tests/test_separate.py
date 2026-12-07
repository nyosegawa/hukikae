import numpy as np
import pytest
import soundfile as sf

from hukikae.separate import STEMS, separate_file

SR = 1000


def scaled_identity(audio):
    """A stand-in separator whose stems are fixed fractions of the input."""
    return {s: audio * w for s, w in zip(STEMS, (0.5, 0.3, 0.2))}


@pytest.mark.parametrize("seconds", [10.0, 10.05, 11.3, 2.5])
def test_blocks_reproduce_one_pass(tmp_path, seconds):
    rng = np.random.default_rng(0)
    audio = rng.standard_normal((int(seconds * SR), 2)).astype(np.float32)
    sf.write(tmp_path / "in.wav", audio, SR, subtype="FLOAT")
    separate_file(tmp_path / "in.wav", tmp_path / "out", scaled_identity, one_pass_max=1.0, block=2.0, margin=0.5,
                  xfade=0.2)
    for stem, w in zip(STEMS, (0.5, 0.3, 0.2)):
        out, sr = sf.read(tmp_path / "out" / f"{stem}.wav", dtype="float32", always_2d=True)
        assert sr == SR and out.shape == audio.shape
        np.testing.assert_allclose(out, audio * w, atol=1e-6)
