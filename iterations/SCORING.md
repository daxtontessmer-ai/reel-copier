# How each iteration is scored

Every iteration runs the **same four jobs on the same files**, then `iterations/score.py` measures the results
the same way every time. Nothing is hand-entered except the **Judge score**, which is clearly marked as an opinion.

## The fixed benchmark (never changes between iterations)

| Job | What it does | Inputs |
|---|---|---|
| `own_DeDAuufgn2C` | **Auto-make** (the CLI version of the "Auto-make my reel" button): `reelcopier16.py auto DeDAuufgn2C user_clips --words … --no-publish` | the 6 videos + 6 photos in `user_clips/`, words `me and the boys before finals week hit` (the same words as portfolio Test 1) |
| `own_DdttsZCqYA5` | Auto-make on the second template | `user_clips/`, words from `auto-proof/words_DdttsZCqYA5.txt` |
| `rebuild_DeDAuufgn2C` | `regress.py`: fill the template with the reel's **own** clips, render, then `verify` against the original | `targets/DeDAuufgn2C.mp4` |
| `rebuild_DdttsZCqYA5` | the same (portfolio Test 2's template) | `targets/DdttsZCqYA5.mp4` |

The word files are copied into `iterations/bench_inputs/`. The originals are in `targets/`. No media was made up.
"Own" jobs answer *"does my reel feel like the original?"*. "Rebuild" jobs answer *"did the template capture the
edit exactly?"*.

## What is measured

**Rebuild jobs** (numbers straight from the app's own `verify` inside `regress.py`):
cuts found / matched / max error in frames, SSIM mean and 5th percentile (p5), the on-screen text transcript F1
(OCR), and the audio lag (ms) and correlation.

**Own-clip jobs** (measured by `score.py` against the original reel in `targets/`):

| Measure | How |
|---|---|
| Cuts | The app's own shot detector (`cuts.detect`) run on the copy. Each original cut must have a copy cut within 1 frame. Extra cuts (a camera swing that looks like a cut) count against it. Score = F1 = 2 × matched / (original cuts + copy cuts). |
| Motion | Per shot: the mean change between frames over the moving pixels, original vs copy. Score = ½ × (rank correlation of calm-vs-busy shots, mapped −1…1 → 0…1) + ½ × mean of e^−\|ln(copy/original)\|. |
| Look (colour) | Per shot: mean colour in Lab over the footage, original vs copy (CIE76 ΔE) plus half the gap in contrast (std of lightness). Score per shot = 1 − (ΔE + ½ × contrast gap) / 40, floored at 0. |
| Caption placement | RapidOCR on one frame every 0.5 s of both videos. On each frame where either shows text: IoU of the two text-box masks. Score = mean IoU. This checks position **and** timing. |
| Words | Share of the typed words that OCR can read anywhere in the copy (one wrong letter allowed). A word the app dropped counts as missing. |
| Audio | Lag and correlation of the copy's sound against the original's. |
| Self-checks | Share of the app's own self-checks (`report.json` → `checks`) that pass. |
| SSIM | Mean SSIM of the whole frame, copy vs original (different footage, so this mostly reflects layout, bars and captions). |
| Render time | Reported in every `scores.json`, **not** in the score (it depends on how busy the machine is). |

## The Copy Fidelity formula (out of 10)

Each part is 0 to 1, averaged over the two templates. Copy Fidelity = Σ (weight × part) / 10.

| Part | Weight (of 100) | Part score (0–1) |
|---|---|---|
| Rebuild cuts | 7 | matched / (original cuts + extra cuts) − 0.1 × max error in frames |
| Rebuild SSIM | 8 | ½ × clamp((mean − 0.90) / 0.10) + ½ × clamp((p5 − 0.85) / 0.15) |
| Rebuild text | 5 | OCR transcript F1 |
| Rebuild audio | 5 | corr × clamp(1 − (\|lag\| − 1 ms) / 40 ms) |
| Own cuts | 15 | cut F1 (above) |
| Own motion | 15 | motion score (above) |
| Own look | 10 | look score (above) |
| Own caption placement | 10 | mean text-mask IoU |
| Own words | 10 | readable share of typed words |
| Own audio | 5 | same formula as rebuild audio |
| Own self-checks | 5 | checks passed / checks run |
| Own SSIM | 5 | clamp((mean SSIM − 0.2) / 0.6) |

Rebuild = 25 points, own clips = 75 points, because making a reel from *your* clips is what the app is for.

## The Judge score (opinion, not a measurement)

After each run, Claude (the AI doing this run) looks at the app's contact sheet (`compare.jpg`: the original's
frame over the copy's frame for every shot) and rates **how close the copy looks to the original, 0–10**, with
a one-line reason. It is stored in `scores.json` → `judge`, labelled as AI judgment. It can disagree with the
measured score, and when it does, that is worth reading.

## Limits of this scoring (honest notes)

- Daxton's test clips are all car-interior footage plus 6 photos, while the originals are outdoor scenery.
  No code can make the colours or motion fully match; scores are about *closer*, not *identical*.
- On DeDAuufgn2C, a horizontal clip plays full width at 16:9 inside the black bars (commit `6c23b4d`, on purpose:
  "your clips keep their own shape"). The original fills a square. This lowers Own SSIM a little and is not "fixed".
- OCR can misread a word. The same reader and settings are used every time, so the error is the same each run.
  Example: the DdttsZCqYA5 rebuild's "words read back" part stays near 0.78 because OCR reads the original as
  "girifriend", "sarme", "samearo" in some frames and the rebuild correctly in others (checked in iteration 005's
  run: `regress.json` mismatched frames). It is not a copy error.
- Motion on a true still photo: DdttsZCqYA5 shot 8 is a still photo in the original too (no zoom or pan in the
  template; its 0.1-0.15 "motion" is video compression noise). The copy shows the user's photo perfectly still
  (0.0), which looks the same, but the motion ratio counts it as a near-total miss for that one shot (about 0.01
  of 1). Left as it is, so every iteration is scored the same way.
