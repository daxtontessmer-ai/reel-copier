# Iteration 003: people where the original has people

- **Result:** KEPT. Copy Fidelity 6.76 -> **7.07** (vs iteration 001).
- **Judge (AI opinion):** 5.0 -> **5.5** / 10. People now land where the original has people (handshake shot 9.1 s, the pair at 14.9 s, the man at 19.0 s), and no more rock-texture shots in people shots. But one clip (the shirtless guy by the car) now fills three shots, so the copy feels repetitive.
- **Code commit:** `92a5cc2` (the benchmark ran on this code). Logged Dec 04, 2026 00:56 CT.

## What changed

New `auto.original_people`: for each shot it checks 3 frames of the original reel with the person model the clip scan already uses, and stores the share of frames that show people. Auto-assign (`Planner.best_window`, new `people_like` term, weight 0.35) then takes points off a clip window whose people / no people differs from the original shot. Cut-out shots and empty landing shots keep their own rules.

## Why

After iteration 002 the clearest miss was clip choice: Auto-assign put a close-up of moving rock texture on the original's handshake shot, which also caused 4 extra cuts. The template knew each shot's motion and colour but not whether it shows people.

## Notes

Compared with 001 (the best kept). Cuts F1 0.609 -> 0.737, all 12 self-checks pass now (panels_pane_count passed with the new clip choice), colour Delta E 8.08 -> 7.63. Events F1 fell 0.566 -> 0.549. Render took 317 s (the auto run also checks 57 extra frames of the original). New problem seen in the frames: one clip fills three shots.

## Measurements (iteration 001 -> 003)

| part | 001 | 003 |
|---|---|---|
| Copy Fidelity /10 | 6.76 | 7.07 |
| sub-score: cuts | 0.609 | 0.737 |
| sub-score: events | 0.566 | 0.549 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.358 | 0.343 |
| sub-score: colour | 0.731 | 0.746 |
| sub-score: motion | 0.428 | 0.421 |
| sub-score: clean | 1.000 | 1.000 |
| sub-score: checks | 0.917 | 1.000 |
| sub-score: variety | 1.000 | 0.993 |
| cuts matched / missing / extra | 7 / 2 / 7 | 7 / 2 / 3 |
| layout SSIM mean | 0.279 | 0.271 |
| full SSIM mean (not scored) | 0.589 | 0.616 |
| colour Delta E (lower is better) | 8.08 | 7.63 |
| motion rank corr | 0.663 | 0.626 |
| motion log2 gap (lower is better) | 1.616 | 1.567 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| self-checks | 11/12 | 12/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 268.1 | 317.2 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
