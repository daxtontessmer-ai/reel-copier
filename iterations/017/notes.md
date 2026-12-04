# Iteration 017: faster colour match

- **Result:** KEPT. Copy Fidelity 7.92 -> **7.92** (vs iteration 016).
- **Judge (AI opinion):** 6.5 -> **6.5** / 10. Looks the same as 016 (pixel values differ by 0.5 levels on average), it just renders faster.
- **Code commit:** `47abc54` (the benchmark ran on this code). Logged Dec 04, 2026 02:37 CT.

## What changed

`render.shot_look`: the frame's Lab mean and spread are measured on every 4th pixel each way instead of all 2 million, and the per-channel change is applied as a 256-entry lookup table on the 8-bit Lab values (`cv2.LUT`) instead of float maths on the whole frame.

## Why

Render time went up from 176 s (baseline) to 345 s after the colour match was added in 001/012. Timing one full-size frame: the old grade took 0.253 s, the new one 0.014 s (18x faster); the two outputs differ by at most 4 levels, 0.48 on average.

## Notes

Render time 345 -> 235 s for the whole auto run (the app's own number); wall time of the auto step 246 s. Copy Fidelity stays at 7.92 (colour Delta E 4.48 -> 4.39). The originals gate still passes.

## Measurements (iteration 016 -> 017)

| part | 016 | 017 |
|---|---|---|
| Copy Fidelity /10 | 7.92 | 7.92 |
| sub-score: cuts | 0.818 | 0.818 |
| sub-score: events | 0.720 | 0.720 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.385 | 0.385 |
| sub-score: colour | 0.851 | 0.854 |
| sub-score: motion | 0.708 | 0.708 |
| sub-score: clean | 1.000 | 1.000 |
| sub-score: checks | 1.000 | 1.000 |
| sub-score: variety | 1.000 | 1.000 |
| cuts matched / missing / extra | 9 / 0 / 4 | 9 / 0 / 4 |
| layout SSIM mean | 0.292 | 0.292 |
| full SSIM mean (not scored) | 0.611 | 0.611 |
| colour Delta E (lower is better) | 4.48 | 4.39 |
| motion rank corr | 0.828 | 0.828 |
| motion log2 gap (lower is better) | 0.826 | 0.825 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| self-checks | 12/12 | 12/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 345.2 | 234.8 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
