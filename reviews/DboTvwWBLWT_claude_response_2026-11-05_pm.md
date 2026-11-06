# Claude response: ChatGPT DboTvwWBLWT review 2026-11-05 PM (7/10)

Render: `auto-proof/DboTvwWBLWT/` (re-rendered 2026-11-05 ~21:50 CT, Daxton's `user_clips`). Frame sheet, original | remake
at frames 179, 230, 248, 330, 378, 428, 446, 448: `reviews/evidence/DboT_transitions_2026-11-05_pm.jpg`.

## Root cause (LESSON 50)
The template already knew each reveal's subject TYPE per frame (`subject_kind`: person / object) and its silhouette,
but the render traced the user's PERSON on every reveal, and the planner asked for a person on every reveal. The
rock (17.77 s), the tree (15.63 s) and the object breakout under the 10.27 s band got whoever was in the car.

## Fix (every template)
- `layers.transition_kind`: one kind per transition (majority of frames). DboT: #7 (10.27 s), #13 (15.63 s), #15
  (17.77 s) are object reveals; #4, #6, #10, #16 person reveals.
- Planner: object reveals ask for scenery with no person (`auto._object_targets`), no person-box fit.
- Render (`segment.UserMatte`): an object reveal uses `segment.fit_shape`: the original's silhouette snapped to the
  user's own frame with GrabCut (the original's size and place, the user's edges, the B plate seen through it so
  nothing jumps). A person reveal uses the traced person unless `shape_gate` fails: person box IoU < 0.2 with the
  original's subject (the hand case), or in a layered reveal the person covers > 2.5x the original's subject
  outside the band (the 18.53 s flood).
- New self-checks in `subject_layers`: `type_fit` (an object reveal is never a traced person), `size_fit` (layered:
  <= 3x), `shape_fit` (shape matte IoU >= 0.6 with the silhouette). Sabotage 24 (11 expectations): his head on the
  rock reveal, a 3.3x close-up in a layered reveal, a shape matte shifted a third of the width, and the planner
  forced to "person" each FAIL.

## Per item
| item | now |
|---|---|
| 17.77 s HIGH | object reveal: his photo of two hikers standing on a rock against the sky, in the original's rock silhouette (box match 0.82). No traced head, so the jagged head edge is gone with it. |
| 18.53 s HIGH | his person covered 0.207 of the frame outside the band vs the original's 0.055 (3.8x), so the original's breakout shape is used: band 1.0 on 6/6 frames, box match 0.98. The band stays a distinct strip. |
| 13.67 s HIGH | centred torso traced (box IoU 0.69 with the original's subject, hand-off IoU 0.86), not the hand at the edge. |
| 15.63 s MED | object reveal: the original's tree shape over his outdoor photo (box match 1.0), not the hand/pillow. |
| 10.27 s MED | object breakout under the band in the original's shape (box match 0.98), band 1.0. |
| 9.50 s MED | his person's box missed the original's (IoU 0.12) -> original's silhouette on his shot (box match 0.79). |
| 7.37 s MED | rebuttal below: real traced person kept (hand-off IoU 0.93), oversized (0.438 vs 0.115 of the frame). |
| 11.60 s MED | not changed this round (a rect inset, not a subject transition in the template); next. |

## Rebuttal: 7.37 s size
Tried: use the original's two-hiker silhouette whenever his person is > 2.5x the original's. On his car close-ups
it became an unreadable car-coloured hole in the shape of two people (frame 179 of the first render this round).
A real person, even oversized, reads as the effect; the hole read as a glitch. Every video clip in `user_clips` is
a car interior; his outdoor shots are photos, which go to the photo slots. With wide video shots in the folder the
planner picks them (the person-box match is in the score).

## Scores
DboT auto-proof: all self-checks PASS, subject_layers 7/7 (box match with the original's subject 0.39-1.0, mean 0.80).
Sabotage suite 79 expectations (new check 24); all hold after the check 22 fix (see CLOUD_LOG run 22).
