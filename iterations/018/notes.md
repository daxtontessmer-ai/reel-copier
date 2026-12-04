# Iteration 018: use more of your clips, third try (failed on the score)

- **Result:** REVERTED. Copy Fidelity 7.92 -> **7.68** (vs iteration 017).
- **Judge (AI opinion):** 6.5 -> **6.5** / 10. More varied and calmer, like 008/010, plus the stills from 013; to the eye about as close as 017, a little less repetitive.
- **Code commit:** `27c3568` (the benchmark ran on this code). Logged Dec 04, 2026 02:42 CT.

## What changed

`auto.REUSE_PER_USE` 0.04 -> 0.12 again, now on top of 013 (still photos), 016 (reframe) and 017.

## Why

In 008 and 010 this made most parts better and lost on cuts and on the panel self-check. The code around it changed since, so I tried once more.

## Notes

Reverted by the rule: 7.92 -> 7.68. Same pattern as 008 and 010: events F1 0.720 -> 0.776, layout SSIM 0.2925 -> 0.2933, motion rank correlation 0.83 -> 0.89, colour Delta E 4.39 -> 4.34 all better, but cuts F1 fell 0.818 -> 0.696 (cut 415 missing, extra 286 and 406) and `panels_pane_count` failed again (a false fail, see 010). I will not try this a fourth time in this run; it is listed in BEFORE_AFTER.md as a trade-off for Daxton to decide.

## Measurements (iteration 017 -> 018)

| part | 017 | 018 |
|---|---|---|
| Copy Fidelity /10 | 7.92 | 7.68 |
| sub-score: cuts | 0.818 | 0.696 |
| sub-score: events | 0.720 | 0.775 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.385 | 0.387 |
| sub-score: colour | 0.854 | 0.856 |
| sub-score: motion | 0.708 | 0.744 |
| sub-score: clean | 1.000 | 1.000 |
| sub-score: checks | 1.000 | 0.917 |
| sub-score: variety | 1.000 | 0.985 |
| cuts matched / missing / extra | 9 / 0 / 4 | 8 / 1 / 6 |
| layout SSIM mean | 0.292 | 0.293 |
| full SSIM mean (not scored) | 0.611 | 0.623 |
| colour Delta E (lower is better) | 4.39 | 4.34 |
| motion rank corr | 0.828 | 0.886 |
| motion log2 gap (lower is better) | 0.825 | 0.795 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| self-checks | 12/12 | 11/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 234.8 | 247.7 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
