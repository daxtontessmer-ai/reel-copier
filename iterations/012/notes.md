# Iteration 012: stronger shot colour match

- **Result:** KEPT. Copy Fidelity 7.37 -> **7.53** (vs iteration 011).
- **Judge (AI opinion):** 6.0 -> **6.0** / 10. Same clips as 011, a little warmer and closer to the original's golden light (the bridge at 16.4 s and the meadow at 20.6 s read as late sun now) without looking over-processed; skin tones still look natural. The rock close-up at 6.0 s and the cool fire at 18.3 s are still the weak spots.
- **Code commit:** `8e67f0b` (the benchmark ran on this code). Logged Dec 04, 2026 02:04 CT.

## What changed

`auto.SHOT_LOOK` 0.7 -> 0.85: each of your shots moves 85 % of the way to the original shot's average light and colour instead of 70 %. The contrast limits from 001 are unchanged.

## Why

After 011 the weakest scored parts were layout (0.37) and motion (0.42); colour (0.74) still had a Delta E of 7.9 per shot. A stronger pull toward the original's light also moves bright and dark areas closer, which is what layout measures. The risk is an over-processed look, so I checked the frames before keeping it.

## Notes

Colour Delta E 7.92 -> 4.57, events F1 0.612 -> 0.720, layout SSIM 0.284 -> 0.291. Cuts F1 fell 0.842 -> 0.762 (new extra cuts at 178 and 329, both inside transitions). Same clips as 011.

## Measurements (iteration 011 -> 012)

| part | 011 | 012 |
|---|---|---|
| Copy Fidelity /10 | 7.37 | 7.53 |
| sub-score: cuts | 0.842 | 0.762 |
| sub-score: events | 0.612 | 0.720 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.367 | 0.381 |
| sub-score: colour | 0.736 | 0.848 |
| sub-score: motion | 0.423 | 0.441 |
| sub-score: clean | 1.000 | 1.000 |
| sub-score: checks | 1.000 | 1.000 |
| sub-score: variety | 1.000 | 1.000 |
| cuts matched / missing / extra | 8 / 1 / 2 | 8 / 1 / 4 |
| layout SSIM mean | 0.284 | 0.291 |
| full SSIM mean (not scored) | 0.605 | 0.611 |
| colour Delta E (lower is better) | 7.92 | 4.57 |
| motion rank corr | 0.535 | 0.556 |
| motion log2 gap (lower is better) | 1.379 | 1.348 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| self-checks | 12/12 | 12/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 339.0 | 341.3 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
