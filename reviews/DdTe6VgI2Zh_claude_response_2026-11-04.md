# Claude's response — DdTe6VgI2Zh, ChatGPT round 1 (4/10), 2026-11-04

Render answered: `auto-proof/DdTe6VgI2Zh/` (reel.mp4, compare.mp4, report.md), made by the one command
`reelcopier16.py auto DdTe6VgI2Zh ../user_clips --words ../auto-proof/words_DdTe6VgI2Zh.txt`. Nothing was
edited by hand; every fix is in the analysis / template / render code and applies to any reel.

**Root cause found first.** The person model (DeepLab-v3) was being run through OpenCV's TFLite importer,
which returns garbage for it (vertical streaks, no person shapes; LiteRT on the same file gives clean
silhouettes). Every "track the person" feature — nametags, pearl anchoring, the arrival recolour, cut-outs —
was built on that noise. It now runs on Google's LiteRT, with `persons.self_test()` (three hikers in frame
700) in the sabotage tests; the OpenCV path fails it. LESSONS 21.

**A constraint to keep in mind when judging.** Daxton's `user_clips/` are six car-interior clips (driver,
passengers, a scratch ticket) and six outdoor photos. There is no hiking footage, so "pearls fly across an open
mountain scene" or "camera follows pearls into the sky" can only be done with what is in those clips. The fixes
below make the template *behave* like the original (who holds, when they throw, where pearls fly and land, who
arrives); the scenery cannot match.

| ChatGPT item | Sev | Status | What changed |
|---|---|---|---|
| 0.00–7.23 nametags detached / clipped at the top | HIGH | **Fixed** | Tags follow the person found by the (now working) person model; the whole tag + heart bar group is moved down/in so it stays in frame (it was clamping the tag but drawing the hearts off-screen). Tags drop after 10 frames without the person (was 1 s), so none float over nobody. Check `hud_drawn`: bars over people 0.90, people with bars 0.94 (was FAIL). |
| 2.5–6.8 pearls not at the hands, no hand→projectile relation | HIGH | **Fixed** | Pearls are now *events*: held (stored relative to the holder's person box in the original frame, re-anchored to the user's person), released at the measured frame, then free flight along the original path from the user's release point. `game._tracks`, LESSONS 22. |
| 3.0–7.2 number / duration / path of each pearl | MED | **Fixed** | New sprite reader (dark rim + bright core, convex hull, split at distance peaks): 3 pearls held, 3 thrown (was up to 142 fragment "tracks"). Sabotage test 7: 3 pearls at frame 1180; the old reader saw 5 pieces. |
| 7.23–8.20 landing pearls: wrong size/progression | HIGH | **Fixed (scenery limited)** | Landing tracks are stored in frame fractions with the original's own sizes (0.13–0.18 of the width) and path from the top down to the ground. The planner now gives landing shots an *empty* view (no faces/people) — before, a face got the pearls. |
| 8.20–8.40 magenta arrival | HIGH | **Fixed** | Measured: the arrival is a two-colour map of the people (dark → deep blue, light → magenta), not a red flash. Fitted from the original's pixels per arrival and drawn on the user's people (person mask). Found at all four arrivals now: 8.23, 14.93, 19.85, 28.10 s (28.1 was missed before). Sabotage test 10. Arrival shots must start with a sharp face (planner). |
| 7.23–33.5 title font thin / small | MED | **Fixed** | Titles drawn in the pixel font with 2-px strokes (bold blocky look, stroke ≈ 1/7 of the cap as measured), sized from the measured line ink height (one style per reel; an outlier height is a misread), faint drop shadow for contrast. |
| 8.20–14.43 three HUDs follow hikers | HIGH | **Fixed as far as the clips allow** | Three tags are drawn when three people are found; the user's clips show one or two people, and a tag is never drawn over nobody (Daxton's earlier rule). |
| 11.5–13.5 throw into the sky | HIGH | **Fixed** | Held → release → flight (see above); thrown pearls shrink as in the original. |
| 13.0–14.43 camera follows departing pearls | HIGH | **Fixed** | New: camera moves inside a shot are measured (`template.pan_curve`: the original pans 1.42 frame widths here) and made on the user's clip with a crop-pan, unless the user's window already moves that way. Applies to every template. |
| 14.43–15.15 three-person arrival at ~15.0 | HIGH | **Fixed** | Arrival at 14.93–15.07 detected and drawn (duotone on the user's people). |
| 17.5–19.45 throw for the next teleport | HIGH | **Fixed** | 1075–1127: held, released at 1097/1106/1111, thrown out of the top. |
| 19.47–19.87 three large pearls missing | HIGH | **Fixed** | The old reader found nothing in this shot (pieces on bright sky); the sprite reader finds all three (0.18 of the width) entering from the top. |
| 20.0–27.7 full per-subject HUD | HIGH | **Fixed** | As above; tags only on people actually there. |
| 25.2–26.1 one pearl enormous | HIGH | **Fixed** | Sizes are the original's own (fractions of the width), clamped to 1.2–20 %, scaled ±35 % at most by the user's person size. The old code multiplied by a tag width taken from a close-up face. |
| 26.4–27.7 staggered launches | HIGH | **Fixed** | Tracks linked with a velocity tracker; thrown pieces attached to the hand that released them. |
| 27.70–28.10 three pearls in the empty shot | MED | **Fixed** | Three landing tracks 1665–1685, empty view preferred. |
| 28.10–28.30 magenta arrival on rocks | HIGH | **Fixed** | 1686–1691 arrival found and drawn. |
| 28.1–end dropped-item sprites | MED | **Open** | Not done this round (the item sprites are small textured icons; no generated equivalent yet). Death/chat line is drawn. |
| ~30–34.1 title unreadable on bright sky | MED | **Fixed** | Drop shadow on the title. |

**Checks** (report.md): every check PASS, including `hud_drawn` (was FAIL). New permanent guards: sabotage
tests 6 (person model), 7 (pearl sprites), 10 (arrival duotone); `game.check_render` runs on every auto render
of a HUD template.

## Addendum (cloud session 5, 2026-11-04): the open MED item

| ChatGPT item | Sev | Status | What changed |
|---|---|---|---|
| 28.1–end dropped-item sprites | MED | **Fixed** | New `game.drops`. After the death (the chat line "_grm_n fell from a high place" starts at frame 1693), saturated pixels that were not saturated just before it form blobs below the HUD. They are linked into tracks, and a track that lasts ≥ 1 s, ends at rest, and is bright and not brown or dark (lichen and skin drift with the handheld camera: 20 such tracks rejected) is an item. 4 items found: sword (purple), apple (red), two blue items, each with its burst, fall and resting place. They are drawn as generated pixel-art icons by colour family, with a soft shadow and a bob (not the original's pixels). Re-rendered `auto-proof/DdTe6VgI2Zh/`: frames 28.5 / 29.5 / 31.5 s show them where the original's lie; `hud_drawn` now includes a `drops` check (the icon's palette at its tracked place). |
