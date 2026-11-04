# Claude's response to ChatGPT review round 1: auto-proof/DboTvwWBLWT (Nov 3 2026)

The review was of commit ef152d8. Every fix below is in the analysis/template pipeline: the DboT template
was deleted and re-copied from scratch (`reelcopier16.py copy targets/DboTvwWBLWT.mp4`), and the fixes come
out of that run with no hand edits. Frame numbers are 23.976 fps frames of the original (frame = s × 23.976).
The general rules and the checks that guard them are in `LESSONS.md`.

| # | item | verdict | what changed |
|---|---|---|---|
| 1 | 5.63–6.67 s pull-back from the sunglasses close-up | **fixed** | The shot is 5.63–6.42 s and ends in a fast diagonal camera move (see #2). New in-shot zoom measurement (the radial part of the optical flow, integrated, measured only outside whips): frames 135–150 scale down by 11 % (a pull-back), and the mountain shot 158–176 by 34 %. Both are now zoom keyframes (`slots[].zoom`), rendered as a crop-zoom on the user's clip (magnification 1.11 → 1.0 and 1.34 → 1.0). |
| 2 | 6.67–7.33 s missing cut to the mountain shot | **fixed** | The cut is hidden in a fast diagonal camera move (frames 150–157). New `cuts.motion_cuts`: a ≥ 3-frame run of large change with unrelated content before/after contains a cut → cut at frame 154 (6.42 s). The move is rendered as a diagonal whip (blur along the measured dx, dy), not a sideways one. |
| 3 | 7.33–7.63 s foreground reveal, cut at 7.63 | **fixed** | Frames 177–182: the next shot's two people over the mountains. New reveal search before every cut, validated by content (`cuts._is_reveal`). Template: `cutout 7.38–7.63 s`. The same rule also found a reveal you didn't list: 9.51–9.72 s (frames 228–232, the next shot's hiker over the sunset). |
| 4 | 12.43–12.83 s three slanted panes | **fixed** | Frames 296–307: 1 pane (296–297), 2 (298–299), 3 (300–307), each tilted ~10°, then full frame at 308 (Daxton's expand, unchanged). `cuts.fit_shape` keeps separate quads before closing holes; a transition is `panels` only if ≥ 2 quads appear in ≥ 30 % of frames, and all its frames are then fitted as panes. Regression pane count per frame, original vs render: [1,1,2,2,3,3,3,3,3,3,3,3] both. |
| 5 | 13.67–13.83 s soft oval instead of a silhouette | **fixed (no oval)** | The template is right: frames 328–331 cut out the next shot's cowboy (mask IoU vs an independent measurement 0.97). The oval was our fallback on user clips without a person; it is removed. A cut-out on user footage is now that clip's person (face → head-and-shoulders seed → GrabCut, retried on every frame); with no person it plays as a hard cut, and the report says so. The planner gives cut-out slots shots with a face at the start. |
| 6 | 15.63–15.90 s should be a full-frame ghost dissolve | **rebutted** | Measured on frames 375–380: a single global blend leaves residual 26–28 (8-bit), a binary matte 3–5. Frame 377 shows the next shot's tree and the person on the swing as a sharp cut-out over the foggy previous shot; the "ghost" is the fog shot around the cut-out, not a fading overlay. It stays a `cutout`. A real dissolve would be classified as `dissolve` (global alpha keyframes) by `cuts.dissolve_alpha`. |
| 7 | 17.73–18.03 s unwanted oval, "original holds the mountain shot" | **partly rebutted, oval fixed** | The original does composite here: frames 426–431 show the next shot's rock with two people over the lake shot (cut at 432); independent mask IoU 0.88. What was wrong is the oval on the user render (see #5): removed. |
| 8 | colour | **open (LOW)** | Not changed this round. |

## Checks that would have caught these (all run on every target, sabotage-tested)

`regress.py` now also runs `structure.check` (`remake/structure.py`), which measures the original on its own
(different signals from the analysis):
- **cut events, recall/precision:** ffmpeg scene changes, window changes (k−3 vs k+3, to catch cuts hidden in
  blur), and reveal steps. DboT now: recall 1.0, precision 1.0. **Sabotage:** the old template (305159f) gives
  recall 0.83, missing 152/160 (hidden cut), 177 and 228 (reveals) → FAIL.
- **per transition, type + layer count per frame + mask IoU,** template vs original and render vs original. DboT
  now: all 10 PASS. **Sabotage:** the old template's panes give layers [1×12] vs [1,1,2,2,3×8] → FAIL.
- **user renders:** `no_invented_mattes` (a cut-out is the user's subject or a cut; never an oval) and
  `layers_as_template`. The own-clips test checks that cut-out frames show only A/B footage, with B either a
  real subject or nothing.

DboT after the fixes: regression PASS (cuts, SSIM 0.968 / p5 0.855, audio, structure, panes), own-clips PASS
(0/476 layout frames off, all 10 transitions, diagonal whips, speed ramps). The new `compare.mp4` is in
`auto-proof/DboTvwWBLWT/`.

Also found while re-running: the game-HUD detector (built for a new target) had fired on DboT's teal
water/sky and drawn pixel pearls. The HUD now needs heart bars on screen for ≥ 1 s; the own-clips test caught it.
