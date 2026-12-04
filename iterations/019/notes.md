# Iteration 019: make the original's hard cuts land (no gain)

- **Result:** REVERTED. Copy Fidelity 7.92 -> **7.92** (vs iteration 017).
- **Judge (AI opinion):** 6.5 -> **6.5** / 10. One still frame changed (shot 18 holds a different moment of the same clip); no visible difference otherwise.
- **Code commit:** `0757a97` (the benchmark ran on this code). Logged Dec 04, 2026 02:47 CT.

## What changed

New `auto._hard_cuts` (ffmpeg scene cuts of the original, measured once) and `auto._before_hard_cut`: where the original cuts hard into a shot (no transition), a clip window whose first half second looks like the last half second of the shot before (Lab distance under 25) loses up to 0.3.

## Why

In 008, 010 and 018 the original's cuts at 415 / 433 went missing when two alike clips met there, which is what sank the clip-variety change.

## Notes

Reverted: the only change on this benchmark was shot 18's still frame (C0297 at 0.00 s instead of 3.00 s), and Copy Fidelity went from 7.9224 to 7.9219 (both show as 7.92; layout SSIM 0.2925 -> 0.2923). Not better, so by the rule it goes. The guard only acts when the clip before is already chosen, and with the current picks the cuts already land.

## Measurements (iteration 017 -> 019)

| part | 017 | 019 |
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
| render seconds (not scored) | 234.8 | 234.9 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
