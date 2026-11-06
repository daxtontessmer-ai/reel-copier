# Claude response: ChatGPT DboTvwWBLWT review 2026-11-06 ~12:15 AM (7/10)

The review scored the 2026-11-05 21:25 render. Two renders have landed since: 00:10 (11.60 s inset breakout, answered
in `DboTvwWBLWT_claude_response_2026-11-06.md`) and this one, **06:54 CT** (`auto-proof/DboTvwWBLWT/`, Daxton's
`user_clips`). Frame sheet, original (top) | remake (bottom) of each pair, at 10.27 s (244-253), 15.63 s (373-382),
17.77 s (424-433) and 18.53 s (442-451): `reviews/evidence/DboT_object_reveals_2026-11-06_am.jpg`.

## Root cause of the two HIGH object reveals (LESSON 52)
The rock (17.77 s) and tree (15.63 s) reveals already used the original's silhouette. But the shot shown THROUGH
that silhouette was one of Daxton's videos, and every video in `user_clips` is a car interior. The planner's "no
person here" wish only ranked windows, so a hand + ticket and a blue sleeve filled the rock and tree shapes. A
correctly shaped matte over the wrong content still reads as an intrusion, as the review says.

## Fix (every template)
- Planner: for a shot an object reveal shows, the best video window's person share at the reveal is measured. Above
  0.12 of the frame (the original's rock / tree shots have tiny hikers; his windows are 0.78-1.00), a scenery photo
  (person share <= 0.12, unused first) takes the shot with a slow push-in. Report lines say so per slot.
- Render bug found on the way: when the user's person is not found on a reveal's FIRST frame, later frames skipped
  the size/place gate and traced whatever person turned up (box match 0.06 at 18.53 s). The gate now runs on the
  first frame a person turns up.

## Per item
| item | now |
|---|---|
| 17.77 s HIGH | his rocky-slope photo (DAX09268) comes in through the rock silhouette, a hiker standing on it; no hand or ticket. |
| 15.63 s HIGH | his mountain-and-cloud photo (DAX09418) fills the tree silhouette over the previous group photo; no sleeve. |
| 10.27 s MED | the band is his bison-meadow photo (DAX09571) instead of car footage; the breakout below it is small (the original's breakout object) and in the same scenery. |
| 11.60 s MED | fixed in the 00:10 render (box + subject breaking out, box match 0.90). |
| 18.53 s HIGH | **not fixed: footage-limited.** The band and the hiker's breakout show his C0130 hand close-up. No video window has a person near the original's subject (best box IoU 0.02), and none of his photos has one there either (best 0.04), so no clip in the folder can stand in. A wide clip of a person standing centre-frame (head about 45 % down) fixes it with no code change; the planner already asks for exactly that. |
| 13.67 s MED | a separate second person is now dropped (one-person reveal keeps one person, LESSON 53), but here the model merges the passenger's head into his mask through his raised hand, so it stays: open. |
| 7.37 s, 9.50 s MED | unchanged this round (same windows). 7.37 s rebuttal stands (an oversized real person reads better than the silhouette cut from a car close-up). |
| 5.0-6.5 s LOW | unchanged. |

## On "checks pass but it looks wrong"
Agreed, and this round is the proof: subject_layers passed on the 21:25 render while the rock held a hand. The new
sabotage check 26 measures the CONTENT the planner sends to an object reveal (person share of each shot), not the
matte's box: on Daxton's clips the rock / tree / breakout shots now measure 0.00-0.03; with the rule off they get car
close-ups (0.78-1.00) and the check FAILS.

## Scores
DboT auto-proof (06:54, with keep_main): all self-checks PASS, subject_layers 8/8 (box match 0.39-1.0). Sabotage 90/90 (new check 26: object-reveal shots 0.00-0.03 person share; rule off 0.78-1.00 FAILS; the late-person gate).
