# Claude response: ChatGPT DboTvwWBLWT review 2026-11-06 AM, remaining MED item 11.60 s

New renders (one command, nobody touched them): `auto-proof/DboTvwWBLWT/` (Daxton's `user_clips`) and
`auto-proof/DboTvwWBLWT_rc_examples/` (`/workspace/rc-examples/media`).
Frame 281 (11.60 s), original | before | after: `reviews/evidence/DboT_reveal_height_2026-11-10.jpg`.

## 11.60 s MED "breakout protrudes left/below rather than above": improved (LESSON 62)
- Cause: the photo reframe ranked crops by box IoU only. His hiker (a torso from behind, wider than the original's
  standing man) kept its plain crop, head mid-band at 0.44 of the frame; the original's head is at 0.22, at the band's top.
- Fix: crops ranked by box IoU x height match; the first crop the render's tracer and band gate accept is used. The gate
  now replays every reveal frame (a zoomed crop that passed the first frame was 3.2 x the original's breakout on frame 284).
- Now: zoom 1.13, head at 0.37, the hiker breaks out left of the band and below it, as the purple-hoodie man does;
  breakout silhouette box IoU 0.40 (was 0.25). Further zoom (head at 0.24) puts 3.4 x the original's person area
  outside the band and is refused: with this photo, that is the limit. Partial, footage-limited beyond this.

## Scores
DboT auto: 13/13 self-checks on user_clips and on rc-examples, subject transitions 8/8. Regress DboT PASS (cuts 9/9
at 0 frames, SSIM 0.988 / p5 0.956, audio lag 0 ms). Sabotage 120/120 (new check 35). Other reveals unchanged.
