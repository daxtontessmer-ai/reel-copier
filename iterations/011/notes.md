# Iteration 011: smooth slow motion

- **Result:** KEPT. Copy Fidelity 7.36 -> **7.37** (vs iteration 009).
- **Judge (AI opinion):** 5.5 -> **6.0** / 10. Same clips as 009, but the slow-motion opening of the 5.6-6.4 s shot now glides instead of stuttering, which is what the original does; the rest is unchanged.
- **Code commit:** `45f951b` (the benchmark ran on this code). Logged Dec 04, 2026 01:57 CT.

## What changed

`render.Source.get`: while a slot's speed curve is clearly slower than real time (rate < 0.9, the slow part of a speed ramp), the render blends the two clip frames on either side of the wanted moment, weighted by how close each is, instead of rounding to one frame. Normal-speed playback and the original's own footage are untouched (the originals gate still renders the same).

## Why

Looking at frame-to-frame change in shot 3 (frames 136-154, a speed ramp from 0.1x to 1x), the copy alternated between near-zero change and big jumps (1.1, 18.7, 1.1, 19.2): each frame of a 30 fps clip was shown several times and then skipped ahead, a visible stutter. The original's slow motion is smooth (it was filmed at a high frame rate).

## Notes

Frame-to-frame change in frames 137-154: before (009) 1.9 1.5 2.0 1.8 2.8 2.8 18.6 2.7 1.1 18.7 1.1 19.2 ...; after (011) 2.5 2.9 3.3 2.5 3.9 4.3 4.2 5.9 6.2 7.4 5.5 9.9 ..., rising smoothly like the original's (5 near-still frames -> 0). See [slowmo_frames_141-148_009_top_011_bottom.jpg](slowmo_frames_141-148_009_top_011_bottom.jpg). Copy Fidelity moved only 7.36 -> 7.37 (events F1 0.600 -> 0.612); the score barely sees stutter, so the judge and the frame numbers carry this one. Render time 350 -> 339 s.

## Measurements (iteration 009 -> 011)

| part | 009 | 011 |
|---|---|---|
| Copy Fidelity /10 | 7.36 | 7.37 |
| sub-score: cuts | 0.842 | 0.842 |
| sub-score: events | 0.600 | 0.612 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.367 | 0.367 |
| sub-score: colour | 0.736 | 0.736 |
| sub-score: motion | 0.427 | 0.423 |
| sub-score: clean | 1.000 | 1.000 |
| sub-score: checks | 1.000 | 1.000 |
| sub-score: variety | 1.000 | 1.000 |
| cuts matched / missing / extra | 8 / 1 / 2 | 8 / 1 / 2 |
| layout SSIM mean | 0.283 | 0.284 |
| full SSIM mean (not scored) | 0.604 | 0.605 |
| colour Delta E (lower is better) | 7.92 | 7.92 |
| motion rank corr | 0.535 | 0.535 |
| motion log2 gap (lower is better) | 1.364 | 1.379 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| self-checks | 12/12 | 12/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 350.2 | 339.0 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
