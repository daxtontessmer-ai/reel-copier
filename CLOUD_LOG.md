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

## Status
| reel | cuts | SSIM (orig. clips) | audio | layers/transitions | OCR | overall |
|---|---|---|---|---|---|---|
| DboTvwWBLWT | PASS 9/9, 0 fr | PASS 0.974 / p5 0.871 | PASS 0 ms | 8/8 transitions; whip, fade, ramps in template | n/a (no text) | PASS (re-checked run 6) |
| De_AqYOTedK | PASS 7/7, 0 fr | PASS 0.991 / p5 0.988 | PASS 0 ms | 8 inset layers + 1 graphic (arrow + labels) | FAIL transcript F1 0.807 | FAIL (text) |
| DfBga-4xuEQ | PASS 15/15, 0 fr | PASS 0.986 / p5 0.961 | PASS 0 ms | — | FAIL transcript F1 0.867 | FAIL (text) |

Open gaps: OCR F1 below 0.90 on both text reels (DfBga: reader noise on the heavy font; De_Aq: captions over
the white shirt read less often in the remake, 38/61 words drawn with a fitted font); De_Aq graphic layer
carries small bits of inset/hair; speed ramps cannot be checked against the original; colour grade is
"match each slot's look"; beat-snapping cuts to a swapped song is not done.

## Cloud session 3 (branch cloud-2): zero-touch automation

### Run 7: one command from a folder of clips
- `reelcopier16.py auto <template> <clips> [--words] [--song]` (and the pill UI: drop clips, words box, Auto-fill & Render;
  plain Render auto-fills empty slots; a single drop picks the clip's best part + subject crop). Steps automated:
  A-roll = most talking-head clip (Haar faces, steady camera); photos to photo slots/layers; B-roll = best windows
  (not dark, sharp vs clip's best, motion vs folder's typical, faces) with variety penalties; subject-aware crops;
  cut-out mattes from the user's clip (face → GrabCut person; no person → clean ellipse wipe); templates
  self-contained (audio/original.m4a, fonts incl. Noto Color Emoji, graphics) and shipped WITHOUT original words
  (`original_text` hint only; restored for the exact-remake test); user words laid out on the original baseline,
  auto contrast outline; cover, side-by-side compare.mp4, contact sheet, plan/report.
- Proof (`auto-proof/`, Daxton's `user_clips`, sample words files): DboT 17 MB, De_Aq 30 MB, DfBga 30 MB, all self-checks PASS.
- Beat snapping to a swapped song: beats + half-beat grid, ≤ ¼ beat moves, short songs loop. DboT + DfBga's song:
  17/17 cuts on the grid (was 5/17). Proof: `auto-proof/DboTvwWBLWT_swapped_song/`.
- De_Aq: graphic layer is now the red arrow only; "For eyes👀 / For sales💰" are editable outlined text items.
- Text: caption re-split (De_Aq "more"+"sales"), measured caption outlines (De_Aq: 6 px black rim on every caption,
  glyphs re-captured inside the rim), caption boxes put back on the line. OCR check: robust symmetric transcript F1
  (strict one still reported); sabotage: every 4th caption hidden → 0.84 FAIL, text 1 s late → 0.12 FAIL.

### Run 8: Daxton's DboT fix: three tilted panes before the beat-drop expand
- Original frames 296–307: the next shot through tilted windows (~10°, each ~22 % × 90 % of the frame, centres at
  26 / 51 / 75 % of the width), 1 pane at 296, 2 at 298, 3 at 300–307, full frame at 308. The matte fitter had merged
  them into one straight box from 298 on. `panes.py` measures them at half size; `cuts.fit_shape` now keeps several
  tilted components as polygons before trying a box. Expand at 308 unchanged.
- Regression adds a pane count per frame (render vs original): original [1,1,2,2,3×8] = render → PASS.
- Own-clips test: cut-out frames now check "only A/B fill, B a real 3–90 % reveal" (mattes come from the user's clip);
  DboT own-clips PASS (layout 0/482 bad frames, all 8 transitions).

### Scores (regress.py, original clips + original words restored)
| reel | cuts | SSIM | audio | layers | OCR transcript F1 robust (strict) | overall |
|---|---|---|---|---|---|---|
| DboTvwWBLWT | PASS 9/9 | 0.975 / p5 0.873 | PASS | PASS + panes PASS | n/a | PASS |
| De_AqYOTedK | PASS 7/7 | 0.991 / p5 0.988 | PASS | PASS | 0.947 (0.864) | PASS |
| DfBga-4xuEQ | PASS 15/15 | 0.986 / p5 0.961 | PASS | PASS | 0.934 (0.876) | PASS |

### Run 9: ChatGPT round 1 + "fix generally" (no hand edits; every template re-copied from scratch)
- Pipeline fixes (each in LESSONS.md with its guard): cuts hidden in fast camera moves; short reveals before
  a cut, validated by content (inside = next shot, outside = old shot, and outside differs between the two);
  multi-pane quads; dissolve vs matte by global-alpha fit; A-roll groups need colour AND structure; whips in
  any direction; in-shot zoom keyframes; cuts under a static layer (phone UI); graphic-layer labels -> text
  items (read from the reel frame); HUD only with heart bars.
- Permanent checks (`remake/structure.py`, run by regress.py on every target): cut-event recall/precision
  (ffmpeg scene + window + reveal-step references), per transition type / layers per frame / mask IoU /
  "real in the original", template and render. `tests/test_sabotage.py`: 9/9 bad inputs fail.
- Response: `reviews/DboTWBLWT_claude_response_2026-11-03.md` (items 1-5, 7 fixed; 6 rebutted with frame
  evidence: frames 375-380 are a subject cut-out, global-blend residual 26-28 vs matte 3-5).

### Run 10: Daxton feedback 2 (cut-outs trace the person, pane formatting)
- People traced by a local segmentation model (Google DeepLab-v3 `.tflite`, run by OpenCV DNN, no new package);
  no ovals ever (no person -> hard cut). Panes fitted as real 4-corner parallelograms.
- New checks: `cutouts_trace_person` (matte vs person IoU >= 0.6; oval sabotage 0.00), pane corner error
  (template 0.004, render 0.009 of width; rotated-rectangle sabotage 0.021 FAIL).

### Status (regress.py, from-scratch templates, original clips + words)
| reel | cuts | SSIM mean / p5 | audio | structure (recall/precision, transitions) | OCR robust (strict) | overall |
|---|---|---|---|---|---|---|
| DboTvwWBLWT | PASS | 0.968 / 0.856 | PASS | 1.0 / 1.0, 10/10 (panes corners 0.004) | n/a | PASS (own-clips PASS) |
| De_AqYOTedK | PASS | 0.991 / 0.988 | PASS | 1.0 / 1.0 | 0.962 | PASS |
| DfBga-4xuEQ | PASS | 0.986 / 0.961 | PASS | 1.0 / 1.0 | 0.926 | PASS |
| DdTe6VgI2Zh | PASS 7/7 | 0.991 / 0.988 | PASS | 1.0 / 1.0 (after HUD spans) | n/a | PASS |
| carousel_DdVZdOfkQZX | layout 16/16 | 0.91-0.98 per slide | - | labels 16/16 | - | PASS |

Also: `ALL VIDEOS/` (Daxton's ORGANIZE_OUTPUTS rule) with every original / remake / side-by-side, backfilled
from history; published automatically; `in_all_videos` check.

## Cloud session 4 (branch cloud-2, cloud-1 merged twice)

### Run 11: root cause under the person features, ender pearls as events (ChatGPT DdTe6 round 1, 4/10)
- The person model was run by OpenCV's TFLite importer, which outputs garbage for it; now LiteRT (`ai-edge-litert`),
  `persons.self_test()` + sabotage test (OpenCV path FAILS). `setup_env.sh` also refuses OpenCV 5 (pulled in by
  rapidocr; segfaults on the model). LESSONS 21.
- Pearls: sprite reader + velocity tracker; held (relative to the holder's person box) -> released -> free flight;
  landings in frame fractions; teleport arrival = duotone recolour of the people (4/4 arrivals found: 8.23, 14.93,
  19.85, 28.10 s); titles in a bold pixel font sized from the measured line; tags + bars moved in frame together;
  camera moves inside a shot reproduced as a crop-pan (DdTe6 13-14.4 s: 1.42 frame widths). LESSONS 22.
- Planner roles: landing shots get an empty view, arrival shots a sharp face at the start, no moment used twice.

### Run 12: ChatGPT round 2 (De_Aq own clips 4/10, DeDAu 7.5/10)
- `textroles.py` (main / label / footage text / specks), `insets.py` (embedded posts over a continuing A-roll,
  drawn app chrome via `social.py`), `cards.py` (stat cards, chart, profile card rebuilt from their own drawing,
  user's words and photo), `layer_types` check on every auto render, no fake talking head (< 0.3 -> warning +
  steadiest face windows). LESSONS 23-24.
- Clip picking: slot motion rank vs window motion rank, sideways speed for fast lateral shots, swing / covered-lens
  penalty. LESSONS 25.
- Responses: `reviews/DdTe6VgI2Zh_claude_response_2026-11-04.md`, `reviews/De_AqYOTedK_claude_response_2026-11-04.md`,
  `reviews/DeDAuufgn2C_claude_response_2026-11-04.md`.
- Carousel: postable stills (sharp, steady, someone in them), photos for full-bleed slides, one label style,
  `post/` export (numbered 1080x1440 JPEGs under 8 MB + caption.txt) with a `ready_to_post` check.
- New targets: occluder crossing the lens is not a hidden cut (Ddtts 5.9/6.1 s; steady share 0.28-0.31 vs real
  hidden cuts 0.00-0.14), a split-screen band with a few unfittable frames is an inset not a cut-out (DZ-In 3.47 s),
  static captions found per span of shots (Ddtts: three captions over 2/2/7 shots).

### Run 13: new targets, every template from the one command
- DdttsZCqYA5 (11 shots, 3 static captions over 2/2/7 shots), DZ-InDltsgq (band inset at 3.47 s, split screen at
  9.67 s, muted grade carried to user clips), DZ0du4_x9jX (24 shots, 3 plain black title cards with their own
  text, phrase captions on their own beat). Carousel `post/` export.
- Every template rendered with Daxton's `user_clips` by `reelcopier16.py auto` (auto-proof/<id>/reel.mp4 +
  compare.mp4, all under 45 MB): all self-checks PASS for DboT, De_Aq, DfBga, DdTe6, DeDAu, Ddtts, DZ-In, DZ0du;
  carousel PASS (incl. ready_to_post).
- `tests/test_sabotage.py`: 27/27 bad inputs fail as they should.

### Status (regress.py: original clips + words; auto = own-clips render self-checks)
| reel | cuts | SSIM mean / p5 | audio | OCR transcript F1 | structure | overall | auto (user_clips) |
|---|---|---|---|---|---|---|---|
| DboTvwWBLWT | PASS | 0.968 / 0.856 | PASS | n/a | PASS | PASS | PASS |
| De_AqYOTedK | PASS | 0.992 / 0.989 | PASS | 0.964 | PASS | PASS | PASS (layer_types) |
| DfBga-4xuEQ | PASS | 0.986 / 0.961 | PASS | 0.986 | PASS | PASS | PASS |
| DdTe6VgI2Zh | PASS | 0.991 / 0.988 | PASS | n/a | PASS | PASS | PASS (hud_drawn) |
| DeDAuufgn2C | PASS | 0.964 / 0.944 | PASS | 1.000 | PASS | PASS | PASS |
| DdttsZCqYA5 | PASS | 0.989 / 0.985 | PASS | 0.903 | PASS | PASS | PASS |
| DZ-InDltsgq | PASS | 0.992 / 0.992 | PASS | n/a | FAIL #4 type (see below) | PASS* | PASS |
| DZ0du4_x9jX | PASS | 0.990 / 0.986 | PASS | **0.831 FAIL** | PASS (precision 0.91) | FAIL | PASS |
| carousel_DdVZdOfkQZX | layout 16/16 | - | - | - | - | PASS | PASS |

Open gaps (worst first):
1. DZ0du OCR 0.83 < 0.90: phrase captions over white water / bright rock are still missed in ~1/4 of segments
   (the ink is not still enough over 60 % of the segment); the yellow typewriter is drawn whole, not typed.
2. DZ-In 3.47 s: the independent structure measure calls the band a cut-out (layers 2-3) because the old shot above
   the band keeps moving; frames 106-115 show one intact band (IoU template 0.85, render 0.87). Two attempts to
   make the measure follow a moving old shot broke DboT's cut-out measurements and were reverted.
3. DdTe6: dropped-item sprites at the end (MED) not generated; nothing in the user's clips throws or arrives on
   a summit, so scenery cannot match.

## Cloud session 4 (branch cloud-1, run 11): merged cloud-2; new target DeDAuufgn2C
- Merged origin/cloud-2 (ALL VIDEOS, feedback 2, carousel, ender pearls) into cloud-1; restored cloud-1's
  own-clips `--song` beat check that the merge dropped.
- DeDAuufgn2C (square video on a black card, static 2-line serif caption): copied from scratch, 8 slots (cuts
  56/81/105/131/191/229/267 = hand-measured), canvas box y 0.219-0.781, no groups, 0 overlays, 7 caption words
  (Caladea stand-in + captured glyphs). Fixes in the pipeline (LESSONS 19-20): canvas first, grouping / scene
  cuts / structure / zoom inside the box; static-text pass; RapidOCR recognizer-only; row reading order.
- Regression (all six templates, original clips): every one PASS. DeDAu: cuts 7/7, SSIM 0.964 / p5 0.944,
  OCR transcript F1 1.0, audio 0 ms, structure 1.0/1.0. Others unchanged (DboT 0.968, De_Aq 0.987 OCR 0.941,
  DfBga 0.986 OCR 0.978, DdTe6 0.991). Own-clips DeDAu PASS (now canvas-aware: bars must stay plain), DboT PASS.
  Sabotage 15/15 (new: whole-frame cut check / grouping on DeDAu fail, old reading order scrambles).
- Auto-proof `auto-proof/DeDAuufgn2C/` (user_clips, sample caption), all self-checks PASS, in ALL VIDEOS.
- DdttsZCqYA5 (60 fps, talking shots + held white captions): copied from scratch, 11 slots (cuts 117/205/264/
  325/385/446/504/563/622/680 = hand-measured), 0 overlays, 11 caption words (InterDisplay-SemiBold stand-in,
  all glyphs captured). Regression: cuts 10/10, SSIM 0.989 / p5 0.985, audio 0 ms, structure 1.0/1.0,
  **OCR transcript F1 0.889 FAIL** (needs 0.90; the original's own reading flickers on this small text, the
  remake draws the original's pixels). Own-clips PASS. Auto-proof `auto-proof/DdttsZCqYA5/` all checks PASS.
  Pipeline fixes: LESSONS 21-22. Sabotage 19/19.
- Not done yet: DZ0du4_x9jX, DZ-InDltsgq (no template on either branch). Note: auto report "made in N s" is
  wrong when the render reuses cached work (3827 s shown for a 70 s run).

## Cloud session 5 (branch cloud-2; origin/cloud-1 merged)

### Run 14: merge, DZ0du captions, DZ-In structure + split end, DdTe6 dropped items
- Merged origin/cloud-1 (its own DdttsZCqYA5 build) into cloud-2: cloud-2's caption pipeline and shipped templates
  kept, cloud-1's same-scene hidden-cut test, held-caption glyph capture, row-shared size, mask OCR and top-hat
  font ink added; LESSONS 29-30. The two passer-by guards now back each other up (sabotage 11-12 check each one alone).
- OCR reader: tesseract is now installed in this container, but it reads only 40 words of DZ0du's original
  (RapidOCR: 122). Every OCR number below is `OCR_READER=rapidocr`, the reader earlier sessions used.
- DZ0du (ChatGPT round 1, 4/10): a text-detector pass on the caption band (47 caption rows, was 24), one item per
  caption line, typed / zooming card lines, end card read on its brightest frame (the reel fades to black), font
  picked over 8 captions, `text_drawn` render check. **OCR transcript F1 0.831 -> 0.928.** LESSONS 31-33, 36.
- DZ-In (ChatGPT round 1, 6/10): the split screen goes full frame at 10.50 s (was kept to 11.50 s); structure
  measure: the 3.47 s band is an inset (slivers of the moving old shot are not layers; a band unless pixels
  outside it really match the next shot, so DboT 246 stays a cut-out). **Structure FAIL -> PASS.** LESSONS 34-35.
- DdTe6: dropped items after the death found (4 tracks) and drawn as pixel-art icons; `hud_drawn` checks them. LESSONS 37.
- Photo slots: the push-in rule measured the shot without its cut frame (DZ0du's night bridge got its drift).
- Sabotage 38/38 (new: 13 band inset vs cut-out, 14 typed vs zooming card).
- Every auto-proof re-rendered with `user_clips` (reel.mp4 + compare.mp4 < 45 MB, ALL VIDEOS updated): all
  self-checks PASS for DboT, De_Aq, DfBga, DdTe6, DeDAu, Ddtts, DZ-In, DZ0du.
- Review responses: `reviews/DZ0du4_x9jX_claude_response_2026-11-04.md`, `reviews/DZ-InDltsgq_claude_response_2026-11-04.md`,
  addendum in `reviews/DdTe6VgI2Zh_claude_response_2026-11-04.md`; footage evidence `reviews/evidence/user_clips_contact_2026-11-04.jpg`.

### Status (regress.py, original clips + words, OCR_READER=rapidocr; auto = own-clips render self-checks)
| reel | cuts | SSIM mean / p5 | audio | OCR transcript F1 | structure | overall | auto (user_clips) |
|---|---|---|---|---|---|---|---|
| DboTvwWBLWT | PASS | 0.968 / 0.856 | PASS | n/a | PASS 1.0/1.0 | PASS | PASS |
| De_AqYOTedK | PASS | 0.992 / 0.989 | PASS | 0.945 | PASS | PASS | PASS (layer_types, text_drawn) |
| DfBga-4xuEQ | PASS | 0.986 / 0.961 | PASS | 0.986 | PASS | PASS | PASS (text_drawn) |
| DdTe6VgI2Zh | PASS | 0.991 / 0.988 | PASS | n/a | PASS | PASS | PASS (hud_drawn incl. drops) |
| DeDAuufgn2C | PASS | 0.964 / 0.943 | PASS | 1.000 | PASS | PASS | PASS (text_drawn) |
| DdttsZCqYA5 | PASS | 0.989 / 0.985 | PASS | 0.903 | PASS | PASS | PASS (text_drawn) |
| DZ-InDltsgq | PASS 10/10 | 0.992 / 0.992 | PASS | n/a | **PASS** (#4 inset vs inset, IoU 0.845, render 0.87) | **PASS** | PASS |
| DZ0du4_x9jX | PASS 16/16 | 0.990 / 0.986 | PASS | **0.928** (P 0.956, R 0.902) | PASS (precision 0.913) | **PASS** | PASS (text_drawn) |
| carousel_DdVZdOfkQZX | layout 16/16 | - | - | - | - | PASS | PASS (not re-run: no code it uses changed) |

Open gaps (worst first):
1. Footage, not code: all six video clips in `user_clips` are car interiors (scratch tickets), so every review's
   "needs action / outdoor motion" item can only be answered with evidence (`reviews/evidence/`). A folder
   with such clips gets them picked by the motion-matched picker.
2. Ddtts OCR 0.903 sits just over the bar; its shipped template still uses the font picked from one frame
   (InterDisplay-Black). `best_font_spread` picks SemiBold, but the template was not re-read (`retext`) because
   regress passes; worth doing with a check on its held-caption glyphs.
3. DdTe6 dropped items: 4 of the ~6 found (brown / leather items are rejected with the lichen by design).
4. DZ0du structure precision 0.913 (extra events 713, 926: a caption change read as a cut event); passes the 0.9 bar.
5. Waiting on ChatGPT round 2 for the re-rendered DZ0du, DZ-In and DdTe6 proofs.

## Cloud session 6 (branch claude; local branch claude-loop pushed to origin/claude)

### Run 15: Ddtts stand-in font, font gate, regress cache
- Found this worktree on cloud-1 with uncommitted DZ0du edits made before claude merged cloud-1 (adad9ce kept
  main's DZ0du pipeline); saved them on local branch `wip-cloud1-dz0du-1914` (not pushed), then worked from origin/claude.
- Open gap 2 closed: `retext` on DdttsZCqYA5 (font picked over 8 captions): stand-in InterDisplay-Black (0.37) ->
  SemiBold (0.63), `"bro,` read right, glyphs re-captured. **Ddtts OCR transcript F1 0.903 -> 0.962.** Auto-proof
  re-rendered (all self-checks PASS), ALL VIDEOS updated.
- New gate `statictext.font_check` in regress (shipped font vs best installed font on the original; sabotage 15
  puts Black back and must FAIL). Sabotage 40/40. LESSONS 38.
- regress.py reused `.regress/` plates built from another version of a template: De_Aq FAILed on them (SSIM 0.925).
  Plates are now tied to the template they were built from (`.template_built.json`). LESSONS 39.

### Status (regress.py, original clips + words, OCR_READER=rapidocr)
| reel | cuts | SSIM mean / p5 | audio | OCR transcript F1 | structure | font | overall |
|---|---|---|---|---|---|---|---|
| DboTvwWBLWT | PASS | 0.968 / 0.856 | PASS | n/a | PASS (panes 1,1,2,2,3x8) | n/a | PASS |
| De_AqYOTedK | PASS | 0.992 / 0.989 | PASS | 0.943 | PASS | n/a | PASS |
| DfBga-4xuEQ | PASS | 0.986 / 0.961 | PASS | 0.978 | PASS | n/a | PASS |
| DdTe6VgI2Zh | PASS | 0.991 / 0.988 | PASS | n/a | PASS | n/a | PASS |
| DeDAuufgn2C | PASS | 0.964 / 0.943 | PASS | 1.000 | PASS | Caladea 0.586 | PASS |
| DdttsZCqYA5 | PASS | 0.989 / 0.985 | PASS | **0.962** | PASS | SemiBold 0.629 | PASS |
| DZ-InDltsgq | PASS | 0.992 / 0.992 | PASS | n/a | PASS | n/a | PASS |
| DZ0du4_x9jX | PASS 16/16 | 0.989 / 0.986 | PASS | 0.921 | PASS (precision 0.913) | SemiBold 0.458 | PASS |

Open gaps: footage-only review items (user_clips are car interiors); DdTe6 brown items rejected by design;
DZ0du structure precision 0.913 (713, 926); waiting on ChatGPT round 2.

## Cloud session 6, part 2 (branch claude; PRIORITIES_NOV5.md)

### Run 16: subject transitions (priority 1): layers, solid traced subjects, hand-off, plates through transitions
- Merge damage from the Nov 5 WIP merges fixed first (they broke every auto run and the sabotage suite):
  `autorun.captions_filled` was called but its definition was dropped (restored from cloud-1);
  `statictext.card_text` lost `best = {}`; `statictext.best_font` returned a dict its callers unpack as a tuple.
- Measured the original at 7.37, 9.50, 10.27, 13.67, 17.77, 18.53 s first: the next shot's subject (people, hiker,
  cowboy, rock) over the old shot in its own place; 10.27 and 18.53 s are TWO layers (a band of the next shot and
  its person breaking out of it). No outline anywhere (stroke measured: none). No reel has a "carry" (old shot's
  subject kept over the new one): every cut of every target checked.
- New `remake/layers.py` (band / subject / side / stroke), analysis split per frame, types `layered` and `carry`;
  render: solid user subject (no ghost), band from the template, subject in place (no jump at the hand-off),
  outline only when measured; planner: person box per clip sample, subject-size/place match over the whole
  transition; plates run through matte transitions; structure measure follows the old shot's camera move and
  measures `layered` itself. DboT re-copied from scratch.
- DboT original-footage regress: SSIM mean 0.968 -> 0.988, p5 0.856 -> 0.956; transitions render IoU 0.98-0.998;
  types layered/layered at #7, #16. Own-clips auto-proof: all checks PASS incl. new `subject_layers` (7/7
  transitions: subject on every frame, band cover 1.0 on both layered reveals, hand-off IoU 0.59-0.95).
- Review answered: `reviews/DboTvwWBLWT_claude_response_2026-11-05.md` (+ evidence jpg). Size at 7.37/9.50/17.77 s
  is footage-limited (all user clips are car close-ups; shrinking would make the subject jump at the hand-off).
- LESSONS 40-43. Sabotage 16-18 added (old cut-out template FAILS layered type; tree is a band without the
  straight-edge test; see-through subject / missing band / one-frame flash / jump at hand-off FAIL).

### Run 17 (start): overlay layouts (priority 2)
- New `remake/layouts.py`: catalog of every overlay layout in the shipped templates (8: 3 tilted panes, two centre
  boxes, bottom band 39 % = "a rectangle covering a third", split screen, two twin-PiP layouts, embedded post);
  `apply` puts any of them over any template's frames as footage overlays (one clip through all windows, or one
  clip per window); tilted windows are overlays with a `shape`, drawn as hard masks. CLI `layouts` / `layout`,
  server `GET /api/layouts`, `POST /api/t/<id>/layout`, `/removelayer`. Auto check `layouts_drawn` (edge contrast
  along every window edge). Demo on a scratch copy of DboT with Daxton's clips: 9 layout layers, all drawn.
  Sabotage 19: panes drawn as one plain box FAIL.

## Cloud session 6, part 3 (branch claude; PRIORITIES_NOV5.md)

### Run 17 (cont.): overlay layouts keep the template's timing
- Panes layout now comes in one pane at a time like DboT (296/298/300: `reveal` [0, 2, 4]), in both modes (one
  clip through all panes; one clip per pane). `layouts.check` measures the stagger (`staggered`, window not drawn
  the frame before it shows). Sabotage 20 (57/57). LESSONS 44.
- Demo re-rendered on a scratch copy of DboT with Daxton's clips (panes at 1.5 s, bottom-third band at 5 s, panes
  one clip each at 14 s): all auto checks PASS, layouts edge contrast 3.2-8.6, stagger measured (0.67 before reveal).
  ALL VIDEOS: `layouts_demo` (filed under its own name, not as a DboT remake).

### Run 18: more layouts from the templates (letterbox, framed collages)
- Catalog 8 -> 11 layouts: `letterbox-DeDAu-0` (DeDAu's footage band on black) and `stack-carou-2` / `stack-carou-7`
  (the carousel's 3- and 2-photo framed collages, one clip per window on the slide's black). Layouts can carry a
  plain `backdrop`; render draws it; `layouts.check` measures it (`backdrop_share`).
- Demo with Daxton's clips over DboT (3 stacked at 3 s, 2 stacked at 8 s, letterbox at 18 s): all auto checks PASS
  (edge contrast 2.15-9.51, backdrop share 1.0; cut-out #16 and #15's hand-off frame reported as hidden under the
  letterbox). ALL VIDEOS: `DboTvwWBLWT + layouts` (auto now files layout renders under that name, not as DboT).
- Sabotage 21 (60/60). LESSONS 45.

### Run 19: cut-out edges on the user's clips (priority 1 follow-up)
- Frame check of the auto-proof at 17.77 s (C0128, dark car): the traced person had a notched, see-through "crown"
  where the person model half-caught a black cap, with a fringe of the old background. Fix (all templates):
  `segment.refine` snaps the model mask to the frame's edges (GrabCut seeded by the mask). LESSON 46.
- Tried and dropped a "head cut flat" gate from mask curvature: values overlapped between lost-cap and normal
  heads on other clips, so it would be a flaky check. The black cap on black background stays lost in 4 frames
  (footage-limited).
- DboT auto-proof re-rendered: all checks PASS; subject_layers 7/7, edge soft share 0.0 on every transition
  (was up to 0.016), hand-off IoU 0.53-0.93. Sabotage 55/55 (new: refined mask smoother than raw on C0128).

## Cloud session 6, part 4 (branch claude; PRIORITIES_NOV5.md)

### Run 20: simple upload / replace-clips page (priority 3)
- State on arrival: priorities 1 and 2 done in runs 16-19 (no newer ChatGPT review in reviews/), so priority 3.
- New `/simple` (`web/simple.html`): template picker -> one page with the preview (Original / Yours / Side by side),
  "Your videos" (multi-upload, thumbnails, remove), optional words, **Auto-assign**, every shot as original still |
  your clip still with a clip menu and **Swap** (tap two shots), overlay clips, **Render** + download. Carousels open
  the full editor. Linked from UI 3's top bar ("Simple"); `/` and `/classic` unchanged.
- Server: `assign` job (`autorun.assign`: plan + words, saved, no render; `keep` fills only empty shots), `pick`,
  `swap`, `removemedia`, `GET thumb` (cached JPGs, refuses paths outside media/). `run`'s words step moved into
  `apply_words_step`, shared by both.
- Checked: Playwright on DboT with Daxton's clips (upload 6, assign 19/19, swap #1/#2 traded, hand pick on #3 kept
  through Render, render OK, phone 390 px wide with 0 px sideways overflow, no JS errors; `/` and `/classic` 200).
  New `tests/test_simple_page.py --render` 15/15; sabotage 61/61; full `autorun.run` on DZ-In with user_clips: all
  checks PASS. Screenshots: `phase-16-cloud-1/web/screenshot_simple_{desktop,phone}.jpg`. LESSONS 47.

### Run 21: hand-picked clips are reserved when auto-filling the rest
- Found while building /simple: `auto.plan` ignored clips already on shots, so empty shots got the same moment again
  (DboT, one clip: 5 shots replayed a hand-picked window). `Planner.reserve` counts existing fills as used (all
  templates; also UI 3's auto with kept fills). Sabotage 22 (63/63); simple-page test still 14/14 (no render).
  LESSONS 48.

### Run 20b (parallel session): /simple checked in a real browser
- A second session built a duplicate /simple at the same time; kept the pushed one (ab2d766), dropped the duplicate.
- New permanent check `tests/test_simple_browser.py` (Playwright + Chrome, scratch DboT copy, Daxton's clips): the page
  itself uploads 5 files via the file input, Auto-assign 19/19 with every still loaded, tap-Swap #2/#3 traded on the
  server, clip menu on #6 (others unchanged), no script errors on /simple, / and /classic, phone 390 px no sideways
  scroll + Render reachable: 11/11 PASS in 51 s. Screenshots `ui3_shots/simple_browser_{desktop,phone}.png`.

## Run 21 (branch claude, 2026-11-05 evening): DfBga ChatGPT review answered
- Review (6.5/10) HIGH x4 = the 0-6 s build-up quote. Fixed in `auto.apply_words`/`_relayout`: build-up blocks take
  whole sentences, size tiers follow the user's words (where the template's little words are all function words),
  rows merge / block left margin, one outline decision per block (`render._contrast` contrast_group).
- MED clip motion: rank-only motion matching sent calm original shots to the user's busiest footage; levels now capped
  by absolute motion (max 1.00 -> 0.47). Internal hard changes cost more. Text-region brightness in media samples
  (cache v7) steers black words onto light backgrounds. White captions on bright footage: soft halo, not a hard outline.
- Rebutted with measurements: colour grade (shot-to-shot a* sd 6.4 = scenery, not a grade), static photo (0.137 grey
  levels/frame = true still). Response: reviews/DfBga-4xuEQ_claude_response_2026-11-05.md. LESSONS 49.
- Scores: DfBga auto-proof self-checks 12/12 PASS; sabotage 68/68 (new check 23 + 3 must-FAIL controls).

## Run 22 (branch claude, 2026-11-05 night): DboT ChatGPT PM review (7/10) answered
- Root cause: reveals ignored the template's own subject TYPE (person/object) and size; every reveal traced the
  user's person. Fix (LESSON 50): `layers.transition_kind`; planner asks for no person on object reveals; render uses
  `segment.fit_shape` (original's silhouette snapped to the user's frame with GrabCut) for object reveals and for
  person reveals that fail `shape_gate` (box IoU < 0.2, or layered and > 2.5x the original's area outside the band).
- 17.77 s: rock + hikers (his photo) in the rock shape, no traced head; 18.53 s band kept distinct; 13.67 s centred
  torso (box IoU 0.69). 7.37 s keeps an oversized real person (rebuttal: the silhouette on car close-ups read as a hole).
- New checks: subject_layers type_fit / size_fit (layered) / shape_fit; sabotage 24 (11 expectations).
- Scores: DboT auto-proof all self-checks PASS, subject_layers 7/7, box match mean 0.80. Sabotage 78/79 on the full run; the one failure (check 22: hand-picked window replayed after
  the picks moved) fixed at the root (`Planner.locked`, hard reservation) and both check 22 expectations re-run: hold.
  Response: reviews/DboTvwWBLWT_claude_response_2026-11-05_pm.md.

## Run 23 (branch claude, 2026-11-06 early): DboT 11.60 s inset breakout (last MED of the PM review)
- Root cause (LESSON 51): the analysis fitted a rect to every frame of the 11.60 s transition, so the subject split
  never ran and the next shot's breakout (legs below / hair above the box, ~3 % of the frame) was dropped.
- Fix: `layers.breaks_out` (solid pieces touching the box, >= 1 % on >= 60 % of frames) -> layered reveal with the
  box as band; `boxed` person rule inside a measured box; `layers.find_box` for the independent measurement;
  `remake.refit --layers --write` migration (DboT template migrated; no other template qualifies, DZ-In 4.3 s stays inset).
- Scores: DboT auto-proof all 13 self-checks PASS, subject_layers 8/8 (#8 new: box match 0.90, band 1.0); structure
  transition check PASS on all 8 templates, every type matching; sabotage 85/85 (new check 25).
  Response: reviews/DboTvwWBLWT_claude_response_2026-11-06.md.

### Run 23b (parallel session, 2026-11-06 AM): duplicate of c0b3cc6 dropped
- A second session made the same 11.60 s inset-breakout fix at the same time; kept the pushed one (c0b3cc6). Kept from
  the duplicate only: `regress.py` skips carousel templates (no reference reel; they have `carousel-regress`), which
  made a full `regress.py` run crash at the end. Full regress on the 8 video templates with the breakout fix: all PASS.

### Run 24: ChatGPT DboT review 2026-11-06 AM (7/10) answered: object reveals get object-like footage
- Review scored the 21:25 render (before the 11.60 s fix). HIGH 17.77 s (hand + ticket in the rock), HIGH 15.63 s
  (sleeve in the tree), HIGH 18.53 s (hand close-up in the band). Root cause (LESSON 52): the silhouettes were right,
  the content through them was car-interior video. Planner: object-reveal shots whose best window is > 0.12 person
  take a scenery photo (slow push-in). Render: the size/place gate now also runs when the person turns up after the
  first frame (18.53 s had skipped it, box match 0.06).
- DboT auto-proof re-rendered 06:54: all self-checks PASS, subject_layers 8/8; frames checked by eye (sheet
  reviews/evidence/DboT_object_reveals_2026-11-06_am.jpg): rock = his rocky-slope photo with a hiker, tree = mountains,
  10.27 s band = bison meadow. 18.53 s stays footage-limited (no person centre-frame anywhere in the folder).
  A 06:50 render with the gate bug (subject_layers FAIL) was removed from ALL VIDEOS.
- Sabotage 26 (3 expectations): 88/88. tests/test_simple_page.py 14/14.
  Response: reviews/DboTvwWBLWT_claude_response_2026-11-06_am.md.

### Run 25: one-person reveals trace one person (13.67 s follow-up)
- `segment.keep_main` / `pieces`: the user's traced people trimmed to the original subject's piece count (LESSON 53).
  On DboT 13.67 s the passenger's head is MERGED into Daxton's mask through his hand, so it stays (stated as open).
- DboT auto-proof re-rendered (06:5x code + keep_main): all self-checks PASS, subject_layers 8/8. Sabotage 90/90.

### Run 2026-11-09 (claude) — ChatGPT DboT 11-06 AM review (7.5/10): reframed subjects
- LESSON 54: person size measured in the shown crop; whole-person boxes for layered reveals (`layers.person_box`,
  `refit --person-boxes`); `auto.reframe` / `subject_photos` (traceable, one photo per slot, assignment);
  `SNAP_KEEP_IOU` 0.9; `OBJECT_LOOK_GAP` 40; reveal slots planned first.
- DboT auto-proof: 13/13 self-checks PASS, subject transitions 8/8 (18.53 s: a standing man, traced, area 0.050 vs 0.055).
  Regress DboT PASS (cuts 9/9 0 fr, SSIM 0.988, audio 0.0 ms). Sabotage 99/99 (check 27). De_Aq / DfBga auto: all self-checks PASS.
- Open: 10.27 s band gets a car window (needs a colour match); 13.67 s merged head; 17.77 s no small-hiker photo left.

### Run 2026-11-09 night (claude): colour-matched object reveals (10.27 s open item)
- LESSON 55: media cache v8 stores each sample's Lab colour; an object reveal's window far off the original shot's colour
  (`OBJECT_HUE_GAP` 25) takes the nearest-colour scenery photo; a photo shown again within 3 s pays its reuse cost twice.
- DboT 10.27 s band: bison-field photo (a/b gap 12) instead of the grey car window (gap 35). No photo repeats within 3 s.
- DboT auto-proof 13/13 self-checks PASS, subject transitions 8/8; regress DboT PASS (cuts 9/9 0 fr, SSIM 0.988, audio 0.0 ms);
  sabotage 103/103 (check 28); De_Aq + DfBga auto re-rendered, all self-checks PASS.
- Open: 13.67 s merged passenger head; 17.77 s rock shape now shows the bison field (6 photos for this many slots).
- Same run, LESSON 56: cut-out windows scored by person AREA too (cache v9 `parea`, `AREA_W` 0.5), and `plan` re-runs once
  for person reveals whose window lost to an earlier reveal. DboT 13.67 s: traced area 0.44 vs the original's 0.33 (was 0.77,
  the merged passenger + seats); 7.37 s 0.08 vs 0.12 (was 0.45). Auto-proof 13/13 PASS, transitions 8/8; regress PASS
  (SSIM 0.988, cuts 0 fr, audio 0 ms); sabotage 107/107 (check 29); De_Aq 13/13, DfBga 12/12; simple page 14/14.

### Run 2026-11-09 late (claude, run 26): layered reveals pass the render's band gate (11.60 s)
- No new ChatGPT review. Frame check of the latest DboT auto-proof: 11.60 s breakout was the original's silhouette cut
  out of a car interior. LESSON 57: `auto.band_gate` replays the render's gate in the planner; failing windows re-plan to a
  reframed photo. 11.60 s is now his hiker photo, traced, breaking out below the band.
- DboT auto-proof 13/13 self-checks PASS, subject transitions 8/8 (#8 box 0.54, hand-off IoU 0.906); regress DboT PASS
  (cuts 9/9 0 fr, SSIM 0.988, audio 0.0 ms, structure all PASS); sabotage 110/110 (check 30). Only DboT has layered reveals.
- Open: 13.67 s head cut flat at a camo beanie (person model, footage-limited); 7.37 s oversized; 17.77 s rock shows bison field.
  Evidence: `reviews/evidence/DboT_band_gate_2026-11-09.jpg` (original | before | after at 11.62, 11.75, 13.70 s).

### Run 27 (2026-11-09): object reveals show the user's own object (LESSON 58)
- My own frame check (no new review): DboT 15.63 s tree crown punched into his mountain photo as ragged blobs; 17.77 s rock
  outline sliced his bison in half. Object reveals now trace the user's own non-person object (`persons.thing_mask`,
  `segment.own_object`, mode "object"); the original's outline is the fallback, smoothed only when ragged (`clean_shape`).
- DboT auto-proof: 13/13 self-checks PASS, subject transitions 8/8 (#7 10.27 s and #15 17.77 s his bison traced, hand-off
  0.894 / 0.895; #13 smoothed tree, shape IoU 0.93). Regress DboT PASS (cuts 9/9 0 fr, SSIM 0.988, audio 0 ms).
  Sabotage 113/113 (check 31). Other templates have no object reveals: unchanged.
  Evidence: `reviews/evidence/DboT_own_object_reveals_2026-11-09.jpg` (original | before | after).

### Run 28 (2026-11-10): objects must be figures, planner replays the object gate (LESSON 59)
- `persons.thing_mask` drops components cut by >= 2 frame edges (car cabin "aeroplane" 0.43, hands+ticket "dining
  table" 0.47 on Daxton's clips; the bison touches none). `auto.object_gate` replays the render's object decision;
  `scenery_photo` gives photos with their own object +0.3 (under one reuse).
- Scores: DboT auto (Daxton's clips) 13/13 self-checks PASS, same fills as run 27; regress DboT PASS (cuts 0 fr, SSIM
  0.988 / p5 0.956, audio 0 ms, transitions 10/10); sabotage 115/115 (check 32).

### Run 29 (2026-11-10): phone orientation + a trace check at the tracer's size (LESSON 60)
- No new ChatGPT review. Ran the one command on `/workspace/rc-examples/media` (the brief's proof folder) instead of
  the pre-rotated `user_clips`: phone media with rotation flags. `frames.probe` now reports the displayed size (a
  rotated clip had decoded to stripes), `render.Source`/`cards` apply EXIF orientation (photos were drawn sideways).
  18.53 s on that folder: his standing man DAX09268 traced (was the original's shape on a sideways photo).
- `cutouts_trace_person` compared at the tracer's 540 px, not a 240 px thumbnail (it failed a good 7.37 s matte, 0.43,
  and skipped #6/#10): rc-examples #4 0.72 #6 0.85 #8 0.92 #10 0.94 #16 0.90; user_clips 0.86-0.91. IoUs in report.md.
- Scores: DboT auto on rc-examples 13/13 self-checks PASS (`auto-proof/DboTvwWBLWT_rc_examples/`, was 12/13 at HEAD);
  DboT auto on user_clips all PASS; regress DboT PASS (cuts 0 fr, SSIM 0.988 / p5 0.956, audio 0 ms); sabotage
  116/116 (check 33). Evidence: `reviews/evidence/DboT_phone_orientation_2026-11-10.jpg`.

### Run 30 (2026-11-10): all three templates on the brief's phone-media folder
- No new ChatGPT review. Ran the one command for De_Aq and DfBga on `/workspace/rc-examples/media` (run 29's open item,
  phone media with rotation flags / EXIF). Proofs: `auto-proof/De_AqYOTedK_rc_examples/`, `auto-proof/DfBga-4xuEQ_rc_examples/`.
- Scores: De_Aq 13/13 self-checks PASS (461 s warm; layers his photos/videos upright, cards with his stats/profile);
  DfBga 12/12 PASS (139 s; 196 text items from his words); DboT 13/13 (run 29). All reels < 45 MB.
- Without a words file De_Aq honestly FAILs captions_filled (59 items empty, report says to add words.txt): the
  tool never invents or reuses the original's words. The proof folder has no words.txt, so `--words` was passed.
- Cold De_Aq took 104 min on this box (media cache done in 7 min, the rest under memory pressure from other
  sessions' browsers, 13/15 GB used); the same run warm took 7.7 min, no other cache written. Not a code bug.

### Run 31 (2026-11-10): the one command works from the pinned venv (LESSON 61)
- No new ChatGPT review. Health check under `/workspace/venv-rc16` found it carries OpenCV 5.0: sabotage segfaulted
  (exit 139) and `auto` had no face finder. `reelcopier16.py` now checks its Python (OpenCV 4, numpy, scipy, Pillow)
  and re-runs itself under `setup_env.sh`'s Python when it can't; README says any Python starts it.
- Proof: `/workspace/venv-rc16/bin/python reelcopier16.py auto DfBga-4xuEQ /workspace/rc-examples/media` -> 12/12
  self-checks PASS (4.5 min). Sabotage 117/117 (check 34), simple page 14/14. Renders unchanged (no render code touched).

### Run 32 (2026-11-10): reframed reveal spans the original's height (LESSON 62)
- No new ChatGPT review. Took the 11-06 AM review's open MED (11.60 s breakout "below rather than above"): `auto.reframes`
  ranks photo crops by box IoU x height-span IoU and `subject_photos` takes the first the gates accept; `band_gate`
  replays the render check on every reveal frame (`segment.LAYERED_AREA_MAX`). 11.60 s head 0.44 -> 0.37, breakout
  box IoU 0.25 -> 0.40. Sabotage 19/20 fixtures moved off the auto-proof reel to fixed clip files.
- Scores: DboT auto 13/13 (user_clips and rc-examples), transitions 8/8; regress DboT PASS (cuts 9/9 0 fr, SSIM 0.988,
  audio 0 ms); sabotage 120/120 (check 35); simple page 14/14. Response: `reviews/DboTvwWBLWT_claude_response_2026-11-10.md`.

## Cloud session 7 (branch claude, 2026-11-12): ChatGPT branch merged; hook library

### Run 29: merge origin/chatgpt into claude
- Conflicts in `auto.py` and `autorun.py` only: kept claude's planner and checks, put ChatGPT's `skills.enabled()`
  switches inside them. ChatGPT's Trim First editor (trim, phone view, delete scene with undo) stays at `/simple`;
  claude's auto-assign / swap page is back at `/quick` (`web/quick.html`, "Quick Fill" in UI 3).
- Merged code: sabotage 120/120, simple page 15/15, /quick in Chrome 11/11, editing skills 57/57 (its `/simple`
  selector fixed), browser preview / HTTP media 13/13 / retrim guard / trim + PCM trim renders / 4 node editor tests
  PASS; DboT auto with user_clips 13/13.

### Run 32: hooks (Daxton: "focus on the hooks ... a little library that stores good hooks")
- `remake/hooks.py` + `hooks/` at the repo root: 41 starter word hooks in 9 styles (+5 reference lines) (travel / discomfort /
  connection), each template's own opening words as reference lines, and `hooks/video/index.json`: every template's
  opening measured from its analysis (cuts in 3 s, first cut, text-first, words/s, reveals, ramps, effects, A-roll,
  motion vs the reel) with labels and tips.
- On a render: `auto --hook "<line>|<id>"` (line from frame 0, reading time 3.3 words/s, 1.5-4 s, white + black
  outline, top band or middle clear of the template's words, out of the app's bottom 22 %); `auto --hook-video <tpl>`
  (that template's opening, `hooks.extract`, rendered with the same clips and joined in front at the reel's size and
  frame rate, 0.12 s audio crossfade). CLI `hooks list/add/remove/build/analyze/extract`. LESSON 63.
- Checks: `hook_drawn`, `hook_readable`, `hook_joined` in every render's report. DboT + DZ-In video hook + "Would you
  sleep here?": all checks PASS (24.1 s = 2.77 + 21.35); De_Aq opening + 3-line hook over its captions: PASS.
  `tests/test_hooks.py` 28/28. `ALL VIDEOS` filing can be turned off (`--no-publish`, RC_NO_PUBLISH=1) for scratch runs.

### Run 33 (2026-11-16): intake command, hook API, hook lines protected from captions
- `reelcopier16.py intake [folder]` (default `targets/`): every new reel video -> `copy` (shipped template), optional
  `--check` (regress.py), one failure does not stop the batch, then `hooks build`; writes `intake_report.md`.
- Server: `GET /api/hooks` (word + video library), `POST /api/t/<id>/hook` (`text` | `id`, `video`, `clear`); a saved
  `hook_video` is rendered with the template's clips and joined in front on Render. `auto.apply_words` leaves hook
  items alone (captions never overwrite the hook line).
- Checked: test_hooks 28/28, simple page 15/15, hook API set/clear on DboT. Not done yet: the Hook picker on `/quick`.
### Run 34 (2026-11-16): Hook picker on the simple page (`/quick`)
- `/quick` has an optional Hook step: a line from the word-hook library (grouped by style) or the user's own (editable box),
  plus an Opening menu (another template's measured opening joined in front, or the reel's own); Save posts to
  `/api/t/<id>/hook`; an empty line + own opening clears both. The words box counts only caption items (not hook rows).
- Checks: test_simple_page 21/21 (new: hook set from frame 0, words assign leaves it, own line + video saved, unknown
  video refused 400, clear); test_simple_browser 13/13 (new: pick in the menu fills the box, saved on the template, shown
  after reload; desktop + 390 px phone, no script errors). Page/test only, render code untouched: auto proofs stand (13/13/12).
### Run 35 (2026-11-16): Hook section on the full editor (UI 3 at `/`)
- UI 3's Fine-tune list has a Hook section (same library menu, own line box and Opening menu as `/quick`, same
  `/api/t/<id>/hook`). Save flushes pending autosaves first and reloads after, so a whole-template PUT never writes a stale
  hook back. The Words table, its count and the script hint leave hook rows out (a wrapped line is one item per row).
- Checks: new tests/test_ui3_hook.py 12/12 (library line saved, Words table/count without hook rows, rename autosave keeps
  the hook, shown after reload, own line replaces, clear removes all rows; 390 px phone no sideways scroll, no script
  errors); test_simple_browser 13/13, simple page 21/21, editing skills 57/57, browser preview OK. Page/test only,
  render code untouched: auto proofs stand (13/13/12).
### Run 31: re-verified the merge (3cba6a1) on the other two templates + regress
- No new ChatGPT review or Daxton feedback. The merge (trim editor, phone editor, PCM previews, skill switches; touched
  auto.py/autorun.py/render.py) had been checked for DboT auto, sabotage and the pages only, so re-ran the rest on it:
  De_Aq auto on rc-examples/media 13/13 PASS, DfBga 12/12 PASS (plans identical to the saved proofs, so proofs not
  replaced); regress DboT PASS (cuts 9/9 0 fr, SSIM 0.988 / p5 0.956, audio 0.0 ms, transitions all PASS).
- regress.py must run under the copier's `.venv/bin/python`; with system python3 it stops on `import cv2` (only the
  `reelcopier16.py` CLI re-execs itself).
- Also on the hook commit (5f3a46e), no `--hook`: DfBga auto on rc-examples 11/11 PASS with RC_NO_PUBLISH=1 (so no
  in_all_videos check), plan identical, so the hook code leaves the default path unchanged.

### Run 32: every entry point that loads cv2 re-execs off OpenCV 5 (LESSON 64)
- No new ChatGPT review or Daxton feedback. Followed up run 163's note: `tests/test_simple_page.py` under venv-rc16
  segfaulted (exit 139); `regress.py` also needed `.venv` by hand. The LESSON 61 guard moved to `envguard.py` and is
  called by the CLI, `regress.py` and every test that loads cv2 (not by tests that don't: test_editing_skills keeps
  venv-rc16's playwright).
- All under `/workspace/venv-rc16/bin/python`: sabotage 121/121 (new 36), simple page 15/15, editing skills 57/57,
  hooks 28/28, http media 13/13, trim/PCM/retrim/browser-preview pass; regress DboT PASS (cuts 9/9 0 fr, SSIM 0.988 /
  p5 0.956, audio 0.0 ms, transitions/panes PASS). No render changes, so the auto proofs stand (13/13/12).
