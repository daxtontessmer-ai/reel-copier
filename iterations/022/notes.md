# Iteration 022: weigh people matching more (failed)

- **Result:** REVERTED. Copy Fidelity 7.92 -> **7.91** (vs iteration 017).
- **Judge (AI opinion):** 6.5 -> **6.5** / 10. One opening shot changed; the 6.0 s rock texture is still there (that window has a person at its right edge, so it already counts as 'people'). No visible gain.
- **Code commit:** `f203c5f` (the benchmark ran on this code). Logged Dec 04, 2026 03:02 CT.

## What changed

`auto.PEOPLE_MATCH_W` 0.35 -> 0.6.

## Why

The worst-looking shot left is the 6.0 s sunglasses close-up filled with rock texture; I hoped a stronger people rule would push it to a person.

## Notes

Reverted: 7.92 -> 7.91 (layout SSIM 0.2925 -> 0.2884). The rock shot did not change: its window has a person at the right edge, so it already passes as 'people'. Only the opening shot moved to another part of the same clip.

## Measurements (iteration 017 -> 022)

| part | 017 | 022 |
|---|---|---|
| Copy Fidelity /10 | 7.92 | 7.91 |
| sub-score: cuts | 0.818 | 0.818 |
| sub-score: events | 0.720 | 0.720 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.385 | 0.377 |
| sub-score: colour | 0.854 | 0.852 |
| sub-score: motion | 0.708 | 0.707 |
| sub-score: clean | 1.000 | 1.000 |
| sub-score: checks | 1.000 | 1.000 |
| sub-score: variety | 1.000 | 1.000 |
| cuts matched / missing / extra | 9 / 0 / 4 | 9 / 0 / 4 |
| layout SSIM mean | 0.292 | 0.288 |
| full SSIM mean (not scored) | 0.611 | 0.612 |
| colour Delta E (lower is better) | 4.39 | 4.45 |
| motion rank corr | 0.828 | 0.828 |
| motion log2 gap (lower is better) | 0.825 | 0.829 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| self-checks | 12/12 | 12/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 234.8 | 228.6 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
