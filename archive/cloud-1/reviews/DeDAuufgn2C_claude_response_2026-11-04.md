# Claude's response — DeDAuufgn2C, ChatGPT round 1 (7.5/10), 2026-11-04

Render answered: `auto-proof/DeDAuufgn2C/` (reel.mp4, compare.mp4, report.md), from the one command
`reelcopier16.py auto DeDAuufgn2C ../user_clips --words ../auto-proof/words_DeDAuufgn2C.txt`. ChatGPT was right
that the timeline engine needed nothing and the clip picker was the weak part: it scored picture quality only.
All changes are in `remake/auto.py` / `media.py` and apply to every template.

| ChatGPT item | Sev | Status | What changed |
|---|---|---|---|
| 3.37–4.37 needs fast horizontal movement | HIGH | **Fixed in the picker; limited by the footage** | Each slot now carries the original's motion: its rank among the reel's shots (picture change per frame) and its sideways speed (this slot: rank 1.00, 0.20 frame widths/s). The user's footage is sampled for its own camera pan (phase correlation, per sample); a window is scored on how close its motion rank is to the slot's and, for a sideways slot, on its own sideways speed. The new render puts the busiest sideways window in the folder there (C0128 2.50–3.50 s, a handheld move in the car). Nothing in Daxton's clips passes the camera fast, so a true pass-by needs such a clip in the folder. |
| 8.65–8.8 obstruction | HIGH | **Fixed** | New `disruptions()` penalty: a sample far darker / blurrier than the rest of its window (the lens covered) or one moving far more than the rest (a camera swing) costs the window 0.12 per sample, so windows with an accident in them lose to clean ones. |
| 10.4–10.6 sudden camera swing | MED | **Fixed** | Same penalty (swing = one sample's motion > 3× the window's median + 0.03). |
| 0–2.33 / 11.13–13.37 steadier shots | MED | **Fixed** | Calm slots (rank 0.00 / 0.14) now get the calmest windows in the folder (motion-rank match). |
| 4.37–5.47 subtle movement on the still | LOW | **Fixed (next render)** | A photo in a slot whose original shot moves (mean picture change > 1.0 per frame) gets a slow 4 % push-in instead of a frozen frame. |
| Shot variety (repeated car interiors) | MED | **Partly** | The same moment of a clip can no longer be used twice (an overlap > 50 % costs an extra 0.6), but Daxton's video clips are all in a car, so interiors remain; the outdoor photos are used where the template has a still. |
| `no_original_words` while "with/bro/before/us" stay | — | **Rebuttal** | The check means "nothing on screen is the original's text unless the user typed it". Those words come from Daxton's own words file (`words_DeDAuufgn2C.txt`: "Sendmaxxing with bro before life catches us:"), so they are the user's words that happen to be the same English words. LESSONS 11 records this rule. |

Also from this round, applying to this template: camera moves inside a shot are reproduced with a crop-pan
when the user's window does not already move that way (`template.pan_curve`).
