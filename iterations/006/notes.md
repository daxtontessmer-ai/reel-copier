# Iteration 006: measure each original shot's motion properly

- **Result:** KEPT. Copy Fidelity 7.31 -> **7.36** (vs iteration 004).
- **Judge (AI opinion):** 5.5 -> **5.5** / 10. Calmer picks overall and the 19.0 s shot now has people on open ground like the original, but the 6.0 s sunglasses close-up became rock texture again and the 9.1 s handshake is now a sunglasses close-up; about the same closeness as 004.
- **Code commit:** `bfdeb2c` (the benchmark ran on this code). Logged Dec 04, 2026 01:18 CT.

## What changed

`auto.original_people` also measures each original shot's motion on two of its frames 0.25 s apart, at the clip scan's size and in the clip scan's own units (`_orig_motion`). `_motion_levels` uses that number instead of the old estimate (grey change per frame x frames per sample), which assumed motion adds up in a straight line.

## Why

Motion was the weakest part after 004 (0.49): the copy moved more than the original in most shots. Printing both numbers for DboT showed the old estimate ran 3 to 7 times higher than the measured motion (shot 13: 0.096 estimated vs 0.003 measured), so calm shots asked for busy handheld windows.

## Notes

Small gain: 7.31 -> 7.36. The motion size gap shrank (mean log2 gap 1.49 -> 1.36) but the motion rank correlation fell (0.74 -> 0.54), so the motion sub-score went down a little (0.494 -> 0.427); cuts F1 rose 0.800 -> 0.842 and events F1 0.583 -> 0.600.

## Measurements (iteration 004 -> 006)

| part | 004 | 006 |
|---|---|---|
| Copy Fidelity /10 | 7.31 | 7.36 |
| sub-score: cuts | 0.800 | 0.842 |
| sub-score: events | 0.583 | 0.600 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.361 | 0.367 |
| sub-score: colour | 0.727 | 0.736 |
| sub-score: motion | 0.494 | 0.427 |
| sub-score: clean | 1.000 | 1.000 |
| sub-score: checks | 1.000 | 1.000 |
| sub-score: variety | 1.000 | 1.000 |
| cuts matched / missing / extra | 8 / 1 / 3 | 8 / 1 / 2 |
| layout SSIM mean | 0.281 | 0.283 |
| full SSIM mean (not scored) | 0.606 | 0.604 |
| colour Delta E (lower is better) | 8.18 | 7.92 |
| motion rank corr | 0.735 | 0.535 |
| motion log2 gap (lower is better) | 1.494 | 1.364 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| self-checks | 12/12 | 12/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 322.4 | 348.3 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
