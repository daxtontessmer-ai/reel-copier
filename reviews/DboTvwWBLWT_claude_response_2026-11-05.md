# Response: DboTvwWBLWT subject transitions (ChatGPT review + Daxton PRIORITIES_NOV5 #1), Nov 5 2026

Items: layered reveals missing at 10.27, 13.67, 18.53 s; people / rock cut-outs the wrong size and shape at
7.37, 9.50, 17.77 s. DboT was re-copied from scratch with the fixes below (nothing hand-edited), then rendered
with `user_clips` (`auto-proof/DboTvwWBLWT/`: reel.mp4, compare.mp4, report.md) and with the original footage
(`regress.py`). Side by side at each moment: `reviews/evidence/DboT_subject_transitions_2026-11-05.jpg`.

## What the original does (measured on its frames before changing anything)
| time | frames | what it is |
|---|---|---|
| 7.37 s | 177-182 | the next shot's two people, hard-edged, over the mountain shot, in the place they have in their own shot; the mountain shot keeps zooming under them; cut at 183 with the people unmoved |
| 9.50 s | 228-232 | the next shot's hiker over the sunset shot, in front of that shot's two men |
| 10.27 s | 246-251 | **two layers**: a horizontal band of the sunset shot (y 0.31-0.69) that grows, and its person breaking out of it (legs below the band) |
| 13.67 s | 328-331 | the next shot's cowboy (hat to torso) over the horses |
| 17.77 s | 426-431 | the next shot's rock with two hikers on it (an object, not a person) |
| 18.53 s | 444-449 | **two layers**: a band of the pink-sky shot (y 0.33-0.67, then 0.16-0.85) and the hooded man breaking out below it |

No outline: rings 1-14 px outside every subject edge match the old shot (`layers.stroke_of` finds none), so no
stroke is drawn. The hand-off is the point of the effect: the subject does not move at the cut.

## Fixes (pipeline, every template)
1. **Layers** (`remake/layers.py`, LESSON 40): each silhouette transition is split per frame into a band (straight
   strip with straight inner edges) and a subject (people traced by the person model and kept only where they are
   unlike the old shot; objects from the cleaned matte). 10.27 and 18.53 s are now type `layered` (2 layers per
   frame); the rest `cutout`. The mirror case (`carry`: the OLD shot's subject kept over the new one) is rendered
   too; no target has one (checked every cut of every target), so nothing is typed carry.
2. **Render** (LESSON 41): on the user's clips the band comes from the template's geometry and the subject is the
   user's person, solid (no see-through ghost: 13.67 s was a half-transparent hand), drawn where it is in its own
   shot so the hand-off has no jump.
3. **Planner**: cut-out slots pick the clip moment whose person box matches the original's subject box over the
   whole transition (person box on every clip sample; the subject frames come from just before the slot's window).
   9.50 s had the subject on 1 of 5 frames (the person walked in): now 5 of 5.
4. **Plates** (LESSON 42): both shots keep playing through a matte transition. Original-footage render: SSIM mean
   0.968 -> 0.988, p5 0.856 -> 0.956, the extra cut at 184 gone.
5. **Measure** (LESSON 43): the structure check follows the old shot's camera move, so a zooming old shot is not
   read as the next one.

## Per item, after
| item | before | now |
|---|---|---|
| 10.27 s layered | drawn as a lone subject, no band (frames 246-250 showed the old shot only) | band + subject on 6/6 frames, band cover 1.0, hand-off IoU 0.82 |
| 13.67 s | a half-transparent hand | solid traced subject 4/4 frames, inside-subject soft share 0.016 -> 0, hand-off IoU 0.73 |
| 18.53 s layered | not drawn (hard cut) | band + subject 6/6 frames, band cover 1.0, hand-off IoU 0.92 |
| 7.37 s | soft blob incl. seat and ticket | solid traced person 6/6 frames, hand-off IoU 0.95 |
| 9.50 s | soft blob | solid traced person 5/5 frames, hand-off IoU 0.59 |
| 17.77 s | soft blob | solid traced person 6/6 frames, hand-off IoU 0.80 |

Template vs original (structure check, independent measure): #4 IoU 0.63, #6 0.62, #7 layered vs layered 0.90,
#10 0.94, #13 0.92, #15 0.88, #16 layered vs layered 0.85; original-footage render vs original 0.98-0.998 on
every transition.

## Rebuttal: size (7.37, 9.50, 17.77 s)
The shapes are now the user's real subjects with clean edges, but they are bigger than the original's because
all six video clips in `user_clips` are car-interior close-ups (`reviews/evidence/user_clips_contact_2026-11-04.jpg`):
no moment has a person as small as the original's wide shots. Best available box match (IoU of the person box with
the original's subject box): 0.40, 0.27, 0.43. Shrinking the subject to the original's size would make it jump at
the cut, which is the opposite of the smooth hand-off Daxton asked for (PRIORITIES_NOV5 #1), so the render keeps
the subject in place and the planner picks the closest-sized moment. With wide shots in the folder the planner
picks them by itself (the box match is part of the score).

## Permanent checks (all targets)
- `structure.transition_check`: `layered` measured independently; type must match. Sabotage 16: the old template
  (cut-outs at #7, #16) FAILS. Sabotage 17: without the straight-edge test, the tree cut-out at 15.64 s is called
  a band.
- auto report `subject_layers` (`autorun.subject_transitions`): solid subject, band on every frame of a layered
  reveal, subject on >= half the frames, hand-off IoU >= 0.5. Sabotage 18: a see-through subject, a missing band,
  a one-frame flash and a subject shifted a third of the width each FAIL.
- `tests/test_sabotage.py`: 51/51.

## Addendum (run 18): cut-out edges
Frame check of the auto-proof at 17.77 s showed the traced person's head top as a notched, see-through "crown"
(the person model half-caught a black cap in a dark car). The user's subject is now snapped to the frame's own
edges (`segment.refine`, LESSON 46): edge soft share 0.0 on all 7 transitions, notches gone; outline raggedness on
C0128 16.95-17.45 s 1.21/1.39/1.23/1.19 -> 1.16/1.17/1.16/1.13. Re-rendered `auto-proof/DboTvwWBLWT/`.
15.63 s: the tree reveal is transition #13 (frames 375-381, cut-out, box match 1.0 with the original), not a missing
cut; it is drawn on 5 of its 6 frames in the current proof.
