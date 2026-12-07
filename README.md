![hukikae](docs/images/header.png)

English | [日本語](README.ja.md)

hukikae dubs a whole video into another language. It writes a dub script that fits every original line, casts
a voice for each character, mixes the new lines over the original music and effects, and re-animates the mouths
of the speakers on screen. By default it dubs into Japanese in the style of a Japanese theatrical dub (吹替):
lively and a little over the top.

- **Script**: Gemini watches the video and writes each line to the length and timing of the original, with an
  acting direction that follows the original delivery.
- **Voices**: every character gets a Gemini TTS voice chosen by comparing candidates with the original actor.
  Characters and voices carry over from chapter to chapter, so videos of any length work.
- **Mix**: the dub lines take the place of the dialogue at the original times and levels; music and effects stay.
- **Lip sync**: TBDub re-animates the mouths of every speaker who faces the camera.
- **Studio**: a browser app to start a dub, follow it, and fix it line by line against the picture. Every edit
  is also a command, so an agent can do the same with the bundled agent skills.

## Demo

[![Tears of Steel, dubbed into Japanese by hukikae](https://img.youtube.com/vi/7pD_xCHOnJA/maxresdefault.jpg)](https://www.youtube.com/watch?v=7pD_xCHOnJA)

The Blender Foundation open movie [Tears of Steel](https://mango.blender.org/) (CC BY 3.0), dubbed into Japanese
by hukikae. The article [I Built hukikae, a Tool That Dubs an Entire Video](https://nyosegawa.com/en/posts/hukikae/)
walks through how each step works.

## Quick start

You need macOS or Linux, Python 3.11 or 3.12, [uv](https://docs.astral.sh/uv/), ffmpeg 6 or later, the
[speech.cpp](https://github.com/nyosegawa/speech.cpp/releases) command line tool 0.11 or later as `speech` on
the PATH, a Gemini API key in `GEMINI_API_KEY` or `~/.config/gemini/api_key`, and a [Modal](https://modal.com)
account. The studio also needs Node.js 22.22 or later.

```
git clone https://github.com/nyosegawa/hukikae.git
cd hukikae
uv sync
uv run modal setup
uv run hukikae env                               # says what is missing
```

Dub from the command line:

```
uv run hukikae dub film.mp4 work/film --remote              # into Japanese
uv run hukikae dub anime.mp4 work/anime --to en --remote    # into English
```

This writes `work/film/output/dubbed.mp4` (dubbed audio) and `work/film/output/dubbed_lipsync.mp4` (dubbed
audio and lip sync). `--remote` runs separation and tracking on Modal too, so no local GPU is needed; lip sync
always runs there. The first run builds the Modal images and downloads the model weights, which takes a few
minutes once.

Or open the studio and start the dub there:

```
uv run hukikae studio work                       # http://127.0.0.1:8765
```

## Cost and time

Tears of Steel (12 minutes, 1920x800) with `--remote` cost about $4.8 at December 2026 list prices:

| Item | Cost |
|---|---|
| Gemini: speaker assignment $1.51, script $0.75, listening $0.64, line timing $0.30, casting $0.18, TTS $0.05 | $3.43 |
| TBDub on H100 | about $1.1 |
| Separation on L40S and tracking on T4 | about $0.3 |

The run took 56 minutes on a laptop. Ten of them went to one Gemini request in speaker assignment that never
answered and waited out its 10-minute timeout.

## Usage

### Dubbing

```
uv run hukikae dub INPUT WORK_DIR [--from auto] [--to ja] [--remote] [--no-lipsync] [--chapter-sec 300]
                   [--yaw-max 60] [--gpus 4] [--until script|audio]
uv run hukikae resume WORK_DIR [--until script|audio]
uv run hukikae status WORK_DIR [--wait [SECONDS]]
uv run hukikae cost WORK_DIR
uv run hukikae review WORK_DIR
```

| Option | Default | Meaning |
|---|---|---|
| `--from` | auto | Language code of the original (`en`, `ja`, `fr`, ...); `auto` tells it from the dialogue. |
| `--to` | ja | Language code of the dub. A region picks the voices of that region (`en-GB`, `pt-PT`, `fr-CA`). |
| `--remote` | off | Separate and track on Modal (L40S and T4). |
| `--no-lipsync` | off | Stop after the dubbed audio. |
| `--chapter-sec` | 300 | Target chapter length. Shorter videos are one chapter. |
| `--yaw-max` | 60 | Faces turned further than this keep the original footage. |
| `--gpus` | 4 | H100 containers for TBDub. |
| `--until` | | Stop after the script and casting (`script`), or after the dubbed audio (`audio`), to check them before paying for the rest. |

- `resume` continues a dub with the input and options it was started with, and makes only what is missing or
  what edits made outdated.
- `status` shows each stage as done, stale (an edit made it outdated), partial or to do. `status --wait` first
  waits up to 9 minutes (or SECONDS) for the run dubbing the directory to end, so an agent that started a run in
  the background can wait for it.
- The first run builds the Modal images and downloads the model weights into the volumes `hukikae-steps` and
  `hukikae-tbdub`. Set `HF_TOKEN` to download from Hugging Face with your token.
- `cost` sums the Gemini tokens and their list price from `WORK_DIR/logs/gemini_usage.jsonl`.
- `review` has Gemini watch the original and the dub of each chapter and list what a viewer would notice (the
  original language still audible, undubbed lines, timing, sudden changes in loudness or energy) with times, in
  `WORK_DIR/review/`. It costs about $0.5 per 5-minute chapter and is a second opinion to check, not a
  measurement.

### Studio

`uv run hukikae studio [ROOT] [--port 8765] [--no-open]` serves the studio on this computer only and opens it in
the browser. ROOT is a folder of work directories (default `work`), or a single work directory. English and
Japanese, light and dark.

- **Projects**: the dubs in ROOT with their progress; a new dub from a video file, with its options, run all
  the way or up to the script or the dubbed audio.
- **Progress**: every stage of every chapter, the run's log, cost so far, and buttons to continue or stop.
- **Review**: the picture, the original and dubbed waveforms and the lines on one timeline, cuts marked. Every
  line shows what was found on it (misread, sped up, running over a cut, too loud or too soft, a review note).
  Play a line in the original and the dub, switch between them, rewrite it (its reading and length are
  counted as you type), ask Gemini for three rewrites, change its acting direction, give TTS a spelling, move
  or re-time it by dragging, keep the original voice, add a line the dub left out, and mark it checked. "Update
  the audio" remakes the takes and the mix of what changed, "Update with lip sync" also the lip sync of the
  shots whose lines changed. The keyboard covers the whole screen (press `?`).
- **Cast**: each character's voice, name, persona and base direction, with samples to compare voices.
- **Lip sync**: every lip-sync job with its result; keep the original footage of a shot, or retry a failed job.
- **Export**: the dubbed videos, the mix, and subtitles of the dub (SRT).
- **Settings**: what the computer has and lacks (`hukikae env`), and the Gemini API key.

### Checking and fixing from the command line

The studio's edits are commands too, for scripts and agents. Lines are named by chapter and number (`c01-034`).

```
uv run hukikae lines WORK_DIR [--check] [--speaker ID] [--chapter N] [--json]   # --check: what still needs a look
uv run hukikae edit WORK_DIR LINE [--dub TEXT] [--reading KANA] [--say KANA] [--style TEXT] [--speaker ID]
                                  [--start SEC] [--end SEC] [--mode dub|original|mute] [--retake]
uv run hukikae suggest WORK_DIR LINE [--fit] [--hint TEXT]       # three rewrites from Gemini
uv run hukikae add WORK_DIR --start SEC --end SEC --speaker ID --transcript TEXT --dub TEXT
uv run hukikae character WORK_DIR SPEAKER [--voice NAME] [--name TEXT] [--persona TEXT] [--base-style TEXT]
uv run hukikae voices WORK_DIR
uv run hukikae lipsync WORK_DIR JOB_ID --off|--on|--retry
uv run hukikae check WORK_DIR LINE... [--undo]
uv run hukikae resume WORK_DIR --until audio                     # remake the takes and the mix of what changed
```

Edits only change the script and `cast.json`; `resume` makes what they affect. Edits are refused while a run is
dubbing the directory.

### Agent skills

`.agents/skills/` holds two [Agent Skills](https://agentskills.io), linked into `.claude/skills/` for Claude
Code; Codex reads `.agents/skills/` directly:

- `hukikae-dub`: make a dub, stopping after the script and after the audio to check them, and finish it.
- `hukikae-review`: go through the lines still to check, fix what is wrong, remake the audio, and mark what is
  settled. Its `scripts/worklist.py` turns `hukikae lines --json` into a short list ordered by what is most
  likely wrong.

### Languages

What a language can be used for depends on the models: the original needs words with times, the dub needs
Gemini TTS voices. The settings of each language (model, how words are matched, the unit a line's length is
counted in, how fast a line may be spoken) are in `hukikae/lang.py`.

| As the original | Languages |
|---|---|
| Words timed by Parakeet | English, Japanese, and Bulgarian, Croatian, Czech, Danish, Dutch, Estonian, Finnish, French, German, Greek, Hungarian, Italian, Latvian, Lithuanian, Maltese, Polish, Portuguese, Romanian, Russian, Slovak, Slovenian, Spanish, Swedish, Ukrainian |
| Words timed by Qwen3-ForcedAligner | Chinese, Cantonese, Korean |
| Words spread evenly over each stretch of speech, so line timing is rough | Arabic, Filipino, Hindi, Indonesian, Macedonian, Malay, Persian, Thai, Turkish, Vietnamese |

| As the dub (Gemini TTS voices, December 2026) | Languages |
|---|---|
| 40 voices or more | English, Japanese, Korean, Hindi, Portuguese, Arabic, German, French, Polish, Italian, Greek, Vietnamese |
| Fewer | Dutch (33), Spanish (22, Spain), Czech (14), Indonesian (6) |
| 2, so characters share voices | Chinese, Cantonese, Russian, Turkish, Thai, Ukrainian, Romanian, Persian, Filipino, Malay |

Only English to Japanese has been checked in full. The other pairs run end to end, but their line lengths and
speech rates are estimates, and nobody has yet listened to their dubs with a native ear.

### Separating locally

Without `--remote`, separation runs locally (Apple Silicon or CUDA). Bandit needs torchaudio 2.5, so it has its
own environment:

```
git clone https://github.com/kwatcharasupat/bandit-v2.git ~/src/bandit-v2
git -C ~/src/bandit-v2 checkout d5563d9031e95fdaa3e5a73d5020b9a0df61adb6
uv venv .venv-bandit --python 3.11
uv pip install --python .venv-bandit torch==2.5.1 torchaudio==2.5.1 pytorch-lightning==2.6.6 librosa==0.11.0 \
  numpy soundfile omegaconf tqdm
curl -L -o models/checkpoint-multi.ckpt --create-dirs \
  "https://zenodo.org/records/12701995/files/checkpoint-multi.ckpt?download=1"
export HUKIKAE_BANDIT_PYTHON=$PWD/.venv-bandit/bin/python HUKIKAE_BANDIT_REPO=~/src/bandit-v2 \
  HUKIKAE_BANDIT_CKPT=$PWD/models/checkpoint-multi.ckpt
```

With `--remote`, passing `--bandit-ckpt` uploads the checkpoint instead of fetching it from Zenodo, which is slow.

## How it works

A dub goes through the stages below. Every stage writes its output atomically and is skipped when the output
exists, so running the same command again resumes an interrupted run. Each stage can also be run alone with
`python -m hukikae.<module> --help`.

| Stage | Module | What it does |
|---|---|---|
| Separation | `separate` | Bandit v2 (DnR v3 multi) splits the audio into dialogue, music and effects. Long inputs run in 60 s blocks with 8 s context, which reproduces the one-pass result. |
| Voices in the bed | `bedvox` | Demucs (htdemucs) separates the vocals of the music and effects stems: shouts, radio voices and voices under loud music that Bandit put there. The mix takes them out under the dub lines and line timing listens to them. With `--remote` it runs on Modal right after separation, in the same job; otherwise on CUDA or the CPU, not on Apple's MPS, where Demucs returned loud clicks instead of the vocals (10 minutes take about two minutes on an Apple Silicon CPU). |
| Language | `transcribe --detect` | Unless `--from` gives it, Qwen3-ASR tells the original's language from the longest stretches of dialogue. |
| Transcription | `transcribe` | Parakeet (via speech.cpp) transcribes the dialogue stem and the original audio word by word, each region that Silero VAD marks as speech on its own: Parakeet TDT 0.6B v3 for English and 24 other European languages, its Japanese model for Japanese. Other languages go through Qwen3-ASR, and Qwen3-ForcedAligner times their words. The voices found in the music and effects are cut at pauses into pieces of at most 15 s instead, since VAD misses most shouts and radio voices. |
| Chapters | `chapters` | Chapters of about `--chapter-sec` seconds, cut at a shot boundary with no speech within 0.6 s, else in the middle of a pause. |
| Listening | `listen` | Gemini watches each chapter and lists every voice in order: lines, radio and off-screen voices, voices buried in music, and non-verbal voices (sighs, groans, screams). |
| Line timing | `reconcile` | The words come from Gemini's list and the times from the audio. Gemini reads its lines beside Parakeet's transcript of the dialogue stem, of the voices in the music and effects, and of the original audio, and copies the part that says each line, however each wrote it (kanji or kana, a misheard name); the line takes the times of those words. The lines Parakeet missed (mostly short replies said over another voice) are asked about 30 s of audio at a time: Gemini listens with Parakeet's words and times as a guide and says where each line is said, refined with Qwen3-ForcedAligner and fitted to the voice there. Lines nobody hears again are dropped. Lines Parakeet heard that Gemini left out are added. Each line gets its original level and whether its voice ended up in the music or effects stem. |
| Script | `script` | Gemini watches the video and writes the characters, the scene acoustics, the dub lines (within a budget of morae, syllables or characters per line) and an acting direction per line that follows the original's loudness. Japanese gets the wording of a Japanese dub of a foreign film; other languages the style usual in their own dubs. Later chapters get the story so far and the known characters. |
| Casting | `cast` | Three candidate voices per character read the same lines; Gemini compares them with the original voice and picks one. Voices that another character already has are left out, so no two characters share a voice. |
| TTS | `synth` | Gemini Flash TTS reads every line. Lines that run long are re-read faster, then shortened by Gemini, then time-stretched, keeping the shortest take; Qwen3-ASR checks each reading against the script, and a line it hears wrong is read again and keeps the take that reads better. A take much louder or softer than the original line, compared within the same speaker, is read again with a softer or louder direction. |
| Mix | `mix` | Lines are placed at the original times over the music and effects, given a reverb that fits the scene, and levelled to the original speaker: each line follows its original level but stays within 6 dB of the median of that speaker's lines within 30 s, and lines whose original level cannot be measured take that median. The voices found in the music and effects are taken out around every original line, up to the end of the voice the line overlaps. Where the original voice is in the music or effects, those are also lowered as far as needed to sit 6 dB under the dub line, by at most 12 dB. Non-verbal voices are taken back from the dialogue stem. The whole mix is matched to the original loudness, with a limiter at -1 dBFS. |
| Tracking | `track` | D-FINE detects people, ByteTrack follows them through each shot, MediaPipe finds face landmarks and head pose. |
| Speaker assignment | `assign` | Gemini sees a clip and stills with labelled people and says who speaks each line. |
| Lip-sync jobs | `lipsync` | Face crops (512x512, 25 fps) and per-person audio for every visible speaker whose face is turned less than `--yaw-max` degrees. A job follows one face, whatever track ids the tracker gave it. |
| Lip sync | `remote/tbdub` | TBDub Student (2 steps) on Modal H100s, jobs spread over several containers. TBDub is patched to ask MediaPipe's short-range face detector where its full-range one finds no face: the full-range one missed some faces as large as in the crops. A job TBDub still cannot run keeps the original footage. |
| Paste | `paste` | Crops are blended back into the original frames inside a feathered ellipse around the face. |

When a line or a character changes (in the studio or with the commands in
[Checking and fixing from the command line](#checking-and-fixing-from-the-command-line)), `hukikae resume` makes
again only what depends on it: TTS, the mix, the lip-sync jobs and the paste run again when their inputs have
changed, so recasting a character remakes only that character's lines and lip-sync jobs.

### Work directory

```
WORK_DIR/
  source/        input audio (48 kHz) and, if needed, the normalized video
  languages.json the original's language and the dub's
  stems/         speech.wav, music.wav, sfx.wav, bed_vocals.wav (voices in the music and effects)
  asr.json       transcription of the dialogue stem; asr_bed.json of bed_vocals.wav; asr_mix.json of the
                 original audio
  chapters.json  chapter plan
  keep_all.json  spans of the dialogue stem the mix keeps (non-verbal voices)
  chapters/cNN/  per chapter: listen.json, segments.json, script.json, casting/, dub/ (TTS lines),
                 vision/ (tracks, assignments), lipsync/
  cast.json      characters and voices across chapters
  logs/          one log per stage, gemini_usage.jsonl
  output/        dub_mix.wav, dubbed.mp4, dubbed_lipsync.mp4
```

Inputs with a variable frame rate, rotation metadata or odd dimensions are re-encoded once at the start, since
frame indices are shared by every stage.

## Development

```
uv run --group dev pytest
uv run hukikae studio work --no-open
cd studio && npm install && npm run dev          # http://127.0.0.1:5173, sends /api to the server
```

## License

hukikae is released under the MIT License. The models and code it runs have their own licenses:

| Component | License |
|---|---|
| [Bandit v2](https://github.com/kwatcharasupat/bandit-v2) code | Apache-2.0 |
| [Bandit v2 checkpoint](https://zenodo.org/records/12701995) | CC BY-SA 4.0 |
| [Demucs](https://github.com/adefossez/demucs) code and htdemucs weights | MIT (the weights are released with the code; their Hugging Face copy states no license) |
| [Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3), [Parakeet TDT-CTC 0.6B ja](https://huggingface.co/nvidia/parakeet-tdt_ctc-0.6b-ja) | CC BY 4.0 |
| [Qwen3-ASR 1.7B and 0.6B](https://huggingface.co/Qwen/Qwen3-ASR-1.7B) | Apache-2.0 |
| [Qwen3-ForcedAligner 0.6B](https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B-hf), [Silero VAD](https://github.com/snakers4/silero-vad) | Apache-2.0, MIT |
| [D-FINE small (COCO)](https://huggingface.co/ustc-community/dfine-small-coco) | Apache-2.0 |
| [trackers](https://github.com/roboflow/trackers) (ByteTrack), [supervision](https://github.com/roboflow/supervision) | Apache-2.0, MIT |
| [MediaPipe](https://github.com/google-ai-edge/mediapipe) and its face landmarker | Apache-2.0 |
| [PySceneDetect](https://github.com/Breakthrough/PySceneDetect) | BSD-3-Clause |
| [TBDub](https://github.com/TaoLiveAIGC/TBDub) code and weights (the code patched with `remote/tbdub_near_faces.patch`) | Apache-2.0 |
| [X-Dub](https://huggingface.co/KlingTeam/X-Dub) Wan2.2 VAE, [HuBERT large](https://huggingface.co/facebook/hubert-large-ll60k) | Apache-2.0 |

The studio runs on [FastAPI](https://github.com/fastapi/fastapi) (MIT), [Uvicorn](https://github.com/encode/uvicorn)
and Starlette (BSD-3-Clause) and python-multipart (Apache-2.0). Its browser app uses React, React Router,
TanStack Query, Radix UI, shadcn/ui, Tailwind CSS, lucide and sonner (MIT or ISC) and is set in
[M PLUS Rounded 1c](https://github.com/coz-m/MPLUS_FONTS) (SIL Open Font License 1.1). Building it uses
Lightning CSS (MPL-2.0) and caniuse-lite (CC BY 4.0), none of which ends up in the built app.

Demucs installs lameenc (LGPL-3.0) for writing MP3, which hukikae does not use. Gemini and Modal are paid
services under their own terms. Dub only video you have the rights to use.
