# Iteration 015: weigh motion matching more (failed)

- **Result:** REVERTED. Copy Fidelity 7.91 -> **7.83** (vs iteration 013).
- **Judge (AI opinion):** 6.5 -> **6.5** / 10. Different picks in a few shots, about as close as 013; no clear visual gain.
- **Code commit:** `5f45033` (the benchmark ran on this code). Logged Dec 04, 2026 02:24 CT.

## What changed

`best_window`'s motion-level term weight 0.45 -> 0.7 (new constant `MOTION_LEVEL_W`).

## Why

Shots 1, 4 and 7 still moved about 1.5-5x more than the original's after 013.

## Notes

Reverted: 7.91 -> 7.83. Events F1 rose 0.720 -> 0.769 and colour Delta E fell 4.57 -> 4.20, but the motion sub-score itself fell (0.710 -> 0.659: rank correlation 0.84 -> 0.79, size gap 0.83 -> 0.95), cuts F1 fell 0.818 -> 0.783 (new extra cuts at 155 and 406) and layout fell 0.291 -> 0.282. The level term ranks windows among Daxton's footage; pushing it harder traded other matches away without making motion closer.

## Measurements (iteration 013 -> 015)

| part | 013 | 015 |
|---|---|---|
| Copy Fidelity /10 | 7.91 | 7.83 |
| sub-score: cuts | 0.818 | 0.783 |
| sub-score: events | 0.720 | 0.769 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.381 | 0.364 |
| sub-score: colour | 0.848 | 0.860 |
| sub-score: motion | 0.710 | 0.659 |
| sub-score: clean | 1.000 | 1.000 |
| sub-score: checks | 1.000 | 1.000 |
| sub-score: variety | 1.000 | 1.000 |
| cuts matched / missing / extra | 9 / 0 / 4 | 9 / 0 / 5 |
| layout SSIM mean | 0.290 | 0.282 |
| full SSIM mean (not scored) | 0.611 | 0.617 |
| colour Delta E (lower is better) | 4.57 | 4.20 |
| motion rank corr | 0.835 | 0.795 |
| motion log2 gap (lower is better) | 0.829 | 0.954 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| self-checks | 12/12 | 12/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 343.6 | 337.2 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
