"""Lay the dub lines over the music and effects stems and match the loudness of the original.

Each line starts where the original line started, at the level of the original speaker (reference_levels)
plus VOICE_LIFT_DB, with a high-pass and a reverb that fits the scene (the line's "reverb": none, light, medium
or heavy). The reverb convolves the line with a decaying noise impulse response. When the stems folder holds
bed_vocals.wav (the voices Demucs found in the music and effects, bedvox.py), they are taken out of the bed
around every original line, up to the ends of the voice the line overlaps (vox_spans). Where the original voice
is in the music or effects stem ("bed_voice"), those stems
are also lowered under the dub line until they sit DUCK_BELOW_DB under it, so the English recedes; with the
voices taken out, only as far as needed. Spans given with --keep take the original dialogue stem back in: sighs,
groans and screams that nobody dubs. Audio is processed in blocks, so memory does not grow with the length of
the video. The high-pass and reverb are linear and time-invariant, so applying them per line, tail included,
gives the same result as applying them to the whole voice track. ffmpeg matches the loudness of the original
and, if peaks would pass -1 dBFS, limits them.

    python -m hukikae.mix <manifest.json> <stems_dir> <original.wav> <out_dir> [--video in.mp4] [--keep keep.json]
Output: <out_dir>/dub_mix.wav, and <out_dir>/dubbed.mp4 when --video is given.
"""
from __future__ import annotations

import argparse
import math
import re
import subprocess
from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import butter, fftconvolve, lfilter, resample_poly

from .util import ffmpeg, mux, read_json

SR = 48000
BLOCK_SEC = 30.0
TAIL_SEC = 3.0    # reverb tail kept after each line
PRE_SEC = 0.25    # silence fed to the effects before each line so they start from rest
CEILING = 0.89    # -1 dBFS
LOUDNESS_TOL = 0.2   # LUFS the dub may fall short of the original after limiting
MAX_EXTRA_DB = 3.0   # the most the gain is raised in one step to make up for limiting
# the dub voice against the music and effects, above the original dialogue's balance; at 6 dB, with the ducking
# at 12 dB under the line, the music and effects of four dubs fell 3 to 8 dB under the ducked lines (median) and
# up to 3 dB everywhere else, and an English ASR heard no more of the original voice at these gentler values
VOICE_LIFT_DB = 3.0
HIGHPASS_HZ = 80.0   # first order, -3 dB here
# decay time of the impulse response (RT60, s) and its energy against the dry voice (dB); on a 0.5 s noise burst
# they measure 0.73 s / -30.6 dB, 0.82 s / -24.2 dB and 1.10 s / -18.4 dB
REVERB = {"none": None, "light": (0.40, -31.55), "medium": (0.52, -25.38), "heavy": (0.89, -20.18)}
REVERB_PREDELAY = 0.025
REVERB_DAMP_HZ = 8000.0  # the reverberation is a little darker than the voice
SILENT_DB = -120.0
MIN_ACTIVE = 0.3   # a stem this rarely above its floor under a line says little about the original level
BED_DB = 15.0      # the stem this far below the original audio: the voice is in the music or effects
LOCAL_SEC = 30.0   # lines of the same speaker this close set the speaker's usual level
MAX_DEV_DB = 6.0   # how far a line may stray from that level
DUCK_BELOW_DB = 6.0           # music and effects under a line whose original voice is in them are lowered
DUCK_RANGE_DB = (-12.0, -6.0)  # until this far below the line, by at least 6 and at most 12 dB
DUCK_RAMP = 0.15
KEEP_RAMP = 0.05   # fades of the original non-verbal voices kept from the dialogue stem
VOX_PAD = (0.3, 0.5)  # s before and after each original line where the voices found in the bed are taken out
VOX_RAMP = 0.1
VOX_FLOOR_DB = -45.0  # the voices found in the bed are this loud where someone speaks (about -50 elsewhere)
VOX_REACH = 1.5       # s the span may grow on either side to take in the rest of a voice it overlaps
VOX_GAP = 0.15        # s of quiet that ends that voice


def active_rms_db(x: np.ndarray, floor_db: float = -50.0) -> float:
    """RMS level in dBFS over the frames that are not silent."""
    frame = int(0.02 * SR)
    n = len(x) // frame
    if n == 0:
        return SILENT_DB
    rms = np.sqrt(np.mean(x[: n * frame].reshape(n, frame) ** 2, axis=1) + 1e-12)
    act = rms[20 * np.log10(rms) > floor_db]
    return float(20 * np.log10(np.sqrt(np.mean(act ** 2)))) if len(act) else SILENT_DB


def integrated_loudness(path: Path) -> float:
    """Integrated loudness in LUFS, measured by ffmpeg while streaming the file."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128=framelog=quiet",
                        "-f", "null", "-"], capture_output=True, text=True, check=True)
    return float(re.findall(r"I:\s+(-?[\d.]+|-inf) LUFS", r.stderr)[-1])


def read_block(f: sf.SoundFile, start: int, n: int, ch: int = 2) -> np.ndarray:
    """n samples from start, zero-padded past the end, as (n, ch)."""
    out = np.zeros((n, ch), np.float32)
    if start < f.frames and n > 0:
        f.seek(start)
        y = f.read(min(n, f.frames - start), dtype="float32", always_2d=True)
        out[:len(y)] = y[:, :ch] if y.shape[1] >= ch else np.repeat(y[:, :1], ch, axis=1)
    return out


def active_share(x: np.ndarray, floor_db: float = -50.0) -> float:
    frame = int(0.02 * SR)
    n = len(x) // frame
    if n == 0:
        return 0.0
    rms = np.sqrt(np.mean(x[: n * frame].reshape(n, frame) ** 2, axis=1) + 1e-12)
    return float(np.mean(20 * np.log10(rms) > floor_db))


def reference_levels(manifest: list[dict], speech: sf.SoundFile, original: sf.SoundFile | None = None) -> list[float]:
    """The level each line is mixed at: the original speaker's level, kept near that speaker's usual level.

    A line's own reference is the RMS of the non-silent frames of the dialogue stem under it. It is not used
    when the stem is far below the original audio there (the voice went into the music or effects) or mostly
    silent. Each line then takes the median of the usable references
    of the same speaker within LOCAL_SEC (of anyone nearby when the speaker has none), and a usable reference
    may stray from that median by at most MAX_DEV_DB, so a shout stays louder than talk but one line does not
    jump out."""
    levels, usable = [], []
    for m in manifest:
        a, b = int(m["start"] * SR), int((m["start"] + m["orig_dur"]) * SR)
        stem = read_block(speech, a, b - a).mean(axis=1)
        level = active_rms_db(stem)
        ok = level > SILENT_DB and active_share(stem) >= MIN_ACTIVE
        if ok and original is not None:
            ok = level > active_rms_db(read_block(original, a, b - a).mean(axis=1)) - BED_DB
        levels.append(level)
        usable.append(ok)
    good = [i for i, ok in enumerate(usable) if ok]
    overall = float(np.median([levels[i] for i in good])) if good else -20.0
    out = []
    for i, m in enumerate(manifest):
        near = [j for j in good if abs(manifest[j]["start"] - m["start"]) <= LOCAL_SEC]
        same = [j for j in near if manifest[j].get("speaker_id") == m.get("speaker_id")]
        pool = same or near
        local = float(np.median([levels[j] for j in pool])) if pool else overall
        out.append(float(np.clip(levels[i], local - MAX_DEV_DB, local + MAX_DEV_DB)) if usable[i] else local)
    return out


def span_weight(spans: list[tuple[float, float]], b0: int, n: int, ramp: float) -> np.ndarray | None:
    """Per sample of [b0, b0 + n): 1 inside a span, falling linearly to 0 over ramp seconds outside it.
    None when no span reaches the block."""
    t0, t1 = b0 / SR, (b0 + n) / SR
    near = [(a, b) for a, b in spans if a - ramp < t1 and b + ramp > t0]
    if not near:
        return None
    t = (b0 + np.arange(n)) / SR
    w = np.zeros(n, np.float32)
    for a, b in near:
        w = np.maximum(w, np.clip(1 - np.maximum(a - t, t - b) / ramp, 0, 1))
    return w


def duck_gain(ducks: list[tuple[float, float, float]], b0: int, n: int) -> np.ndarray | None:
    """Gain per sample of [b0, b0 + n) for spans (start, end, dB), with DUCK_RAMP fades; None if none apply."""
    gain = None
    for a, b, db in ducks:
        if (w := span_weight([(a, b)], b0, n, DUCK_RAMP)) is not None:
            g = 1 - (1 - 10 ** (db / 20)) * w
            gain = g if gain is None else np.minimum(gain, g)
    return gain


def duck_depths(manifest: list[dict], levels: list[float], music: sf.SoundFile, sfx: sf.SoundFile,
                vocals: sf.SoundFile | None = None) -> list[tuple]:
    """(start, end, dB) for every line whose original voice is in the music or effects: the bed is lowered until
    it is DUCK_BELOW_DB under the line, within DUCK_RANGE_DB, so a loud English voice there recedes further.
    When the voices found in the bed (vocals) are taken out of it, or the only sign of the voice is the bed rising
    during the line ("rise" in bed_why), which music can do too, the bed is lowered only as far as needed, with
    no minimum."""
    out = []
    for m, level in zip(manifest, levels):
        if m.get("bed_voice"):
            a, b = int(m["start"] * SR), int((m["start"] + m["orig_dur"]) * SR)
            bed = read_block(music, a, b - a) + read_block(sfx, a, b - a)
            if vocals is not None:
                bed -= read_block(vocals, a, b - a)
            bed = active_rms_db(bed.mean(axis=1))
            lo, hi = DUCK_RANGE_DB
            if vocals is not None or m.get("bed_why") == ["rise"]:
                hi = 0.0
            db = float(np.clip(level + VOICE_LIFT_DB - DUCK_BELOW_DB - bed, lo, hi))
            out.append((m["start"] - 0.05, m["start"] + m["orig_dur"] + 0.1, db))
    return out


def frame_levels(f: sf.SoundFile, hop_sec: float = 0.02) -> np.ndarray:
    """dBFS of each hop_sec frame of a whole file, read in blocks."""
    hop, out = int(hop_sec * SR), []
    f.seek(0)
    while len(y := f.read(hop * 1500, dtype="float32", always_2d=True)):
        n = len(y) // hop
        out.append(20 * np.log10(np.sqrt(np.mean(y[:n * hop].mean(axis=1).reshape(n, hop) ** 2, axis=1)) + 1e-9))
    return np.concatenate(out) if out else np.zeros(0)


def vox_spans(manifest: list[dict], vocals: sf.SoundFile, hop_sec: float = 0.02) -> list[tuple[float, float]]:
    """Where the voices found in the bed are taken out: each original line with VOX_PAD, grown by up to VOX_REACH
    on either side while the voice it overlaps goes on, since a line's times can miss the end of a shout."""
    on = frame_levels(vocals, hop_sec) > VOX_FLOOR_DB
    reach, gap = int(VOX_REACH / hop_sec), int(VOX_GAP / hop_sec)

    def grow(k: int, step: int) -> int:
        last, j = k, k
        while 0 <= j + step < len(on) and abs(j + step - k) <= reach:
            j += step
            if on[j]:
                last = j
            elif abs(j - last) > gap:
                break
        return last

    out = []
    for m in manifest:
        a = max(0, int((m["start"] - VOX_PAD[0]) / hop_sec))
        b = min(len(on) - 1, int((m["start"] + m["orig_dur"] + VOX_PAD[1]) / hop_sec))
        if b > a:
            out.append((grow(a, -1) * hop_sec, (grow(b, 1) + 1) * hop_sec))
    return out


@lru_cache(maxsize=None)
def reverb_ir(name: str) -> np.ndarray | None:
    """Impulse response of the reverberation alone, without the dry voice: noise decaying by 60 dB in RT60
    after a short pre-delay, a little darker than the voice, with the energy REVERB gives against the voice.
    The noise has a fixed seed, so every run sounds the same."""
    if REVERB.get(name) is None:
        return None
    rt60, wet_db = REVERB[name]
    t = np.arange(int(min(TAIL_SEC, 1.5 * rt60) * SR)) / SR
    h = np.random.default_rng(0).standard_normal(len(t)) * np.exp(-6.91 * t / rt60) * np.clip(t / 0.01, 0, 1)
    h = lfilter(*butter(1, REVERB_DAMP_HZ, "lowpass", fs=SR), h)
    h *= np.sqrt(10 ** (wet_db / 10) / np.sum(h ** 2))
    return np.concatenate([np.zeros(int(REVERB_PREDELAY * SR)), h]).astype(np.float32)


def render_line(m: dict, level_db: float, default_reverb: str) -> tuple[int, np.ndarray]:
    """One line at the reference level with effects, as (first sample, (len, 2))."""
    y, ysr = sf.read(m["path"], dtype="float32")
    y = resample_poly(y.mean(axis=1) if y.ndim > 1 else y, SR, ysr).astype(np.float32)
    m["gain_db"] = float(np.clip(level_db - active_rms_db(y), -18, 18))
    y *= 10 ** ((m["gain_db"] + VOICE_LIFT_DB) / 20)
    ir = reverb_ir(m.get("reverb") or default_reverb)
    tail = 0 if ir is None else int(TAIL_SEC * SR)
    a = int(m["start"] * SR)
    pre = min(a, int(PRE_SEC * SR))
    y = np.concatenate([np.zeros(pre, np.float32), y, np.zeros(tail, np.float32)])
    y = lfilter(*butter(1, HIGHPASS_HZ, "highpass", fs=SR), y)
    if ir is not None:
        y = y + fftconvolve(y, ir)[:len(y)]
    st = np.stack([y, y], axis=1).astype(np.float32)
    if tail:
        k = int(0.5 * SR)
        st[-k:] *= np.linspace(1.0, 0.0, k, dtype=np.float32)[:, None]
    return a - pre, st


def mix(manifest: list[dict], stems: Path, original: Path, out_dir: Path, default_reverb: str = "light",
        block_sec: float = BLOCK_SEC, keep: list[dict] | None = None) -> Path:
    """keep: spans {start, end} of the dialogue stem to keep (sighs, groans and screams nobody dubs)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    n = sf.info(stems / "music.wav").frames
    B = int(block_sec * SR)
    manifest = sorted(manifest, key=lambda m: m["start"])
    raw_path, out_path = out_dir / "dub_mix.raw.wav", out_dir / "dub_mix.wav"
    kept = [(k["start"], k["end"]) for k in keep or []]

    peak, nxt, live = 0.0, 0, []
    with ExitStack() as stack:
        speech, music, sfx, orig = (stack.enter_context(sf.SoundFile(p)) for p in (
            stems / "speech.wav", stems / "music.wav", stems / "sfx.wav", original))
        vocals = (stack.enter_context(sf.SoundFile(stems / "bed_vocals.wav"))
                  if (stems / "bed_vocals.wav").exists() else None)
        raw = stack.enter_context(sf.SoundFile(raw_path, "w", SR, 2, subtype="FLOAT"))
        if {f.samplerate for f in (speech, music, sfx, vocals) if f is not None} != {SR}:
            raise ValueError(f"stems must be {SR} Hz")
        levels = reference_levels(manifest, speech, orig if orig.samplerate == SR else None)
        ducks = duck_depths(manifest, levels, music, sfx, vocals)
        lines = vox_spans(manifest, vocals) if vocals is not None else []
        for b0 in range(0, n, B):
            b1 = min(n, b0 + B)
            out = read_block(music, b0, b1 - b0) + read_block(sfx, b0, b1 - b0)
            wk = span_weight(kept, b0, b1 - b0, KEEP_RAMP)
            if vocals is not None and (wv := span_weight(lines, b0, b1 - b0, VOX_RAMP)) is not None:
                if wk is not None:  # a kept scream keeps the part of it that is in the bed
                    wv = wv * (1 - wk)
                out -= read_block(vocals, b0, b1 - b0) * wv[:, None]
            if (g := duck_gain(ducks, b0, b1 - b0)) is not None:
                out *= g[:, None]
            if wk is not None:
                out += read_block(speech, b0, b1 - b0) * wk[:, None]
            while nxt < len(manifest) and int((manifest[nxt]["start"] - PRE_SEC) * SR) < b1:
                live.append(render_line(manifest[nxt], levels[nxt], default_reverb))
                nxt += 1
            for a, st in live:
                lo, hi = max(a, b0), min(a + len(st), b1)
                if hi > lo:
                    out[lo - b0:hi - b0] += st[lo - a:hi - a]
            live = [(a, st) for a, st in live if a + len(st) > b1]
            peak = max(peak, float(np.abs(out).max(initial=0.0)))
            raw.write(out)

    target, current = integrated_loudness(original), integrated_loudness(raw_path)
    gain_db = target - current if math.isfinite(target) and math.isfinite(current) else 0.0
    # limiting the peaks lowers the loudness, so raise the gain by what is missing and limit again
    for _ in range(4):
        limit = peak * 10 ** (gain_db / 20) > CEILING
        chain = [f"volume={gain_db:.3f}dB"]
        if limit:  # level=0: no make-up gain; latency=1: the look-ahead does not delay the audio
            chain.append(f"alimiter=limit={CEILING}:attack=5:release=100:level=0:latency=1")
        ffmpeg("-i", raw_path, "-af", ",".join(chain), "-c:a", "pcm_s16le", out_path)
        result = integrated_loudness(out_path)
        if not (limit and math.isfinite(target) and target - result > LOUDNESS_TOL):
            break
        gain_db += min(target - result, MAX_EXTRA_DB)
    raw_path.unlink()
    print(f"loudness: original {target:.1f} LUFS, dub {result:.1f} LUFS, gain {gain_db:+.1f} dB, "
          f"limiter {'on' if limit else 'off'}", flush=True)
    return out_path


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest", type=Path)
    ap.add_argument("stems", type=Path)
    ap.add_argument("original", type=Path, help="original audio, for the loudness target")
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--video", type=Path)
    ap.add_argument("--reverb", default="light", choices=list(REVERB))
    ap.add_argument("--keep", type=Path, help="JSON list of {start, end}: spans of the dialogue stem to keep")
    args = ap.parse_args(argv)
    keep = read_json(args.keep) if args.keep else None
    out = mix(read_json(args.manifest), args.stems, args.original, args.out_dir, args.reverb, keep=keep)
    if args.video:
        mux(args.video, out, args.out_dir / "dubbed.mp4")


if __name__ == "__main__":
    main()
