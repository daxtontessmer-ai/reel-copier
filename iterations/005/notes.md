# Iteration 005: pick clips already near each shot's colour (failed)

- **Result:** REVERTED. Copy Fidelity 7.31 -> **7.05** (vs iteration 004).
- **Judge (AI opinion):** 5.5 -> **5.5** / 10. More varied (the car clip is used once) and colour sits closer, but the 20.6 s meadow is now a close-up of a backpack and the 18.3 s cliff is a hot spring; about as close overall as 004.
- **Code commit:** `bc7de8a` (the benchmark ran on this code). Logged Dec 04, 2026 01:09 CT.

## What changed

`best_window` took up to 0.25 off a window whose average colour (Lab a/b) was far from the original shot's (new `look` term, using the existing `hue_gap`).

## Why

Colour still had room (Delta E 8.2) and the grade turns a blue rock mauve when pushed to a golden sunset; a clip that is already warm needs less push.

## Notes

Reverted: Copy Fidelity fell 7.31 -> 7.05. Colour did get better (Delta E 8.18 -> 6.56) and events F1 rose 0.583 -> 0.694, but cuts F1 fell 0.800 -> 0.667, motion fell (rank corr 0.74 -> 0.55), one black frame came back and the `panels_pane_count` self-check failed again with the new clip on the panel transition. The colour term pulled picks away from the people / light-layout matches.

## Measurements (iteration 004 -> 005)

| part | 004 | 005 |
|---|---|---|
| Copy Fidelity /10 | 7.31 | 7.05 |
| sub-score: cuts | 0.800 | 0.667 |
| sub-score: events | 0.583 | 0.694 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.361 | 0.359 |
| sub-score: colour | 0.727 | 0.781 |
| sub-score: motion | 0.494 | 0.433 |
| sub-score: clean | 1.000 | 0.961 |
| sub-score: checks | 1.000 | 0.917 |
| sub-score: variety | 1.000 | 0.964 |
| cuts matched / missing / extra | 8 / 1 / 3 | 7 / 2 / 5 |
| layout SSIM mean | 0.281 | 0.280 |
| full SSIM mean (not scored) | 0.606 | 0.609 |
| colour Delta E (lower is better) | 8.18 | 6.56 |
| motion rank corr | 0.735 | 0.549 |
| motion log2 gap (lower is better) | 1.494 | 1.367 |
| black / frozen frames | 0 / 0 | 1 / 0 |
| self-checks | 12/12 | 11/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 322.4 | 322.4 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
