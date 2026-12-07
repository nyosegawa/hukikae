"""Lip-sync the jobs from hukikae.lipsync with TBDub Student (2 steps) on Modal H100s.

    python -m modal run --detach -m hukikae.remote.tbdub::main --jobs-dir <dir>[,<dir>...] [--gpus 4] [--force]
    python -m modal run --detach -m hukikae.remote.tbdub::main --jobs-list <dirs.json> [--gpus 4] [--force]

--jobs-list names a JSON list of the folders, for paths that may have a comma in them.

Jobs are spread over up to --gpus containers, longest first; each container loads the model once. A job
whose output was made from its current crop and audio is skipped, and so is one that already failed on them
or that off.json turns off (hukikae.lipsync.to_run), so a rerun only runs what changed; --force runs every job
that is not turned off. The weights are downloaded into the volume on the first run (set HF_TOKEN locally to
use a Hugging Face token).
Output: <jobs_dir>/<name>_out.mp4 and <name>_out.key (see hukikae.lipsync.input_key), or <name>_out.failed
with the key and the error
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import modal

VOLUME = "hukikae-tbdub"
VOL = "/vol"
CKPT_DIR = f"{VOL}/checkpoints"
REPO_URL = "https://github.com/TaoLiveAIGC/TBDub.git"
REPO_COMMIT = "19e18e4ba8e2a19e6716cb38110ee2de1dae9bb3"
REPO_DIR = "/opt/TBDub"
# TBDub finds the face with MediaPipe's full-range detector, which misses some faces as large as in our crops
# (none found in 3 of 110 jobs of a 10-minute clip, a face track broken in 2 more); the patch asks the
# short-range detector in the frames where the full-range one finds nothing.
NEAR_FACES_PATCH = "tbdub_near_faces.patch"
HF_FILES = [  # (repo, files, subdirectory of CKPT_DIR), as listed in the TBDub README
    ("TaoLiveAIGC/TBDub", ["config.json", "null_prompt_emb.pt", "tbdub_student.safetensors"], ""),
    ("KlingTeam/X-Dub", ["Wan2.2_VAE.safetensors"], ""),
    ("facebook/hubert-large-ll60k", ["config.json", "preprocessor_config.json", "pytorch_model.bin"],
     "hubert-large-ll60k"),
]
LANDMARKER_URL = ("https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/"
                  "face_landmarker.task")
LANDMARKER_SHA256 = "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"
H100_USD_PER_HOUR = 4.29

image = (
    modal.Image.debian_slim(python_version="3.10")
    .apt_install("git", "ffmpeg", "curl", "libgl1", "libglib2.0-0", "libportaudio2")
    .pip_install("torch==2.9.0", "torchvision==0.24.0", index_url="https://download.pytorch.org/whl/cu128")
    .add_local_file(Path(__file__).with_name(NEAR_FACES_PATCH), f"/opt/{NEAR_FACES_PATCH}", copy=True)
    .run_commands(f"git clone {REPO_URL} {REPO_DIR}", f"git -C {REPO_DIR} checkout {REPO_COMMIT}",
                  f"git -C {REPO_DIR} apply /opt/{NEAR_FACES_PATCH}", f"pip install -r {REPO_DIR}/requirements.txt")
    .env({"PYTHONUNBUFFERED": "1", "TBDUB_CHECKPOINT_DIR": CKPT_DIR})
    .add_local_python_source("hukikae")
)
app = modal.App("hukikae-tbdub", image=image)
volume = modal.Volume.from_name(VOLUME, create_if_missing=True)
hf_secrets = [modal.Secret.from_dict({"HF_TOKEN": os.environ["HF_TOKEN"]})] if os.environ.get("HF_TOKEN") else []


def _sha256(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1 << 26):
            digest.update(block)
    return digest.hexdigest()


@app.function(volumes={VOL: volume}, secrets=hf_secrets, cpu=4.0, memory=8192, timeout=3600)
def download_weights() -> None:
    """Fetch the README file set into the volume and verify it; does nothing when it is already there."""
    import urllib.request

    from huggingface_hub import hf_hub_download

    root = Path(CKPT_DIR)
    marker = root / ".complete.json"
    if marker.exists() and all((root / f).is_file() for f in json.loads(marker.read_text())):
        return
    root.mkdir(parents=True, exist_ok=True)
    files = []
    for repo, names, sub in HF_FILES:
        for name in names:
            path = Path(hf_hub_download(repo, name, local_dir=str(root / sub if sub else root)))
            files.append(str(path.relative_to(root)))
            print(f"[download] {repo}/{name}", flush=True)
    landmarker = root / "face_landmarker.task"
    urllib.request.urlretrieve(LANDMARKER_URL, landmarker)
    if _sha256(landmarker) != LANDMARKER_SHA256:
        raise RuntimeError("face_landmarker.task sha256 mismatch")
    expected = json.loads((root / "config.json").read_text())["variants"]["student"]["checkpoint_sha256"]
    if _sha256(root / "tbdub_student.safetensors") != expected:
        raise RuntimeError("tbdub_student.safetensors sha256 mismatch")
    marker.write_text(json.dumps([*files, "face_landmarker.task"]))
    volume.commit()


def student_argv(video, audio, name: str, out_dir) -> list[str]:
    return ["--video", str(video), "--audio", str(audio), "--inference-mode", "student", "--num-student-steps", "2",
            "--sigma-shift", "1.0", "--motion-from-latents", "--seed", "42", "--output-dir", str(out_dir),
            "--checkpoint-dir", CKPT_DIR, "--sample-name", name]


# .map hands the next input over at once, so an idle container only costs money: stop it right away
@app.cls(gpu="H100", volumes={VOL: volume}, cpu=8.0, memory=65536, timeout=3600, max_containers=4,
         scaledown_window=5)
class TBDub:
    @modal.enter()
    def load(self):
        os.chdir(REPO_DIR)
        sys.path.insert(0, REPO_DIR)
        import inference

        self.inf = inference
        self.work = Path("/tmp/jobs")
        self.work.mkdir(parents=True, exist_ok=True)
        args = inference.parse_args(student_argv("/tmp/none.mp4", "/tmp/none.wav", "none", self.work / "out"))
        self.pipeline, self.prompt = inference.build_pipeline(args)

    @modal.method()
    def run(self, job: dict) -> dict:
        t0 = time.time()
        v, a = self.work / f"{job['name']}.mp4", self.work / f"{job['name']}.wav"
        v.write_bytes(job["video"])
        a.write_bytes(job["audio"])
        try:
            args = self.inf.parse_args(student_argv(v, a, job["name"], self.work / "out"))
            sample = self.inf.preprocess_inputs(args.video, args.audio, args)
            out = Path(self.inf.run_inference(self.pipeline, self.prompt, sample, job["name"], args))
            res = {"key": job["key"], "ok": True, "video": out.read_bytes()}
            out.unlink()
        except Exception as e:  # one bad job must not stop the others
            import traceback

            traceback.print_exc()
            res = {"key": job["key"], "ok": False, "error": repr(e)}
        finally:
            v.unlink(missing_ok=True)
            a.unlink(missing_ok=True)
        res["seconds"] = time.time() - t0
        return res


@app.local_entrypoint()
def main(jobs_dir: str = "", gpus: int = 4, force: bool = False, jobs_list: str = "") -> None:
    # local only; the container image lacks their dependencies
    from hukikae.lipsync import input_key, is_off, off_spans, synced, to_run

    dirs = json.loads(Path(jobs_list).read_text()) if jobs_list else [d for d in jobs_dir.split(",") if d]
    if not dirs:
        raise SystemExit("give --jobs-dir or --jobs-list")
    todo, total = {}, 0
    for d in map(Path, dirs):
        jobs = json.loads((d / "jobs.json").read_text())["jobs"]
        total += len(jobs)
        spans = off_spans(d)
        for j in [j for j in jobs if not is_off(j, spans)] if force else to_run(d):
            todo[f"{d}::{j['name']}"] = (d, j)
    print(f"{len(todo)} of {total} jobs to run on up to {gpus} H100", flush=True)
    if not todo:
        return
    download_weights.remote()

    sent = {}

    def payloads():  # longest first, read while sending
        for key, (d, j) in sorted(todo.items(), key=lambda kv: kv[1][1]["f0"] - kv[1][1]["f1"]):
            sent[key] = input_key(d, j["name"])
            yield {"key": key, "name": j["name"], "video": (d / f"{j['name']}.mp4").read_bytes(),
                   "audio": (d / f"{j['name']}.wav").read_bytes()}

    t0, busy = time.time(), 0.0
    for r in TBDub.with_options(max_containers=gpus)().run.map(payloads(), order_outputs=False,
                                                              return_exceptions=True):
        if isinstance(r, BaseException):
            print("container error:", repr(r), flush=True)
            continue
        d, j = todo[r["key"]]
        busy += r["seconds"]
        if r["ok"]:
            part = d / f"{j['name']}_out.partial.mp4"
            part.write_bytes(r["video"])
            part.replace(d / f"{j['name']}_out.mp4")
            (d / f"{j['name']}_out.key").write_text(sent[r["key"]])
            (d / f"{j['name']}_out.failed").unlink(missing_ok=True)
        else:  # not sent again on the next run unless the input changes (lipsync.failed)
            (d / f"{j['name']}_out.failed").write_text(f"{sent[r['key']]}\n{r['error']}")
        print(f"{r['key']} {'ok' if r['ok'] else 'FAILED ' + r['error']} {r['seconds']:.1f}s", flush=True)
    missing = [k for k, (d, j) in todo.items() if not synced(d, j["name"])]
    print(f"done: {len(todo) - len(missing)}/{len(todo)} in {time.time() - t0:.0f}s, {busy:.0f}s of inference "
          f"(about ${busy / 3600 * H100_USD_PER_HOUR:.2f} plus model loading)")
    if missing:
        print("no output (rerun to retry):", ", ".join(missing))
