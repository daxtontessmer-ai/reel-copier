# Iteration 008: use more of your clips (failed on the score)

- **Result:** REVERTED. Copy Fidelity 7.36 -> **7.24** (vs iteration 006).
- **Judge (AI opinion):** 5.5 -> **6.0** / 10. The most varied copy so far: fewer repeats of the same clip, and the motion feels calmer and closer to the original's pace. Still rock texture on the 6.0 s close-up.
- **Code commit:** `2443b75` (the benchmark ran on this code). Logged Dec 04, 2026 01:32 CT.

## What changed

`auto.REUSE_PER_USE` 0.04 -> 0.12: each earlier use of a clip costs a window 0.12 instead of 0.04.

## Why

From the frames, the copy felt repetitive: one clip (the shirtless guy by the car) filled two or three shots in 003-007. The variety sub-score only counts replayed seconds, so it could not see this.

## Notes

Reverted by the rule (Copy Fidelity 7.36 -> 7.24), even though most parts got better: events F1 0.600 -> 0.667, layout 0.283 -> 0.287, motion sub-score 0.427 -> 0.549. What pulled it down: cuts F1 0.842 -> 0.727 (new extra cuts 178, 286, 406) and the `panels_pane_count` self-check failed again. That check fails whenever the two clips in the tilted-panel transition (12.35-12.85 s) look alike, because the copy draws no edge between the panels. The original has bright light-leak strips on the panel edges. That is the next fix; after it, this change is worth trying again.

## Measurements (iteration 006 -> 008)

| part | 006 | 008 |
|---|---|---|
| Copy Fidelity /10 | 7.36 | 7.24 |
| sub-score: cuts | 0.842 | 0.727 |
| sub-score: events | 0.600 | 0.667 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.367 | 0.374 |
| sub-score: colour | 0.736 | 0.736 |
| sub-score: motion | 0.427 | 0.549 |
| sub-score: clean | 1.000 | 1.000 |
| sub-score: checks | 1.000 | 0.917 |
| sub-score: variety | 1.000 | 0.985 |
| cuts matched / missing / extra | 8 / 1 / 2 | 8 / 1 / 5 |
| layout SSIM mean | 0.283 | 0.287 |
| full SSIM mean (not scored) | 0.604 | 0.615 |
| colour Delta E (lower is better) | 7.92 | 7.91 |
| motion rank corr | 0.535 | 0.739 |
| motion log2 gap (lower is better) | 1.364 | 1.283 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| self-checks | 12/12 | 11/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 348.3 | 350.5 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
