# What each issue means and how to fix it

`hukikae lines` attaches issues to lines. `warn` (`!` in the worklist) means likely wrong, `info` (`i`) means
worth a listen. A line stays on the worklist (and in `hukikae lines --check`) until its warnings are gone or
someone marks it with `hukikae check`.

## Contents

- [misread](#misread) · [fast](#fast) · [long](#long) · [energy](#energy) · [no_take](#no_take)
- [music_rise and music_lowered](#music_rise-and-music_lowered) · [shortened](#shortened)
- [lipsync_failed](#lipsync_failed) · [review](#review)
- [After a fix](#after-a-fix)

## misread

Speech recognition of the take differs from the dub text by a character error rate above 0.30. The pipeline
already retried such a take once, so what is left needs a decision. TTS reads the dub text itself, with its
kanji and digits (`reading` is only for counting the length), so a kanji or a number it reads wrong stays wrong
on every take until it gets a spelling.

Compare `heard` with the dub and its reading:

- **The same sounds, written differently**: a homophone in other kanji (偏光 and 変更 are both へんこう), digits
  against kanji numerals, or punctuation only. The take is fine. Mark it checked.
- **A word read with other sounds** (a kanji read the wrong way, a number read as a date, a unit added or
  dropped): give TTS a spelling it reads right with `--say`, usually the line's `reading` with the fix in it,
  e.g. a dub 出力38％ that TTS reads as しゅつりょくさんじゅうはちど:
  `--say "しゅつりょく、さんじゅうはちぱーせんと"`. `--say` changes
  only what TTS pronounces; the subtitle and the counted length stay with `--dub` and `--reading`.
- **The right sounds, slurred or clipped** (one sound off, such as また heard as まだ): `--retake`. Takes vary,
  so another one is often clean. If a retake has the same fault, try `--say`, then a different wording.
- **The line is also `fast`**: the take was squeezed. Fix the length first (see fast); the misreading
  usually goes with it.
- **A line of one or two morae** (おう, ん, はい): recognition is unreliable on so little sound, and TTS often
  clips it too. When `slot_sec` is well above `orig_sec`, there is room for a slightly longer, clearer wording
  (いや、追跡中だ rather than 追う); write it with `edit --dub`, or ask `suggest` without `--fit`. When there is
  no room, a single sound that matches the original (an interjection) is fine: listen-check it and mark it.

## fast

The take had to be sped up 1.3 times or more to fit its slot, which sounds hurried. Shorten the line:
`hukikae suggest WD LINE --fit` gives three rewrites no longer than the original, each with its reading. Pick
one and apply it with `edit --dub ... --reading ...`. The slot already runs from the line's start to the next
line's start, so a later `--end` gives no more room; an earlier `--start` does, when the original has a pause
before the line. Muting the next line (`--mode mute`) also lets this one run into its time.

## long

The take runs on past the original line by more than 0.3 s or 20 %. It is a warning when it runs across a cut
while the speaker is on screen (the voice spills into the next shot), otherwise a note. Shorten it as for
`fast`, or start it earlier with `--start` if the original line has a pause before it.

## energy

The take the line has is more than 8 dB louder or quieter than the original line, measured against the same
character's other lines. The pipeline already asked once for a softer or louder take: the dB is that retake's
when it was kept, and the first take's when the retake was no closer. Change the acting direction (`--style`,
in English) and the line is read again (and corrected again automatically, once, if it is still off). Phrases
the studio offers:

- softer: "Keep the voice down: low vocal effort, as if close to the microphone, never raising the voice."
- louder: "Raise the voice: strong, projected vocal effort, as loud as the moment demands."

Append the phrase to the existing style rather than replacing it. A positive dB means the take is too loud.

## no_take

The chapter has takes but this line has none, usually because the last run stopped before it.
`hukikae resume WD --until audio` makes it. If it is still missing, read `WD/chapters/cNN/logs/synth.log` (NN is the chapter in the line ID).

## music_rise and music_lowered

The original voice of this line seems to be in the music or effects stem, so the mix lowers that stem under the
dub line to keep the original language from being heard.

- `music_rise` (warn): the only sign was the music getting louder during the line, which music also does on
  its own. The music may dip for no reason. This is a listening check: it needs a person. No command changes it;
  if the dip is audible and bothers the user, keeping the original voice (`--mode original`) or leaving it is
  their call. Do not mark these checked without telling the user.
- `music_lowered` (info): stronger evidence (`level`, `asr`). Usually right.

## shortened

The take was too long even at a faster pace, so Gemini shortened the text and TTS read the short version. The
worklist then shows "the take reads another text". Check the short version still says what the line needs to; if
not, write a better short line yourself with `edit --dub`. (The same worklist entry also appears for a line
edited since its take was made; `resume --until audio` remakes it.)

## lipsync_failed

A lip-sync job failed on Modal. `hukikae lipsync WD JOB_ID --retry` lets the next `resume` send it again;
`--off` keeps the original footage for that shot. Job IDs are in the worklist row's `lipsync_jobs` (the line's
`jobs` in `lines --json`), and `hukikae status WD --json` counts the failed jobs in `jobs.failed`.

## review

A note from `hukikae review`, where Gemini watched the dubbed chapter against the original. It is a second
opinion, not a measurement: times can be a second or two off and it sometimes describes the wrong line. Severity
2 or 3 is a warning, 1 a note. A note on a line that was changed after the review is about the old version, so
it no longer counts as an issue; run the review again to judge the new one. A note near no line comes in the
worklist as a row of its own, with no line ID (it is often a `missing` line). By `review` kind:

| Kind | Meaning | Fix |
|---|---|---|
| translation | The meaning differs from the original or does not fit the scene. | `edit --dub` (and `--reading`), or `suggest --hint "..."`. |
| missing | Someone speaks in the original and the dub has no line there. | `hukikae add WD --start --end --speaker --transcript --dub`; check `dropped` in `lines --json` first, it may list the words. |
| timing | The line comes clearly early or late. | `edit --start` / `--end`. |
| energy, level_jump | Delivery or loudness does not match. | `edit --style`. |
| voice | The voice does not fit, or changes. | `hukikae character WD SPEAKER --voice NAME` (see `hukikae voices WD`); this re-reads all of that character's lines. |
| original_left | The original language is still audible. | Often a voice in the music stem; see music_rise. If a whole line was left in the original, check its mode. |
| other | Anything else. | Read the detail. |

The dub aims for an exaggerated, theatrical Japanese dubbing style. Do not tone a line down only because it is
over the top; the user wants that style.

## After a fix

Edits are only written to the script. `hukikae resume WD --until audio` makes the new takes and the mix (Gemini
TTS, a few seconds per line); always `resume`, never `dub` again. Then run the worklist again: a fix worked when
its warning is gone. Moving or adding a line changes the slot of the line before it; that line gets a new take
only if its take had to be fitted (sped up, shortened or stretched) or no longer fits.

In `hukikae status`, a `stale` `synth` means edits are waiting for `resume --until audio`, even when `reached`
still says `audio`. `assign`, `prepare`, `lipsync` and `paste` stay `stale` after edits; that is expected until
the full `resume`, which redoes lip sync only for the shots whose lines changed. Run it once after all fixes,
not after each one.
