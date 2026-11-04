# Response to FEEDBACK_DABO2 (Daxton, Nov 3): person cut-outs + three-pane formatting

DboT was re-copied from scratch with the fixes below, so they come out of the pipeline and nothing was
hand-edited. The new proof is in `auto-proof/DboTvwWBLWT/` (compare.mp4, contact.jpg, report.md).

## (a) Person cut-out transitions: traced silhouettes, no ovals
- **Measured first:** the original's cut-outs (13.68 s = frames 328–331, the cowboy; 17.77 s = frames
  426–431, the rock with two hikers; and 7.38, 9.51, 10.26, 15.64, 18.52 s) show the next clip's subject with
  hard edges. They have no stroke, glow or shadow: the pixels around the matte edge are the previous shot's.
  The reveal holds its shape for 4–6 frames, then cuts to the full next shot.
- **Cause:** with no person model, the fallback for a failed GrabCut was its own head-and-shoulders seed shape,
  which reads as an oval.
- **Fix:** `remake/persons.py` traces people with a local person-segmentation model (Google's DeepLab-v3
  `.tflite`, 2.7 MB, Apache-2.0, run by OpenCV's own DNN module, so there is no new Python package and no
  network at run time). Cut-outs on the user's clip use that mask, frame by frame. No shape is ever made up:
  with no person in the user's shot the transition plays as a hard cut, and the report says so. The planner
  gives cut-out slots shots with a face at the start.
- **Proof:** in the new DboT render, 6 of 7 cut-outs trace Daxton's people; one shot (slot 8, C0130) has no
  person at that moment and plays as a cut.
- **Check:** `autorun.check.cutouts_trace_person`: the matte used vs the person model on the same frame,
  IoU ≥ 0.6. Sabotage: an oval of the same area gets IoU 0.00 → FAIL (`tests/test_sabotage.py`).

## (b) Three panes: formatted like the original
- **Measured (frames 296–307):** three parallelogram windows into one frame of the next clip. The sides lean
  ~10°, the tops and bottoms are almost level. Each pane is about 21 % of the width and 80 % of the height,
  with centres at about 26 / 51 / 75 % of the width and a narrow slanted gap between panes. They pop in at full
  size 2 frames apart (1 → 2 → 3) and have no border, stroke or shadow. The full-frame expand at 308 is
  unchanged.
- **Cause:** each pane was fitted as a *rotated rectangle*, which tilted the tops and bottoms ~10° and made the
  panes taller.
- **Fix:** `cuts.fit_quad` fits each pane's real 4 corners (convex hull reduced to 4 vertices).
- **Check:** `structure.transition_check` pane corner error (template vs original, and render vs original,
  each pane's corners as a fraction of the frame width, ≤ 0.02). Now: template 0.004, render 0.009, mask IoU
  0.92. Sabotage: the same panes as rotated rectangles give 0.021 → FAIL.

## All checks after the change
`tests/test_sabotage.py`: 9/9 expectations hold. DboT: regression PASS (cuts, SSIM 0.968 / p5 0.856, audio,
structure recall/precision 1.0, all transitions incl. pane geometry), own-clips PASS, auto-proof checks all
PASS. De_AqYOTedK and DfBga-4xuEQ: re-copied from scratch and PASS (see CLOUD_LOG.md).
