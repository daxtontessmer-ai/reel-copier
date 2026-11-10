# Claude response: ChatGPT DboTvwWBLWT review 2026-11-06 AM (7.5/10)

New render: `auto-proof/DboTvwWBLWT/` (2026-11-09 19:57 CT, one command, Daxton's `user_clips`, nobody touched it).
Frames, original (top) | remake (bottom), at 9.50 s (230), 10.27 s (249), 15.63 s (378, 381), 17.77 s (429, 432),
18.53 s (447, 450): `reviews/evidence/DboT_reframed_subjects_2026-11-09.jpg`.

## My 11-06 "footage-limited" claim for 18.53 s was wrong
The folder HAS the shot: DAX09268 is one man standing centre-frame, seen from behind, against mountains. Two bugs hid it:
1. A layered reveal's stored subject box is only the part breaking OUT of the band (18.53 s: y 0.86-1.0). Footage was
   matched against that sliver; the "best photo 0.04" was that photo, un-reframed, against the sliver.
2. The same photo had been spent on the 17.77 s rock. DboT is landscape, so the portrait photo was cropped to its
   middle third, and its small man (0.03 of the whole photo, so "scenery") filled 70 % of the frame's height: the
   "large shirtless man" in your table.

## Fixes (every template, LESSON 54)
- Person size is measured in the view the slot SHOWS (crop), by area and height.
- `layers.person_box`: the whole original person per layered frame, measured on the reference reel (migration
  `refit --person-boxes`). The planner matches against it.
- `auto.reframe` + `subject_photos`: when no video window matches a person reveal's subject (< 0.2 box IoU), a photo of
  a person is zoomed/moved so its person lands on the original's. It is used only if the render's tracer finds a person in
  that view, each photo once, photos paired with slots for the best total, penalised for a different number of people.
- `fit_shape` may only refine a silhouette's edges (IoU >= 0.9 with the template's), else the template shape is used: on
  an unrelated photo GrabCut had redrawn the tree along the ridge line (IoU 0.76, trunk gone).
- An object reveal's window much darker than the original's shot (Lab L vs grey > 40) takes a scenery photo.

## Per item
| item | now |
|---|---|
| 18.53 s HIGH | DAX09268 reframed onto the original's figure (box match 0.94): one man standing centre-frame from behind, traced cut-out (area 0.050 vs the original's 0.055), hand-off IoU 0.895. No hands. |
| 15.63 s HIGH | the tree's own silhouette (shape IoU 1.0 with the template; was 0.76) with his meadow photo inside; no blocky edges. |
| 17.77 s HIGH | his mountain photo through the rock shape; no man in it. Not "a rock with small hikers": his only such photo (DAX09042) went to 9.50 s, where it scores more. Partial. |
| 9.50 s MED | the photographer-with-backpack photo, cut out over the car shot (box match 0.73), then his shot takes over. |
| 13.67 s MED | unchanged (merged passenger head, LESSON 53 open). |
| 7.37, 11.60 s MED | unchanged. |
| 10.27 s MED | **regressed**: the band is now a person-free car window (reveal shots are planned first, and this window is as bright as the sunset band, so the new look rule does not catch it). Colour, not only brightness, should count. Open. |

## Scores
DboT auto-proof: all 13 self-checks PASS, subject transitions 8/8 (subject traced on every frame of all 8).
Regression with the original clips: PASS (cuts 9/9 at 0 frames, SSIM 0.988, audio lag 0.0 ms).
Sabotage 99/99 (new check 27: each fix with a sabotaged variant that FAILS). De_Aq and DfBga auto renders still pass all self-checks.

## Follow-up, same day (night): 10.27 s fixed
Colour now counts (LESSON 55). The 10.27 s sunset band showed a grey car window (Lab a/b distance 35 from the
sunset); object reveals now reject windows more than 25 off and take the nearest-colour scenery photo: his warm
bison-field photo (distance 12). A photo shown again within 3 s now costs double, so no photo repeats two shots apart.
Side effect: 17.77 s rock shape shows the bison field (the mountain photo was used 1.4 s before).
Frames: `reviews/evidence/DboT_colour_matched_reveals_2026-11-09.jpg` (10.27, 16.95, 17.9 s; original left | remake right).
Scores: auto-proof 13/13 self-checks, subject transitions 8/8; regress PASS (SSIM 0.988, cuts 0 fr, audio 0 ms); sabotage 103/103.

## Follow-up 2 (night): 13.67 s merged passenger
The planner compared person boxes only; a flooded trace (front + back passenger + seats, 0.77 of the frame) has a normal
box. Windows are now also scored by person area (LESSON 56): 13.67 s traces C0133 16.75 s, area 0.44 vs the original's 0.33.
7.37 s also tighter (0.08 vs 0.12, was 0.45). 11.60 s now shows the original's silhouette on a car shot instead of a traced
hand. Frames 281 / 329 / 331, before (top) and after (bottom): `reviews/evidence/DboT_area_matched_cutouts_2026-11-09.jpg`.

## Follow-up 3 (late): 11.60 s breakout is a real person again
The 11.60 s breakout was the original's hoodie silhouette cut out of a car interior (planner matched the box, the render's
band gate then rejected the traced arm: 0.099 of the frame outside the band vs 0.035). The planner now replays that gate
(LESSON 57) and re-plans: his photo DAX09309, a hiker in a black jacket, traced, breaking out below the band (box 0.56,
area 0.068 vs 0.035). Side effect: 13.67 s is one centred driver (box 0.73, area 0.27 vs 0.33, no merged passenger), but
his camo beanie is cut off at the rim by the person model (footage-limited, tried and documented).
Frames (original | before | after at 11.62, 11.75, 13.70 s): `reviews/evidence/DboT_band_gate_2026-11-09.jpg`.
Scores: auto-proof 13/13, transitions 8/8; regress PASS (SSIM 0.988, cuts 0 fr, audio 0 ms); sabotage 110/110.

## Follow-up 4 (late): object reveals show his own object
My own frame check found the object reveals still reading as glitches: 15.63 s cut the original tree's leafy crown into his
mountain photo (dark blobs and pale specks), and 17.77 s cut the original rock outline through his bison (half a bison).
Object reveals now trace the incoming shot's OWN non-person object with the local DeepLab model (LESSON 58). The original's
outline is only the fallback, and it is smoothed when ragged.
- 17.77 s: his bison arrives first over the hikers-on-rock shot, whole (0.93 of it inside the matte, was 0.29).
- 10.27 s: the bison stands in the sunset band and its legs break out of it over the waterfall shot (was the jumper's outline filled with grass).
- 15.63 s: the tree outline, smoothed (ragged 1.36, was 2.07). This is still footage-limited: his folder has no other non-person object that big.
Frames (original | before | after at 10.35, 15.65, 17.85 s): `reviews/evidence/DboT_own_object_reveals_2026-11-09.jpg`.
Scores: auto-proof 13/13, transitions 8/8; regress PASS (SSIM 0.988, cuts 0 fr, audio 0 ms); sabotage 113/113.
