#!/usr/bin/env python3
"""Turn `hukikae lines WORK_DIR --json` into a short worklist of the lines still to check, most urgent first.

    uv run hukikae lines WORK_DIR --json | python3 worklist.py            # markdown, for reading
    uv run hukikae lines WORK_DIR --json | python3 worklist.py --json     # the same rows as JSON
    python3 worklist.py lines.json --kind misread --limit 20

A line is on the list when something likely wrong was found on it ("warn") and nobody marked it as checked
(`hukikae check`). --all adds the lines with only notes ("info") and the checked ones. Gemini review notes that
are near no line come as rows of their own, with no line id. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import sys

# How urgent each kind of issue is: what the audience hears as plainly wrong comes first.
ORDER = ["no_take", "misread", "long", "fast", "review", "energy", "music_rise", "lipsync_failed", "shortened",
         "music_lowered"]


def clock(t: float) -> str:
    m, s = divmod(round(t, 1), 60)  # 59.96 s is 1:00.0, not 0:60.0
    return f"{int(m)}:{s:04.1f}"


def issue_text(i: dict) -> str:
    k = i["kind"]
    if k == "misread":
        return f"misread: heard \"{i.get('heard', '')}\" (CER {i.get('cer', 0):.2f})"
    if k == "fast":
        return f"fast: sped up {i.get('ratio', 1):.2f}x"
    if k == "long":
        return f"long: {i.get('over', 0):.1f}s past the original" + (", across a cut" if i.get("cut") else "")
    if k == "energy":
        return f"energy: {i.get('db', 0):+.1f} dB against the character's other lines"
    if k == "review":
        return f"review/{i.get('review')} (severity {i.get('severity')}): {i.get('detail', '')}"
    if k == "music_lowered":
        return f"music_lowered ({', '.join(i.get('reasons') or [])})"
    return k


def rank(row: dict) -> tuple:
    """The most serious kind of warning first, then lines with more warnings, then by time."""
    issues = row["issues_raw"]
    warn = [i["kind"] for i in issues if i["level"] == "warn"]
    kinds = warn or [i["kind"] for i in issues]
    first = min((ORDER.index(k) if k in ORDER else len(ORDER) for k in kinds), default=len(ORDER))
    return (first, -len(warn), row["start"])


def worklist(data: dict, kinds: set[str] | None, everything: bool) -> list[dict]:
    rows = []
    for r in data["lines"]:
        warn = [i for i in r["issues"] if i["level"] == "warn"]
        if not everything and (r["checked"] or not warn):
            continue
        if everything and not r["issues"]:
            continue
        if kinds and not any(i["kind"] in kinds for i in r["issues"]):
            continue
        t = r.get("take") or {}
        rows.append({
            "id": r["id"], "time": clock(r["start"]), "start": r["start"], "end": r["end"],
            "speaker": r["speaker_id"], "transcript": r["transcript"], "dub": r["dub"], "reading": r["reading"],
            "say": r["say"] or None, "style": r["style"],
            "mode": "mute" if r["mute"] else "original" if r["original"] else "dub",
            "orig_sec": round(r["end"] - r["start"], 2),
            "take_sec": round(t["final_dur"], 2) if t.get("final_dur") else None,
            "slot_sec": round(t["slot"], 2) if t.get("slot") else None,
            "heard": t.get("asr"), "take_text": t.get("text") if t.get("text") not in (None, r["dub"]) else None,
            "edited": r["edited"], "checked": r["checked"],
            "issues": [issue_text(i) for i in r["issues"]], "levels": [i["level"] for i in r["issues"]],
            "lipsync_jobs": r["jobs"], "issues_raw": r["issues"],
        })
    for n in data.get("review", []):  # a note near no line; it cannot be marked as checked, only acted on
        if n.get("line"):
            continue
        issue = {"kind": "review", "level": "warn" if n["severity"] >= 2 else "info", "review": n["kind"],
                 "detail": n["detail"], "severity": n["severity"]}
        if (not everything and issue["level"] != "warn") or (kinds and "review" not in kinds):
            continue
        rows.append({
            "id": None, "time": clock(n["time"]), "start": n["time"], "end": n["time"], "speaker": None,
            "transcript": None, "dub": None, "reading": None, "say": None, "style": None, "mode": None,
            "orig_sec": None, "take_sec": None, "slot_sec": None, "heard": None, "take_text": None,
            "edited": False, "checked": False, "issues": [issue_text(issue)], "levels": [issue["level"]],
            "lipsync_jobs": [], "issues_raw": [issue],
        })
    rows.sort(key=rank)
    return rows


def markdown(rows: list[dict], limit: int, total: int, target: dict, everything: bool) -> str:
    counts: dict[str, int] = {}
    for r in rows:
        for i in r["issues_raw"]:
            if i["level"] == "warn":
                counts[i["kind"]] = counts.get(i["kind"], 0) + 1
    what = "lines with issues" if everything else "lines to check"
    shown = f", showing the first {limit}" if limit and limit < len(rows) else ""
    by_kind = ", ".join(f"{k} {n}" for k, n in sorted(counts.items(), key=lambda kv: -kv[1])) or "none"
    head = f"{len(rows)} of {total} {what}{shown}; target {target.get('code')} ({target.get('rate')} {target.get('unit')}/s)"
    out = [head, f"warnings by kind: {by_kind}", "(! is a warning, likely wrong; i is a note, worth a listen)", ""]
    for r in rows[:limit or None]:
        if r["id"] is None:
            out.append(f"## {r['time']} (no line near it)")
            out += [f"- {'!' if level == 'warn' else 'i'} {text}" for text, level in zip(r["issues"], r["levels"])]
            out.append("")
            continue
        timing = f"{r['orig_sec']}s"
        if r["take_sec"] is not None:
            timing += f" -> take {r['take_sec']}s in a {r['slot_sec']}s slot"
        flags = " ".join(f for f, on in (("[edited]", r["edited"]), ("[checked]", r["checked"]),
                                         (f"[{r['mode']}]", r["mode"] != "dub")) if on)
        out.append(f"## {r['id']} {r['time']} {r['speaker']} {timing} {flags}".rstrip())
        out.append(f"- original: {r['transcript']}")
        out.append(f"- dub: {r['dub']}  (reading: {r['reading']})")
        if r["say"]:
            out.append(f"- said as: {r['say']}")
        if r["take_text"]:
            out.append(f"- the take reads another text: {r['take_text']}")
        if r["heard"]:
            out.append(f"- heard: {r['heard']}")
        for text, level in zip(r["issues"], r["levels"]):
            out.append(f"- {'!' if level == 'warn' else 'i'} {text}")
        out.append("")
    return "\n".join(out)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("file", nargs="?", help="output of `hukikae lines --json` (default: stdin)")
    ap.add_argument("--kind", action="append", help="only lines with this issue kind (repeatable)")
    ap.add_argument("--limit", type=int, default=0, help="at most this many lines")
    ap.add_argument("--all", action="store_true", help="also notes (info) and lines already checked")
    ap.add_argument("--json", action="store_true", help="JSON rows instead of markdown")
    args = ap.parse_args(argv)
    try:
        if args.file:
            with open(args.file, encoding="utf-8") as f:
                data = json.load(f)
        else:
            data = json.load(sys.stdin)
    except (OSError, json.JSONDecodeError) as e:
        sys.exit(f"error: could not read `hukikae lines --json` output: {e}")
    if "lines" not in data:
        sys.exit("error: this is not `hukikae lines --json` output (no \"lines\")")
    rows = worklist(data, set(args.kind) if args.kind else None, args.all)
    if args.json:
        # levels runs alongside issues: "warn" (likely wrong) or "info" (worth a listen)
        json.dump([{k: v for k, v in r.items() if k != "issues_raw"} for r in rows[:args.limit or None]],
                  sys.stdout, ensure_ascii=False, indent=1)
        print()
    else:
        print(markdown(rows, args.limit, len(data["lines"]), data.get("target", {}), args.all))


if __name__ == "__main__":
    main()
