"""Separate dialogue, music and effects with Bandit v2 (DnR v3 multi).

Bandit's chunked handler unfolds the whole input at once (about 11 GB per hour of audio), so inputs longer
than ONE_PASS_MAX_SEC are processed in blocks with MARGIN_SEC of context on each side and a short crossfade.
The handler's windows sit on a 1 s grid, so the blocks reproduce the one-pass result.

Bandit needs torchaudio <= 2.8, so this module runs in its own environment (or on Modal):
    python -m hukikae.separate <input.wav> <out_dir> --repo <bandit-v2 clone> --ckpt <checkpoint-multi.ckpt>
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import soundfile as sf

FS = 48000
STEMS = ("speech", "music", "sfx")
ONE_PASS_MAX_SEC = 150.0
BLOCK_SEC, MARGIN_SEC, XFADE_SEC = 60.0, 8.0, 1.0
MODEL_KWARGS = dict(  # bandit-v2 configs/models/bandit-mus64.yaml
    in_channels=1, band_type="musical", n_bands=64, normalize_channel_independently=False,
    treat_channel_as_feature=True, n_sqm_modules=8, emb_dim=128, rnn_dim=256, bidirectional=True, rnn_type="GRU",
    mlp_dim=512, hidden_activation="Tanh", hidden_activation_kwargs=None, complex_mask=True, use_freq_weights=True,
    n_fft=2048, win_length=2048, hop_length=512, window_fn="hann_window", wkwargs=None, power=None, center=True,
    normalized=True, pad_mode="reflect", onesided=True)


def load_separator(repo: Path, ckpt: Path, device: str):
    """Return fn(audio[n, ch]) -> {stem: array[n, ch]} backed by Bandit."""
    import torch

    sys.path.insert(0, str(repo))
    from src.models.bandit.bandit import Bandit
    from src.system.inference_handler import StandardTensorChunkedInferenceHandler

    model = Bandit(stems=list(STEMS), fs=FS, **MODEL_KWARGS)
    state = torch.load(ckpt, map_location="cpu", weights_only=False)["state_dict"]
    missing, _ = model.load_state_dict({k[6:]: v for k, v in state.items() if k.startswith("model.")}, strict=False)
    if missing:
        raise RuntimeError(f"checkpoint is missing {len(missing)} tensors, e.g. {missing[:3]}")
    model.float().eval().to(device)  # MPS has no float64
    handler = StandardTensorChunkedInferenceHandler(
        chunk_size_seconds=8.0, hop_size_seconds=1.0, inference_batch_size=4, fs=FS).to(device)

    def separate(audio: np.ndarray) -> dict:
        x = torch.from_numpy(np.ascontiguousarray(audio.T))[None].to(device)
        with torch.inference_mode():
            out = handler(x, model)
        return {s: out["estimates"][s]["audio"][0].float().cpu().numpy().T for s in STEMS}

    return separate


def separate_file(src: Path, out_dir: Path, fn, one_pass_max: float = ONE_PASS_MAX_SEC,
                  block: float = BLOCK_SEC, margin: float = MARGIN_SEC, xfade: float = XFADE_SEC,
                  stems: tuple[str, ...] = STEMS) -> None:
    """Write <out_dir>/<stem>.wav for every stem, separating long inputs block by block."""
    out_dir.mkdir(parents=True, exist_ok=True)
    with sf.SoundFile(src) as f:
        n, ch, sr = f.frames, f.channels, f.samplerate
        if n / sr <= one_pass_max:
            est = fn(f.read(dtype="float32", always_2d=True))
            for stem in stems:
                sf.write(out_dir / f"{stem}.wav", est[stem], sr, subtype="FLOAT")
            return
        B, M, X = int(block * sr), int(margin * sr), int(xfade * sr)
        writers = {s: sf.SoundFile(out_dir / f"{s}.wav", "w", sr, ch, subtype="FLOAT") for s in stems}
        tail, s = None, 0
        while s < n:
            e = n if n - (s + B) < max(X, B // 6) else s + B  # fold a short remainder into this block
            a, b = max(0, s - M), min(n, e + X + M)
            f.seek(a)
            est = fn(f.read(b - a, dtype="float32", always_2d=True))
            core_end = min(n, e + X)  # keep X extra samples to crossfade into the next block
            new_tail = {}
            for stem in stems:
                seg = est[stem][s - a:core_end - a].copy()
                if tail is not None:
                    k = len(tail[stem])
                    w = np.linspace(0.0, 1.0, k, dtype=np.float32)[:, None]
                    seg[:k] = tail[stem] * (1 - w) + seg[:k] * w
                writers[stem].write(seg[:e - s])
                new_tail[stem] = seg[e - s:]
            print(f"block {s / sr:.0f}-{e / sr:.0f}s of {n / sr:.0f}s", flush=True)
            tail, s = new_tail, e
        for w in writers.values():
            w.close()


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--repo", type=Path, required=True)
    ap.add_argument("--ckpt", type=Path, required=True)
    ap.add_argument("--device", default=None)
    args = ap.parse_args(argv)

    import torch

    device = args.device or ("cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available()
                             else "cpu")
    fn = load_separator(args.repo, args.ckpt, device)
    t0 = time.time()
    with tempfile.TemporaryDirectory() as td:
        src = args.input
        if sf.info(src).samplerate != FS:
            src = Path(td) / "in.wav"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", args.input, "-ar", str(FS), "-c:a", "pcm_f32le",
                            src], check=True)
        separate_file(src, args.out_dir, fn)
    print(f"separated {sf.info(args.input).duration:.0f}s on {device} in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
