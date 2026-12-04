# Iteration 013: hold photo shots still

- **Result:** KEPT. Copy Fidelity 7.53 -> **7.91** (vs iteration 012).
- **Judge (AI opinion):** 6.0 -> **6.5** / 10. Same clips and colours as 012, but the three photo beats (15.3, 17.3, 19.3 s) now hold still like the original's photos, so the rhythm of moving shot, still, moving shot comes through; the rock close-up at 6.0 s is still the weakest shot.
- **Code commit:** `3caab5c` (the benchmark ran on this code). Logged Dec 04, 2026 02:11 CT.

## What changed

In Auto-assign (`auto._plan`), when a shot the original shows as a photo has no photo to fill it and gets a video window instead, the window's sharpest, steadiest moment is picked and `fill.still` is set. `render.Source` then holds that one frame for the whole shot. The 4 % slow push-in a photo already gets when the original's still drifts a little is applied the same way. The report says so ("held as a still at 3.00 s (the original shot is a photo)").

## Why

Per-shot motion after 012 showed the three photo shots (13, 15, 18) moving 3.4-9.7 grey levels a frame in the copy against 0.12-0.15 in the original: Daxton uploaded only videos, so Auto-assign played video in photo shots.

## Notes

The biggest single gain of the run: 7.53 -> 7.91. Motion rank correlation 0.56 -> 0.84, motion size gap 1.35 -> 0.83, and all 9 of the original's hard cuts are now matched (433 came back, because a held still cuts cleanly into the next shot). Extra cuts unchanged (178, 329, 333, 367).

## Measurements (iteration 012 -> 013)

| part | 012 | 013 |
|---|---|---|
| Copy Fidelity /10 | 7.53 | 7.91 |
| sub-score: cuts | 0.762 | 0.818 |
| sub-score: events | 0.720 | 0.720 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.381 | 0.381 |
| sub-score: colour | 0.848 | 0.848 |
| sub-score: motion | 0.441 | 0.710 |
| sub-score: clean | 1.000 | 1.000 |
| sub-score: checks | 1.000 | 1.000 |
| sub-score: variety | 1.000 | 1.000 |
| cuts matched / missing / extra | 8 / 1 / 4 | 9 / 0 / 4 |
| layout SSIM mean | 0.291 | 0.290 |
| full SSIM mean (not scored) | 0.611 | 0.611 |
| colour Delta E (lower is better) | 4.57 | 4.57 |
| motion rank corr | 0.556 | 0.835 |
| motion log2 gap (lower is better) | 1.348 | 0.829 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| self-checks | 12/12 | 12/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 341.3 | 343.6 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
