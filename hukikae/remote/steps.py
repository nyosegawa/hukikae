"""Separation and tracking on Modal, for machines without a GPU.

    python -m modal run --detach -m hukikae.remote.steps::separate_main --input mix.wav --out-dir stems
    python -m modal run --detach -m hukikae.remote.steps::track_main --video video.mp4 --out-dir vision

The remote functions run `python -m hukikae.separate` (followed by `python -m hukikae.bedvox` on its music and
effects, so separate_main also writes bed_vocals.wav) and `python -m hukikae.track` unchanged. Files go through
the volume (jobs/<id>/), not through arguments, so hour-long inputs work. The Bandit checkpoint stays in the
volume: uploaded from --ckpt when given, otherwise downloaded from Zenodo once.

With --detach a remote call survives a lost connection; the local side keeps retrying for RETRY_SEC and
then fetches the outputs.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

import modal

VOLUME = "hukikae-steps"
VOL = "/vol"
BANDIT_REPO = "https://github.com/kwatcharasupat/bandit-v2.git"
BANDIT_COMMIT = "d5563d9031e95fdaa3e5a73d5020b9a0df61adb6"
BANDIT_DIR = "/opt/bandit-v2"
CKPT_REL = "bandit-v2/checkpoint-multi.ckpt"
CKPT_URL = "https://zenodo.org/records/12701995/files/checkpoint-multi.ckpt?download=1"
CKPT_SIZE = 446680129
CKPT_SHA256 = "abcfccf65446752a057f4a302c941479a54b7560ebf8d7bca039d2ea98e64cfc"
LANDMARKER_URL = ("https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/"
                  "face_landmarker.task")
LANDMARKER_SHA256 = "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"
CACHE = "/opt/hukikae-cache"
STEMS = ("speech", "music", "sfx")
# Separation is GPU-bound (about 12 GB): L40S took 147 s for 10 minutes of audio, L4 412 s at a similar cost.
# Tracking is bound by MediaPipe and decoding on the CPU, so the cheapest GPU is as fast as any.
SEPARATE_GPU, TRACK_GPU = "L40S", "T4"
RETRY_SEC = 30 * 60

bandit_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("git", "ffmpeg")
    .uv_pip_install("torch==2.5.1", "torchaudio==2.5.1", index_url="https://download.pytorch.org/whl/cu124")
    .uv_pip_install("pytorch-lightning==2.6.6", "librosa==0.11.0", "numpy==2.4.6", "soundfile==0.14.0",
                    "omegaconf==2.4.0", "tqdm==4.70.1")
    .uv_pip_install("demucs==4.1.0")  # bedvox, right after Bandit in the same job
    .run_commands(f"git clone {BANDIT_REPO} {BANDIT_DIR}", f"git -C {BANDIT_DIR} checkout {BANDIT_COMMIT}")
    .env({"PYTHONUNBUFFERED": "1", "PYTHONPATH": "/root", "TORCH_HOME": f"{VOL}/torch", "HF_HOME": f"{VOL}/hf"})
    .add_local_python_source("hukikae")
)

# mediapipe 0.10.21 declares numpy<2 but runs on numpy 2; the GUI builds of OpenCV need libGL, so they are
# replaced by the headless build.
VISION_OVERRIDES = ["numpy==2.4.6", "opencv-python; sys_platform == 'never'",
                    "opencv-contrib-python; sys_platform == 'never'"]
vision_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("curl", "ffmpeg")
    .uv_pip_install("torch==2.15.0", "torchvision==0.29.2")
    .run_commands("printf '%s\\n' " + " ".join(repr(x) for x in VISION_OVERRIDES) + " > /opt/overrides.txt")
    .uv_pip_install("transformers==5.26.0", "huggingface-hub==2.6.0", "kernels==0.19.1", "mediapipe==0.10.21",
                    "jax==0.7.1", "jaxlib==0.7.1", "protobuf==4.25.9", "numpy==2.4.6",
                    "opencv-python-headless==4.11.0.86", "trackers==2.7.1", "supervision==0.32.3",
                    "scenedetect==0.7.3", "scipy==1.17.1", "soundfile==0.14.0", "pillow==13.0.0",
                    extra_options="--override /opt/overrides.txt")
    .run_commands(f"mkdir -p {CACHE}", f"curl -fsSL -o {CACHE}/face_landmarker.task {LANDMARKER_URL}",
                  f"echo '{LANDMARKER_SHA256}  {CACHE}/face_landmarker.task' | sha256sum -c -",
                  "python -c 'import cv2, mediapipe'")
    .env({"PYTHONUNBUFFERED": "1", "PYTHONPATH": "/root", "HF_HOME": f"{VOL}/hf", "HUKIKAE_CACHE": CACHE})
    .add_local_python_source("hukikae")
)

app = modal.App("hukikae-steps")
volume = modal.Volume.from_name(VOLUME, create_if_missing=True)


@app.function(image=bandit_image, volumes={VOL: volume}, timeout=3600)
def fetch_checkpoint() -> None:
    """Download the Bandit checkpoint from Zenodo into the volume (slow: Zenodo serves about 1 MB/s)."""
    import hashlib
    import urllib.request

    dst = Path(VOL) / CKPT_REL
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp, digest = dst.with_suffix(".part"), hashlib.sha256()
    with urllib.request.urlopen(CKPT_URL, timeout=600) as r, tmp.open("wb") as f:
        while block := r.read(1 << 22):
            f.write(block)
            digest.update(block)
    if digest.hexdigest() != CKPT_SHA256:
        tmp.unlink()
        raise RuntimeError("Bandit checkpoint sha256 mismatch")
    tmp.rename(dst)
    volume.commit()


def _run_in_job(cmd: list[str], src: Path, out_dir: Path, then: list[list[str]] = ()) -> float:
    """Copy src from the volume to local disk, run cmd(local_in, local_out) and every then(local_out), copy the
    outputs back."""
    volume.reload()
    work = Path("/tmp/job")
    shutil.rmtree(work, ignore_errors=True)
    (work / "out").mkdir(parents=True)
    local_in = work / src.name
    shutil.copyfile(src, local_in)
    t0 = time.time()
    subprocess.run([sys.executable, *cmd, str(local_in), str(work / "out")], check=True)
    for more in then:
        subprocess.run([sys.executable, *more, str(work / "out")], check=True)
    seconds = time.time() - t0
    out_dir.mkdir(parents=True, exist_ok=True)
    for f in (work / "out").iterdir():
        if f.is_file():
            shutil.copyfile(f, out_dir / f.name)
    volume.commit()
    return seconds


@app.function(image=bandit_image, gpu=SEPARATE_GPU, cpu=2.0, memory=8192, volumes={VOL: volume},
              timeout=2 * 3600, scaledown_window=2)
def separate(input_rel: str, out_rel: str) -> dict:
    """Bandit's three stems, then Demucs's vocals of the music and effects (bedvox) on the same GPU."""
    seconds = _run_in_job(["-m", "hukikae.separate", "--repo", BANDIT_DIR, "--ckpt", f"{VOL}/{CKPT_REL}",
                           "--device", "cuda"], Path(VOL) / input_rel, Path(VOL) / out_rel,
                          then=[["-m", "hukikae.bedvox", "--device", "cuda"]])
    return {"seconds": round(seconds, 1), "outputs": {s: f"{out_rel}/{s}.wav" for s in (*STEMS, "bed_vocals")}}


@app.function(image=vision_image, gpu=TRACK_GPU, cpu=4.0, memory=8192, volumes={VOL: volume},
              timeout=3 * 3600, scaledown_window=2)
def track(video_rel: str, out_rel: str) -> dict:
    seconds = _run_in_job(["-m", "hukikae.track", "--device", "cuda"], Path(VOL) / video_rel, Path(VOL) / out_rel)
    return {"seconds": round(seconds, 1), "outputs": {"tracks": f"{out_rel}/tracks.json"}}


# ---------------------------------------------------------------------------------------------- local side

def _transient() -> tuple:
    import grpclib.exceptions

    return ConnectionError, TimeoutError, modal.exception.ConnectionError, grpclib.exceptions.StreamTerminatedError


def _retry(what: str, fn):
    started = time.time()
    while True:
        try:
            return fn()
        except _transient() as e:
            if time.time() - started > RETRY_SEC:
                raise
            print(f"[local] {what} failed ({type(e).__name__}: {e}); retrying in 15 s", flush=True)
            time.sleep(15)


def _wait(call):
    failing_since = None
    while True:
        try:
            return call.get(timeout=60)
        except TimeoutError:  # the call is still running
            failing_since = None
        except _transient() as e:
            failing_since = failing_since or time.time()
            if time.time() - failing_since > RETRY_SEC:
                raise
            print(f"[local] waiting failed ({type(e).__name__}); retrying in 15 s", flush=True)
            time.sleep(15)


def _upload(files: dict[str, Path]) -> None:
    def put():
        with volume.batch_upload(force=True) as batch:
            for remote, local in files.items():
                batch.put_file(str(local), remote)

    _retry("upload", put)


def _download(remote: str, local: Path) -> None:
    local.parent.mkdir(parents=True, exist_ok=True)
    part = local.with_name(local.name + ".part")

    def get():
        with part.open("wb") as f:
            volume.read_file_into_fileobj(remote, f)

    _retry(f"download of {remote}", get)
    part.replace(local)


def _ensure_checkpoint(local: Path | None) -> None:
    try:
        sizes = {e.path.lstrip("/"): e.size for e in volume.listdir(str(Path(CKPT_REL).parent))}
    except modal.exception.NotFoundError:
        sizes = {}
    if sizes.get(CKPT_REL) == CKPT_SIZE:
        return
    if local and local.exists():
        print(f"[local] uploading {local} to {VOLUME}:{CKPT_REL}", flush=True)
        _upload({CKPT_REL: local})
    else:
        print(f"[local] downloading the Bandit checkpoint from Zenodo into {VOLUME} (once)", flush=True)
        _wait(fetch_checkpoint.spawn())


def _run_job(fn, gpu: str, src: Path, fetch) -> None:
    """Upload src to a new job directory, run fn, fetch the outputs and delete the directory.

    When Modal stays unreachable, the directory is kept: the call may still finish and leave its outputs. So it is
    when the outputs cannot be fetched.
    """
    job = f"jobs/{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
    keep = False
    try:
        _upload({f"{job}/{src.name}": src})
        call = (fn.with_options(gpu=gpu) if gpu else fn).spawn(f"{job}/{src.name}", f"{job}/out")
        print(f"[local] {VOLUME}:{job} running as {call.object_id}", flush=True)
        try:
            result = _wait(call)
        except _transient():
            keep = True
            print(f"[local] gave up reaching Modal; outputs will be in {VOLUME}:{job}/out", flush=True)
            raise
        try:
            fetch(result["outputs"])
        except BaseException:  # the outputs took GPU time to make; keep them for another try at fetching
            keep = True
            print(f"[local] could not fetch the outputs; they stay in {VOLUME}:{job}/out", flush=True)
            raise
        print(f"[local] remote step took {result['seconds']}s", flush=True)
    finally:
        if not keep:
            try:
                _retry(f"removing {job}", lambda: volume.remove_file(job, recursive=True))
            except Exception as e:  # report, but keep the original error
                print(f"[local] could not remove {VOLUME}:{job}: {e}", flush=True)


@app.local_entrypoint()
def separate_main(input: str, out_dir: str, gpu: str = "", ckpt: str = "") -> None:
    """Write speech.wav, music.wav, sfx.wav and bed_vocals.wav for a local audio file into out_dir."""
    _ensure_checkpoint(Path(ckpt) if ckpt else None)
    out = Path(out_dir)
    _run_job(separate, gpu, Path(input),
             lambda outputs: [_download(remote, out / f"{stem}.wav") for stem, remote in outputs.items()])


@app.local_entrypoint()
def track_main(video: str, out_dir: str, gpu: str = "") -> None:
    """Write tracks.json for a local video into out_dir."""
    out = Path(out_dir)
    _run_job(track, gpu, Path(video), lambda outputs: _download(outputs["tracks"], out / "tracks.json"))
