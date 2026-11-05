# Claude's response: DZ0du4_x9jX, ChatGPT round 1 (4/10), 2026-11-04

Render answered: `auto-proof/DZ0du4_x9jX/` (reel.mp4, compare.mp4, report.md), re-rendered with the one command
`reelcopier16.py auto DZ0du4_x9jX ../user_clips --words ../auto-proof/words_DZ0du4_x9jX.txt` (cloud-1).
The template was re-copied from scratch (`reelcopier16.py copy targets/DZ0du4_x9jX.mp4`). All fixes are in the
analysis/render code (LESSONS 31). No hand edits.

Root cause of the HIGH items: the template itself was missing whole caption runs. The caption reader built
its line from "bright thin marks". Over white water or bright rock the footage passed that test too, so the
line box spanned the frame and OCR failed. Two captions in a row over a still camera also looked like one
segment. The end card was read on its last frame, which is already blank. The self-checks only looked at
footage slots, so they passed with the captions missing.

| ChatGPT item | Sev | Status | What changed / evidence |
|---|---|---|---|
| 2.0-2.9 s "very important" missing | HIGH | **Fixed** | New `statictext.band_track`: OCR (detection + recognition) on the caption band scaled 2x, every 3rd frame. A caption is a run of samples with the same text, and each boundary is refined to the frame. Template now has "very important" at frames 57-78 and "to do something" at 78-97. |
| 12.5-14.9 s captions missing + still photo needs motion | HIGH | **Fixed** | "like when I travel to airports" (373-407) and "I always hear people" (407-443), formerly one merged ink segment. The bridge shot drifts 4.2 px over the slot (real stills: 0.75 px or less; per-frame motion rounded it to zero). Photo slots now get the slow push-in when the plate drifts 1.5 px or more (`auto.slot_drift`). |
| 31.0-37.3 s whole caption run missing | HIGH | **Fixed** | "that / do / not / matter / I think that the more / experiences you have / with real fear / and real danger / the less likely / you are" are all in the template (frames 926-1117). |
| 37.5-38.9 s end card typewriter + cursor | HIGH | **Fixed** | The band reads grow by prefix ("to make" -> "to make mou" -> ... "molehills."), so the words are typed. Each word starts when the typing reaches it, at a measured letters-per-frame rate (1.17 frames/letter). `render._typed` reveals left to right with a block cursor and blinks it after the last letter. The user's own line types at the same rate. |
| 19.8-20.7 s phrases merged into one full-width line | HIGH | **Fixed** | The sample words file had 26 lines for 47 caption rows, so the filler fell back to word-by-word and ran phrases together. The words file now has one line per caption row (47), and typed lines count as one row. |
| `all_layers_filled` PASS contradicted | HIGH | **Agreed, new check** | New self-check `captions_filled`: every caption row of the original has the user's words on screen for at least 95 % of its frames. Sabotage 15: a words file with half the lines FAILs. |
| Heavier / bolder caption font, outline | MED | **Fixed (font pick)** | The stand-in font was scored on the first caption only, which sits over bright sky (InterDisplay-Black, IoU 0.25). It is now scored on the 4 captions with the clearest background: InterDisplay-Medium, IoU 0.46. Held and phrase captions of one colour class also share one size (the measured boxes swung 36-82 px with footage specks, so "miles you drive" came out twice the size of its neighbours). The outline is the auto-contrast rule: it is added only where the user's footage behind the words is as bright as the text. **Still open:** the user's words are about 20 % larger than the original's thin captions (the fit uses ink boxes inflated by specks; next: fit on the captured glyph box). |
| 7.0-8.0 s two-line "because if you don't / experience" | MED | **Fixed** | Detected as two rows of one caption (202-245); the words file gives each row its own line. |
| ~8.0 s caption gap | MED | **Fixed** | 245-270 "real fear" was missing; now present. |
| 15.0-16.4 s "stressing out about" tiny/faint | MED | **Fixed** | The template had a misread item at that place. Now 443-468 with the measured box and size. |
| Caption wording differs from the original | MED | **By design** | Template text defaults to the user's words, never leftover original words (Daxton's rule). Phrase lengths and the number of lines follow the original. |
| Clip picks lack action (car interiors, scratch ticket) at 6.5-8.0, 15-18.3, 27-31, 31-34.3 s | HIGH/MED | **Rebuttal (footage)** | Same as DZ-In/DeDAu round 1. `user_clips` holds 6 videos, all inside a car, plus 6 outdoor stills (`reviews/evidence/user_clips_contact_2026-11-04.jpg`). The picker ranks windows by motion and matches the original's motion rank per slot (`report.md`), but there is no jump or outdoor action to pick. |
| Card "physical danger" smaller / subdued yellow | LOW | **Fixed** | Card text keeps the measured yellow (rgb ~199,183,88, the stroke cores, not the edge blend). |

Scores (regress.py, original clips + words): cuts 16/16 at 0 frames, SSIM 0.989 / p5 0.986, audio 0 ms,
**OCR transcript F1 0.924 PASS** (was 0.83 FAIL). Structure recall 1.0. Auto-proof: all 11 self-checks PASS,
including the new `captions_filled`. Sabotage 42/42.
