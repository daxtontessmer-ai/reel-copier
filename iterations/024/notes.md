# Iteration 024: final confirmation run 2 of 2

- **Result:** FINAL. Copy Fidelity 7.92 -> **7.92** (vs iteration 017).
- **Judge (AI opinion):** 6.5 -> **6.5** / 10. Same video as 017 (byte-for-byte), so the same opinion as 017.
- **Code commit:** `48aecc7` (the benchmark ran on this code). Logged Dec 04, 2026 03:11 CT.

## What changed

No code change. The benchmark was run again on the final code (the same code as 017; everything after 017 was reverted).

## Why

The brief asks for the final benchmark to be run twice to show the score holds.

## Notes

Run 2: Copy Fidelity 7.92, render time 243.8 s. The rendered reel is byte-for-byte the same file as 017's (checked with `cmp`), so every quality number is identical; only the render time varies from run to run.

## Measurements (iteration 017 -> 024)

| part | 017 | 024 |
|---|---|---|
| Copy Fidelity /10 | 7.92 | 7.92 |
| sub-score: cuts | 0.818 | 0.818 |
| sub-score: events | 0.720 | 0.720 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.385 | 0.385 |
| sub-score: colour | 0.854 | 0.854 |
| sub-score: motion | 0.708 | 0.708 |
| sub-score: clean | 1.000 | 1.000 |
| sub-score: checks | 1.000 | 1.000 |
| sub-score: variety | 1.000 | 1.000 |
| cuts matched / missing / extra | 9 / 0 / 4 | 9 / 0 / 4 |
| layout SSIM mean | 0.292 | 0.292 |
| full SSIM mean (not scored) | 0.611 | 0.611 |
| colour Delta E (lower is better) | 4.39 | 4.39 |
| motion rank corr | 0.828 | 0.828 |
| motion log2 gap (lower is better) | 0.825 | 0.825 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| self-checks | 12/12 | 12/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 234.8 | 243.8 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
