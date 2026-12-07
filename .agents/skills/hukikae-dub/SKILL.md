---
name: hukikae-dub
description: Dub a video into another language with hukikae (Japanese by default), from the input file to the lip-synced mp4, and resume or finish a dub that stopped. Use when the user asks to dub, voice over, or translate the speech of a video or film clip, e.g. 「この動画を吹替にして」「日本語吹替を作って」「吹替の続きを走らせて」「リップシンクまで仕上げて」, "dub this video into Japanese", "make a Japanese dub", "resume the dub". For checking and fixing the lines of a dub that already exists, use hukikae-review instead.
---

# Dub a video with hukikae

hukikae turns a video into a dubbed one in stages: separation, transcription, script, casting, TTS, mix, then
lip sync on Modal. Every stage writes files into a work directory, so a dub can stop at any point and resume
from where it was. Run every command from the hukikae repository with `uv run`.

## Workflow

1. **Check the environment.** `uv run hukikae env`. It exits 1 when something required is missing and prints
   how to fix it. Do not start a dub while a required item is missing; tell the user what to set up. API keys
   and `modal setup` are the user's to do: never type a key yourself.
2. **Pick a work directory.** One directory per video, e.g. `work/<short-name>`. If it already exists, run
   `uv run hukikae status WORK_DIR` first: it may be a dub in progress. Continue one with `resume`; `dub` on an
   existing work directory also resumes it, but refuses another input or other languages.
3. **Make the script first and stop.**
   `uv run hukikae dub INPUT WORK_DIR --remote --until script` (add `--from`, `--to` and the other options in
   [references/options.md](references/options.md) when the user asked for them). Even this part takes several
   minutes for a short video, so start it in the background and wait for it as in [Waiting for a run](#waiting-for-a-run).
4. **Show the user the script and cast before paying for audio.** `uv run hukikae lines WORK_DIR` lists every
   line; `uv run hukikae voices WORK_DIR` lists the voices. Changes here are cheap: use the hukikae-review
   skill's commands (`edit`, `character`) if the user wants any.
5. **Make the dubbed audio.** `uv run hukikae resume WORK_DIR --until audio`, in the background, and wait for
   it. Then check the lines with the hukikae-review skill. Fixing lines before lip sync saves running lip sync
   twice.
6. **Finish.** `uv run hukikae resume WORK_DIR` runs tracking, lip sync and the final mp4; wait for it too.
   The results are `WORK_DIR/output/dubbed.mp4` (audio only) and `WORK_DIR/output/dubbed_lipsync.mp4`.

If the user wants it all in one go without stopping, run `uv run hukikae dub INPUT WORK_DIR --remote` once.

Steps 3 and 5 are stopping points, not requirements: skip them when the user asked for the whole dub. Lip sync
and Gemini cost money (see [references/options.md](references/options.md#cost-and-time)); say what a run will
roughly cost before starting a long video.

## Waiting for a run

A run started from your shell ends when your session ends, so do not end your turn while one is going unless
the user is there to come back to you. After starting it in the background, run
`uv run hukikae status WORK_DIR --wait` with a 10-minute command timeout: it waits up to 9 minutes for the run
to end, then prints the status, with the last line of the run's log (`all done`, `stopped after the script`,
`error: ...`). While it still says `running`, run it again. A whole dub of a 5-minute video takes about 20
minutes.

## Watching a run

- `uv run hukikae status WORK_DIR` (or `--json`) shows each stage as `done`, `stale` (an edit made it
  outdated), `partial` or `todo`, how far the dub has reached, and the Gemini cost so far.
- `WORK_DIR/logs/pipeline.log` is the run's log. Each stage also writes its own log, in `WORK_DIR/logs/` or
  in the chapter's `chapters/cNN/logs/`.
- `uv run hukikae cost WORK_DIR` totals Gemini usage.
- The user can also follow and run everything in the browser: `uv run hukikae studio WORK_ROOT` opens the
  editor on the directory that holds the work directories.

## When a run fails

Read the end of `WORK_DIR/logs/pipeline.log` and the log of the stage that failed (`WORK_DIR/logs/` for
whole-video stages, `WORK_DIR/chapters/cNN/logs/` for per-chapter ones), then rerun
`uv run hukikae resume WORK_DIR`: finished stages are kept, so a rerun after a network or Modal error continues
where it stopped. For a lip-sync job that failed, `uv run hukikae lipsync WORK_DIR JOB_ID --retry` and then
`resume`; `--off` keeps the original footage for that shot instead. If the same stage fails twice with the same
error, stop and show the user the error rather than retrying again.

## Done when

`status` shows `reached: end` with no `stale` stage, the output file exists, `jobs.failed` in `status --json` is
0 (or you told the user which shots kept the original footage), and you have given the user its path and the
Gemini cost from `hukikae cost`.
