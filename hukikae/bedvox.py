"""Find the voices that separation left in the music and effects (the bed) with Demucs (htdemucs, MIT license).

Bandit puts shouts, radio voices and voices under loud music partly or wholly into the music or effects stems,
where they stay in the dub as English. Demucs separates the vocals of a piece of music, and run on the bed it
returns those voices. The mix subtracts them from the bed under every dub line, and reconcile.py listens to them
to find and time those lines. Away from voices the vocals hold little, so the bed is not changed elsewhere.

Demucs runs on CUDA or the CPU, never on Apple's MPS: with torch 2.15 on MPS its vocals of a quiet bed came out
10 dB louder than the bed itself and full of clicks, and taking them out of the bed put a crackle behind the dub
lines. On the CPU ten minutes take about two minutes.

    python -m hukikae.bedvox <stems_dir> [--device cpu]
reads music.wav and sfx.wav in stems_dir and writes bed_vocals.wav there, at the same rate and channels.
"""
from __future__ import annotations

import argparse
import math
import os
import tempfile
import time
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from .separate import separate_file

MODEL = "htdemucs"


def load_vocals(device: str, sr: int):
    """Return fn(audio[n, ch] at sr) -> {"vocals": array[n, ch]} backed by Demucs."""
    import torch
    from demucs.api import Separator

    sep = Separator(model=MODEL, device=device, shifts=0)  # shifts=0: no random offset, so runs agree
    g = math.gcd(sr, sep.samplerate)

    def fn(audio: np.ndarray) -> dict:
        x = torch.from_numpy(np.ascontiguousarray(audio.T))
        with torch.inference_mode():
            _, stems = sep.separate_tensor(x, sr)  # resampled to the model's 44.1 kHz inside
        v = stems["vocals"].cpu().numpy().T
        v = resample_poly(v, sr // g, sep.samplerate // g, axis=0).astype(np.float32)[:len(audio)]
        v = np.pad(v, ((0, len(audio) - len(v)), (0, 0)))
        return {"vocals": v if audio.shape[1] > 1 else v.mean(axis=1, keepdims=True)}  # the model is stereo

    return fn


def bed_vocals(stems: Path, device: str) -> Path:
    out = stems / "bed_vocals.wav"
    with tempfile.TemporaryDirectory(dir=stems) as td:
        bed = Path(td) / "bed.wav"
        with sf.SoundFile(stems / "music.wav") as mu, sf.SoundFile(stems / "sfx.wav") as fx, \
                sf.SoundFile(bed, "w", mu.samplerate, mu.channels, subtype="FLOAT") as w:
            sr = mu.samplerate
            while len(y := mu.read(sr * 30, dtype="float32", always_2d=True)):
                w.write(y + fx.read(len(y), dtype="float32", always_2d=True))
        separate_file(bed, Path(td), load_vocals(device, sr), one_pass_max=0.0, stems=("vocals",))
        os.replace(Path(td) / "vocals.wav", out)
    return out


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stems", type=Path)
    ap.add_argument("--device", default=None)
    args = ap.parse_args(argv)

    import torch

    device = args.device or ("cuda" if torch.cuda.is_available() else "cpu")
    t0 = time.time()
    out = bed_vocals(args.stems, device)
    print(f"bed vocals of {sf.info(out).duration:.0f}s on {device} in {time.time() - t0:.0f}s -> {out}", flush=True)


if __name__ == "__main__":
    main()
