# CLOUD_LOG — exact remakes of target reels (branch `cloud-1`)

Code: `phase-16-cloud-1/` (`reelcopier16.py`, `remake/`). Targets: `targets/*.mp4` (no `targets/*/GAPS.md`
existed at the start of this run, so the gaps below come from running the tool).

**Where the fill footage comes from.** There is no raw footage for these reels, only the finished posts. The
remake's fill clips are cut from the reel itself (`plates`): each slot gets only its own frames, never the
frames of a transition or a fade, and the on-screen text the analysis found is painted out (OpenCV
inpainting). The render must then put the transitions, fades, text and audio back on its own, so the
SSIM/OCR scores measure the analysis + render, not a copy. Transition frames are built from the last clean
frame of shot A and the first clean frame of shot B (held), so motion inside a transition is lost by design.

**Tests** (`remake/verify.py`, independent of the analysis; thresholds are mine):

| test | how | pass |
|---|---|---|
| cut timing | ffmpeg `select=gt(scene,0.3)` on both videos, greedy matching | every cut within 1 frame, none extra |
| SSIM | ffmpeg `ssim`, per frame ("All") | mean ≥ 0.95 and 5th percentile ≥ 0.85 |
| OCR | tesseract `--psm 11` on white-text and black-text binarised frames, every 6th frame | word F1 ≥ 0.90 |
| audio | cross-correlation, mono 8 kHz | lag ≤ 1 ms, normalised correlation ≥ 0.90 |

## Baseline: phase-15 tool (`reelcopier15.py template`)

- DboTvwWBLWT: 29 slots (the matte transitions are split into extra slots), "24 hard cut, 1 flash, 1 zoom,
  2 glitches"; no on-screen text (correct). Render is always 1080x1920 with placeholders/your clips: no
  exact remake possible.
- DfBga-4xuEQ: 18 slots, 17 hard cuts (correct), but only 27 text items for ~240 pop-on words, and no way to
  render the reel's own kinetic word layout at its own size (1080x1080, 24 fps).

## Runs
