# FEEDBACK_DABO2 — Daxton, Nov 3 2026 (TOP PRIORITY)
Target: DboTvwWBLWT remake (render at cloud-2 2fd5d45, auto-proof/DboTvwWBLWT; compare.mp4 + frames/strip*.jpg).

Daxton verbatim: "it needs to perform the transitions between clips where it outlines the person in the next frame better. it tried to do that on the last section of the edit with someone. also with the three pane fix check, it did fix that, but now we need those 3 panes to be formatted the same as the ones in the copied edit"

## (a) Person cut-out transitions
Where the original outlines or cuts out the person from the INCOMING clip and reveals them over the current clip, the remake must trace a REAL subject mask that follows the person's actual silhouette, frame by frame, with clean edges. No ovals or invented shapes. Match the original's outline/stroke (color, width, glow), timing, and reveal motion.
- Last section: ~13.67 s should be a subject cut-out, not an oval (ChatGPT flagged this too). ~17.73 s has an unwanted oval; remove it or replace it with what the original does.
- Measure the original's frames at those times BEFORE changing anything.

## (b) Three panes (~12.3–12.9 s in compare.mp4)
Count and timing are now right. Each pane must be FORMATTED like the original: size, aspect, tilt angle, position, spacing/stagger, crop/framing of the clip inside, border/stroke, shadow, corner shape, and per-pane animate-in. Measure all of these from the original's frames. Keep the full-frame expand on the beat drop.

## (c) Fix generally (per FIX_GENERALLY.md)
- Improve detection and render in general, so future copies get both of these right.
- Add permanent checks: mask IoU against the original's subject outline (cut-out transitions), and pane geometry error (size/angle/position/spacing/border). Each check needs a sabotage test proving it fails on a bad render.
- Record the lessons in LESSONS.md.
- Re-render DboT, and confirm ALL other targets still pass.
