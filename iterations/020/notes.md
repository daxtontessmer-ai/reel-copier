# Iteration 020: weigh the light layout more (failed)

- **Result:** REVERTED. Copy Fidelity 7.92 -> **7.82** (vs iteration 017).
- **Judge (AI opinion):** 6.5 -> **6.5** / 10. A few shots swapped for ones with a closer sky-over-ground layout, but they move more than the original's; about as close as 017 overall.
- **Code commit:** `10dad7e` (the benchmark ran on this code). Logged Dec 04, 2026 02:52 CT.

## What changed

`auto.BANDS_W` 0.3 -> 0.5: a clip window whose top / middle / bottom brightness differs from the original shot's loses up to 0.5 instead of 0.3.

## Why

Layout is still the weakest scored part (0.385).

## Notes

Reverted: 7.92 -> 7.82. Layout did rise (SSIM 0.2925 -> 0.2978) and events F1 0.720 -> 0.760, but motion fell hard (rank correlation 0.83 -> 0.72, size gap 0.82 -> 0.97) and cuts F1 fell 0.818 -> 0.783 (extra cuts 286, 309). With 11 clips, every extra weight on one kind of match takes picks away from another.

## Measurements (iteration 017 -> 020)

| part | 017 | 020 |
|---|---|---|
| Copy Fidelity /10 | 7.92 | 7.82 |
| sub-score: cuts | 0.818 | 0.783 |
| sub-score: events | 0.720 | 0.760 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.385 | 0.396 |
| sub-score: colour | 0.854 | 0.855 |
| sub-score: motion | 0.708 | 0.617 |
| sub-score: clean | 1.000 | 1.000 |
| sub-score: checks | 1.000 | 1.000 |
| sub-score: variety | 1.000 | 1.000 |
| cuts matched / missing / extra | 9 / 0 / 4 | 9 / 0 / 5 |
| layout SSIM mean | 0.292 | 0.298 |
| full SSIM mean (not scored) | 0.611 | 0.609 |
| colour Delta E (lower is better) | 4.39 | 4.34 |
| motion rank corr | 0.828 | 0.718 |
| motion log2 gap (lower is better) | 0.825 | 0.965 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| self-checks | 12/12 | 12/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 234.8 | 231.5 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
