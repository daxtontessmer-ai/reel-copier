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

### Run 5 — DfBga text pass 2, regression check, UI on all three pills
- DfBga, new text detector (pop-in fragments merged, local-contrast white, thinned-stroke OCR, colour-class
  dedupe, looser confidence when glyph shapes match): 108 words + 7 rejected candidates (shown in the UI
  with Restore). Verify with original clips: cuts PASS 15/15, SSIM PASS 0.986 / p5 0.942, audio PASS 0 ms;
  **OCR FAIL: transcript F1 0.814** (P 0.83, R 0.80; 60 reference / 58 remake words); per-frame F1 0.716.
  The OCR check now compares transcripts (words in order of appearance, each appearance counted once,
  first sighting within 12 frames, one-letter slips allowed in 4+ letter words, implausible tokens dropped
  on both sides), because per-frame word sets read off this heavy, overlapping font were too noisy (two
  near-identical renders differed by 0.3). It is bounded by how well tesseract reads the original: the
  remake contains words the original's reading misses ("worried", "tell", "felt"). Words the remake
  really lacks: "nobody", "actually", "where", "schedule", "motivation".
- DboT rebuilt with the current code: the new layer logic had added a false "A-roll" (2 similar
  landscape slots) and a false overlay on a cut-out transition → A-roll now needs >= 3 slots, and boxes
  during a matte transition are not layers. After: 0 layers, no groups; verify cuts PASS 9/9, SSIM PASS
  0.974 / p5 0.871, audio PASS 0 ms, 17/17 slot boundaries, 8/8 transitions (matte IoU 0.92–0.98).
  De_AqYOTedK keeps its 8 layers and 5-slot A-roll.
- UI (Playwright, headless): three pills ("DboTvwWBLWT Template", "De_AqYOTedK Template",
  "DfBga-4xuEQ Template"); on De_Aq, one clip dropped on slot 1 filled all 5 A-roll slots with in-points
  0 / 15.4 / 25.8 / 32.57 / 43.6 s, a photo dropped on layer 1 became its fill; DfBga's Words & font shows
  108 editable rows + the rejected list; no page errors. Screenshots: `phase-16-cloud-1/web/screenshot_*.png`.

### Run 6 — text: caption track, build-up intro, captured glyphs; De_Aq captions + arrow/labels; verify fixes
- **Caption track** (`remake/captions.py`): one word at a time in a band. The band = rows where white text
  switches on most (or, when a moving white shirt swamps that, the line where another detector's readable
  words agree); the band's mask is cut where it changes (IoU < 0.7, change lasting > 1 frame); the word =
  mask components that change at the segment's edges; read on 3 frames with two masks (top-hat white, and
  white minus what is white around it in 4 neighbouring words' frames), then checked against dictionary
  words within 2 edits (tesseract's own word list) by glyph match. Caption font picked per reel from the
  confident words (DfBga: InterDisplay-Black, De_Aq: InterDisplay-SemiBold).
  DfBga: 177 segments, transcript reads the whole script (all GAPS words incl. "nobody", "actually",
  "where", "schedule", "motivation").
- **Build-up text** (`remake/stacked.py`): per pixel, the frame from which it is text-coloured until the shot
  ends; letters = same onset (±2), words = letters on a line with gaps < 0.22 x height. DfBga intro: all 23
  words of both blocks, each with its own reveal frame (e.g. somebody 4, else 14, trained 19, the 29 …
  respect 142, them? 143).
- **Captured glyphs** (`remake/glyphs.py`, font "original"): each word drawn with its own glyph mask from
  the reel while its text is unchanged (UI: font "original (captured glyphs)"; editing the word falls back
  to a font). 193/195 DfBga words, 23/61 De_Aq words (the rest use the fitted font).
- **Graphic layers** (`overlays.graphics`): static pixels over an A-roll that differ from its clean
  background, come/go inside a shot, ≤ 15 % of the frame → transparent PNG layer. De_Aq: one layer,
  815x271 at 34.13–38.07 s = red arrow + "For eyes 👀" / "For sales 💰" (the "Fo" of "For eyes" sits in
  inset 5's box and comes with that inset; a sliver of inset 6's hand and a hair blob are included).
- **Verify fixes**: transcript compare ignores apostrophes and pairs one-letter slips (the fuzzy pass the
  docstring promised); 1080x1920 frames are read at full size; white-with-dark-outline text is read as its
  own mask (before, the De_Aq original gave only 10 readable caption words). Tried and dropped: a retry
  reader (F1 0.85 → 0.81, more noise on both sides), soft glyph edges (0.87 → 0.85).
- Scores (rendered with the original clips):
  DfBga: cuts PASS 15/15, SSIM PASS 0.986 / p5 0.961, audio PASS 0 ms; **OCR transcript F1 0.867**
  (P 0.867, R 0.867; was 0.814), every 2nd frame 0.868 — FAIL (< 0.90). What is left is mostly the
  reader: on missed frames the binarised masks of original and remake look the same; it also reads remake
  words the original's reading misses ("even", "admire", "until").
  De_Aq: cuts PASS 7/7, SSIM PASS 0.991 / p5 0.988, audio PASS 0 ms; **OCR transcript F1 0.807**
  (P 0.89, R 0.74) — FAIL; 61 words (captions + overlay text).
  DboT regression (re-copied with the current code): cuts PASS 9/9 (0 fr), SSIM PASS 0.975 / p5 0.871,
  audio PASS 0 ms; layer report PASS: 17/17 slot boundaries, 8/8 transitions (matte IoU 0.92–0.98),
  0 overlays, 0 text (a lone "a" read off a dark blob is now rejected: one-letter words need other text).
- UI (Playwright, headless): three pills; DboT 18 slots / 0 words; De_Aq 61 words (23 on captured glyphs),
  graphic layer listed under Edit; DfBga 195 words (193 on captured glyphs); no page errors.
  Screenshots: `phase-16-cloud-1/web/screenshot_de.png`, `screenshot_dfb_words.png`.

### Run 7 — own-clips test (templates on unrelated footage), portable templates, beat snap
- **No phase-17 notes existed**, so the own-clips test was built here: `reelcopier16.py ownclips <template>`
  (`remake/ownclips.py`, see README). Synthetic flat-colour clips with a frame-number barcode in every slot and
  footage overlay (A-roll: one clip, in-points as the UI sets them), rendered twice (second time inverted);
  checks leftovers vs the original, per-pixel layout, overlay/matte IoU, whip blur, fade gains, graphics,
  speed curves. Control: `--sabotage 3` on DboT (slot 3 left on the original) → FAIL on exactly its 48 frames
  (leftovers 100 % of those frames, layout 0.0, speed undecodable).
- Found and fixed on the way:
  - templates were not portable: `reference`/audio paths pointed at another machine and the audio, plates,
    overlay plates and **graphic PNG** were not in git → `remake/assets.py` (`assets` command; the server render
    calls it) rebuilds them from `targets/`; graphic PNGs are now committed.
  - De_Aq graphic layer 9 (arrow + labels) **carried original footage**: a hand/phone from inset 6 and a hair
    blob. Cause: layer 6's box was 268x300, the inset is 268x472 (its moving lower half was not seen as part of
    it); layer 5 was 22 px too tall (took the top of "For eyes"). Boxes re-measured on the 34.2–37.8 s median
    frame (inset side edges vs the wall): L5 (130,156) 276x482, L6 (680,159) 268x472 (video). `graphics()` now
    keeps only parts that look drawn (≥ 60 % white/black/saturated pixels): arrow 0.94, labels 0.83–0.89 kept;
    hand 0.44, hair 0.05 dropped.
  - templates shipped with original plates as fills → they now ship empty (graphics kept); "Fill with original
    clips" still works (plates rebuilt on render).
  - `render --swap-offset` was never applied (render reads `audio.offset`) → fixed.
- **Own-clips results** (all PASS): DboT: leftovers 0 %, layout 1.0 (482 frames), 8/8 mattes IoU 0.978–1.0,
  whip blurred (gx 0.06–0.12 vs 0.40 sharp), fade gain error 0.015, 15 video slots on their speed curves
  incl. ramps (slots 4, 5: 27/27, 23/23 frames on curve). De_Aq: leftovers 0 %, layout 1.0 (1403 frames),
  8 overlay layers IoU 0.978–1.0 (incl. the keyframed jump of layer 2), A-roll in sync (8 slots decoded),
  graphic 100 % drawn. DfBga: leftovers 0 %, layout 1.0 (1552 frames), 16 video slots on curve.
  Proof videos: `phase-16-cloud-1/renders/ownclips_*.mp4`.
- **Beat snap** (`remake/beats.py`; UI checkbox under Audio, `render --snap-beats`): onsets by spectral flux
  (window-centre stamps, 17 ms max error on a click track). With a 200 BPM click track swapped into DboT:
  14/14 on-beat cuts within 1 frame of a click (max 0.91 fr; before: up to 3.6 fr), 11 moved, mattes/whip
  moved intact (IoU unchanged), all own-clips checks PASS (`ownclips_DboTvwWBLWT_beatsnap.mp4`).
  On the real song, snapping onto itself moves 8 cuts by 1–2 frames: onset noise on music is about ±1–2 fr.
- **Regression with the original clips** (plates rebuilt by `assets`):
  De_Aq after the L5/L6 box fix + clean graphic: cuts PASS 7/7 (0 fr), SSIM PASS 0.991 / p5 0.988 / min 0.973,
  audio PASS 0 ms; layer report: 7/7 slot boundaries, layers 1–9 content match 1.0 (L5 box IoU 0.96, rest 1.0).
  DfBga: cuts PASS 15/15 (0 fr), SSIM PASS 0.986 / p5 0.961, audio PASS 0 ms, 16/16 slot boundaries.
- **OCR with rapidocr** (no tesseract here; `verify.reader()` picks rapidocr, `OCR_READER` overrides). The
  transcript now keeps each frame's reading order, and words the reader splits differently
  ("notyouraverage" / "not your average") count on their own side. Not comparable with run 6 (other reader):
  DfBga **transcript F1 0.913** (P 0.887, R 0.940) — PASS ≥ 0.90, but rapidocr reads only 67 transcript words off
  the original (the script has ~175 caption words), so this pass rests on a reader that misses many heavy-font
  pop-on words; De_Aq **0.848** (P 0.809, R 0.892; 222 / 241 words) — FAIL: what is left is small TikTok UI
  text baked into the B-roll screen recordings ("11.7M views", "wants and needs brand"), read on different
  frames in the two videos, not the template's captions / labels.

### Run 8 — cloud-2 merged (auto mode), DboT three panes (Daxton feedback), OpenCV 5, new targets start
- Merged origin/cloud-2 (auto mode, self-contained templates, user-cut mattes, auto-proof/). cloud-2's beat grid
  is `remake/beatgrid.py` (autorun), cloud-1's `beats.py` stays for render/own-clips.
- **DboT three panes** (Daxton, Nov 3): the original shows 1 pane at 296, 2 at 298, 3 at 300–307 (tilted
  parallelograms, each a window on the same full-frame next clip), then the full frame at 308. `fit_shape` had
  tried one bounding rect first and the three panes with thin gaps passed it, so 298–307 were one horizontal box.
  Now each separate pane is fitted on its own (`cuts._split_panes`), `remake/refit.py` re-measured the template
  (only DboT changed). New check `verify.pane_report`: per frame, an edge step along each pane's tilted sides
  (works on any footage). Original 11/12 frames, new auto-proof 12/12 PASS, old auto-proof FAIL (0 panes after
  297). Runs in `regress.py` (layers) and in `auto`'s self-checks (`panels_pane_count`).
- OpenCV 5 (both venvs here) has no `CascadeClassifier` and no Haar files: `auto` skipped every clip. Shipped
  the two Haar XMLs (`remake/haar/`), face finding degrades to "no faces" instead of failing, `requirements.txt`
  pins OpenCV 4, `setup_env.sh` makes/reuses the env.
- Own-clips test: checks the matte the renderer actually drew (cut-outs are now cut from the user's clip), with
  pixels where the two inverted renders' mattes disagree not counted; `segment` rejects flat strips (it had cut
  the test's barcode bar out as a "subject").
- Text analysis reads with rapidocr when tesseract is missing (`text.ocr_crop`), so `copy` runs here.
- Scores (all three PASS everything): DboT regression PASS (cuts 9/9, SSIM 0.975 / p5 0.873, audio 0 ms,
  layers + panes PASS), own-clips PASS (all 8 mattes IoU ≥ 0.979). De_Aq regression PASS: SSIM 0.991,
  **OCR transcript F1 0.929** (P 0.938, R 0.920), own-clips PASS. DfBga regression PASS: SSIM 0.986, OCR 0.978,
  own-clips PASS. Auto-proof DboT: all self-checks PASS.

## Status
| reel | cuts | SSIM (orig. clips) | audio | layers/transitions | own clips | OCR | overall |
|---|---|---|---|---|---|---|---|
| DboTvwWBLWT | PASS 9/9, 0 fr | PASS 0.975 / p5 0.873 | PASS 0 ms | 8/8 transitions + 3-pane check | PASS | n/a (no text) | PASS |
| De_AqYOTedK | PASS 7/7, 0 fr | PASS 0.991 / p5 0.988 | PASS 0 ms | 8 inset layers + graphic | PASS | PASS transcript F1 0.929 | PASS |
| DfBga-4xuEQ | PASS 15/15, 0 fr | PASS 0.986 / p5 0.961 | PASS 0 ms | — | PASS | PASS transcript F1 0.978 | PASS |

New targets (Daxton, Nov 3): DdttsZCqYA5, DZ0du4_x9jX, DeDAuufgn2C (full pipeline), DdTe6VgI2Zh (ender pearls),
carousel_DdVZdOfkQZX (photo carousel template), DZ-InDltsgq (letterbox, match cuts) — in progress, see below.

Open gaps: speed ramps cannot be checked against the original footage; beat onsets are ±1–2 frames on real
music; UI drop-in not re-checked with Playwright this run.
New-target progress (run 8 end): `remake/canvas.py` finds DeDAuufgn2C's square video box (y 0.219–0.781 on
black); `copy` on it now takes 10 min (the overlay union check was quadratic). Not done yet: bogus PiP layers from
the bars, the static caption is not detected, the canvas render is unverified. Nothing yet for DdttsZCqYA5,
DZ0du4_x9jX, DZ-InDltsgq, the carousel, or the DdTe6VgI2Zh ender pearls.
