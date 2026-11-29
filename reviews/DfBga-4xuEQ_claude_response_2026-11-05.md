# Claude response — DfBga-4xuEQ review (ChatGPT, 2026-11-05, 6.5/10)
Re-rendered: `auto-proof/DfBga-4xuEQ/compare.mp4` (same user_clips, same sample words file). All auto self-checks PASS.
Fixes are in the shared code (every template with build-up text / motion matching benefits); LESSONS 49; sabotage 23.

## HIGH: opening typography 0:00-0:06 — FIXED (root causes, not hand-placement)
| item | cause found | fix |
|---|---|---|
| words scattered, wrong hierarchy | user words filled slots one by one; size belonged to the slot, so "if" took the hero size of "somebody" and "what" the tiny size of "if" | `auto._tier_sizes`: the template's own small words are all function words (if/the/you, 68-72 px vs 91-168 px), so a function word in a big slot gets the block's small size and a content word in a small slot the middle size |
| "road?" fragments lower centre/bottom | a 13-word question in a 12-word block spilled its last word into the second block | `auto.buildup_blocks` + `_sentence_len`: each build-up block (split where the next word sits >1.5 lines below) takes the user's sentence whole; block 1 now ends "...remember the road?", block 2 starts "what if you..." |
| compact upper-left block, overlap | "else" (inside the tall "somebody" line) became its own row; the full-width first line was judged centred | row-merge pass + block-margin alignment in `_relayout`: line 1 starts on the block's left margin like lines 2-3 |
| mixed black + white-outlined words | the readability outline was decided word by word on the first frame each word shows (a hand covers the lens at 0.0 s) | one decision per block on the median of the block's area (`contrast_group`): block 1 is now black with no outline throughout; block 2 sits over the user's dark dashboard, so it gets one consistent thin white edge (black on near-black would be unreadable) |
Clip choice for text slots: media samples now carry top/middle/bottom brightness, and the planner penalises windows where black words would sit on a dark background (`text_bands`/`text_clash`). With these clips (all car/road footage, no landscape) slot 1 has no clean option; the penalty is logged in the score (0.67 -> 0.27).

## MED: clip continuity / motion (0:12.6, 0:17.2, 0:20.6-28.2, 0:36.4, 0:43.2, 0:47.3, 0:55.3) — FIXED at the cause
Measured: motion was matched by RANK only. DfBga's shots are all calm (0.9-1.4 grey levels/frame), but the
"busiest" of them (slot 3: 1.09, slot 4: 1.40, slot 15: 1.12) asked for the user's busiest handheld windows
(rank 0.88-1.00) -> whip pans between passengers (0:12.6 is a whip pan in C0128, not a source cut: no colour-histogram
spike there, Bhattacharyya 0.23 = the clip's median). `_motion_levels(tpl, P)` now caps each rank by where the
original's absolute motion sits among the user's windows: every level is now <= 0.47 (was up to 1.00), so the
planner picks the calmest windows available. `disruptions` also charges more for a one-sample near-total picture
change (internal cut / sudden reframing). New picks: see `auto-proof/DfBga-4xuEQ/report.md`.

## MED: post-intro captions "black outline stronger/harder" — FIXED
The original captions are plain white (crop at 8.0 s: no rim). Our readability aid for white words on bright
footage was a 7 %-height black outline; it is now a soft dark halo (Gaussian, 9 % of height), closer to the
original's look and still readable on bright sky.

## MED: whole-reel colour grade — REBUTTAL (measured)
DfBga's per-shot Lab a* means vary a lot (median 118, sd 6.4 across the 17 shots); 65 % of the shots are green
landscapes. A grade applied in post is uniform across shots (De_Aq: sd 0.7; DZ-In's muted grade is matched
already via `reel_grade`). The "teal" is the scenery, so tinting the user's car footage toward it would add a
green cast, not copy an edit. Kept the user's own colour.

## LOW: 0:32.0-36.4 static photo — REBUTTAL
Original slot 9 changes 0.137 grey levels/frame (2nd frame on): the same as true stills (0.13-0.14, DZ0du); the
push-in rule fires above 0.2. It is the stillest shot of the reel.

## MED: "5 replacement words unused"
The sample words file (a stand-in for what Daxton types) has more words than the reel's text items. With whole
sentences per intro block, 3 are left over, and the report says so.

## Audio
Template audio is the original song at frame 0 (regression: lag 0 ms, PASS); the proof uses the template's copy.
