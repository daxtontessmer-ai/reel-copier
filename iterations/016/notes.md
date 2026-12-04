# Iteration 016: reframe people toward the original's spot

- **Result:** KEPT. Copy Fidelity 7.91 -> **7.92** (vs iteration 013).
- **Judge (AI opinion):** 6.5 -> **6.5** / 10. Two shots are cropped in a little (5.3 s and 14.9 s); the people sit a bit more to one side, but the original's two small figures at the bottom of a cloud sea are still nothing like one big face by a car. Hard to see a difference from 013.
- **Code commit:** `721d8bf` (the benchmark ran on this code). Logged Dec 04, 2026 02:32 CT.

## What changed

`auto.original_people` also keeps the original shot's person box (`_orig_pbox`, median of 3 frames). New `auto.reframe_to`: when a shot that is not part of a transition has a person in both the original and the chosen clip window, and they sit more than 8 % of the frame apart, the clip is cropped to 85 % (1.18x) and placed so the person moves toward the original's spot. The report says "reframed so the person sits where the original's does".

## Why

Layout (blurred SSIM 0.29) is still the weakest scored part. Where the subject sits is the part of layout Auto-assign can change without picking another clip.

## Notes

Tiny gain: 7.91 -> 7.92 (layout SSIM 0.2905 -> 0.2925). Only 2 of 19 shots qualified (slots 2 and 12). [reframe_original_013_016.jpg](reframe_original_013_016.jpg): original | 013 | 016 at frames 127 (top) and 357 (bottom). The crop can only move a person so far, so the gain is small; it is kept because it is not worse and the change is visible in the report.

## Measurements (iteration 013 -> 016)

| part | 013 | 016 |
|---|---|---|
| Copy Fidelity /10 | 7.91 | 7.92 |
| sub-score: cuts | 0.818 | 0.818 |
| sub-score: events | 0.720 | 0.720 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.381 | 0.385 |
| sub-score: colour | 0.848 | 0.851 |
| sub-score: motion | 0.710 | 0.708 |
| sub-score: clean | 1.000 | 1.000 |
| sub-score: checks | 1.000 | 1.000 |
| sub-score: variety | 1.000 | 1.000 |
| cuts matched / missing / extra | 9 / 0 / 4 | 9 / 0 / 4 |
| layout SSIM mean | 0.290 | 0.292 |
| full SSIM mean (not scored) | 0.611 | 0.611 |
| colour Delta E (lower is better) | 4.57 | 4.48 |
| motion rank corr | 0.835 | 0.828 |
| motion log2 gap (lower is better) | 0.829 | 0.826 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| self-checks | 12/12 | 12/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 343.6 | 345.2 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
