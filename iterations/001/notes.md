# Iteration 001: copy each shot's light and colour

- **Result:** KEPT. Copy Fidelity 5.96 -> **6.76** (vs iteration 000).
- **Judge (AI opinion):** 4.0 -> **5.0** / 10. Warmer and closer in light to the original in most shots (11.1 s, 14.2 s, 20.6 s now read as golden hour), but the blue rock shots (9.1 s, 18.3 s) turned an odd mauve, and the contrast lift makes the rock texture in shot 6 jumpy.
- **Code commit:** `096b232` (the benchmark ran on this code). Logged Dec 04, 2026 00:44 CT.

## What changed

New grade mode `match_shots` (`remake/auto.py` reel_grade, `remake/render.py` shot_look). When the reel is not a muted cinematic one, every user clip is moved 70 % of the way to the original shot's average Lab colour and brightness, and its contrast and colour spread are scaled toward the original's within limits (L 0.75-1.35x, colour 0.6-1.5x). Original footage is never graded. The colour skill switch still turns it off.

## Why

Colour was the weakest part (sub-score 0.17, Delta E 24.9): the original is warm golden-hour, Daxton's clips came out cool, blue and darker in 15 of 19 shots. The template already stored each shot's look but only muted reels used it.

## Notes

Side effect: cuts F1 fell 0.667 -> 0.609 and events F1 0.638 -> 0.566. The extra cuts (218-226) are inside shot 6, a moving rock texture whose contrast got lifted, so ffmpeg's scene score now jumps there; the average colour per frame does not flicker (checked frames 212-230). Render time went up 176 -> 268 s because the grade is worked out on every full-size frame. Both are the next targets.

## Measurements (iteration 000 -> 001)

| part | 000 | 001 |
|---|---|---|
| Copy Fidelity /10 | 5.96 | 6.76 |
| sub-score: cuts | 0.667 | 0.609 |
| sub-score: events | 0.638 | 0.566 |
| sub-score: audio | 1.000 | 1.000 |
| sub-score: layout | 0.282 | 0.358 |
| sub-score: colour | 0.171 | 0.731 |
| sub-score: motion | 0.408 | 0.428 |
| sub-score: clean | 0.961 | 1.000 |
| sub-score: checks | 0.917 | 0.917 |
| sub-score: variety | 1.000 | 1.000 |
| cuts matched / missing / extra | 6 / 3 / 3 | 7 / 2 / 7 |
| layout SSIM mean | 0.241 | 0.279 |
| full SSIM mean (not scored) | 0.546 | 0.589 |
| colour Delta E (lower is better) | 24.88 | 8.08 |
| motion rank corr | 0.654 | 0.663 |
| motion log2 gap (lower is better) | 1.677 | 1.616 |
| black / frozen frames | 1 / 0 | 0 / 0 |
| self-checks | 11/12 | 11/12 |
| audio lag ms / corr | 0.0 / 0.9998 | 0.0 / 0.9998 |
| render seconds (not scored) | 176.2 | 268.1 |
| originals gate | PASS | PASS (SSIM 0.9876) |

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).
- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.
- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.
