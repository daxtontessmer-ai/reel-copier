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

### Run 1 — DboTvwWBLWT, spec remake (cuts + matte transitions + fade + original audio)
- analysis: 19 slots, 8 matte transitions (246, 278, 296, 328, 375, 405, 426, 444), fade-out 485–512.
- verify (no OCR; the reel has no text): cuts PASS 9/9 at 0 frames error (ffmpeg scene 0.3 finds 9);
  SSIM PASS mean 0.977, p5 0.879, min 0.564 (frames 444–449: band reveal with held frames);
  audio PASS lag 0.0 ms, r 0.9998. Overall PASS.
- Not yet covered: whip pan, speed ramps, editable slots/UI (see EDIT_TEMPLATE_PRIORITY.md, now top priority).

### Run 2 — edit-template system + pill UI; DboTvwWBLWT template
- `reelcopier16.py copy targets/DboTvwWBLWT.mp4` → `phase-16-cloud-1/templates/DboTvwWBLWT/template.json`:
  18 slots (15 video, 3 photo/still: 15.27, 17.27, 19.31 s), ramp-up 7.63–8.76 s and ramp-down 8.76–9.72 s;
  transitions: whip (4.96 s, left, 8 % of width per frame), 2 inset (11.60, 16.89 s), 1 tilted panels (12.35 s),
  5 cut-out reveals (10.26, 13.68 flash-overlay, 15.64, 17.77, 18.52 s), fade to black 20.23–21.36 s.
  The fast move at 6.3 s (sunglasses → sky) is camera motion inside one clip, not a cut: a colour-histogram
  check now rejects cuts that only come from motion (it had produced a false cut and a bad synthetic whip).
- Template verify, rendered with the reel's own clips (`Fill with original clips`):
  cuts PASS 9/9 (0 frames), SSIM PASS mean 0.975 / p5 0.871, audio PASS 0.0 ms r 0.9998;
  layer report: 17/17 slot boundaries, 8/8 matte transitions at the same frames, matte IoU 0.92–0.99
  (rect/panels/band; raster cut-outs compared too).
- UI (`reelcopier16.py serve`, http://127.0.0.1:8616): one pill per template (name editable); dropdown
  sections Audio / Words & font / Clip timing (thumb, in/out, drop zone per slot) / Edit (overlays & PiP with
  x,y,w,h, radius, border, opacity, crop, in/out, + Add PiP; transitions; speed keyframes) / Color & look /
  Aspect & export / Preview & verify. Checked headless with Playwright: dropped a clip into slot 2 and a
  photo into slot 3, rendered; filled with originals, rendered, verified (PASS). Screenshot:
  `phase-16-cloud-1/web/screenshot_dbo.png`.

### Run 3 — De_AqYOTedK template (picture-in-picture + graphic overlays)
- Template: 8 base slots; 5 of them (0–2.70, 15.40–16.07, 25.80–32.57, 32.57–43.60, 43.60–46.80 s) are
  grouped as one **A-roll** (the talking head comes back; lower-frame structure correlation ≥ 0.65): one
  clip dropped into any of them fills all five, in sync. 3 B-roll slots (screen recordings).
- 8 overlay layers, found from per-segment median frames (the talking head blurs out, overlays stay crisp),
  checked for inside/outside independence, trimmed to content against the A-roll background, merged
  across appearances, and keyframed when they jump:
  1. left inset 352x624 at (108,116), shown 0–2.70, 15.40–16.07, 25.80–27.20 s (GAPS: 106–460 x 112–740);
  2. right inset 356x636 at (600,108), same spans, then **jumps to the centre** (352,96) at 27.20 s until
     28.10 s (GAPS: 600–954 x 112–740);
  3./4. two analytics cards 520x244/248, 28.10–32.57 s; 5./6. the arrow group's two small insets,
     34.13–38.07 s; 7. bar-chart card 812x360, 38.07–43.60 s; 8. profile card 788x472, 44.90–46.80 s.
  Not found as layers: the red arrow and the "For eyes / For sales" labels (small graphics).
- Verify, rendered with the original clips (A-roll plates have the overlay areas replaced by the clean wall
  from other A-roll moments, so the overlays must be drawn by the render):
  cuts PASS (7/7, 0 frames; one 0.29 vs 0.31 scene-score pair at frame 649 is not counted as a cut error),
  SSIM PASS mean 0.990 / p5 0.978 / min 0.939, audio PASS 0.0 ms r 1.000;
  layer report: 7/7 slot boundaries; 8/8 layers at the template box (IoU 1.0) with content matching the
  original in 100 % of their frames.
- With stand-in user media (one A-roll clip, 8 photos, a B-roll clip): every photo lands in its box,
  cover-cropped (`phase-16-cloud-1/web/test_render_de_user_media.png`).
- Gaps: word captions (white with black outline) are mostly missed by the text detector (new
  "outlined" class added, not yet re-run on this reel); OCR verify on this 1080x1920 reel timed out at
  30 min and was sped up (half-size frames, skip empty masks), not yet re-run.

### Run 4 — DfBga-4xuEQ template (word-by-word captions, kinetic intro)
- Template: 17 slots, cuts as in GAPS (6.17, 10.46, … 62.00 s); slot 9 (32.04–36.38 s) is a still; no
  overlays; 92 text items from the first text pass.
- Verify, rendered with the original clips (text painted out of the plates and re-rendered by the
  tool): cuts PASS 15/15 (0 frames), SSIM PASS mean 0.986 / p5 0.941 / min 0.919 (worst: the intro's
  dense kinetic text), audio PASS 0.0 ms r 0.9999.
- OCR (word F1 of the remake against the original, every 6th frame, words read per blob with thinned
  strokes): **F1 0.689** (P 0.741, R 0.643, 485 reference words) — FAIL (< 0.90). Missing: the big intro
  words ("if", "somebody"), and captions the first text pass never found.
- Fixed since: OCR verify took > 50 min (tesseract runs multi-threaded; 4 parallel workers
  oversubscribed 4 cores ~4x, and line-shaped crops took seconds each) → pinned to 1 thread, line-shaped
  crops skipped (~2 min per reel). Text detector: pop-in fragments merged, local-contrast white mask,
  OCR with thinned strokes (heavy font). Re-running the DfBga template with it.
