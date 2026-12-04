# Iteration 004: match the light layout of each shot

- **Result:** KEPT. Copy Fidelity 7.07 -> **7.31** (vs iteration 003).
- **Judge (AI opinion):** 5.5 -> **5.5** / 10. The 9.1 s handshake shot is now two people standing in a wide frame with sky over ground, closer to the original's framing; the car clip is down from three shots to two. But the last shot (20.6 s) is now flat grey rock where the original is a wide meadow, and the fire at 18.3 s does not fit a cliff shot.
- **Code commit:** `c834ab5` (the benchmark ran on this code). Logged Dec 04, 2026 01:03 CT.

## What changed

`auto.original_people` now also stores the brightness of the top, middle and bottom thirds of each original shot (`_orig_bands`). New `auto.bands_gap` compares that layout with a clip window's own thirds (from the clip scan, each minus the frame's average, so a dark clip with a bright sky still matches a bright sunset with a bright sky). `best_window` loses up to 0.3 for a different layout.

## Why

After 003 the layout sub-score (blurred SSIM, 0.34) and the motion sub-score (0.42) were the weakest. Most DboT shots are bright sky over dark land; Auto-assign did not look at where the light is in a frame.

## Notes

Cuts F1 0.737 -> 0.800, motion rank correlation 0.63 -> 0.74, layout SSIM 0.271 -> 0.281. Colour Delta E went a little up (7.63 -> 8.18).

## Measurements (iteration 003 -> 004)

| part | 003 | 004 |
|---|---|---|
| Copy Fidelity /10 | 7.07 | 7.31 |
| sub-score: cuts | 0.737 | 0.800 |
| sub-score: events | 0.549 | 0.583 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.343 | 0.361 |
| sub-score: colour | 0.746 | 0.727 |
| sub-score: motion | 0.421 | 0.494 |
| sub-score: clean | 1.000 | 1.000 |
| sub-score: checks | 1.000 | 1.000 |
| sub-score: variety | 0.993 | 1.000 |
| cuts matched / missing / extra | 7 / 2 / 3 | 8 / 1 / 3 |
| layout SSIM mean | 0.271 | 0.281 |
| full SSIM mean (not scored) | 0.616 | 0.606 |
| colour Delta E (lower is better) | 7.63 | 8.18 |
| motion rank corr | 0.626 | 0.735 |
| motion log2 gap (lower is better) | 1.567 | 1.494 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| self-checks | 12/12 | 12/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 317.2 | 322.4 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
