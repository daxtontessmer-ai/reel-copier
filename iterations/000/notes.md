# Iteration 000: baseline (the unchanged `claude` head)

- **Code:** branch `claude` at `b238283` (Dec 3, phone mode merged). No app code changed. Only the scorer
  (`iterations/score.py`) and the handoff package folder were added on this branch.
- **Run:** Dec 4 2026, started 00:22 CT, scored 00:29 CT, in a fresh Linux cloud VM (4 cores, 15 GB RAM, Python 3.12,
  ffmpeg from Ubuntu, packages from `setup_env.sh`, no extra fonts installed).
- **Copy Fidelity: 2.26 / 10. Judge: 0 / 10** (no reel was made, so there was nothing to look at).

## What happened

Both **Auto-make** jobs crashed before rendering anything:

```
own_DeDAuufgn2C:  FileNotFoundError: Caladea-Regular        (after 128 s)
own_DdttsZCqYA5:  FileNotFoundError: InterDisplay-SemiBold  (after 128 s)
```

Both fonts **are** in the templates (`templates/DeDAuufgn2C/fonts/Caladea-Regular.ttf`,
`templates/DdttsZCqYA5/fonts/InterDisplay-SemiBold.ttf`). The bug: the step that lays out the user's words
(`auto.apply_words` → `_relayout` → `textrender.fit`) looks the font up **before** the template's `fonts/` folder
is added to the search list. Only `render.py` adds that folder, and it runs later. On Daxton's Mac (and the Nov 13
test box) those fonts were installed system-wide, so nobody saw it. On a fresh computer, Auto-make can't run at all.

The two **rebuild** jobs (the reel's own clips, checked by the app's `verify`) did run:

| Template | Cuts | SSIM mean / p5 | Text F1 (OCR) | Audio | regress |
|---|---|---|---|---|---|
| DeDAuufgn2C | 7/7, 0 frames off | 0.9641 / 0.9434 | 1.0 | lag 0 ms, corr 0.9998 | PASS |
| DdttsZCqYA5 | 10/10, 0 frames off | 0.9892 / 0.985 | **0.7846** (needs 0.90) | lag 0 ms, corr 1.0 | **FAIL** |

The DdttsZCqYA5 cut, SSIM and audio numbers match portfolio Test 2 exactly (that test ran with OCR off). With OCR
on, its text check fails here.

## Files
- `scores.json`: every number above, as measured.
- No `compare.jpg`: no own-clip reel was made.
