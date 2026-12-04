# Iteration 010: use more of your clips, second try (failed on the score)

- **Result:** REVERTED. Copy Fidelity 7.36 -> **7.24** (vs iteration 009).
- **Judge (AI opinion):** 5.5 -> **6.0** / 10. Same render as 008: the most varied copy so far, calmer pace. The three tilted panes at 12.4 s are plainly visible (fire panes over a car interior), even though the panel self-check says they are not.
- **Code commit:** `a6fad6b` (the benchmark ran on this code). Logged Dec 04, 2026 01:49 CT.

## What changed

Same as 008: `auto.REUSE_PER_USE` 0.04 -> 0.12, now on top of the 009 panel guard.

## Why

008 looked better to the eye and improved events, layout and motion; it lost on cuts and on the panel self-check. 009 was meant to protect the panel check.

## Notes

Reverted by the rule: 7.36 -> 7.24, the exact same numbers as 008 (Auto-assign made the same choices; the 009 guard did lower the panel shot's score, 0.66 -> 0.58, but it still won). [panes_298-305.jpg](panes_298-305.jpg) shows frames 298-305 of this render: the panes ARE visible, fire over a car interior. So `panels_pane_count` is giving a false fail here: its edge test (`verify.visible_panes`, edge step >= 1.3) is fooled by busy textures like fire. I did not change that check, because it also feeds my score; it is listed as a known issue instead.

## Measurements (iteration 009 -> 010)

| part | 009 | 010 |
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
| render seconds (not scored) | 350.2 | 357.0 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
