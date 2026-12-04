# Iteration 014: 3x3 light layout (failed)

- **Result:** REVERTED. Copy Fidelity 7.91 -> **7.81** (vs iteration 013).
- **Judge (AI opinion):** 6.5 -> **6.5** / 10. A few different picks, about as close as 013 to the eye; nothing better or worse stands out.
- **Code commit:** `a6c5221` (the benchmark ran on this code). Logged Dec 04, 2026 02:18 CT.

## What changed

The clip scan (`media._frame_stats`, cache version 9 -> 10) also stored a 3x3 grid of brightness per sample, and `auto.bands_gap` compared that grid (left / centre / right as well as top / middle / bottom) with the original shot's instead of three rows.

## Why

Layout (blurred SSIM 0.29) was the weakest scored part after 013, and three rows say nothing about where the subject sits across the frame.

## Notes

Reverted: 7.91 -> 7.81. Layout SSIM went DOWN (0.291 -> 0.287), events F1 0.720 -> 0.654, motion size gap 0.83 -> 0.91. Nine numbers from 4 samples a second are noisier than three, and with only 11 clips the grid mostly moved picks between equally poor matches.

## Measurements (iteration 013 -> 014)

| part | 013 | 014 |
|---|---|---|
| Copy Fidelity /10 | 7.91 | 7.81 |
| sub-score: cuts | 0.818 | 0.818 |
| sub-score: events | 0.720 | 0.654 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.381 | 0.373 |
| sub-score: colour | 0.848 | 0.850 |
| sub-score: motion | 0.710 | 0.688 |
| sub-score: clean | 1.000 | 1.000 |
| sub-score: checks | 1.000 | 1.000 |
| sub-score: variety | 1.000 | 0.998 |
| cuts matched / missing / extra | 9 / 0 / 4 | 9 / 0 / 4 |
| layout SSIM mean | 0.290 | 0.287 |
| full SSIM mean (not scored) | 0.611 | 0.600 |
| colour Delta E (lower is better) | 4.57 | 4.49 |
| motion rank corr | 0.835 | 0.830 |
| motion log2 gap (lower is better) | 0.829 | 0.907 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| self-checks | 12/12 | 12/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 343.6 | 342.1 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
