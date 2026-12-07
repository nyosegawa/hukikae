"""Command line.

    hukikae dub INPUT WORK_DIR [options] [--until script|audio]   start a dub (or resume it)
    hukikae resume WORK_DIR [--until script|audio]                continue with the input and options it started with
    hukikae status WORK_DIR [--wait [S]] [--json]                 how far it has come (after the run ends)
    hukikae lines WORK_DIR [--check] [--speaker ID] [--json]      the lines, with what to check
    hukikae edit WORK_DIR LINE_ID [--dub ...] [...]               change a line
    hukikae add WORK_DIR --start S --end E --speaker ID ...       add a line the dub left out
    hukikae suggest WORK_DIR LINE_ID [--fit] [--hint ...]         three rewrites from Gemini
    hukikae character WORK_DIR SPEAKER_ID [--voice ...] [...]     change a character
    hukikae voices WORK_DIR                                       the voices of the dub's language
    hukikae lipsync WORK_DIR JOB_ID --off|--on|--retry            keep the original footage of a job, or retry it
    hukikae review WORK_DIR [--chapters 0,1]                      Gemini compares the dub with the original
    hukikae cost WORK_DIR                                         Gemini usage and cost
    hukikae studio [ROOT] [--port 8765]                           the editor in the browser

Edits only change the work directory's files; `hukikae resume` makes what they change. Every command that
reads a work directory has --json for other programs and agents.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import platform
import re
import sys
from importlib import metadata
from pathlib import Path

from . import gemini
from . import lang as L
from .pipeline import UNTIL, Options, Pipeline, load_project
from .util import StepError


def env_path(name: str) -> Path | None:
    return Path(os.environ[name]).expanduser() if os.environ.get(name) else None


def clock(t: float) -> str:
    t = round(t, 1)  # 59.96 s is 1:00.0, not 0:60.0
    return f"{int(t // 60)}:{t % 60:04.1f}"


def print_json(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=1, default=str))


def universal_tags(wheel: str) -> str:
    """A WHEEL file's macOS x86_64 tags said as universal2."""
    return re.sub(r"^(Tag: \S+-\S+-)macosx_\d+_\d+_x86_64$", r"\1macosx_11_0_universal2", wheel, flags=re.MULTILINE)


def fix_mediapipe_tags() -> None:
    """mediapipe 0.10.21's macOS wheel holds x86_64 and arm64 code and is named universal2, but its WHEEL file says
    x86_64 only. On Apple silicon `uv run` then takes it for another platform's and installs it again on every
    call, while a run may be using it. Say universal2 there, once, as the wheel's name does."""
    if sys.platform != "darwin" or platform.machine() != "arm64":
        return
    try:
        dist = metadata.distribution("mediapipe")
        if dist.version != "0.10.21":
            return
        wheel = next(Path(dist.locate_file(f)) for f in dist.files or []
                     if f.name == "WHEEL" and f.parent.name.endswith(".dist-info"))
        text = wheel.read_text()
        if universal_tags(text) != text:
            wheel.write_text(universal_tags(text))
    except (metadata.PackageNotFoundError, StopIteration, OSError):
        pass


def main(argv=None) -> None:
    fix_mediapipe_tags()
    ap = argparse.ArgumentParser(prog="hukikae", description="Dub video into another language, by default into "
                                 "over-the-top Japanese.")
    sub = ap.add_subparsers(dest="command", required=True)

    # options left out keep the values a work directory was started with (the defaults for a new one)
    dub = sub.add_parser("dub", help="dub a video; rerun the same command to resume")
    dub.add_argument("input", type=Path)
    dub.add_argument("work_dir", type=Path)
    dub.add_argument("--from", dest="source",
                     help="language code of the original (en, ja, ...), or auto to tell it from the dialogue "
                          "(default: auto)")
    dub.add_argument("--to", dest="target",
                     help="language code of the dub, with a region to pick its voices (en-GB, pt-PT; default: ja)")
    dub.add_argument("--remote", action="store_true", default=None,
                     help="separate and track on Modal (no local GPU needed)")
    dub.add_argument("--no-lipsync", action="store_true", default=None, help="dub the audio only")
    dub.add_argument("--chapter-sec", type=float, help="target chapter length for long videos (default: 300)")
    dub.add_argument("--yaw-max", type=float, help="skip lip sync on faces turned further than this (default: 60)")
    dub.add_argument("--gpus", type=int, help="H100 containers for TBDub (default: 4)")
    dub.add_argument("--bandit-python", type=Path, help="default: HUKIKAE_BANDIT_PYTHON")
    dub.add_argument("--bandit-repo", type=Path, help="default: HUKIKAE_BANDIT_REPO")
    dub.add_argument("--bandit-ckpt", type=Path, help="default: HUKIKAE_BANDIT_CKPT")
    dub.add_argument("--until", choices=UNTIL, help="stop after the script and casting, or after the dubbed audio")

    resume = sub.add_parser("resume", help="continue a dub with the input and options it was started with; "
                            "makes what edits changed")
    resume.add_argument("work_dir", type=Path)
    resume.add_argument("--until", choices=UNTIL)

    env = sub.add_parser("env", help="what a dub needs on this computer, and what is missing")
    env.add_argument("--json", action="store_true")

    st = sub.add_parser("status", help="how far a dub has come")
    st.add_argument("work_dir", type=Path)
    st.add_argument("--json", action="store_true")
    st.add_argument("--wait", type=float, nargs="?", const=540.0, metavar="SECONDS",
                    help="first wait up to SECONDS (540) for the run dubbing the directory to end")

    ls = sub.add_parser("lines", help="the lines of a dub, with what to check")
    ls.add_argument("work_dir", type=Path)
    ls.add_argument("--check", action="store_true",
                    help="only lines with something likely wrong that are not marked as checked")
    ls.add_argument("--speaker", help="only this character's lines")
    ls.add_argument("--chapter", type=int)
    ls.add_argument("--json", action="store_true", help="everything, as the studio sees it")

    ed = sub.add_parser("edit", help="change a line (cNN-NNN, from `hukikae lines`)")
    ed.add_argument("work_dir", type=Path)
    ed.add_argument("line_id")
    ed.add_argument("--dub", help="the dub line; its reading is asked from Gemini unless --reading gives it")
    ed.add_argument("--reading", help="the reading the line's length is counted from (kana for Japanese)")
    ed.add_argument("--say", help="what TTS reads instead of the line, e.g. kana for a word it misreads; "
                    "an empty string clears it")
    ed.add_argument("--style", help="acting direction for TTS, in English")
    ed.add_argument("--speaker", help="give the line to another character")
    ed.add_argument("--start", type=float, help="start, in seconds of the whole video")
    ed.add_argument("--end", type=float, help="end of the original line, in seconds of the whole video")
    ed.add_argument("--mode", choices=("dub", "original", "mute"),
                    help="dub it, keep the original voice, or say nothing")
    ed.add_argument("--retake", action="store_true", help="ask TTS for another take")

    ck = sub.add_parser("check", help="mark lines as checked, so `hukikae lines --check` and the studio leave them out")
    ck.add_argument("work_dir", type=Path)
    ck.add_argument("line_ids", nargs="+", metavar="line_id")
    ck.add_argument("--undo", action="store_true", help="mark them as not checked again")

    add = sub.add_parser("add", help="add a line the dub left out")
    add.add_argument("work_dir", type=Path)
    add.add_argument("--start", type=float, required=True)
    add.add_argument("--end", type=float, required=True)
    add.add_argument("--speaker", required=True)
    add.add_argument("--transcript", required=True, help="the original words")
    add.add_argument("--dub", required=True)
    add.add_argument("--reading")
    add.add_argument("--style")

    sg = sub.add_parser("suggest", help="three rewrites of a line from Gemini")
    sg.add_argument("work_dir", type=Path)
    sg.add_argument("line_id")
    sg.add_argument("--fit", action="store_true", help="no longer than the original line")
    sg.add_argument("--hint", default="", help="a direction, e.g. 'more polite' or 'angrier'")
    sg.add_argument("--json", action="store_true")

    ch = sub.add_parser("character", help="change a character's voice, name, persona or base acting direction")
    ch.add_argument("work_dir", type=Path)
    ch.add_argument("speaker_id")
    ch.add_argument("--voice")
    ch.add_argument("--name")
    ch.add_argument("--persona", dest="dub_persona")
    ch.add_argument("--base-style")

    vs = sub.add_parser("voices", help="the TTS voices of the dub's language")
    vs.add_argument("work_dir", type=Path)
    vs.add_argument("--json", action="store_true")

    lp = sub.add_parser("lipsync", help="keep the original footage of a lip-sync job, or retry a failed one")
    lp.add_argument("work_dir", type=Path)
    lp.add_argument("job_id", help="cNN/jNNN_..., from `hukikae status --json` or `hukikae lines --json`")
    g = lp.add_mutually_exclusive_group(required=True)
    g.add_argument("--off", action="store_true")
    g.add_argument("--on", action="store_true")
    g.add_argument("--retry", action="store_true")

    rv = sub.add_parser("review", help="Gemini watches each chapter of the dub against the original "
                        "(about $0.5 per 5-minute chapter)")
    rv.add_argument("work_dir", type=Path)
    rv.add_argument("--chapters", help="comma-separated chapter indices (default: all)")

    cost = sub.add_parser("cost", help="Gemini usage and cost of a work directory")
    cost.add_argument("work_dir", type=Path)

    studio = sub.add_parser("studio", help="open the editor in the browser")
    studio.add_argument("root", type=Path, nargs="?", default=Path("work"),
                        help="folder of work directories (or one work directory)")
    studio.add_argument("--host", default="127.0.0.1")
    studio.add_argument("--port", type=int, default=8765)
    studio.add_argument("--no-open", action="store_true", help="do not open the browser")

    args = ap.parse_args(argv)
    try:
        run(args)
    except StepError as e:
        sys.exit(f"error: {e}")
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as e:  # a short message for people and agents; HUKIKAE_DEBUG=1 shows the traceback
        if os.environ.get("HUKIKAE_DEBUG"):
            raise
        sys.exit(f"error: {type(e).__name__}: {e}")


def work_dir(path: Path) -> Path:
    """A folder a dub was started in, or an error that says it is not one."""
    if not ((path / "project.json").exists() or (path / "source/video.json").exists()):
        raise StepError(f"{path} is not a work directory: start a dub in it with `hukikae dub INPUT {path}`")
    return path


def dub_options(args) -> Options:
    """The options of a dub command: those given, over the ones the work directory was started with. A work
    directory keeps its input and languages."""
    given = {"source": args.source, "target": args.target, "chapter_sec": args.chapter_sec, "remote": args.remote,
             "lipsync": False if args.no_lipsync else None, "yaw_max": args.yaw_max, "gpus": args.gpus,
             "bandit_python": args.bandit_python, "bandit_repo": args.bandit_repo, "bandit_ckpt": args.bandit_ckpt}
    given = {k: v for k, v in given.items() if v is not None}
    for code in (given.get("target"), given.get("source")):
        if code and code != "auto":
            try:
                L.get(code)
            except ValueError as e:
                raise StepError(str(e)) from None
    wd = args.work_dir
    if not (wd / "project.json").exists() and not (wd / "source/video.json").exists():
        bandit = {k: env_path(f"HUKIKAE_{k.upper()}") for k in ("bandit_python", "bandit_repo", "bandit_ckpt")}
        return Options(**{**bandit, **given})
    video, opts = load_project(wd)
    if (wd / "project.json").exists() and video.resolve() != args.input.resolve():
        raise StepError(f"{wd} dubs {video}, not {args.input}; give that input, or another work directory")
    if (wd / "languages.json").exists():
        from .workdir import languages
        langs = languages(wd)
        for key in ("source", "target"):
            if given.get(key, "auto") != "auto" and L.get(given[key]) != L.get(langs[key]):
                raise StepError(f"{wd} was started with {key} {langs[key]}, not {given[key]}; "
                                "use another work directory")
    return dataclasses.replace(opts, **given)


def run(args) -> None:
    from . import edit, workdir

    c = args.command
    if c == "cost":
        log = args.work_dir / "logs/gemini_usage.jsonl"
        usage = gemini.usage_cost(log) if log.exists() else {}  # nothing asked of Gemini yet
        for model, m in usage.items():
            print(f"{model:24s} {m['calls']:5d} calls {m['input']:>12,} in {m['output']:>12,} out  ${m['usd']:.2f}")
        print(f"{'total':24s} ${sum(m['usd'] for m in usage.values()):.2f}")
    elif c == "dub":
        if not args.input.is_file():
            raise StepError(f"{args.input} is not a file")
        opts = dub_options(args)
        Pipeline(args.input, args.work_dir, opts).run(args.until, save=True)  # saved once the run has the lock
    elif c == "resume":
        video, opts = load_project(args.work_dir)
        Pipeline(video, args.work_dir, opts).run(args.until)
    elif c == "env":
        checks = workdir.environment()
        if args.json:
            print_json(checks)
        else:
            for e in checks:
                print(f"{e['id']:8s} {'ok' if e['ok'] else 'missing':8s} "
                      f"{'required' if e['required'] else 'optional':9s}" + ("" if e["ok"] else f" {e['fix']}"))
        if not all(e["ok"] for e in checks if e["required"]):
            sys.exit(1)
    elif c == "status":
        if args.wait:  # before the folder is checked: a dub started a moment ago has not written it yet
            from .pipeline import wait_for_run
            wait_for_run(args.work_dir, args.wait)
        st = workdir.status(work_dir(args.work_dir))
        if args.json:
            print_json(st)
            return
        print(f"{st['name']}: {st['input']}")
        if st["languages"]:
            print(f"  {st['languages']['source']} -> {st['languages']['target']}, "
                  f"{st['video']['duration']:.0f}s, {len(st['chapters'])} chapters, {st['lines']} lines")
        print(f"  reached: {st['reached'] or 'not yet the script'}"
              + (f"; running (process {st['running']['pid']})" if st["running"] else ""))
        for s in st["stages"]:
            per = "".join({"done": "#", "stale": "~", "todo": ".", "skip": "-"}.get(p["stages"].get(s["id"], ""), "")
                          for p in st["chapters"]) if s["scope"] == "chapter" else ""
            print(f"  {s['id']:11s} {s['state']:8s} {per}")
        if st["edited"]:
            print(f"  {st['edited']} lines edited since their takes: `hukikae resume` makes them")
        j = st["jobs"]
        if any(j.values()):
            print(f"  lip sync: {j['done']} done, {j['failed']} failed, {j['todo']} to run, {j['off']} off")
        print(f"  Gemini ${st['cost']['gemini']:.2f}")
        if st["log"]:
            print(f"  log: {st['log']}")
    elif c == "lines":
        data = workdir.lines(work_dir(args.work_dir))
        rows = [r for r in data["lines"]
                if (not args.check or (not r["checked"] and any(i["level"] == "warn" for i in r["issues"])))
                and (args.speaker is None or r["speaker_id"] == args.speaker)
                and (args.chapter is None or r["chapter"] == args.chapter)]
        if args.json:
            print_json({**data, "lines": rows})
            return
        for r in rows:
            t = r["take"]
            mode = " [original voice]" if r["original"] else " [muted]" if r["mute"] else ""
            dur = f"{r['end'] - r['start']:.1f}s" + (f"->{t['final_dur']:.1f}s" if t else "")
            print(f"{r['id']} {clock(r['start'])} {dur:12s} {r['speaker_id']}{mode}"
                  + (" [edited]" if r["edited"] else "") + (" [checked]" if r["checked"] else ""))
            print(f"    {r['transcript']}")
            print(f"    {r['dub']}" + (f"  (heard: {t['asr']})" if t and t.get("asr") and (t.get("cer") or 0) > 0.3 else ""))
            if r["say"]:
                print(f"    said as: {r['say']}")
            for i in r["issues"]:
                extra = {k: v for k, v in i.items() if k not in ("kind", "level")}
                print(f"    ! {i['level']} {i['kind']} {json.dumps(extra, ensure_ascii=False) if extra else ''}")
        if not args.check:
            for d in data["dropped"]:
                print(f"dropped {clock(d['start'])} {d['speaker']}: {d['text']} ({d['reason']})")
    elif c == "edit":
        ln = edit.edit_line(args.work_dir, args.line_id, dub=args.dub, reading=args.reading, say=args.say,
                            style=args.style, speaker_id=args.speaker, start=args.start, end=args.end,
                            mode=args.mode, retake=args.retake)
        print(f"{args.line_id}: {ln['dub']} ({ln['reading']}) — run `hukikae resume` to make it")
    elif c == "check":
        for lid in args.line_ids:  # every id is looked up first, so a wrong one marks none
            workdir.find_line(args.work_dir, lid)
        for lid in args.line_ids:
            edit.set_checked(args.work_dir, lid, not args.undo)
        n = len(args.line_ids)
        print(f"{n} line{'s' if n != 1 else ''} marked as {'not ' if args.undo else ''}checked")
    elif c == "add":
        lid = edit.add_line(args.work_dir, args.start, args.end, args.speaker, args.transcript, args.dub,
                            args.reading, args.style)
        print(f"added {lid} — run `hukikae resume` to make it")
    elif c == "suggest":
        opts = edit.suggest(args.work_dir, args.line_id, args.hint, args.fit)
        if args.json:
            print_json(opts)
            return
        for k, o in enumerate(opts, 1):
            print(f"{k}. {o['dub']}  ({o['reading']})\n   {o['note']}\n   style: {o['style']}")
    elif c == "character":
        e = edit.edit_character(args.work_dir, args.speaker_id, voice=args.voice, name=args.name,
                                dub_persona=args.dub_persona, base_style=args.base_style)
        print(f"{args.speaker_id}: {e.get('name')} voice={e.get('voice')} — run `hukikae resume` to make it")
    elif c == "voices":
        tts = L.get(workdir.languages(work_dir(args.work_dir))["target"]).tts  # the voices the run cast from
        voices = gemini.voices(tts, args.work_dir / f"voices_{tts}.json")
        if args.json:
            print_json(voices)
            return
        used = {ch.get("voice"): ch["speaker_id"] for ch in workdir.cast_of(args.work_dir)}
        for v in voices:
            who = f"  <- {used[v['id']]}" if v["id"] in used else ""
            print(f"{v['id']:26s} {v.get('gender', ''):7s} {v.get('description', '')}{who}")
    elif c == "lipsync":
        if args.retry:
            edit.retry_lipsync(args.work_dir, args.job_id)
        else:
            edit.set_lipsync(args.work_dir, args.job_id, on=args.on)
        print(f"{args.job_id}: {'retry' if args.retry else 'on' if args.on else 'off'} — run `hukikae resume`")
    elif c == "review":
        from . import review
        review.main([str(work_dir(args.work_dir)), *(["--chapters", args.chapters] if args.chapters else [])])
    elif c == "studio":
        from .studio.server import serve
        serve(args.root, args.host, args.port, open_browser=not args.no_open)


if __name__ == "__main__":
    main()
