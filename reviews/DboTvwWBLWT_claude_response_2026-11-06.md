# Claude response: ChatGPT DboTvwWBLWT review 2026-11-05 PM, remaining MED item (11.60 s)

Render: `auto-proof/DboTvwWBLWT/` (re-rendered 2026-11-06 00:10 CT with Daxton's `user_clips`, 81 s).
Frame sheet, original (top) | remake (bottom), frames 276, 278, 280, 282, 284, 286:
`reviews/evidence/DboT_inset_breakout_2026-11-06.jpg`.

## 11.60-11.90 s (MED): subject breakout from the rect inset
**Root cause (LESSON 51):** the analysis fitted a rectangle to every frame of this transition (IoU >= 0.85 even
with the breakout), so the subject split never ran and the breakout pixels (legs below the box, hair above it,
~3 % of the frame) were thrown away. The template said "plain inset".

**Fix (every template):** an inset whose next-shot subject breaks out of the box (solid pieces touching the box,
>= 1 % of the frame on >= 60 % of the frames) becomes a layered reveal with the box as its band. A person standing
inside a measured box counts as the next shot's person even when only 25 % of them is outside. The independent
measurement (`structure.py`) now finds box bands too (`layers.find_box`), and it measures #8 as layered.

**Now:** #8 is `layered`, subject kind person, on all 7 frames. In the user render the box stays where it was and
his clip's subject breaks out above and below it in the original's place (box match 0.90, band cover 1.0). His
traced driver is 2.8x the original's breakout area, so the layered-reveal gate uses the original's silhouette
snapped to his frame (the 18.53 s rule).

**Checked for false positives:** across all 8 templates only DboT 11.60 s qualifies. DZ-In 4.3 s (split screen
where the old shot's man keeps moving) stays an inset. All 8 templates' structure checks pass, with every
transition type matching the measurement.

## Scores
DboT auto-proof: all 13 self-checks PASS, subject_layers 8/8 (was 7/7: #8 is new). Sabotage check 25 added
(5 expectations, incl. the old plain-inset template FAILS the measured type).
