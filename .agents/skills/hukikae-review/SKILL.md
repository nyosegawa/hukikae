---
name: hukikae-review
description: Check and fix the lines of a hukikae dub: find what was misread, rushed, too long, too loud or quiet, or mistranslated, rewrite or re-time lines, change a character's voice, remake the audio, and mark lines as checked. Use when the user asks to review, proofread, fix or polish a dub or its lines, e.g. 「吹替を確認して直して」「セリフを直して」「読み間違いを直して」「早口のセリフを短くして」「この人物の声を変えて」, "review the dub", "fix the misread lines", "go through the lines to check". For making a new dub or running the pipeline, use hukikae-dub instead.
---

# Check and fix a hukikae dub

A dub's lines live in its work directory. `hukikae lines` lists them with what the pipeline found suspicious;
`hukikae edit` and the other commands below change the script; `hukikae resume --until audio` remakes only the
takes and the mix of what changed. Run every command from the hukikae repository with `uv run`. Below, `WD` is
the work directory and `LINE` a line ID such as `c01-034` (chapter 01, line 034, both counted from 0).

The dub needs its audio (`hukikae status WD` shows `reached: audio` or `end`). If it only has the script, the
text can still be edited, but take-based checks (misread, fast, long, energy) are not there yet.

## Workflow

1. **Get the worklist.** Run the bundled script; it reads the line list and prints the lines still to check
   with the original, the dub, what speech recognition heard, and the timing. Lines are ordered by their most
   serious kind of warning (no take, misread, long, fast, review, energy, music), then by how many warnings
   they have, then by time:

   ```
   uv run hukikae lines WD --json | python3 .agents/skills/hukikae-review/scripts/worklist.py --limit 30
   ```

   `--kind misread` (repeatable) narrows it to one kind; `--json` gives the same rows as JSON; `--all` adds
   notes and lines already checked. For one line in full, `uv run hukikae lines WD --json` and find its ID.
2. **Decide line by line.** Read [references/issues.md](references/issues.md) for what each issue means and its
   usual fix. Many warnings are false alarms (a homophone counted as a misreading); those need no change, only
   a check mark. Then sort the lines into three groups:
   - **Apply without asking**: a `--say` spelling, a `--retake`, an `--style` change for energy, marking false
     alarms as checked. These keep the line's meaning and only remake its take.
   - **Show the user first**: new wording (`--dub`), moving a line, a voice or character change, adding a line,
     keeping the original voice. Present them as one list with the current and the proposed text, and apply
     what the user accepts. If the user said to fix everything without asking, apply these too and list them
     afterwards.
   - **Leave to the user**: what needs ears (music_rise, a take that may or may not sound right) and anything
     you could not decide. List them with the line ID and time. The user can open each one in the studio:
     `uv run hukikae studio <folder holding WD>`, then `http://127.0.0.1:8765/p/<WD's name>/review?line=LINE`.
3. **Apply the fixes** with the commands in the table below.
4. **Remake the audio.** `uv run hukikae resume WD --until audio`. It re-synthesizes the edited lines and
   remixes. For more than a handful of lines, run it in the background and then `uv run hukikae status WD --wait`
   (10-minute command timeout, again while it says `running`); do not end your turn while it runs.
5. **Verify.** Run the worklist again. A fix worked when the line's warning is gone. A line that still warns
   after two attempts goes to the user with what you tried.
6. **Mark what is settled.** `uv run hukikae check WD LINE...` for lines you reviewed and found fine, including
   false alarms. `--undo` clears the mark. Do not mark lines that need a listening check (music_rise) without
   telling the user; list them for the user instead.
7. **Finish.** Once the lines are settled, a full `uv run hukikae resume WD` redoes lip sync for the shots whose
   lines changed. Optionally `uv run hukikae review WD` asks Gemini for a second opinion on the whole dub (about
   $0.5 per 5-minute chapter; ask the user first), and its notes show up as `review` issues in the next worklist.

## Commands

| To | Command |
|---|---|
| Change the dub text | `hukikae edit WD LINE --dub "..."` (Gemini writes the reading; pass `--reading` to give it) |
| Get rewrites | `hukikae suggest WD LINE [--fit] [--hint "more polite"] [--json]`: three options with reading and style |
| Fix how TTS reads a word | `hukikae edit WD LINE --say "かなで書いた読み"`; `--say ""` clears it |
| Change the acting | `hukikae edit WD LINE --style "..."` (English) |
| Ask for another take | `hukikae edit WD LINE --retake` |
| Move the line | `hukikae edit WD LINE --start SEC --end SEC` (seconds of the whole video) |
| Keep the original voice / say nothing | `hukikae edit WD LINE --mode original` / `--mode mute` (`--mode dub` undoes it) |
| Give the line to another character | `hukikae edit WD LINE --speaker SPEAKER_ID` |
| Change a character | `hukikae character WD SPEAKER_ID --voice NAME --name "..." --persona "..." --base-style "..."` |
| See the voices | `hukikae voices WD` |
| Add a missing line | `hukikae add WD --start SEC --end SEC --speaker ID --transcript "original" --dub "..."` |
| Lip sync of one shot | `hukikae lipsync WD JOB_ID --off` / `--on` / `--retry` |
| Mark as checked | `hukikae check WD LINE... [--undo]` |

Edits are refused while a run is dubbing the directory; wait for it with `hukikae status WD --wait`.

## Writing dub lines

- Keep the dub no longer than the original when the line is `fast` or `long`: `suggest --fit` counts length
  the way the pipeline does (morae of the reading for Japanese, at about 7.5 per second).
- The dub aims for an exaggerated, theatrical Japanese dubbing style (洋画吹替調). Keep it; do not flatten a
  line into plain or polite Japanese unless the user asks.
- `--dub` is what the audience reads and what is counted; `--say` only changes what TTS pronounces. Fix a
  misreading with `--say`, not by writing the subtitle in kana.
- A character change of `--voice` or `--base-style` re-reads all of that character's lines: say so before doing it.

## Done when

The worklist is empty or holds only lines left for the user, the edited lines have new takes (`synth` and `mix`
are not `stale` in `hukikae status WD`; `assign`, `prepare`, `lipsync` and `paste` stay `stale` until the full
`resume`), no lip-sync job is left failed without the user knowing (`jobs.failed` in `hukikae status WD --json`
is 0, or you listed those jobs), and you have told the user what you changed, what you marked as checked, and
what still needs their ears.
