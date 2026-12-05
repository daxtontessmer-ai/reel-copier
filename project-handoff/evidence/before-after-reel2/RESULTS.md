# Second reel: before / after on DeDAuufgn2C

**Copy Fidelity (measured by `iterations/score.py`): 4.59 before -> 5.31 after (out of 10).**

- Template: `DeDAuufgn2C` (original `targets/DeDAuufgn2C.mp4`: 1080x1920, 24 fps, 13.4 s, 8 shots, video in a band between black bars, a caption on the top bar).
- Clips: the same 11 bench clips as the first run (C0103 ... C0414, hashes in `iterations/clips_sha256.txt`).
- Before = baseline code `b238283` (run from a git worktree). After = final code from `iterate-dec4-claude` (`f6d5065`, app code same as `48aecc7`). No app code was changed for this.
- Both runs: zero-touch `reelcopier16.py auto DeDAuufgn2C <clips>` (Auto-assign, render, self-checks). No words were typed, so the caption is empty in both.
- Render wall time on this 4-core cloud machine, both running at the same time: before 126 s, after 150 s.
- No Judge (AI opinion) score was taken for this reel.

## Scores

| Part (weight) | Before (b238283) | After (final) |
|---|---|---|
| sub-score: cuts (0.2) | 0.000 | 0.000 |
| sub-score: events (0.1) | 0.000 | 0.400 |
| sub-score: audio (0.1) | 1.000 | 1.000 |
| sub-score: layout (0.15) | 0.551 | 0.160 |
| sub-score: colour (0.15) | 0.259 | 0.763 |
| sub-score: motion (0.1) | 0.479 | 0.627 |
| sub-score: clean (0.05) | 1.000 | 1.000 |
| sub-score: checks (0.1) | 0.900 | 0.900 |
| sub-score: variety (0.05) | 1.000 | 0.993 |
| **Copy Fidelity /10** | **4.59** | **5.31** |

## Measurements

| Measure | Before | After |
|---|---|---|
| cuts F1 (matched / missing / extra) | 0.0 (0 / 3 / 0) | 0.0 (0 / 3 / 0) |
| events F1 | 0.0 | 0.4 |
| layout SSIM mean (blurred) | 0.3754 | 0.1798 |
| full SSIM mean (not scored) | 0.6682 | 0.6265 |
| colour Delta E (lower is better) | 22.24 | 7.11 |
| motion rank corr | 0.4762 | 0.7381 |
| motion log2 gap (lower is better) | 1.0349 | 0.9667 |
| black / frozen frames | 0 / 0 | 0 / 0 |
| app self-checks | 9/10 (fails: captions_filled) | 9/10 (fails: captions_filled) |
| audio lag / corr | 0.0 ms / 0.9998 | 0.0 ms / 0.9998 |

## What to know (read before using these numbers)

- **Overall it went up, but not everywhere.** Colour got much closer (Delta E 22.2 -> 7.1) and motion matches better. Layout got worse (0.375 -> 0.180).
- **Why layout got worse: the final code tints the black bars.** Most likely the shot colour match added in the iteration run (it changes the whole frame; not checked line by line), so on this template the black bars above and below the video band turn dark green or grey (a bar pixel at frame 160 is BGR 0,0,0 before and 0,21,8 after; the original's is 0,0,0). You can see it in the contact sheet. This is a real bug the first reel (no bars) did not show. Not fixed here, because this task said not to change app code.
- **Cuts score 0 in both, but both renders do cut in the right places.** `score.py`'s cut finder (the app's `verify.scene_cuts`) finds 3 cuts in the original and none in either render, because only the band changes and the bars stay still. A separate frame-difference check (largest jumps between frames) puts both renders' cuts at 2.33, 3.38, 4.38, 5.46, 7.96, 9.54 and 11.12 s, the same as the template's shot starts. That check is not part of the score; the score was left as `score.py` gives it, so both columns lose the same 2 points here.
- **The caption is missing in both** because no words were given. That is why `captions_filled` fails in both (9/10 checks).
- The originals gate (regress.py) was not run for this reel.

## Files

| File | What it is |
|---|---|
| `before_render.mp4` | the copy made by the baseline code (H.264, 1080x1920, with the song) |
| `after_render.mp4` | the copy made by the final code (H.264, 1080x1920) |
| `side_by_side_before.mp4` | original left, before copy right (540x960 each, sound from the copy) |
| `side_by_side_after.mp4` | original left, after copy right |
| `three_way_original_before_after.mp4` | Original / Before / After next to each other with small labels (the reel is vertical, so they sit left to right) |
| `contact_sheet_same_moments.png` | the same 8 moments: original row, before row, after row (from the app's own contact sheets) |
| `scores_base.json`, `scores_final.json` | every number from `score.py` |
