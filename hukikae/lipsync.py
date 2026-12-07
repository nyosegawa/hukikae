"""Turn speaker assignments into lip-sync jobs: a face crop video and the dub audio of one person.

- A job covers the frames of a line (the longer of dub and original, with some margin) in which the assigned
  person's face has landmarks and is not turned too far (|yaw| <= yaw_max). It follows the face, not the
  tracker's id for the person, which changes when people's boxes overlap (face_chains), and it never crosses a
  shot boundary.
- Nearby spans of the same person are merged; spans longer than MAX_JOB_SEC are split at a quiet point and
  overlap by OVERLAP frames, which paste blends.
- The crop is a square around the face, 512x512 at 25 fps (TBDub assumes 25 fps). Other faces in the crop are
  blurred so the model does not pick the wrong one. The audio is 16 kHz mono with only this person's lines.
- All crops are written in one sequential pass over the video. A job whose crop and audio were already lip-synced
  under another name gets that output (reuse_outputs).

    python -m hukikae.lipsync <video.mp4> <manifest.json> <vision_dir> <jobs_dir> [--yaw-max 60]
Output: <jobs_dir>/jobs.json and <jobs_dir>/<job>.mp4, <job>.wav
TBDub writes <job>_out.mp4 and <job>_out.key, the hash of the crop and audio it was made from (input_key).
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from .util import FrameWriter, frames, read_json, read_takes, write_json

PLAN = 7             # how jobs are planned; jobs planned otherwise are planned again (pipeline.jobs_current)
EDGE = 3             # frames: a face found this close after a cut (or before one) was there from the cut
YAW_MAX = 60.0
MIN_RUN = 6          # frames
GAP_FILL = 4         # frames of missing face that are interpolated
MERGE_GAP = 12       # frames
PRE, POST = 0.15, 0.30
MAX_JOB_SEC = 40.0
OVERLAP = 5          # frames; equals paste.RAMP
CROP_SCALE = 2.6
SAME_FACE = 0.5      # another track's face covering this much of the job's face is the same face
LINK_IOU = 0.3       # a face continues a face chain when its box and the chain's last box overlap this much (IoU)
BRIDGE = 12          # frames a face chain waits for its face (a missed detection, a hand passing) before it ends
OUT, OUT_FPS, SR = 512, 25, 16000


def usable(face: dict | None, yaw_max: float) -> bool:
    return bool(face and face.get("landmarks") and face.get("yaw") is not None and abs(face["yaw"]) <= yaw_max)


def iou(a: list[float], b: list[float]) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - w * h
    return w * h / union if union > 0 else 0.0


Chain = dict[int, tuple[str | None, dict]]


def face_chains(tracks: dict, s: int, e: int) -> list[Chain]:
    """Every face in frames [s, e), each linked to the face in the frame before whose box it overlaps most: one
    chain per face, frame -> (track id, face). The tracker follows people's boxes, and where they overlap (a
    close-up fills the frame) it swaps their ids, so one face shows under several ids within a shot; a chain
    stays on the face. Over up to BRIDGE frames without its face (a missed detection, a hand passing) the chain
    goes on, with the box interpolated, no track id and marked "interp", so the frames are not given to another
    face; a job takes only faces that were found (face_series)."""
    chains: list[dict] = []
    live: list[dict] = []
    for f in range(s, min(e, len(tracks["frames"]))):
        faces = [(p["id"], p["face"]) for p in tracks["frames"][f]["persons"] if p["face"] and p["face"].get("landmarks")]
        live = [c for c in live if f - c["last"] <= BRIDGE + 1]
        pairs = sorted(((iou(c["box"], face["box"]), ci, fi) for ci, c in enumerate(live)
                        for fi, (_, face) in enumerate(faces)), key=lambda x: -x[0])
        linked_c, linked_f = set(), set()
        for v, ci, fi in pairs:
            if v < LINK_IOU:
                break
            if ci in linked_c or fi in linked_f:
                continue
            linked_c.add(ci)
            linked_f.add(fi)
            live[ci]["frames"][f] = faces[fi]
            live[ci].update(last=f, box=faces[fi][1]["box"])
        for fi, item in enumerate(faces):
            if fi not in linked_f:
                c = {"frames": {f: item}, "last": f, "box": item[1]["box"]}
                chains.append(c)
                live.append(c)
    out = []
    for c in chains:
        seen = c["frames"]
        full: Chain = dict(seen)
        keys = sorted(seen)
        for a, b in zip(keys, keys[1:]):
            for k in range(a + 1, b):
                r = (k - a) / (b - a)
                box = [seen[a][1]["box"][j] * (1 - r) + seen[b][1]["box"][j] * r for j in range(4)]
                full[k] = (None, {"box": box, "yaw": seen[a][1].get("yaw"), "interp": True})
        out.append(full)
    return out


def speaker_chains(chains: list[Chain], pid: str, picks: list[int]) -> list[tuple[Chain, list[int]]]:
    """The chains of the speaker's face, each with the frames it was found in: for each frame Gemini was shown
    (picks), the chain holding the face of the person the speaker was found to be (their track id) in that frame,
    or failing that two frames either side. Without any, the chains in which most faces carry that id, with no
    frames."""
    found: dict[int, list[int]] = {}
    for p in picks:
        for slack in (0, 2):
            hits = [i for i, c in enumerate(chains)
                    if any(c.get(g, (None,))[0] == pid for g in range(p - slack, p + slack + 1))]
            if hits:
                for i in hits:
                    found.setdefault(i, []).append(p)
                break
    if found:
        return [(chains[i], ps) for i, ps in sorted(found.items())]
    mine = []
    for c in chains:
        ids = [v[0] for v in c.values() if v[0] is not None]
        if 2 * ids.count(pid) > len(ids):
            mine.append((c, []))
    return mine


def lines_by_face(mine: list[tuple[Chain, list[int]]], wanted: dict[int, set[int]], line_picks: dict[int, list[int]],
                  speakers: dict[int, str | None], inside: dict[int, float] | None = None) -> dict[int, dict[int, set[int]]]:
    """Which of the speaker's chains (mine) each line's frames go to: chain index -> frame -> lines. A line goes to
    the chains holding the id at its own picks; where two of them hold a face in a frame (the tracker gave the id
    to two faces in turn), to the one it was seen on nearest in time. One id may be on two people who each say a
    line, and each face then gets only its own lines. A line whose picks found no face (turned away, say) may go
    to any of them but those another speaker's lines were seen on."""
    inside = inside or {}  # line -> share of it in the shot
    own: dict[int, list[tuple[int, list[int]]]] = {}
    for line, ps in line_picks.items():
        own[line] = one_person(mine, [(k, hit) for k, (_, found) in enumerate(mine)
                                      if (hit := [p for p in found if p in set(ps)])])
    out: dict[int, dict[int, set[int]]] = {}
    for line in sorted({ln for lines in wanted.values() for ln in lines}):
        others = {k for other, seen in own.items() if speakers.get(other) != speakers.get(line) for k, _ in seen}
        seen = own.get(line) or [(k, found) for k, (_, found) in enumerate(mine) if k not in others]
        for f in (f for f, lines in wanted.items() if line in lines):
            here = [(min((abs(f - p) for p in found), default=1 << 30), k) for k, found in seen if f in mine[k][0]]
            if here:
                out.setdefault(min(here)[1], {}).setdefault(f, set()).add(line)
    # a face is one person. A line that only spills over the cut into this shot (it starts just before the cut
    # while the person on screen is still saying their own line, and Gemini saw that mouth move) does not move
    # a face another speaker's line, more of it in the shot, is on. Lines of two speakers that are both in the
    # shot are a script that does not agree with what Gemini saw: each moves the mouth Gemini saw say it.
    for on_face in out.values():
        on = {ln for lines in on_face.values() for ln in lines}
        spill = {ln for ln in on if inside.get(ln, 1.0) < 0.5 and any(
            speakers.get(o) != speakers.get(ln) and inside.get(o, 1.0) > inside.get(ln, 1.0) for o in on)}
        for f in list(on_face):
            on_face[f] -= spill
            if not on_face[f]:
                del on_face[f]
    return {k: fr for k, fr in out.items() if fr}


def one_person(mine: list[tuple[Chain, list[int]]], seen: list[tuple[int, list[int]]]) -> list[tuple[int, list[int]]]:
    """Of the chains a line was seen on (chain index, picks), those it was said on. One person says a line: where the
    tracker swapped two people's ids between two stills, a later still finds the other face, on screen at the same
    time. Of chains on screen together, the one more stills found is kept; with as many, all are (none is
    likelier)."""
    keep = []
    for k, hit in sorted(seen, key=lambda kh: -len(kh[1])):
        rival = [j for j, h in keep if mine[k][0].keys() & mine[j][0].keys()]
        if not rival or all(len(hit) == len(keep_hit) for j, keep_hit in keep if j in rival):
            keep.append((k, hit))
    return sorted(keep)


def runs(mask) -> list[list[int]]:
    """[start, end) of every run of True."""
    res, start = [], None
    for i, m in enumerate([*mask, False]):
        if m and start is None:
            start = i
        elif not m and start is not None:
            res.append([start, i])
            start = None
    return res


def fill_gaps(faces: list) -> list:
    """Interpolate the face box over short dropouts (a face turned too far)."""
    idx = [i for i, f in enumerate(faces) if f]
    for a, b in zip(idx, idx[1:]):
        if 1 < b - a <= GAP_FILL + 1:
            for k in range(a + 1, b):
                r = (k - a) / (b - a)
                faces[k] = {"box": [faces[a]["box"][j] * (1 - r) + faces[b]["box"][j] * r for j in range(4)],
                            "yaw": faces[a]["yaw"], "interp": True}
    return faces


def smooth(x, k: int = 9) -> np.ndarray:
    x = np.asarray(x, dtype=np.float64)
    if len(x) < 3:
        return x
    return np.convolve(np.pad(x, (k // 2, k // 2), mode="edge"), np.ones(k) / k, mode="valid")


def person_audio(manifest: dict, lines: list[int], t0: float, t1: float) -> np.ndarray:
    """t0..t1 seconds with only the given lines placed at their start."""
    audio = np.zeros(int(round((t1 - t0) * SR)), np.float32)
    for li in lines:
        y, sr = sf.read(manifest[li]["path"], dtype="float32")
        y = resample_poly(y.mean(axis=1) if y.ndim > 1 else y, SR, sr).astype(np.float32)
        off = int(round((manifest[li]["start"] - t0) * SR))
        a, b = max(0, off), min(len(audio), off + len(y))
        if b > a:
            audio[a:b] += y[a - off:b - off]
    return audio


def split_points(audio: np.ndarray, fps: float, n: int, max_sec: float = MAX_JOB_SEC) -> list[int]:
    """Frame offsets that split n frames into pieces of at most max_sec, each at the quietest frame of the
    last quarter."""
    hop = SR / fps
    energy = np.array([np.sqrt(np.mean(audio[int(i * hop):int((i + 1) * hop)] ** 2) + 1e-12) for i in range(n)])
    energy = np.convolve(energy, np.ones(5) / 5, mode="same")
    pts, start, step = [], 0, int(max_sec * fps)
    while n - start > step:
        lo = start + int(step * 0.75)
        start = lo + int(np.argmin(energy[lo:start + step]))
        pts.append(start)
    return pts


def wanted_frames(assigns: list[dict], manifest: dict, tracks: dict) -> dict:
    """(person, shot) -> {frame: lines} for the frames that should move with the dub."""
    fps, wanted = tracks["fps"], {}
    for a in assigns:
        if not a.get("track") or a.get("mouth_visible") == "no" or a["line"] not in manifest:
            continue
        m = manifest[a["line"]]
        s, e = tracks["shots"][a["shot"]]
        f0 = max(s, int((m["start"] - PRE) * fps))
        f1 = min(e, int(np.ceil((m["start"] + max(m["final_dur"], m["orig_dur"]) + POST) * fps)))
        d = wanted.setdefault((a["track"], a["shot"]), {})
        for f in range(f0, f1):
            d.setdefault(f, set()).add(a["line"])
    return {k: v for k, v in wanted.items() if v}


def plan_jobs(assigns: list[dict], manifest: dict, tracks: dict, yaw_max: float = YAW_MAX) -> list[dict]:
    """Jobs for each face the speakers were seen on (lines_by_face), over the frames of their lines in which the
    face was found. A job stays on one face, and a face found under several ids is one face (face_chains): the
    lines of every id found on it are gathered first, so two lines of a speaker the tracker gave a new id between
    them make one job, not two drawn over each other. A job's track is the id most of its frames came from, and
    tracks all of them.
    TBDub finds the face in every frame of the crop again and gives up on a gap of more than 10 frames, so a
    box a chain interpolated is not taken, and fill_gaps bridges only short gaps."""
    fps, jobs = tracks["fps"], []
    picks: dict[tuple[str, int], dict[int, list[int]]] = {}
    speakers = {a["line"]: a.get("speaker_id") for a in assigns}
    for a in assigns:
        if a.get("track"):
            picks.setdefault((a["track"], a["shot"]), {}).setdefault(a["line"], []).extend(a.get("picks") or [])
    shot_chains: dict[int, list[Chain]] = {}
    # (shot, chain index) -> the frames of the face with their lines, the frames its lines want, the ids found on it
    on_face: dict[tuple[int, int], dict] = {}
    for (pid, shot), wanted in sorted(wanted_frames(assigns, manifest, tracks).items(), key=lambda kv: min(kv[1])):
        s, e = tracks["shots"][shot]
        if shot not in shot_chains:
            shot_chains[shot] = face_chains(tracks, s, e)
        by_line = picks.get((pid, shot), {})
        mine = speaker_chains(shot_chains[shot], pid, [p for ps in by_line.values() for p in ps])
        inside = {}
        for line in {ln for lines in wanted.values() for ln in lines}:
            m = manifest[line]
            t0, t1 = m["start"], m["start"] + max(m["final_dur"], m["orig_dur"], 1e-3)
            inside[line] = max(0.0, min(t1, e / fps) - max(t0, s / fps)) / (t1 - t0)
        index = {id(c): i for i, c in enumerate(shot_chains[shot])}
        for k, fr in lines_by_face(mine, wanted, by_line, speakers, inside).items():
            g = on_face.setdefault((shot, index[id(mine[k][0])]), {"frames": {}, "wanted": set(), "ids": {}})
            for f, lines in fr.items():
                g["frames"].setdefault(f, set()).update(lines)
            g["wanted"] |= set(wanted)
            g["ids"][pid] = g["ids"].get(pid, 0) + len(fr)
    for (shot, ci), g in sorted(on_face.items(), key=lambda kv: min(kv[1]["frames"])):
        s, e = tracks["shots"][shot]
        chain, fr, wanted = shot_chains[shot][ci], g["frames"], g["wanted"]
        pid = max(sorted(g["ids"]), key=g["ids"].get)
        lo, hi = min(fr), max(fr) + 1
        faces = fill_gaps([chain[f][1] if f in chain and usable(chain[f][1], yaw_max) else None
                           for f in range(lo, hi)])
        ok = [lo + i in fr and faces[i] is not None for i in range(hi - lo)]
        merged = []
        for r in (r for r in runs(ok) if r[1] - r[0] >= MIN_RUN):
            if merged and r[0] - merged[-1][1] <= MERGE_GAP and all(faces[i] for i in range(merged[-1][1], r[0])):
                merged[-1][1] = r[1]
            else:
                merged.append(r)
        for a, b in merged:
            f0, f1 = lo + a, lo + b
            # the tracker names nobody on the first frame of a shot, at times on a frame or two more: a face found
            # that near a cut with the line already said was there from the cut, and the job starts there
            # instead of fading in over the line (the same before the next cut)
            head = f0 - s if 0 < f0 - s <= EDGE and all(f in wanted for f in range(s, f0)) else 0
            tail = e - f1 if 0 < e - f1 <= EDGE and all(f in wanted for f in range(f1, e)) else 0
            run_faces = [faces[a]] * head + faces[a:b] + [faces[b - 1]] * tail
            f0, f1 = f0 - head, f1 + tail
            lines = sorted(set().union(*(fr.get(f, set()) for f in range(f0, f1))))
            splits = [f0 + c for c in split_points(person_audio(manifest, lines, f0 / fps, f1 / fps), fps, f1 - f0)]
            bounds = [f0, *splits, f1]
            for i, (c0, c1) in enumerate(zip(bounds, bounds[1:])):
                j0 = c0 - OVERLAP if i > 0 else c0
                jobs.append({"name": f"j{len(jobs):03d}_{pid}", "track": pid, "tracks": sorted(g["ids"]),
                             "shot": shot, "lines": lines,
                             "f0": j0, "f1": c1, "faces": run_faces[j0 - f0:c1 - f0],
                             "ramp_in": j0 > s if i == 0 else True,
                             "ramp_out": c1 < e if i == len(bounds) - 2 else False})
    return jobs


def crop_track(job: dict) -> list[list[float]]:
    """Smoothed crop centre and size for every frame of the job."""
    boxes = np.array([f["box"] for f in job["faces"]])
    cx = smooth((boxes[:, 0] + boxes[:, 2]) / 2)
    cy = smooth((boxes[:, 1] + boxes[:, 3]) / 2)
    size = np.maximum(smooth(np.maximum(boxes[:, 2] - boxes[:, 0], boxes[:, 3] - boxes[:, 1]) * CROP_SCALE, k=15), 96)
    return [[round(float(x), 2), round(float(y), 2), round(float(s), 2)] for x, y, s in zip(cx, cy, size)]


def source_frames(job: dict, fps: float) -> list[int]:
    """Source frame for each 25 fps output frame."""
    n = job["f1"] - job["f0"]
    return [job["f0"] + min(n - 1, int(round(j * fps / OUT_FPS))) for j in range(int(round(n * OUT_FPS / fps)))]


def overlap(a: list[float], b: list[float]) -> float:
    """The part of the smaller of two boxes that the other covers."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    area = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return w * h / area if area > 0 else 0.0


def blurred_boxes(persons: list[dict], job: dict, k: int, width: int, height: int) -> list[tuple[int, int, int, int]]:
    """The pixels render_crop blurs in frame k of the job, as boxes (x1, y1, x2, y2): every face but the job's own.
    A face that covers half of the job's own face is the speaker under another track id (the tracker sometimes
    swaps ids for a few frames, and the speaker's own face was then blurred), so it is left alone. paste keeps
    these pixels out of what it blends back, so the blur never reaches the dubbed video."""
    own = job["faces"][k]["box"] if 0 <= k < len(job["faces"]) and job["faces"][k] else None
    out = []
    for p in persons:
        if not p["face"]:
            continue
        # the job follows a face, not a track id (face_chains), so under the job's own id there may be another
        # person, after the tracker swapped ids
        if (own and overlap(p["face"]["box"], own) >= SAME_FACE) or (not own and p["id"] in job_tracks(job)):
            continue
        x1, y1, x2, y2 = p["face"]["box"]
        x1, y1 = max(0, int(x1) - 4), max(0, int(y1) - 4)
        x2, y2 = min(width, int(x2) + 4), min(height, int(y2) + 4)
        if x2 > x1 and y2 > y1:
            out.append((x1, y1, x2, y2))
    return out


def render_crop(img: np.ndarray, persons: list[dict], job: dict, k: int) -> np.ndarray:
    """The job's crop of one frame, with every other face blurred (blurred_boxes)."""
    import cv2

    img = img.copy()
    for x1, y1, x2, y2 in blurred_boxes(persons, job, k, img.shape[1], img.shape[0]):
        img[y1:y2, x1:x2] = cv2.GaussianBlur(img[y1:y2, x1:x2], (0, 0), max(4, (x2 - x1) / 6))
    x, y, sz = job["crop"][k]
    sc = OUT / sz
    M = np.array([[sc, 0, OUT / 2 - x * sc], [0, sc, OUT / 2 - y * sc]])
    return cv2.warpAffine(img, M, (OUT, OUT), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def write_crops(video: Path, tracks: dict, jobs: list[dict], jobs_dir: Path) -> None:
    """Write every job's crop video in one pass; a writer is open only while its job is in progress."""
    fps = tracks["fps"]
    plans = {j["name"]: source_frames(j, fps) for j in jobs}
    pending = sorted(jobs, key=lambda j: j["f0"])
    active, nxt, last = {}, 0, max((j["f1"] for j in jobs), default=0)
    for fi, img in frames(video):
        if fi >= last:
            break
        while nxt < len(pending) and pending[nxt]["f0"] <= fi:
            job = pending[nxt]
            active[job["name"]] = [job, FrameWriter(jobs_dir / f"{job['name']}.mp4", OUT, OUT, str(OUT_FPS), crf=12,
                                                    preset="medium"), 0]
            nxt += 1
        for name, st in list(active.items()):
            job, writer, j = st
            src = plans[name]
            if j < len(src) and src[j] == fi:
                crop = render_crop(img, tracks["frames"][fi]["persons"], job, fi - job["f0"])
                while j < len(src) and src[j] == fi:
                    writer.write(crop)
                    j += 1
                st[2] = j
            if j >= len(src):
                writer.close()
                del active[name]
    for job, writer, _ in active.values():  # the video ended early
        writer.close()


def reuse_outputs(jobs_dir: Path, names: list[str]) -> int:
    """Give each job without a current output the lip sync made for the same crop and audio under another name:
    preparing the jobs again numbers them anew, and a job that only changed its name is not sent to TBDub again.
    Returns how many jobs got one."""
    made: dict[str, str] = {}
    for key in jobs_dir.glob("*_out.key"):
        name = key.name[:-len("_out.key")]
        if (jobs_dir / f"{name}_out.mp4").exists():
            made.setdefault(key.read_text(), name)
    copies = []
    for name in names:
        if synced(jobs_dir, name):
            continue
        key = input_key(jobs_dir, name)
        if (src := made.get(key)) and src != name:
            tmp = jobs_dir / f"{name}_out.reused"
            shutil.copy2(jobs_dir / f"{src}_out.mp4", tmp)  # all copied before any is replaced: a source may be
            copies.append((tmp, name, key))                  # another job's old output
    for tmp, name, key in copies:
        os.replace(tmp, jobs_dir / f"{name}_out.mp4")
        (jobs_dir / f"{name}_out.key").write_text(key)
        (jobs_dir / f"{name}_out.failed").unlink(missing_ok=True)
    return len(copies)


def prepare(video: Path, manifest_list: list[dict], vision_dir: Path, jobs_dir: Path,
            yaw_max: float = YAW_MAX) -> list[dict]:
    jobs_dir.mkdir(parents=True, exist_ok=True)
    manifest = {m["i"]: m for m in manifest_list}
    tracks = read_json(vision_dir / "tracks.json")
    fps = tracks["fps"]
    jobs = plan_jobs(read_json(vision_dir / "assignments.json"), manifest, tracks, yaw_max)
    for job in jobs:
        job["crop"] = crop_track(job)
        job["n25"] = len(source_frames(job, fps))
    write_crops(video, tracks, jobs, jobs_dir)
    for job in jobs:
        audio = person_audio(manifest, job["lines"], job["f0"] / fps, job["f0"] / fps + job["n25"] / OUT_FPS)
        if (peak := np.abs(audio).max(initial=0.0)) > 0:
            audio *= 0.9 / peak
        sf.write(jobs_dir / f"{job['name']}.wav", audio, SR)
        job["faces"] = [{"box": [round(float(v), 1) for v in f["box"]], "yaw": f["yaw"]} for f in job["faces"]]
    reused = reuse_outputs(jobs_dir, [j["name"] for j in jobs])
    if reused:
        print(f"{reused} jobs keep the lip sync made for the same crop and audio under another name")
    write_json(jobs_dir / "jobs.json", {"fps": fps, "out_fps": OUT_FPS, "out_size": OUT, "plan": PLAN,
                                        "yaw_max": yaw_max, "jobs": jobs}, indent=None)
    return jobs


_keys: dict[tuple, str] = {}  # input_key by the size and time of the files: the studio asks for every job on each poll


def input_key(jobs_dir: Path, name: str) -> str:
    paths = [jobs_dir / f"{name}{suffix}" for suffix in (".mp4", ".wav")]
    stats = tuple((str(p), st.st_size, st.st_mtime_ns) for p in paths for st in [p.stat()])
    if stats not in _keys:
        h = hashlib.sha1()
        for p in paths:
            h.update(p.read_bytes())
        if len(_keys) > 50000:
            _keys.clear()
        _keys[stats] = h.hexdigest()
    return _keys[stats]


def synced(jobs_dir: Path, name: str) -> bool:
    """The job has a lip-sync output, made from the crop and audio it has now."""
    out, key = jobs_dir / f"{name}_out.mp4", jobs_dir / f"{name}_out.key"
    return out.exists() and key.exists() and key.read_text() == input_key(jobs_dir, name)


def failed(jobs_dir: Path, name: str) -> bool:
    """TBDub already failed on the crop and audio the job has now (<name>_out.failed holds their key and the
    error). Such a job is not sent again until the file is deleted or its input changes."""
    p = jobs_dir / f"{name}_out.failed"
    return p.exists() and p.read_text().split("\n", 1)[0] == input_key(jobs_dir, name)


def off_spans(jobs_dir: Path) -> list[dict]:
    """Spans of a person set to keep the original footage: off.json, [{track, f0, f1}] in chapter frames."""
    p = jobs_dir / "off.json"
    return read_json(p) if p.exists() else []


def job_tracks(job: dict) -> list[str]:
    """The track ids of the people a job's face was found as (jobs planned before PLAN 7 name one)."""
    return job.get("tracks") or [job["track"]]


def is_off(job: dict, spans: list[dict]) -> bool:
    """Whether most of a job's frames lie in spans of its person turned off. Spans are kept apart from job names,
    since preparing the jobs again may split, join and name them otherwise; a job that only reaches into a span,
    after a line next to it was joined to it, keeps its lip sync."""
    parts = sorted((max(s["f0"], job["f0"]), min(s["f1"], job["f1"])) for s in spans
                   if s["track"] in job_tracks(job) and s["f0"] < job["f1"] and job["f0"] < s["f1"])
    covered, end = 0, job["f0"]
    for a, b in parts:  # spans may overlap; each frame counts once
        a = max(a, end)
        if b > a:
            covered, end = covered + b - a, b
    return covered * 2 > job["f1"] - job["f0"]


def to_run(jobs_dir: Path) -> list[dict]:
    """The jobs TBDub should run: not turned off, without a current output and not already failed on it."""
    spans = off_spans(jobs_dir)
    return [j for j in read_json(jobs_dir / "jobs.json")["jobs"]
            if not is_off(j, spans) and not synced(jobs_dir, j["name"]) and not failed(jobs_dir, j["name"])]


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("video", type=Path)
    ap.add_argument("manifest", type=Path)
    ap.add_argument("vision_dir", type=Path)
    ap.add_argument("jobs_dir", type=Path)
    ap.add_argument("--yaw-max", type=float, default=YAW_MAX)
    args = ap.parse_args(argv)
    jobs = prepare(args.video, read_takes(args.manifest), args.vision_dir, args.jobs_dir, args.yaw_max)
    for j in jobs:
        print(f"{j['name']}: shot {j['shot']} lines {j['lines']} frames {j['f0']}-{j['f1']} "
              f"ramp_in={j['ramp_in']} ramp_out={j['ramp_out']}")
    print(f"{len(jobs)} jobs -> {args.jobs_dir}")


if __name__ == "__main__":
    main()
