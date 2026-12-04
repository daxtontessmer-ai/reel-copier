# Iteration 009: keep the tilted panels visible (no change on this benchmark)

- **Result:** KEPT. Copy Fidelity 7.36 -> **7.36** (vs iteration 006).
- **Judge (AI opinion):** 5.5 -> **5.5** / 10. Same video as 006, frame for frame, so the same opinion.
- **Code commit:** `79db45a (first try `9265c4a` crashed with a NameError before rendering and was fixed in this commit)` (the benchmark ran on this code). Logged Dec 04, 2026 01:42 CT.

## What changed

New `auto._panes_under` and a `contrast_with` term in `best_window`: for the next shot of a tilted-panel transition, a clip window loses up to 0.4 when its average colour and light are close (Lab distance under 30) to the clip already under the panes.

## Why

Iteration 008 failed partly because the `panels_pane_count` self-check depends on the two clips looking different: the copy draws no frame around the panes (and neither does the original; I checked frame 304 of the original: the strip between panes is the previous shot showing through). So the clip choice has to keep them apart.

## Notes

No change on this benchmark: Auto-assign made the same 19 choices as 006 and the render is byte-for-byte the same file (checked with `cmp`), so every score is identical (7.36). That also shows the benchmark is repeatable. Kept because it does no harm here and protects the panel check when the clips are more alike (as in 008).

## Measurements (iteration 006 -> 009)

| part | 006 | 009 |
|---|---|---|
| Copy Fidelity /10 | 7.36 | 7.36 |
| sub-score: cuts | 0.842 | 0.842 |
| sub-score: events | 0.600 | 0.600 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.367 | 0.367 |
| sub-score: colour | 0.736 | 0.736 |
| sub-score: motion | 0.427 | 0.427 |
| sub-score: clean | 1.000 | 1.000 |
| sub-score: checks | 1.000 | 1.000 |
| sub-score: variety | 1.000 | 1.000 |
| cuts matched / missing / extra | 8 / 1 / 2 | 8 / 1 / 2 |
| layout SSIM mean | 0.283 | 0.283 |
| full SSIM mean (not scored) | 0.604 | 0.604 |
| colour Delta E (lower is better) | 7.92 | 7.92 |
| motion rank corr | 0.535 | 0.535 |
| motion log2 gap (lower is better) | 1.364 | 1.364 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| self-checks | 12/12 | 12/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 348.3 | 350.2 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
