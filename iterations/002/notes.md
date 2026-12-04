# Iteration 002: one steady grade per shot (failed)

- **Result:** REVERTED. Copy Fidelity 6.76 -> **6.65** (vs iteration 001).
- **Judge (AI opinion):** 5.0 -> **5.0** / 10. Looks about the same as 001: still golden in most shots; the rock shot is a little less harsh but still mauve and still jumpy, so the jumps come from the clip itself, not the grade.
- **Code commit:** `0ad7a6d` (the benchmark ran on this code). Logged Dec 04, 2026 00:49 CT.

## What changed

`render.shot_look` measured the clip's colour once per shot (on a quarter-size copy of its first frame) instead of on every frame, and the contrast lift was capped at 0.85-1.15x instead of 0.75-1.35x.

## Why

Iteration 001 left extra cuts at frames 218-226 (inside shot 6) and made renders 92 s slower. I guessed the per-frame grade caused both.

## Notes

Reverted with `git revert`: Copy Fidelity dropped 6.76 -> 6.65. Colour got worse (Delta E 8.08 -> 10.16) because the first frame of a shot is not always typical of the shot and the gentler lift matches less. Render time did drop (268 -> 236 s). The extra cuts at 218-226 did NOT go away: looking at those frames, shot 6 is a close-up of a rock texture moving under the camera (Auto-assign picked it), so ffmpeg reads every few frames as a new scene. The real problem is the clip choice: the original shot 6 is two people shaking hands at sunset.

## Measurements (iteration 001 -> 002)

| part | 001 | 002 |
|---|---|---|
| Copy Fidelity /10 | 6.76 | 6.65 |
| sub-score: cuts | 0.609 | 0.583 |
| sub-score: events | 0.566 | 0.641 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.358 | 0.348 |
| sub-score: colour | 0.731 | 0.661 |
| sub-score: motion | 0.428 | 0.409 |
| sub-score: clean | 1.000 | 1.000 |
| sub-score: checks | 0.917 | 0.917 |
| sub-score: variety | 1.000 | 1.000 |
| cuts matched / missing / extra | 7 / 2 / 7 | 7 / 2 / 8 |
| layout SSIM mean | 0.279 | 0.274 |
| full SSIM mean (not scored) | 0.589 | 0.586 |
| colour Delta E (lower is better) | 8.08 | 10.16 |
| motion rank corr | 0.663 | 0.633 |
| motion log2 gap (lower is better) | 1.616 | 1.630 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| self-checks | 11/12 | 11/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 268.1 | 236.4 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
