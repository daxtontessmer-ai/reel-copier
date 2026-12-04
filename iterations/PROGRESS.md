# Progress: every iteration of the Dec 4 run

Copy Fidelity is measured (`score.py`, formula in `SCORING.md`). Judge is Claude's own visual opinion, not a measurement. Times are Central Time.

| Iter | Time | Change | Copy Fidelity /10 | Judge /10 | Key metrics | Kept? |
|---|---|---|---|---|---|---|
| [000](000/notes.md) | 00:29 | Baseline: unchanged claude head b238283 | 2.26 | 0.0 | DeDA own: crashed; Ddtt own: crashed; DeDA rebuild: SSIM 0.9641/0.9434, text F1 1.0; Ddtt rebuild: SSIM 0.9892/0.985, text F1 0.7846 | baseline |
| [001](001/notes.md) | 00:39 | Find the template's own fonts before laying out words (Auto-make crashed on a fresh computer) | 8.19 | 6.0 | DeDA own: cuts 7/7 (+0 extra), motion 0.75, dE 31.9, caption IoU 0.64, words 0.88, checks 11/11; Ddtt own: cuts 10/10 (+0 extra), motion 0.78, dE 18.8, caption IoU 0.71, words 1.00, checks 11/11; DeDA rebuild: SSIM 0.9641/0.9434, text F1 1.0; Ddtt rebuild: SSIM 0.9892/0.985, text F1 0.7846 | kept |
| [002](002/notes.md) | 00:49 | Extra typed words go into the caption's rows instead of being dropped | 8.27 | 6.2 | DeDA own: cuts 7/7 (+0 extra), motion 0.75, dE 31.9, caption IoU 0.66, words 1.00, checks 11/11; Ddtt own: cuts 10/10 (+0 extra), motion 0.78, dE 18.8, caption IoU 0.71, words 1.00, checks 11/11; DeDA rebuild: SSIM 0.9641/0.9434, text F1 1.0; Ddtt rebuild: SSIM 0.9892/0.985, text F1 0.7846 | kept |
| [003](003/notes.md) | 00:58 | Each clip pulled toward its original shot's light and colour (inside the footage only) | 8.44 | 6.6 | DeDA own: cuts 6/7 (+0 extra), motion 0.74, dE 19.5, caption IoU 0.67, words 1.00, checks 11/11; Ddtt own: cuts 10/10 (+0 extra), motion 0.79, dE 10.9, caption IoU 0.71, words 1.00, checks 11/11; DeDA rebuild: SSIM 0.9641/0.9434, text F1 1.0; Ddtt rebuild: SSIM 0.9892/0.985, text F1 0.7846 | kept |
