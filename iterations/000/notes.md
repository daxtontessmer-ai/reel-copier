# Iteration 000: baseline

- **Code:** unchanged `claude` head `b238283` (Dec 3, phone mode merged).
- **Run:** Dec 4, 2026, 00:31-00:35 CT, in a cloud Linux VM (4 cores), app run locally only (no `--remote`).
- **Benchmark:** DboTvwWBLWT + Daxton's 11 clips, see [../SCORING.md](../SCORING.md).

## Scores

- **Copy Fidelity: 5.96 / 10** (from `scores.json`)
- **Judge (AI opinion): 4 / 10.** Cut rhythm, transition shapes and the song follow the original, but the look is far
  off: the original is warm golden-hour orange and teal, the copy is cool and blue; two shots (9.1 s, 18.3 s) are
  flat blue rock texture where the original has people, and the still "photo" shots move.

| part | value | sub-score |
|---|---|---|
| cuts (ffmpeg, within 1 frame) | 6 of 9 matched, 3 missing [234, 376, 464], 3 extra [333, 367, 382] | 0.667 |
| edit events (within 2 frames) | recall 0.625, precision 0.652 | 0.638 |
| audio | lag 0.0 ms, corr 0.9998 | 1.000 |
| layout SSIM (96x54) | mean 0.241, p5 0.120 | 0.282 |
| colour | mean Delta E 24.9 (copy darker in 15 of 19 shots) | 0.171 |
| motion | rank corr 0.65, mean log2 gap 1.68 (the copy moves more than the original in 17 of 19 shots) | 0.408 |
| clean frames | 1 black frame (505), 0 frozen | 0.961 |
| self-checks | 11 / 12, `panels_pane_count` FAILS | 0.917 |
| variety | 0 % replayed | 1.000 |
| render time | 176.2 s | (not scored) |
| originals gate | PASS: 9/9 cuts, SSIM 0.988 mean, audio corr 0.9998 | (gate) |

Full-size ffmpeg SSIM (recorded only): mean 0.546, p5 0.391.

## Evidence

- [contact.jpg](contact.jpg): original row over the copy row, the app's own contact sheet.
- [side_by_side.mp4](side_by_side.mp4): original | copy, 270 px tall, with sound.
- [ui_quick.jpg](ui_quick.jpg): the Quick fill page for this template, from the app running in the VM.
- [app_report.md](app_report.md): what the app says it put where.

## Weakest areas to work on

1. Colour (0.17): the copy does not carry the original's warm grade.
2. Layout (0.28) and motion (0.41).
3. The one failing self-check, `panels_pane_count`.
