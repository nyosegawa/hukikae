# hukikae dub: options, stopping points, cost and time

## Contents

- [Options](#options)
- [Stopping points](#stopping-points)
- [What `status` says](#what-status-says)
- [Cost and time](#cost-and-time)
- [Environment](#environment)

## Options

`uv run hukikae dub INPUT WORK_DIR [options]`. `resume WORK_DIR` reuses the input and options the dub was
started with, so pass options only to `dub`. `dub` on an existing work directory keeps its saved options except
those given again, and refuses another input or other languages.

| Option | Default | Use it when |
|---|---|---|
| `--from CODE` | auto | The original's language is known (`en`, `ja`, `fr`, ...). `auto` tells it from the dialogue. |
| `--to CODE` | ja | The dub is not Japanese. A region picks that region's voices (`en-GB`, `pt-PT`, `fr-CA`). |
| `--remote` | off | Almost always: separation and tracking run on Modal, so no local GPU is needed. Without it, separation needs the local Bandit setup (`env` shows `bandit` as missing when it is not there). |
| `--no-lipsync` | off | The user wants the dubbed audio only. Saves the TBDub cost. |
| `--chapter-sec N` | 300 | Rarely. Long videos are split into chapters of about this length; shorter videos are one chapter. |
| `--yaw-max DEG` | 60 | Rarely. Faces turned further than this keep the original footage, since lip sync looks wrong on them. |
| `--gpus N` | 4 | Rarely. More H100 containers finish lip sync sooner. |
| `--until script\|audio` | none | Stop after the script and casting, or after the dubbed audio. Also accepted by `resume`. |

Only English to Japanese has been checked in full. Other pairs run, but their line lengths and speech rates
are estimates: say so when the user dubs into another language.

## Stopping points

| `--until` | Stages it runs | What exists afterwards |
|---|---|---|
| `script` | ingest, separate, bedvox, languages, transcribe, chapters, listen, timing, script, cast | Every line's original text, dub text and reading, and a voice for every character. `hukikae lines` and `hukikae voices` work. |
| `audio` | the above, then synth and mix | A TTS take for each line, `output/dub_mix.wav` and `output/dubbed.mp4`. Every check in `hukikae lines` works. |
| (none) | the above, then track, assign, prepare, lipsync, paste | `output/dubbed_lipsync.mp4`. |

A later `resume` makes only what is missing or outdated. After edits (`hukikae edit`, the studio), `resume
--until audio` re-synthesizes the edited lines and remixes; the lip-sync stages turn `stale` and the next full
`resume` redoes the lip sync of the shots those lines are in.

Only one run per work directory at a time: a second `dub` or `resume` stops with "is already being dubbed by
process N". `status` shows the running process.

## What `status` says

Each stage is `done`, `stale` (an edit made it outdated), `partial` (some chapters done), `todo` or `skip`.
`reached` is the furthest stopping point whose stages are all done: `script`, `audio` or `end`. The `##` after a
per-chapter stage shows each chapter (`#` done, `~` stale, `.` to do, `-` skipped). With `--json`, the same data as JSON.

## Cost and time

Measured on a 12-minute 1920x800 video (57 lines, 2 chapters, 32 lip-sync jobs) with `--remote`, at December
2026 list prices:

| Item | Cost |
|---|---|
| Gemini (script, casting, speaker assignment, TTS) | $2.05 |
| TBDub lip sync on H100 (4 containers) | about $0.7 |
| Separation on L40S, tracking on T4 | about $0.25 |
| `hukikae review` (optional) | about $0.5 per 5-minute chapter |

The whole run took 30 minutes. Gemini cost grows with the number of lines and shots, TBDub with how long
speakers face the camera. A 10-minute video with many short lines (163 lines) cost about $6.7 in Gemini. For a
rough estimate, assume $3 to $7 of Gemini per 10 minutes plus $1 of Modal; `hukikae cost WORK_DIR` gives the
real total so far.

## Environment

`uv run hukikae env` (or `--json`) checks:

| Item | Needed for | Fix |
|---|---|---|
| ffmpeg | every stage | Install ffmpeg 6 or later. |
| speech | transcription | The speech.cpp command line tool 0.11 or later as `speech` on the PATH, from https://github.com/nyosegawa/speech.cpp/releases. |
| gemini | script, casting, TTS, review | `GEMINI_API_KEY` or `~/.config/gemini/api_key`. The user sets it, or enters it on the studio's settings screen. |
| modal | lip sync, and separation and tracking with `--remote` | `uv run modal setup`, done by the user in their own terminal. |
| bandit | separation without `--remote` (optional) | See "Separating locally" in README.md, or use `--remote`. |
