# Iteration 007: match how much of the frame people fill (failed)

- **Result:** REVERTED. Copy Fidelity 7.36 -> **7.34** (vs iteration 006).
- **Judge (AI opinion):** 5.5 -> **5.5** / 10. Nearly the same picks as 006; the 6.0 s sunglasses close-up is still rock texture (the person model finds no person in that close-up, so 'no people, tiny people area' matched the rock), and the 14.9 s pair became a second bridge shot.
- **Code commit:** `cb64dd0` (the benchmark ran on this code). Logged Dec 04, 2026 01:25 CT.

## What changed

`auto.original_people` also stored the person-mask area of each original shot (`_orig_parea`, same person model as the clip scan), and `best_window` lost up to 0.3 when a window's person area was far from it (log2 ratio).

## Why

The 6.0 s shot is a sunglasses close-up, and Auto-assign gave it rock texture; the people-count rule ignores people that fill more than 45 % of the frame.

## Notes

Reverted: 7.36 -> 7.34. Motion improved (sub-score 0.427 -> 0.512) but cuts F1 fell 0.842 -> 0.800 (a new extra cut at 149) and events F1 0.600 -> 0.588. In the frames the close-up was still filled with rock: the person model also finds no person in the original's close-up (area 0.0 for that shot), so the new term could not help there.

## Measurements (iteration 006 -> 007)

| part | 006 | 007 |
|---|---|---|
| Copy Fidelity /10 | 7.36 | 7.34 |
| sub-score: cuts | 0.842 | 0.800 |
| sub-score: events | 0.600 | 0.588 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.367 | 0.364 |
| sub-score: colour | 0.736 | 0.726 |
| sub-score: motion | 0.427 | 0.512 |
| sub-score: clean | 1.000 | 1.000 |
| sub-score: checks | 1.000 | 1.000 |
| sub-score: variety | 1.000 | 1.000 |
| cuts matched / missing / extra | 8 / 1 / 2 | 8 / 1 / 3 |
| layout SSIM mean | 0.283 | 0.282 |
| full SSIM mean (not scored) | 0.604 | 0.612 |
| colour Delta E (lower is better) | 7.92 | 8.23 |
| motion rank corr | 0.535 | 0.667 |
| motion log2 gap (lower is better) | 1.364 | 1.284 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| self-checks | 12/12 | 12/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 348.3 | 348.9 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
