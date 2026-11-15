# Lessons (reel copier)

Each lesson: what broke, the general rule now in the pipeline, and the check that guards it. Checks run on
every target via `phase-16-cloud-1/regress.py` (exact remakes) and `reelcopier16.py auto` (user renders).

## 1. Adjacent tilted panes collapsed into one rectangle
- **Broke:** DboT 12.35–12.85 s shows the next clip through 3 slanted panes (added 2 frames apart). The matte
  fitter closed holes before fitting, which bridged the thin gaps; the union was "close enough" to a box, so it
  became one straight rectangle (ChatGPT round 1, item 4; Daxton's top fix).
- **Rule:** `cuts.fit_shape` looks for separate tilted quads on the matte *before* hole-closing and keeps
  them as polygons; a transition is `panels` only if ≥ 2 quads show in ≥ 30 % of its frames
  (`template.classify_transition`); a single (even slightly tilted) box/band is an `inset`.
- **Guard:** `structure.transition_check`: layers per frame (template vs original measured independently at
  480 px) + mask IoU + type. Sabotage: the old template (one rectangle) FAILS (layers 1×12 vs
  [1,1,2,2,3×8]). Also `regress.panes_check` on the render.

## 2. A cut hidden inside a fast camera move was missed
- **Broke:** DboT ~6.4 s: the sunglasses shot tilts up fast into the mountain shot. No single frame changes
  "impulsively", so the cut detector merged two shots (item 2).
- **Rule:** `cuts.motion_cuts`: a run of ≥ 3 frames where most blocks change, with unrelated content before
  and after (colour histogram jump ≥ 0.4 and coarse picture change), contains a cut (at its biggest change).
  Tilt-whips (vertical) are detected and rendered like pan-whips.
- **Guard:** `structure.cut_check` recall: reference events include "window" changes (frames k−3 vs k+3).
  Sabotage: the old template misses 152/160 → FAIL.

## 3. Short reveals before a cut were missed
- **Broke:** DboT 7.38 s (two people from the next shot appear over the mountains, 6 frames) and 9.51 s (a
  hiker from the next shot over the sunset, 5 frames). Their first change is small (impulse 0.1), and the old
  chain rule wanted the second impulse to cover *different* blocks, so both were dropped (item 3).
- **Rule:** before every plain cut, look back ≤ 12 frames for a partial change and validate it by content
  (`cuts._is_reveal`): inside the would-be matte the frame is clearly the next shot, outside it is still the
  last one, for every frame.
- **Guard:** `structure.cut_check`: reference "partial" events = a step in the share of cells that already
  look like the next shot. Sabotage: the old template misses 177 and 228 → FAIL.

## 4. Never invent a matte
- **Broke:** on user clips without a person, the cut-out fell back to a soft oval (items 5 and 7: an oval
  that is not in the original).
- **Rule:** a cut-out on the user's clip is that clip's person (face or upper body → GrabCut, tracked); with
  no person it plays as a hard cut at its end. The planner gives cut-out slots clips with a face at the very
  start. Shape wipes/insets/panes keep the template's geometry.
- **Guard:** `autorun.check`: `no_invented_mattes` (only `segment` or `none`), `layers_as_template`;
  own-clips test: cut-out frames must show only A/B fill and B either a real subject (3–90 %) or nothing.

## 5. Dissolve vs cut-out vs PiP vs wipe
- **Rule:** a full-frame dissolve is a global blend (one α explains the frame better than any binary mask,
  `cuts.dissolve_alpha`) and is stored as alpha keyframes, never as a mask; panes = several quads; inset =
  boxes; wipe = a convex shape that grows; cut-out = a silhouette.
- **Evidence (DboT 15.64–15.89 s):** ChatGPT called it a ghost dissolve. Measured: the binary-matte residual
  is 3–5 vs 26–28 for the best global blend; frame 377 shows the next shot's tree and swing rider cut out over
  the foggy shot, so it is a cut-out (the fog around them is the previous shot, not a ghost).
- **Guard:** `structure.transition_check` type match (measured independently).

## 6. "all_layers_filled" is not a structure check
- **Rule:** file completeness says nothing about the edit. Every regression also runs `structure.check`: cut
  events recall ≥ 0.95 / precision ≥ 0.9 (short beats included), per-transition type, layer count per frame,
  mask IoU (≥ 0.7 geometric, ≥ 0.5 silhouettes), no matte where the original shows none; and on the render,
  the same measurement must match the original's.

## 7. A detector built for one reel must not fire on another
- **Broke:** the game-HUD effect (pearls, nametags) was gated on "≥ 5 teal tracks"; DboT's water and sky
  passed, and its template drew pixel pearls over a waterfall.
- **Rule:** an effect family is switched on only by its unmistakable signature (heart bars ≥ 1 s for the
  HUD); its parts (pearls, titles, chat) are only looked for inside it.
- **Guard:** the own-clips test (synthetic fills: anything not from the fills or the template's graphics is
  a leftover); regress on every target.

## 8. "Footage that keeps coming back" needs structure, not just colour
- **Broke:** DboT's similar landscapes (colour correlation 0.65–0.8) were chained into a false A-roll group,
  so they would all have been filled with one clip.
- **Rule:** `overlays.base_groups`: same footage = colour layout AND edge structure both match one hub slot
  (no transitive chains). De_Aq's talking head stays one group of 5; DboT and DfBga have none.

## 9. Whips go in any direction
- **Rule:** whips are found on both axes and store the full per-frame move (dx, dy); the render blurs along
  that vector, and the own-clips check measures smear along it.

## 10. Camera zooms inside a shot are part of the edit
- **Broke:** DboT 5.63–6.42 s pulls back from a close-up (−11 %) and the mountain shot pulls back 34 %; the
  template kept only speed, so user clips played static (ChatGPT round 1, item 1).
- **Rule:** `template.zoom_curve`: per-frame scale change = the radial part of the optical flow, integrated
  between whips; ≥ 8 % in one direction (steady or accelerating) → zoom keyframes, rendered as a crop-zoom.
- **Guard:** own-clips layout check still runs on zoom slots (barcode band excluded); regress exact remake.

## 11. A check must test the rule, not a coincidence
- **Broke:** the carousel's `no_original_words` compared each label to the original's text, so a user who
  typed the same word failed. The rule is "every drawn label came from the user", tracked as `user: true`.

## 12. A matte needs both halves to be true
- **Broke:** De_Aq: a moving hand inside a screen recording looked "closer to the next shot" in colour, and a
  cut inside the recording left the phone UI unchanged; both were taken for reveals. DdTe6: the teleport
  arrival (a cut, then the people flash red) was taken for an inset box.
- **Rule:** a reveal/matte transition must have the matte's inside within 28 (8-bit) of the next shot, the
  outside still the previous shot, and the outside must differ between the two shots
  (`cuts._is_reveal`, `cuts._outside_is_a`). Otherwise it is a cut, and any tint is an effect.
- **Guard:** `structure.transition_check` `real_in_original` + type match; regress on every target.

## 13. Cuts under a static layer
- **Broke:** De_Aq frame 439: the video inside a phone UI cuts while ~25 % of the frame (the UI) never moves;
  the impulse and motion tests ran on the whole frame and missed it.
- **Rule:** cut and hidden-cut tests run on the blocks that move (static blocks over ±8 frames are left out).
- **Guard:** `structure.cut_check` recall (window events) — De_Aq missed 436 before the fix.

## 14. Fit what the window is, not a convenient shape
- **Broke:** the three panes were fitted as rotated rectangles; the original's are parallelograms (sides
  slanted ~10°, tops level), so the remake's panes tilted their tops and grew taller (Daxton, feedback 2).
- **Rule:** `cuts.fit_quad`: a window is its convex hull reduced to 4 corners.
- **Guard:** pane corner error ≤ 2 % of the width (template and render vs original); sabotage with rotated
  rectangles → 0.021 FAIL.

## 15. A cut-out is the person, traced
- **Broke:** when GrabCut failed, its seed (a head-and-shoulders shape) was used as the matte: an oval.
- **Rule:** people are traced by a local person-segmentation model (DeepLab-v3 via OpenCV DNN,
  `remake/persons.py`); a component counts only if it is sizable and confidently a person; a seed or a
  default shape is never a matte. No person → a hard cut.
- **Guard:** `cutouts_trace_person` (matte vs person mask IoU ≥ 0.6); sabotage: oval → 0.00 FAIL; own-clips:
  synthetic clips have no person, so cut-outs must show nothing of B.

## 16. Every video in one place
- **Rule (Daxton, ORGANIZE_OUTPUTS.md):** every original, remake and side-by-side is also copied to the flat
  `ALL VIDEOS/` folder (`ORIGINAL - id`, `REMAKE - id - label`, `SIDE BY SIDE - id - label`, the newest per reel
  prefixed `NEWEST - `, carousel slides in `Carousel <id> slides/`), with `README.txt`. `remake/allvideos.py`;
  `autorun` and the carousel export publish automatically.
- **Guard:** `in_all_videos` in every auto report (fails if the finished render / side-by-side has no
  identical copy there); `allvideos.check()` over all targets and proofs.

## 17. A short shot of its own is not a matte
- **Broke:** DZ-In frames 56-66 are their own shot between two cuts; colours partly resembled both
  neighbours, so the analysis made a 12-frame "cut-out" from the shot before into the shot after (render SSIM
  0.72 there, and the remake lost the cut at 56).
- **Rule:** every pixel of a matte frame must be explained by the old shot or the new one: mean
  min(|F-A|, |F-B|) <= 22 (real mattes measure 2-19, the short shot 25-28); reveals need >= 3 frames
  (1-2 frame "reveals" were motion-blur coincidences).
- **Guard:** regress `cuts` (ffmpeg scene cuts render vs original caught the missing 56) and structure.

## 18. Atomic outputs
- **Broke:** a worker restart mid-render left a 0.1 s `reel.mp4` next to an older report.
- **Rule:** renders and side-by-sides are written to `*.part.mp4` and renamed when complete.

## 19. Footage in a box: compare only the box
- **Broke:** DeDAuufgn2C (a square video on a black card under a static caption): the black bars and the caption
  made every shot "look alike", so 5 of 8 unrelated shots became one false A-roll; ffmpeg's whole-frame scene
  score missed the real cut at 229 (bars dilute it), so the structure check called it "extra"; the slot zoom
  cropped the whole frame, so the bars and caption zoomed with the footage.
- **Rule:** `canvas.detect` runs first in `template.build`; grouping (`overlays.footage_view`), scene scores
  (`verify.scene_scores(box=)`), structure reference events and slot zooms (render, `Boxed`) all work inside
  the canvas box.
- **Guard:** regress `cuts` + `structure` use the box (DeDAu 7/7, recall/precision 1.0); the template shows no
  groups.

## 20. Text that never pops on
- **Broke:** the DeDAu caption is on screen from frame 0 to the end; the word detector only finds text that
  switches on, so the template had 0 text items (and later 7 unordered ones: words were sorted by their top
  pixel, "with" 1 px above "Loremaxxing", so the user's words came out scrambled).
- **Rule:** `statictext.py`: pixels that stay put across all shots and stand out from their surroundings ->
  lines -> words split at the biggest gap-width jump -> each word read on its own; stand-in font = the
  installed face that draws the words most alike (serif here). Reading order groups words into rows first
  (`auto.reading_order`). Glyphs on a plain dark card keep thin anti-aliased strokes.
- **Also:** older RapidOCR ignores `use_det/use_cls` and runs its detector + 180-degree classifier on a word
  crop ("us:" read as ":sn", words dropped): `text._rapid_rec` calls the recognizer directly.
- **Guard:** regress OCR on DeDAu (transcript F1 1.0); auto report `no_original_words`.

## 21. Check the model, not just the code that uses it
- **Broke:** the person model (DeepLab-v3 .tflite) was run by OpenCV's DNN importer, which silently computes garbage
  for it (vertical streaks, no person shapes). Every cut-out matte, HUD anchor and "people in this clip" count
  since cloud session 2 sat on that noise; the checks compared the matte with the same broken model, so they passed.
  Separately, `rapidocr` pulled in OpenCV 5, which segfaults on the model.
- **Rule:** the model runs on Google's LiteRT interpreter (`ai-edge-litert`); OpenCV-DNN is a fallback only.
  `setup_env.sh` refuses an env whose cv2 is not 4.x or whose person model does not run on LiteRT.
- **Guard:** `persons.self_test()` (three hikers found in DdTe6 frame 700, nothing in the sky), in
  `tests/test_sabotage.py`; the OpenCV-DNN run of the same model FAILS it.

## 22. An effect is an event, not a blob track
- **Broke:** DdTe6's ender pearls were stored as teal blob tracks offset from a nametag, so on the user's clips they
  floated over upholstery, one grew to fill the screen (scaled by a close-up's tag width), and the three landing
  pearls were missed (a pearl read as 3-6 separate pieces). ChatGPT round 1: 4/10.
- **Rule:** pearls are read as sprites (teal with a dark rim and bright core, convex hull, split at distance peaks),
  linked with a velocity tracker, and stored as events: *held* (relative to the holder's person box, the person
  found in the original frame), *released* (free flight from the user's release point along the original's path,
  original sizes), *landing* (frame fractions, in the empty shot after the cut). The teleport *arrival* is a
  duotone recolour of the people (dark -> blue, light -> magenta), fitted from the original's pixels.
  The planner gives landing shots an empty view and arrival shots sharp people at the start.
- **Guard:** sabotage tests 7 (three landing pearls at 1180; the old reader fails) and 10 (duotone on a person);
  `game.check_render` (bars over people, pearls drawn, titles) in every auto report.

## 23. Words go where they belong
- **Broke:** De_Aq's words file filled every text item in screen order, so an embedded post's "11.7M views" became a
  caption word frozen for 12 s, OCR specks ("ha", "4a") became huge words, and the arrow labels got caption words.
- **Rule:** `textroles.classify`: main words (captions / build-up / static title) take the words file; labels take
  `@label<n>`; text inside an embedded post or on screen >= 1 s while captions change is footage text (`@ui<n>`);
  duplicates and specks are rejected.
- **Guard:** sabotage test 8 (with roles stripped a caption word lands on the view count).

## 24. A layer's TYPE is part of the edit
- **Broke:** stat cards, a bar chart and a profile card were "photo" boxes, so the user's photos replaced them; two
  embedded posts over a talking head were made full-frame B-roll, so the presenter vanished. `layers_as_template`
  compared the template with itself (always PASS).
- **Rule:** `insets.py`: a steady box over a slot whose margin looks like the A-roll -> the slot joins the A-roll and
  the box becomes a footage layer with drawn app chrome (`social.py`). `cards.py`: a static layer that is mostly one
  flat colour is a card, rebuilt from its own drawing with words and photos painted out; the user's words
  (`@card<n>`) and photo are drawn on it.
- **Guard:** auto report `layer_types` (cards render flat, posts keep the A-roll under them and show chrome);
  sabotage test 9 (a photo in a card's place fails).

## 25. Pick footage for what the shot does, and never for an accident in it
- **Broke:** DeDAu 3.37-4.37 s (a car passing fast) got a still close-up; the picker scored quality only and took
  windows with the lens covered (8.65 s) or a camera swing (10.4 s). De_Aq's A-roll went to a clip with
  talking-head score 0.107.
- **Rule:** each slot's motion rank in the original (picture change per frame, ranked among its shots) is matched to
  the window's rank among the user's footage; windows with a swing (one sample >> the rest) or a covered lens (a
  sample far darker/blurrier) are penalised; with no talking head (< 0.3) each A-roll slot takes the steadiest
  face window and the report warns. Camera moves in the original (>= 0.25 of the frame at >= 0.12/s) are made
  with a crop-pan unless the user's window already moves that way.

## 26. Something crossing the lens is not a cut
- **Broke:** Ddtts 5.9 / 6.1 s: a runner's legs filled the frame for a moment; the hidden-cut test (a run of big
  changes with unrelated colour before/after) made two cuts, splitting one shot into three slots (one 2 frames long).
- **Rule:** `cuts.motion_cuts`: if a part of the moving picture never jumps through the run (steady share
  >= 0.22; occlusions 0.28-0.31, real hidden cuts 0.00-0.14), the shot carries on behind the occluder. No second
  cut within 8 frames after a cut (its own blur).
- **Guard:** sabotage test 11; regress `cuts` + structure recall/precision on every target.

## 27. Text that stays for a while, then changes
- **Broke:** Ddtts captions stay over 2-7 shots, DZ0du's phrase captions change every ~1 s independently of the cuts:
  the pop-on reader and the reel-long static pass found 2-3 garbled words.
- **Rule:** `statictext.caption_spans` (shots that share a still line, compared by ink) and `caption_segments` (the
  caption band's mask changes) give spans; each is read on its clearest frame (whole-line OCR keeps the spaces);
  polarity comes from the still ink; glyphs are captured as the per-pixel min over the span (no font needed).
  A words file with one line per on-screen caption line fills them line by line.
- **Guard:** regress OCR transcript F1 (Ddtts 0.903).

## 28. A plain card is a card; a band that stays is a layer
- **Broke:** DZ0du's three black title cards were grouped as a talking-head "A-roll"; DZ-In 3.47 s (a band of the
  next shot under the old one) was called a person cut-out, and 9.67 s (the next shot taking the right half while
  the old one plays on) was missed.
- **Rule:** a slot of one flat colour is a card slot (solid colour, never user footage, never grouped);
  a matte that is the same box in >= 60 % of its frames is an inset (the odd frames are fitting noise);
  `insets.splits`: a partial impulse that fills its box and stays to the end of the shot is a split-screen layer.
- **Guard:** regress structure recall (DZ-In 290 found); `layer_types`. Known limit: the independent structure
  measure still calls DZ-In 3.47 s a cut-out because the old shot above the band keeps moving (frames 109-115
  show the band intact: `reviews` / CLOUD_LOG).
## 29. Someone passing the lens is not a cut
- **Broke:** DdttsZCqYA5 325-385 is one shot of runners passing close to the camera; legs filling the frame
  swing the colours, so `motion_cuts` added hidden cuts at 327/354/367 and the overlay pass made two "PiP"
  layers of the legs.
- **Rule:** a hidden cut needs the scene to change: frames before vs after the would-be cut (bounded by the
  neighbouring cuts) must not match on >= 27 % of the picture outside layers that stay static for +-40 frames
  (a phone UI). Passers-by 0.32-0.36, real hidden cuts <= 0.22.
- **Guard:** sabotage 8 (Dtts none; disabled test -> false cuts return; DboT 154 and De_Aq 439 kept);
  regress structure recall/precision.

## 30. Captions held through a section
- **Broke:** Dtts captions ("bro, i need a girlfriend", "same bro", "what we really need:") stay on for
  several shots; neither the pop-on detector nor the whole-reel static pass found them. White text over a
  bright busy shot failed a "differs from a smooth background" test; the font picker thresholded at 128 and
  chose the heaviest face; glyphs taken from one frame baked a white shirt into "same bro".
- **Rule:** `statictext` scans the whole reel and every shot span; ink = static + top-hat (thin strokes
  brighter than their surroundings), light and dark text separately; words merged across spans (same box,
  alike text), on/off walked by the word's own strokes and snapped to cuts; font picked on top-hat ink;
  held-caption glyphs = per-pixel minimum over the word's frames. Words on one row share one size in the
  user relayout (a misread "wel" no longer shrinks "we").
- **Guard:** regress OCR (Dtts 0.889: still just under 0.90, reader noise on small text over moving shots,
  see CLOUD_LOG), DeDAu OCR 1.0.

## 31. Captions over bright, moving footage: find them with a text detector, not an ink mask
- **Broke:** DZ0du's phrase captions over white water and pale rock: every ink-mask reader (static pixels,
  top-hat marks present in 60 % of a segment) missed ~1/4 of them (2-3 s, 12.5-15 s, all of 31-37 s) and garbled
  others ("secausefyudon't", "dosomething"). ChatGPT round 1 scored the reel 4/10 for it.
- **Rule:** on a phrase-caption reel (>= 6 caption segments, >= 40 % of them not on a cut) `statictext.band_ocr`
  runs the text DETECTOR + reader on the caption band every 4th frame; runs of alike reads are one caption, its
  change frame is where the band's bright marks change most, its text the read most samples agree with (the
  longest for a typed line). A run joins reads that are alike or that EXTEND the last one (typing); a shorter
  line the last one starts with is a new caption ("what if..." after "what if we miss the flight?"). Each caption
  LINE is one item boxed by the detector: word boxes split out of it (by letter count, or by ink gaps that water
  speckle shifts) cut letters off the glyphs and off the painted-out plates. Its items replace the ink readers'
  in the band. A short centred word needs less confidence ("bro", "do"); a shirt logo off to the side does not.
- **Also:** in regress the plates have the captions painted out, and the template's text is drawn back. Text that
  is not pixel-aligned (a font stand-in, an outline, a shifted glyph) doubles or cuts the letters and the reading
  fails. So a held caption's glyph whose shape does not match its word (IoU < 0.55 with the font's drawing) keeps
  only the captured pixels near the word's letters instead of switching to the font.
- **Guard:** regress OCR transcript F1 (DZ0du); `text_drawn` render check (below).

## 32. A line that types on is not a line that zooms in
- **Broke:** DZ0du's end card types "to make mountains out of molehills." with a white cursor; the card reader
  read the last frame (black: the reel fades out) and drew nothing. A first test ("share of the final ink
  columns drawn") called the slowly zooming "to create fears out of nothing." card a typewriter too.
- **Rule:** card text is read on the card's frame with the most ink; a line TYPES when its left edge and letter
  height hold while its right edge grows from < 60 % of the line; each word gets `animation` type-on with the
  measured reveal and cursor position; the render draws only the typed letters plus the cursor block. A typed
  word's glyph is captured only from frames where it is whole.
- **Guard:** `text_drawn` (a type-on word is checked on its last frame).

## 33. Check the text in the RENDER, not in the template
- **Broke:** `all_layers_filled` and `no_original_words` passed while whole caption runs were missing on screen.
- **Rule:** `autorun.text_drawn`: at every text item's middle frame the render's pixels under the item's own
  drawn ink are its colour in >= 50 % of them; >= 90 % of items must pass.

## 34. A split screen can end before the cut
- **Broke:** DZ-In 9.67 s: the right panel takes the whole frame at 10.50 s, a second before the cut; the template
  kept both panels to 11.50 s (ChatGPT round 1 HIGH).
- **Rule:** after a split starts, a second partial impulse whose changed blocks are outside the layer, after which
  the old side is gone, keys the layer to full frame; a layer plate that changes size has the largest box.
- **Guard:** regress DZ-In SSIM (p5 0.992 with the full-frame phase; 0.74 when the plate was the small box).

## 35. The structure measure: an old shot that keeps moving is not a second layer
- **Broke:** DZ-In 3.47 s band: the man above the band moves, so his edges look less unlike the next frame than
  the frame before did: 2-3 "layers" and a cut-out label (two earlier fixes broke DboT's cut-out measurements).
- **Rule:** pieces under 15 % of the biggest are not layers; a mask whose rows cover half the frame in one strip
  that holds it is a band, unless pixels outside the strip really match the next shot (|F - B| within 4x the
  strip's own) on >= 1 % of the mask: then a subject is stepping out of the band (DboT 246) and it is a cut-out.
- **Guard:** sabotage 13 (DZ-In inset; DboT 246 cut-out; band test off -> DZ-In cut-out); every other template's
  transitions measured exactly as before.

## 36. Pick the stand-in font over many captions
- **Broke:** DZ0du's plain sans captions got DejaVuSerif (retext) / InterDisplay-Black (shipped): the font was
  scored on one frame of one caption over turbulent water. ChatGPT: "heavier, bolder captions".
- **Rule:** `statictext.best_font_spread`: up to 8 captions spread over the reel, each on its own middle frame.

## 37. Dropped items are events after a death, drawn as game art
- **Broke:** DdTe6 28.1 s-end: the player's items burst out and lie bobbing on the rocks; nothing was drawn.
- **Rule:** `game.drops`: saturated pixels that were not saturated just before the death (the chat line's start)
  form blobs below the HUD; linked tracks that last >= 1 s and end at rest, bright and not brown/dark (lichen and
  skin drift with the camera), are items; same-family tracks that continue each other are joined; one size for
  all. Drawn as generated pixel-art icons by colour family with a soft shadow and a bob.
- **Guard:** `hud_drawn` includes `drops` (the item's palette at its tracked place).

## 38. A better rule only helps templates that are re-read with it
- **Broke:** Lesson 36 fixed the font pick in `copy`, but the shipped DdttsZCqYA5 template was built before it and
  kept InterDisplay-Black (score 0.37 on one frame); the caption is SemiBold (0.63 over 8 captions). The user's
  words came out too heavy, and the template's OCR sat at 0.903 because regress still passed.
- **Rule:** after improving a `copy` pass, re-run it (`retext`) on every shipped template it touches, not only the
  one that showed the bug. Ddtts after `retext`: OCR transcript F1 0.903 -> 0.962, glyphs re-captured.
- **Guard:** `statictext.font_check` in regress.py: the shipped stand-in font is scored against every installed
  font over captions spread across the original; FAIL when another beats it by > 0.05. Sabotage 15 sets Black
  back and must FAIL.

## 39. A cache must know what it was built from
- **Broke:** `regress.py` kept `.regress/<id>/` plates between runs to save time. Plates left there by another
  branch's De_Aq build (same worktree) made De_Aq FAIL (SSIM 0.925, cut 1143 missing, OCR 0.870) although the
  shipped template passes from scratch (SSIM 0.992, OCR 0.943).
- **Rule:** cached build products carry the input they were built from; a different input wipes the cache.
  regress writes `.template_built.json` (the template it built plates for) and starts clean when it differs.

## 40. A cut-out transition has layers: a band, a subject, and the side it comes from
- **Broke (ChatGPT DboT review, Daxton Nov 5 #1):** DboT 10.27 s and 18.53 s are a horizontal band of the next
  shot growing over the old one, with the next shot's person breaking out above and below the band. The analysis
  stored one blob per frame and typed them `cutout`; on the user's clips the render traced the user's person only,
  so the band (the layered reveal) never showed, and on two transitions nothing showed at all. The other cut-outs'
  mattes were noisy "looks like the frame after the cut" blobs (trees at 7.37 s, a patchy hiker at 9.50 s).
- **Rule:** `remake/layers.py` splits every silhouette transition per frame into a **band** (a straight strip
  covering most of the frame's width, sharp straight inner edges, found on "like the next shot" or, when the
  band's own picture moves, on "unlike the old shot") and a **subject** (people traced by the person model on the
  frame, kept only where they are unlike the old shot and inside the matte, so an old-shot person touching them is
  not taken; objects such as the rock from the cleaned matte). Type `layered` when a band shows on half the frames
  and its subject breaks out; `carry` when the OLD shot's subject is kept over the new one (the mirror case, drawn
  by the render; no target has one yet, so nothing is measured as carry). A frame whose subject collapses holds
  the frame before (the original's reveals keep their shape). Any outline is measured (`stroke_of`: a ring that
  matches neither shot, one colour); DboT has none, so none is drawn.
- **Guard:** `structure.transition_check` measures `layered` independently (band with straight edges + pixels
  outside it that match the next shot). Sabotage 16: the old template (cut-outs at #7, #16) FAILS the type check.
  Sabotage 17: with the straight-edge test off, the tree cut-out at 15.64 s is called a band.

## 41. A subject cut-out is opaque and stays where it is in its own shot
- **Broke:** the person model's soft edge made the user's hand at 13.67 s half transparent (a ghost), and the
  subject was drawn on some frames only.
- **Rule:** the user's subject is a solid shape (components >= 15 % of the largest, holes filled) with a 1 px
  anti-aliased edge, drawn where it is in its own shot, so nothing jumps at the hand-off (the original's people
  are in the same place before and after the cut). Its size and place come from the moment the planner picks:
  every clip sample now carries the person's box (`pbox`, every sample, not every other one: a person walking in
  shows up 0.25 s later), and cut-out slots prefer windows whose person box matches the original's subject box
  for the WHOLE transition. A "next" subject plays BEFORE the slot's window (the render takes those frames from
  just before it), so the planner scores that span.
- **Guard:** `autorun.subject_transitions` (auto report `subject_layers`): no half-transparent pixels inside the
  subject, the band on every frame of a layered reveal, the subject on >= half the frames once found, and the
  hand-off (last drawn subject vs the person in the first frame after, IoU >= 0.5). Sabotage 18: a see-through
  subject, a missing band, a one-frame flash and a subject shifted a third of the width each FAIL.
  Box match vs the original is reported per transition (footage-limited: all user clips are car close-ups).

## 42. Both shots keep playing through a matte transition
- **Broke:** plates stopped at the transition: the old shot froze on its last frame under the new one (DboT
  177-182: the mountain shot zooms on in the original) and the new shot's subject was its first frame, frozen.
  SSIM 0.56 there, and the cut at 184 became an extra scene cut.
- **Rule:** `plates.make` writes the transition frames to both plates (the old shot outside the matte, held from
  its last clean frame inside it; the new shot from the transition's first frame, a positive in-point).
- **Guard:** regress `cuts` (the extra 184 is gone) and SSIM: DboT mean 0.968 -> 0.988, p5 0.856 -> 0.956.

## 43. Measure the old shot's camera move before calling a pixel "next shot"
- **Broke:** the structure measure compared every transition frame with the old shot's LAST frame; a zooming old
  shot (DboT 177) read as the next shot in its moving rock, so a traced person scored IoU 0.47.
- **Rule:** `structure._best_camera`: the old shot's affine move (ECC over its last 3 frames) is applied to its
  last frame when that explains the transition frames better (residual < 0.95x); silhouettes are compared with
  their full extent (connected pixels clearly unlike the old shot, capped at 1.6x so a moving old shot is not let
  in): a jumping subject is not where it is in the frame after the cut.
- **Guard:** DboT 177 IoU 0.47 -> 0.63, 228 0.43 -> 0.62, inset 278 unchanged (0.873: the camera move is not used
  where it does not help).

## 44. A layout is its windows AND the order they come in
- **Broke:** the overlay-layout catalog (PRIORITIES_NOV5 #2) stored the 3 tilted panes as the frame with the most
  panes, so an applied panes layout popped in with all three at once. In the template (DboT 296, 298, 300) they
  come in one at a time, two frames apart: that stagger is what makes it read as "the 3-pane layout".
- **Rule:** `layouts._reveal_of`: each window's first frame in the source transition (a quad with its centre within
  4 % of the window's) is kept as `reveal`; `apply` writes it on the shared overlay's `shape.reveal` (render masks
  only the windows shown so far) or offsets each window's own overlay (`--each`, one clip per pane).
- **Guard:** `layouts.check` also measures each staggered window on the frame before it shows (edge contrast must
  stay < 1.5: `staggered`). Sabotage 20: panes one at a time pass; all three at once FAIL.

## 45. Layouts on a plain background, and what they hide
- **Broke:** the catalog only read transitions and footage overlays, so DeDAu's letterbox (footage in a box on
  black) and the carousel's 2- and 3-photo framed collages were not layouts. Once added, three new failures showed:
  the edge check failed a correct window whose clip is black where it meets the black frame; a letterbox over a
  cut-out transition failed the subject check on frames nobody can see; and `auto` on a template with added
  layouts filed it in ALL VIDEOS as a plain remake of that template.
- **Rule:** a layout may carry a `backdrop` colour (drawn over the whole frame before its windows). An edge whose
  outside is the backdrop passes when the inside is not that colour and is skipped when it is (unmeasurable);
  `layouts.covers` tells the subject check a transition (or its hand-off frame) is hidden under a backdrop layout;
  a render with added layouts is filed as "<id> + layouts".
- **Guard:** `layouts.check` measures `backdrop_share` (>= 0.8 of the frame outside the windows is the colour).
  Sabotage 21: letterbox on black passes; the same window over the template's footage FAILS (0.024).

## 46. Snap the user's traced subject to the frame's own edges
- **Broke:** the person model's mask was drawn as-is. Where it half-catches a dark cap or hair (DboT 17.77 s on
  Daxton's C0128, a dark car interior) the head top came out as a notched "crown" with the next shot showing
  through the notches, plus a fringe of the old background.
- **Rule:** `segment.refine`: GrabCut seeded by the model (sure-person inside the eroded mask, maybe-person where
  the model is unsure and in a strip above the head, maybe-background in a ring around it), on every user cut-out.
  Tried and dropped: judging "head cut flat" from the mask outline alone (curvature of the top edge): lost-cap and
  normal heads overlapped on other clips, so it is not a gate. A black cap on a black background stays lost; that is
  the footage (a brighter moment of the same clip keeps it).
- **Guard:** `segment.ragged` (perimeter / convex-hull perimeter); sabotage: on C0128 16.95-17.45 s the refined mask
  is smoother than the raw model mask on every frame. Auto report `subject_layers` still PASSes 7/7 on DboT.

## 47. A simple page shows what will render, and hand picks are never overwritten
- **What happened:** priority 3 asked for a simple upload/replace page (pick, see slots, upload, auto-assign, swap,
  Render). The only auto path (`/auto`) planned AND rendered in one go, re-planning every auto fill each time, so a
  page built on it could not show the assignment first, and a re-run could silently move clips the user had seen.
- **Fix:** `autorun.assign` = steps 1-3 of `run` (plan + words), saved into template.json with relative
  `media/` paths, no render; Render then renders exactly the saved fills. Fills from the planner carry `auto`;
  a hand pick / swap goes through `auto.fit_one`, which drops `auto`, so a fresh Auto-assign re-plans only the auto
  ones; `keep=True` (used right before Render) fills only empty shots. The words step is one shared function
  (`apply_words_step`) so `run` and `assign` cannot drift apart.
- **Guard:** `tests/test_simple_page.py` (15 checks incl. hand pick survives re-assign, keep leaves every fill,
  swap trades, removemedia empties, thumb refuses paths outside media/, optional real render).

## 48. Clips already on shots count as used
- **What happened:** with one shot picked by hand (simple page, UI 3's per-shot drop, or `assign keep`), the planner
  started from an empty "used" list, so it filled other shots with the very same moment of that clip. DboT with
  only C0128: 5 shots (#5, #9, #10, #12, #13) replayed the hand-picked 11.5-16.5 s.
- **Fix:** `Planner.reserve` registers every existing fill (its window, or a photo use) before planning.
- **Guard:** sabotage 22: with reserve no shot overlaps the hand-picked window; with reserve disabled 5 do (FAIL).

## 49. Build-up text is typography, not a list of word slots
- **What happened:** ChatGPT review of the DfBga auto-proof (2026-11-05, 6.5/10, HIGH x4): the 0-6 s quote came out
  scattered. Three root causes in `auto.apply_words` / `_relayout`: (1) user words filled the slots one by one, so a
  13-word question in a 12-word block spilled "road?" into the second block; (2) sizes belonged to the slots, so
  "if" took the hero size of "somebody" and "what" the little size of "if"; (3) rows were grouped in bottom-edge
  order, so "else" (inside the tall "somebody" line) became its own row, and a full-width line was judged centred.
  Plus the outline: `_contrast` decided word by word on the first frame each word shows, so a hand passing the lens
  at 0 s gave some words white outlines and not others.
- **Fix:** `auto.buildup_blocks` (stacked words of one shot split where the next word sits 1.5 lines below; adopts a
  word the build-up pass missed but the generic pass read in the same area), `_sentence_len` (a block takes the
  sentence ending nearest its size, within n/4), `_tier_sizes` (only where the template's own small words are all
  function words: a function word in a big slot gets the block's small size, a content word in a small slot the
  middle size), a row-merge pass and block-margin alignment in `_relayout`, and one outline decision per block on
  the median of the block's area (`contrast_group`, `render._contrast`). Clip choice: `text_bands` / `text_clash`
  (black words prefer footage that is light behind them; media samples now carry top/middle/bottom brightness,
  media cache v7).
- **Also:** motion matching was rank-only, so DfBga's calm landscape shots ranked "busiest" asked for the user's
  busiest handheld footage (whip pans at 0:12.6, 0:36.4). `_motion_levels(tpl, P)` caps the rank by where the
  original's absolute motion (grey levels/frame -> sample units) sits among the user's windows. Internal hard
  changes (one sample changing far beyond the window) cost more in `disruptions`.
- **Guard:** sabotage 23: the sentence stays in its block, function words smaller than the median content word,
  first line on the margin, one contrast group; controls with blocks / tiers / absolute motion disabled FAIL.

## 50. A reveal's subject has a type and a size: the user's matte must keep both
- **What happened:** ChatGPT review of the DboT auto-proof (2026-11-05 PM, 7/10, HIGH x3): at 17.77 s the original
  reveals a rock platform with two tiny hikers, the remake a huge jagged head; at 18.53 s a car-interior close-up
  flooded the band; 7.37 / 9.50 s people 4-6x the original's size. Root cause: the template already recorded the
  subject's kind per frame (`subject_kind`: person / object) and its silhouette, but the render traced the user's
  PERSON on every reveal and the planner asked for a person on every reveal, so object reveals got whoever was in
  the car, at whatever size.
- **Fix:** `layers.transition_kind` (one kind per transition, majority of frames). Planner: object reveals leave
  the person set and ask for no people (`auto._object_targets`, `no_people`), no person-box fit. Render
  (`segment.UserMatte`): an object reveal, or a person reveal whose traced person fails `segment.shape_gate`
  (box IoU < 0.2 with the original's subject, or in a layered reveal > 2.5x its area outside the band; decided
  once per transition), uses
  `segment.fit_shape`: the original's silhouette snapped to the user's own frame with GrabCut (sure core, maybe
  inside, maybe-background ring). It is the B plate seen through it, so nothing jumps at the cut.
  Tried and dropped: the area rule on plain cut-outs too. On Daxton's car close-ups the original's two-hiker
  silhouette (7.37 / 9.50 s) became an unreadable car-coloured hole; a real oversized person reads better.
- **Guard:** `autorun.subject_transitions` adds kind/mode, `type_fit` (an object reveal is never a traced person),
  `size_fit` (layered: traced person <= 3x the original's subject outside the band), `shape_fit` (shape matte IoU >= 0.6
  with the silhouette). Sabotage 24: his head on the rock reveal, a 3.3x close-up in a layered reveal, a shape matte shifted a third
  of the width, and the planner with every reveal forced to "person" each FAIL.
- **Also (run 22):** the full sabotage run caught check 22 regressing: once the object reveals stopped asking for a
  person, other picks moved and two shots replayed the hand-picked C0128 window, which was only a soft reuse
  penalty. A hand-picked / kept moment is now a hard reservation (`Planner.locked`, `RESERVED_OVERLAP` 3.0): other
  shots take it only as a last resort. Check 22 passes again; its control (reserve off) still replays it.

## 51. A PiP box can have a subject breaking out of it: that is a layered reveal, not a plain inset
- **What happened:** ChatGPT review of the DboT auto-proof (2026-11-05 PM, MED 11.60 s): in the original the
  next shot comes in as a box over the old one and its hooded man breaks out of the box (legs below it, hair
  above it); the remake drew a plain box. Root cause: the analysis fitted a rectangle to the matte on every frame
  (IoU >= 0.85 even with the breakout), so the transition never reached the subject split (`_subject_layers` ran
  only when >= 40 % of frames stayed raster). The breakout pixels (3 % of the frame) were thrown away. A second
  gap: `find_band` only knows full-width strips (mean row cover >= 0.8), so a 0.77-wide box was no band to it.
- **Fix:** `layers.breakout` / `breaks_out`: solid pieces (opening 1/48 of the width) of the next shot outside
  an inset's box, touching it, >= 1 % of the frame on >= 60 % of the frames -> the analysis runs the subject split
  with the box as the band (`split_transition(bands=...)`), typed "layered". Inside a measured box every pixel
  is the next shot, so a person standing in it with only 25 % outside is the next shot's person (`boxed` rule in
  `_person_layer`; found bands keep the old 30 % rule: DboT 18.53 s unchanged). `layers.find_box` (plateau
  coverage, >= 90 % filled, sharp sides) lets the independent measurement in `structure.py` see a box band.
  `python -m remake.refit templates/<id> --layers --write` migrates existing templates (it also keeps the
  timeline copy in sync).
- **Not a breakout:** DZ-In 4.3 s (split screen; the old shot's moving man leaves slivers that look like the next
  shot) hits on 5/12 frames and thin pieces only: stays an inset. All 8 templates' structure checks pass with
  every transition type matching the measurement.
- **Guard:** sabotage 25: DboT #8 layered/person and measured layered; the old template (82d3615, plain inset)
  FAILS the type check; DZ-In stays an inset, and a looser steadiness rule (40 %) flips it (FAIL).

## 52. A correct silhouette over the wrong content is still wrong: object reveals need object-like footage
- **Symptom (ChatGPT DboT 2026-11-06, 7/10, HIGH x2):** the rock reveal (17.77 s) showed a hand and a ticket, the tree
  reveal (15.63 s) a blue sleeve, although both used the original's silhouette (box match 0.78 / 1.0, all checks
  PASS). Root cause: the shot seen THROUGH the silhouette was a car-interior video (every video in `user_clips` is
  one); the planner's "no person here" only ranked windows, it never refused a close-up.
- **Fix (every template):** `auto.person_area` measures the best window's person share at the reveal; above
  `OBJECT_PERSON_MAX` (0.12) a scenery photo (`Planner.scenery_photo`, person share <= 0.12, measured once with the
  person model: `photo_person_area`) takes the shot with a slow push-in. DboT: 10.27 s band, 15.63 s tree,
  17.77 s rock now his bison meadow / mountain / rocky-slope photos (0.00-0.03 vs 0.78-1.00 for the windows).
- **Also:** `segment.UserMatte` skipped the size/place gate when the person turned up only from the 2nd frame of a
  reveal (mode "none" was not gated): 18.53 s traced a hand at box match 0.06. Gated now; a frame with no person in the
  gated branch stays the old shot (no second, ungated person-model run).
- **Not fixable in code:** 18.53 s needs a person centre-frame; no window (best IoU 0.02) or photo (0.04) has one.
- **Guard:** sabotage 26: object-reveal shots measure <= 0.12 person share (rule off: 0.78-1.00, FAILS); a person
  found only on a later frame, far off the original's subject, goes to the shape path.

## 53. A one-person reveal traces one person
- **Symptom (ChatGPT DboT 2026-11-06, 13.67 s MED):** a second, partial head rode along with the centred person.
- **Fix (every template):** `segment.keep_main` trims the user's traced people to the original subject's piece
  count (`segment.pieces`: DboT 7.37 s two hikers = 2, the other reveals 1), plus any piece at least half the size
  of the main one. Guard: sabotage 26 (synthetic: a separate back-seat head is dropped for a one-piece original,
  kept for a two-piece one).
- **Still open:** at 13.67 s on Daxton's C0128 the model MERGES the passenger's head into his mask through his raised
  hand (one piece at 15.2 s), so the head stays. Splitting merged people needs a per-person model, not a size rule.

## 54. Measure the subject where it will be SHOWN, and match the whole subject
- **Symptom (ChatGPT DboT 2026-11-06 AM, 7.5/10, HIGH x3):** 17.77 s a large shirtless man in the rock reveal; 15.63 s
  "a broad irregular shape, not tree-like"; 18.53 s huge hands in the band instead of a standing man. All self-checks PASSED.
- **Root causes (four, all general):**
  1. DboT is landscape. A portrait photo (DAX09268) was cropped to its middle third for the rock slot, and its small
     standing man (0.03 of the WHOLE photo, so "scenery") filled 70 % of the shown frame's height. Person share was
     measured on the photo, not on the view the slot shows.
  2. A layered reveal's stored `subject_box` is only the part breaking OUT of the band (18.53 s: y 0.86-1.0). The
     planner matched footage against that sliver, so no clip "fit" and the standing-person photo in the folder was
     never considered (my 11-06 claim "footage-limited, best photo 0.04" was wrong: that was un-reframed IoU vs the sliver).
  3. `segment.fit_shape` accepted a GrabCut result at IoU 0.6 with the template's silhouette. On a picture with nothing
     tree-like in it GrabCut follows the ridge line: the trunk vanished (IoU 0.76, accepted).
  4. The object-reveal footage rule only looked for people: a person-free, dark car-roof window took the bright tree shot.
- **Fix (every template):** `auto.view_box` / `crop_for`: person size measured in the crop, by area and height
  (`OBJECT_PERSON_H` 0.45). `layers.person_box` measures the whole original person per layered frame (made at analysis
  time; `python -m remake.refit templates/<id> --person-boxes --write` migrates old templates; only DboT has layered
  frames). `auto.reframe` zooms (<= 2.5x past the cover crop) and moves a photo so its person lands on that box, scored by
  box IoU x the share of the person in view (a head at the bottom edge is not a hiker). `auto.subject_photos` gives such a
  photo to a person reveal only when the best video window misses the subject (< 0.2), the photo reaches 0.4 and
  0.2 more, and the render's tracer finds a person in the reframed view (`traceable`); photos are paired with slots by
  `linear_sum_assignment`, each used once, with a penalty for another number of people than the original's subject.
  Reveal slots are planned before the others, plain photo slots last. `SNAP_KEEP_IOU` 0.9: a snapped silhouette may only
  refine edges. `OBJECT_LOOK_GAP` 40: an object reveal's window that much darker than the original's shot (slot `look`)
  takes a scenery photo.
- **Result on Daxton's clips:** 18.53 s DAX09268 (one man, from behind, centred; traced area 0.050 vs the original's 0.055,
  hand-off IoU 0.895); 9.50 s the photographer-with-backpack photo, cut out (box match 0.73); 15.63 s meadow photo through
  the tree's own shape (box match 1.0); 17.77 s mountain photo through the rock shape, no man.
- **Guard:** sabotage 27 (each piece with a sabotaged variant that FAILS).
- **Open:** 10.27 s band now gets a person-free car window (brightness close to the original's sunset band, so no gap):
  colour, not only brightness, should count. Needs Lab means per media sample.

## LESSON 55: an object reveal's footage must match the original shot's colour, not only its brightness; and a photo is not shown twice a few seconds apart
- **Symptom (own response to ChatGPT DboT 2026-11-06 AM, 10.27 s):** after LESSON 54 the sunset band of the layered reveal
  showed a grey car window with hands in it. The brightness rule (`OBJECT_LOOK_GAP`) passed it: the window (grey 94) was
  about as bright as the sunset (Lab L 98). Its colour was far off: Lab a/b 127/113 vs the sunset's 139/146 (distance 35).
- **Root cause:** media samples stored only grey brightness, so the planner could not see colour at all.
- **Fix (every template):** media cache v8 stores each sample's mean Lab (same scale as a slot's `look`). `auto.hue_gap`;
  an object reveal's window more than `OBJECT_HUE_GAP` (25) off in a/b takes a scenery photo, and `scenery_photo(look=)`
  prefers the photo nearest the original's colour (`HUE_WEIGHT` 0.01 per unit). Fixing that moved photos around and put
  DAX09418 at both 15.89 s and 18.02 s: `Planner.reuse_pen` now charges a photo's reuse twice when it was already shown
  within `NEAR_REUSE_S` (3 s); every photo pick passes its slot time.
- **Result on Daxton's clips:** 10.27 s band is his warm bison-field photo (DAX09571, a/b gap 12), not the car window.
  No photo repeats within 3 s. 17.77 s now gets the bison field through the rock shape (the mountain photo was shown
  1.4 s before): with 6 photos for this many photo/reveal slots something has to repeat; footage-limited trade-off.
- **Guard:** sabotage 28 (band is a scenery photo / colour rule off -> car window FAILS; no photo within 3 s / nearby-reuse
  cost off -> DAX09418 at 15.89 + 18.02 s FAILS).

## LESSON 56: a cut-out's person must match the original subject's SIZE, not only its box; reveals that lose their window to another reveal get the photo search again
- **Symptom (ChatGPT DboT 2026-11-06 AM, 13.67 s, open since LESSON 53):** the cut-out of Daxton's C0128 2.75 s was the
  front passenger, the back-seat passenger's head and the seats as one blob (traced area 0.77 vs the original's 0.33).
  `keep_main` cannot split it: it is ONE piece, and the front passenger looks down, so no face seeds a split.
- **Root cause:** the planner scored cut-out windows by person BOX IoU only. A flooded mask has a box like a real
  person's (0.55), so the window looked fine. Better windows existed (C0131 5.0 s: box 0.89, area 0.41).
- **Fix (every template):** media cache v9 stores each sample's confident person area (`parea`). `auto.subject_area`
  reads the original subject's area from the plain cut-out's middle silhouette (not layered: that is only the breakout);
  `best_window(subject_area=)` subtracts `AREA_W` (0.5) x (1 - `area_match`) (smaller/larger area ratio).
  Side effect found on the first render: the earlier reveal (7.37 s) now took the window that 9.50 s's photo check had
  probed, so 9.50 s kept a 0.15 box match and no photo. `plan` now re-runs once (`_plan(..., force)`) with every person
  reveal whose final window misses the subject (< `VIDEO_FIT_POOR`) eligible for a reframed photo.
- **Result on Daxton's clips:** 13.67 s traces C0133 16.75 s (area 0.44 vs 0.33, box 0.57; was 0.77 / 0.55);
  9.50 s keeps the reframed photographer photo (box 0.73); 7.37 s traced area 0.08 vs 0.12 (was 0.45 vs 0.12).
  11.60 s now draws the original's silhouette on a car shot (traced person 0.099 vs 0.035 failed the band gate);
  before it traced a hand. All car interiors: footage-limited either way.
- **Guard:** sabotage 29 (area term off -> flooded C0128 2.75 s FAILS; re-plan off -> 9.50 s box 0.15, no photo FAILS).
  Check 27's look-rule sabotage now turns all three object-footage rules off together (each has its own check).

## LESSON 57: a layered reveal's window must pass the render's own band gate, not only match the subject's box
- **Symptom (DboT 11.60 s on Daxton's clips, my own frame check of the 11-09 night render):** the subject breaking out of
  the band was the original's purple-hoodie silhouette cut out of a car interior: a person-shaped hole of seats.
- **Root cause:** two decisions disagreed. The planner picked C0129 1.5 s because its person BOX matched the original's
  (0.55); the render's `segment.shape_gate` then measured the traced person OUTSIDE the band (0.099 of the frame vs the
  original's 0.035, limit 2.5x) and fell back to the original's silhouette on the user's frame. The planner never saw that
  number (layered reveals have no `subject_area`: their silhouette is only the breakout), so no photo was searched.
- **Fix (every template):** `auto.band_gate(tpl, slot, fill, base)` replays the render's exact decision (the frames the fill
  plays there, `segment.subject` + `keep_main` + `shape_gate` with the band) on the planned fill. `plan` treats a failing
  layered person reveal as "no match" (re-plan with force 0.0), and `subject_photos` only offers photos that pass it.
  Prediction matches the render to 3 decimals (0.099 vs 0.035).
- **Result:** 11.60 s is his hiker photo DAX09309 (box 0.56), the man in the black jacket breaking out below the band,
  traced (area 0.068 vs 0.035, hand-off IoU 0.906). Side effect of the re-plan: 13.67 s now traces C0128 17.25 s, one
  centred driver (box 0.73, area 0.27 vs 0.33; was C0133's merged passenger 0.44), but the person model stops at his camo
  beanie, so the head is cut flat at the beanie's rim. Tried seeding the skull above the Haar face as (maybe-)person for
  GrabCut: the beanie is ~1.2 face heights tall and the same colour as the car roof, GrabCut still drops it, and a sure
  dome that tall would paint a fake helmet on bare heads. Dropped; footage-limited (dark caps, LESSON 46).
- **Guard:** sabotage 30 (gate replays the render on C0129 1.5 s -> rejected; planned 11.60 s fill passes; with `band_gate`
  off the plan takes C0129 again and the real gate FAILS it).

## LESSON 58: an object reveal shows the user's OWN object; the original's outline is only the fallback, smoothed when ragged
- **Symptom (DboT on Daxton's clips, my own frame check of the 11-09 late render, no review pending):** 15.63 s cut the
  original's tree crown (a leaf fringe, ragged 2.07) into his mountain photo: a scatter of dark blobs with pale specks
  over the previous shot. 17.77 s cut the original's rock outline through his bison photo: half a bison plus jagged
  grass edges. 10.27 s showed the original jumper's outline as a tan, field-filled cut-out above the band.
- **Root cause:** object reveals (LESSON 50) always took the original's silhouette snapped to the user's frame, and
  the snap falls back to the silhouette itself when the user's picture has no such object (LESSON 54). The incoming
  shot's own object, when it has one, was never looked for: the person model's other 19 classes went unused.
- **Fix (every template):** `persons.thing_mask` (DeepLab classes other than background and person: animals, vehicles,
  ...). `segment.UserMatte._object` decides once per object reveal: the original's object found in the user's frame
  (snap IoU >= SNAP_KEEP_IOU) -> "shape"; else `segment.own_object`, the user's own object traced on every frame
  (OBJECT_AREA 0.3-3x the original's; in a layered reveal only the breakout counts, at most 2.5x + 0.01 like a traced
  person) -> new mode "object"; else `segment.clean_shape`: the original's outline, smoothed only above RAGGED_CLEAN 1.6
  (kernel in step with the object's size; people/rocks 1.15-1.44 stay as they are). People are never an object
  reveal's object (his head in a car close-up as the rock: LESSON 50; check 24 caught it on the first try).
  Checks: `subject_layers` size_fit and hand-off for "object" mode (hand-off vs `thing_mask` on the frame after).
- **Result:** 17.77 s his bison arrives first over the hikers-on-rock shot, whole (0.93 of it inside the matte, was 0.29),
  hand-off IoU 0.895; 10.27 s the bison stands in the band and its legs break out over the previous shot (area 0.79x
  the jumper's breakout, hand-off 0.894); 15.63 s the tree outline, smoothed (ragged 1.36, IoU 0.93 with the original).
  First try had a fixed 2 % opening: it cut the jumper's legs off (shape IoU 0.58 FAIL) -> raggedness gate.
- **Limit:** 15.63 s is still a tree-shaped window onto a mountain photo; his folder has no second photo with a
  non-person object of the tree's size (0.49 of the frame). A planner bonus for photos with an own object is the
  next step if a folder has one.
- **Guard:** sabotage 31 (bison inside the matte 0.93 vs 0.29 with `own_object` off; tree smoothed 1.36 vs 2.07 with
  RAGGED_CLEAN off; jumper's legs kept IoU 1.00).

## LESSON 59: an object is a figure in the frame, not the surroundings; the planner prefers photos with their own object
- **Symptom (my own check of LESSON 58's open limit, no review pending):** surveying `thing_mask` on Daxton's car
  clips (one frame a second, RGB as the render feeds it) found confident "objects" (>= 0.75) that are the space the
  camera is in: the cabin as "aeroplane" (C0129 frame 118, 0.43 of the frame), his hands holding the lottery ticket
  as "dining table" (C0131 frame 767, 0.47), more on C0128/C0129. Any of them would have been traced as an object
  reveal's own object and checked as its hand-off. And the planner picked an object reveal's scenery photo without
  asking whether the render would find an object in it (17.77 s: DAX09418, no object, scored 0.903 vs the bison 0.877
  before reuse costs).
- **Root cause:** `thing_mask` kept every large confident component, including ones the frame cuts on two or more
  sides (a corner of the scene, the walls around the camera). The planner had no replay of the render's object
  decision (the gap LESSON 57 closed for layered person reveals).
- **Fix (every template):** `persons.frame_edges`; `thing_mask` drops components touching >= 2 frame edges (the bison
  touches 0; an object cut by one edge, legs in grass, stays). `auto.object_gate` replays `UserMatte._object` on a
  photo as the slot shows it ("shape" / "object" / "clean"); `scenery_photo(own=...)` adds OWN_OBJECT_BONUS 0.3 for
  "object"/"shape", less than one reuse (0.5) so his bison is never shown a third time within 3 s.
- **Result:** DboT on Daxton's folder unchanged (same fills in every slot, 13/13 self-checks): the bison already wins
  10.27 and 17.77 s through reuse costs, and at 15.63 s it is too small for the tree (gate "clean"), so the tree window
  stays, footage-limited. Regress DboT PASS (cuts 0 fr, SSIM 0.988, audio 0 ms).
- **Mistake on the way:** my first survey read frames with cv2.imread (BGR) and blamed a scree slope on DAX09309; in
  RGB the model sees nothing there. Feed the model RGB in every probe, as the render does.
- **Guard:** sabotage 32 (cabin and hands+ticket rejected, 0.42/0.47 without the edge rule; slot 15 picks the bison
  only with the bonus, DAX09418 without, and not when the bison was shown 1 s earlier).

## LESSON 60: phone media is upright only after its rotation flag; a check must look at the size the tracer used
- **Symptom:** run on `/workspace/rc-examples/media` (the folder the brief names), not the hand-rotated `user_clips`
  copies. 13 of Daxton's 27 camera photos (`DAX*.JPG`) carry EXIF orientation 6/8 and phones store portrait video
  landscape with a display-rotation flag. A synthetic rotated clip decoded through `frames.read_frames` came out as
  scrambled stripes; the planner looked at photos upright (`exif_transpose` in media/auto) but `render.Source` drew
  them as stored, sideways, with a crop measured on the upright view. At HEAD the 18.53 s layered reveal on that folder
  fell back to the original's shape (sideways DAX09268 had no traceable man); now his standing man is traced (0.889).
- **Root cause:** `frames.probe` reported the coded size while ffmpeg decodes upright, so rawvideo rows were cut at the
  wrong width; `media._sample_video` patched this locally with its own `_rotation`, which hid the bug from every other
  reader. Photos: one `Image.open` without `exif_transpose` in the render (and in `cards`).
- **Fix (every template):** `frames.rotation(stream)`; `probe` returns the displayed size (all readers fixed at once;
  media's private swap removed). `render.Source` and `cards` transpose EXIF.
- **Second fix, a check that failed a good matte:** `cutouts_trace_person` re-ran the person model on a 240 px thumbnail
  of the matte frame. There it missed the driver's dark sleeve the 540 px tracer had found (DboT 7.37 s: IoU 0.43 FAIL
  on a clean cut-out) and found nobody at all in #6 / #10, which were then silently skipped. `segment._sample` keeps the
  sample at the tracer's width (2 * SW): #4 0.72, all five cut-outs now measured; report.md lists every IoU.
- **Guard:** sabotage 33 (rotated clip and EXIF photo through `render.Source` match ffmpeg's / PIL's upright decode,
  error 0.0 / 0.4; with rotation ignored 51 / 63: FAIL). Proof: `auto-proof/DboTvwWBLWT_rc_examples/`.

## LESSON 61: the one command must refuse a Python it cannot run on, not crash in it
- **Symptom (run 31):** `tests/test_sabotage.py` under the pinned `/workspace/venv-rc16` died with a segfault (exit 139);
  `auto` there had no face finder ("no face detector in this OpenCV (5.0.0)"). That venv carries opencv-python-headless
  5.0 (pulled in by rapidocr). Earlier runs had silently used `phase-16-cloud-1/.venv` (OpenCV 4.14), so it went unseen.
- **Root cause:** only `setup_env.sh` knew OpenCV 5 is unusable; `reelcopier16.py` ran under whatever Python started it.
- **Fix (every command, UI server too):** `reelcopier16._usable_env()` (numpy/scipy/Pillow + OpenCV 4 with
  CascadeClassifier); when it fails, the CLI runs `setup_env.sh` (reuses the caller's Python if it passes the full
  check, else makes/repairs `.venv`) and re-execs itself there (`RC_REEXEC` stops loops). `venv-rc16 python
  reelcopier16.py auto DfBga-4xuEQ /workspace/rc-examples/media ...`: 12/12 self-checks PASS in 4.5 min.
- **Guard:** sabotage 34 (OpenCV 4 accepted, a fake OpenCV 5 refused; an import-only check accepts it: FAIL).

## LESSON 62: a reframed person must span the original's height, and the planner's gate must replay every frame
- **Symptom (ChatGPT DboT 2026-11-06 AM, 11.60 s MED, still open):** the breakout "protrudes below rather than above".
  His hiker photo DAX09309 was shown at its plain crop: head at 0.44 of the frame, mid-band, while the original's
  purple-hoodie man spans 0.22-1.0 and his head reaches the band's top.
- **Root cause 1:** `auto.reframe` ranked crops by box IoU alone. A torso shot from behind is wider than a standing
  man (box 0.32 x 0.56 vs 0.23 x 0.78), so zooming it to the original's height cost width IoU (0.56 plain vs 0.55
  zoomed) and the plain crop won.
- **Root cause 2 (found by the first fix):** the planner's `band_gate` replayed only the render's first-frame decision
  (2.5 x the original's breakout + 0.01), but the render check holds every reveal frame to 3 x, and the original's
  breakout shrinks as the band closes (0.035 -> 0.029). A zoomed crop passed the planner and failed the check
  (3.2 x on frame 284).
- **Fix (every template with person reveals):** `auto.reframes` ranks crops by box IoU x sqrt(height-span IoU);
  `subject_photos` tries the ranked crops (REFRAME_TRIES 6, plus the best-box-IoU crop last so no photo is lost)
  until the tracer and band gate accept one. `band_gate` also replays the check's per-frame rule; both use
  `segment.LAYERED_AREA_MAX`. Other reveals' top crops are unchanged (checked for every slot x person photo).
- **Result:** 11.60 s zoom 1.13, head 0.37 (was 0.44), breaks out left and below the band like the original; breakout
  silhouette box IoU 0.40 (was 0.25). DboT auto 13/13 on user_clips and rc-examples; regress PASS.
- **Also:** sabotage checks 19/20 used frame 300 of the auto-proof reel as fixture content (itself a panes composite
  over slot 9), so this planner change moved them (edge contrast 1.53 -> 1.12, already marginal). They now use fixed
  clip files (C0133 16.1 s, DAX09418): 6.80 vs 0.71. Don't build a check's fixture from a render the planner changes.
- **Guard:** sabotage 35 (top crop lifts the head 0.44 -> 0.24, box IoU alone keeps 0.44: FAIL; a stand-in person
  2.73 x on the first frame is rejected at 3.2 x on frame 284, first frame only accepts it: FAIL).

## LESSON 63: a hook is judged on the final file's first frame, and its check must look for what was drawn
- **What happened:** with both a word hook and a video hook, the line went on the reel body, and the body now starts
  after the 2.8 s video hook, so the "first frame" line showed up at 2.8 s. The first draw-check measured edges in
  the hook's box; over De_Aq's inset photos the frame after the hook had as many edges as the words, so a drawn
  hook FAILED.
- **Fix:** the line goes on whatever is first in the final file (the video hook when there is one; its own render
  checks it). Hook lines always get a solid black outline (they must read over sky and dark cabins alike), and the
  check looks for that look: near-white pixels with near-black right next to them, on vs 2 frames after the hook.
  De_Aq 0.096 vs 0.001, DboT 0.218 vs 0.000.
- **Guard:** `tests/test_hooks.py` (28): a missing hook, a hook left on screen past its end, 13 words in 1.7 s, and a
  caption under a forced top hook all FAIL.

## LESSON 64: the env guard belongs to every entry point that loads cv2, not only the CLI
- **Symptom (run 163/164):** `/workspace/venv-rc16/bin/python tests/test_simple_page.py` segfaulted (exit 139) after the
  OpenCV-5 face-detector note; `regress.py` needed `.venv/bin/python` by hand (CLOUD_LOG run 31).
- **Root cause:** LESSON 61's re-exec lived inside `reelcopier16.py` under `__main__`, so only `python reelcopier16.py`
  got it; tests and `regress.py` import `remake` (which loads cv2) under whatever Python started them.
- **Fix:** `envguard.py` (`usable_env`, `reexec_if_needed(__file__)` re-runs the calling script under setup_env.sh's
  Python); called by the CLI, `regress.py` and each test that loads cv2, before that import. Tests that never load cv2
  keep the caller's Python: re-execing `test_editing_skills.py` into `.venv` (no playwright) dropped it from 57/57 to
  38/39, so the guard is placed only where cv2 is really loaded. Under venv-rc16: sabotage 121/121, simple page 15/15,
  editing skills 57/57, hooks 28/28, trim/retrim/http/browser-preview pass, regress DboT PASS.
- **Guard:** sabotage 36: for each test, the CLI and `regress.py`, the first import that loads cv2 (checked in a
  subprocess, not by name) must come after `envguard.reexec_if_needed`; test_simple_page with the guard removed: FAIL.
