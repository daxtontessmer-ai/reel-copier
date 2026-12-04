# Iteration 021: full colour match (failed)

- **Result:** REVERTED. Copy Fidelity 7.92 -> **7.84** (vs iteration 017).
- **Judge (AI opinion):** 6.5 -> **6.0** / 10. Colours sit right on the original's, but some shots start to look painted (the car interior and the fire turn the same orange as the sunset); 85 % looked more natural.
- **Code commit:** `0be3462` (the benchmark ran on this code). Logged Dec 04, 2026 02:57 CT.

## What changed

`auto.SHOT_LOOK` 0.85 -> 1.0: each shot is moved all the way to the original shot's average light and colour.

## Why

012 showed a stronger pull helped (0.70 -> 0.85). Testing whether the rest of the way helps too.

## Notes

Reverted: 7.92 -> 7.84. Colour Delta E fell to 1.30 and layout SSIM rose to 0.299, but the matching colours blur the cuts: cuts F1 0.818 -> 0.727 (433 missing, extra 406) and events F1 0.720 -> 0.640. To the eye some shots look painted. 85 % stays.

## Measurements (iteration 017 -> 021)

| part | 017 | 021 |
|---|---|---|
| Copy Fidelity /10 | 7.92 | 7.84 |
| sub-score: cuts | 0.818 | 0.727 |
| sub-score: events | 0.720 | 0.640 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.385 | 0.399 |
| sub-score: colour | 0.854 | 0.957 |
| sub-score: motion | 0.708 | 0.713 |
| sub-score: clean | 1.000 | 1.000 |
| sub-score: checks | 1.000 | 1.000 |
| sub-score: variety | 1.000 | 1.000 |
| cuts matched / missing / extra | 9 / 0 / 4 | 8 / 1 / 5 |
| layout SSIM mean | 0.292 | 0.299 |
| full SSIM mean (not scored) | 0.611 | 0.617 |
| colour Delta E (lower is better) | 4.39 | 1.30 |
| motion rank corr | 0.828 | 0.828 |
| motion log2 gap (lower is better) | 0.825 | 0.805 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| self-checks | 12/12 | 12/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 234.8 | 231.4 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
