# GAPS — DboTvwWBLWT (1916x1078 landscape, 23.976 fps, 21.39 s, 17 shots, music only, no on-screen text)
Original: /workspace/reel-targets/DboTvwWBLWT.mp4. The remake was hand-scripted (build2.py). The cuts match frame-exact: 4.963,5.631,8.759,9.718,11.595,13.680,13.847,14.515,15.265,15.641,16.892,17.267,18.018,19.311,19.770. The original song is aligned at t=0.

## Gaps the tool can't handle yet
1. **Non-9:16 output.** The 1916x1078 landscape frame needs a native output size option. The remake hard-coded it.
2. **Whip pan / motion-blur transition** at about 5.6 s (sunglasses close-up → sky). Not reproduced; the remake uses a hard cut.
3. **Frame-in-frame / overlay flash** at about 13.68–13.85 s (a 4-frame shot where the next clip appears inset over the previous one). Not reproduced.
4. **Speed ramps and slow-mo** on several shots (the horses and the cowboy). Not detected or reproduced.
5. **Fade to black** at the end (about 20.6→21.39 s). Added by hand. Layer 11 should detect it.
6. **Beat-synced cuts.** The cuts sit on the music's beats. Layer 8/beats should snap user cuts to the beats of a new song when the audio is swapped.
7. **Color grade.** Warm golden-hour / teal look. Not matched.
8. **Shot content matching.** The original uses wide landscape and two-person scenes. Daxton's media library (/workspace/rc-examples/media) has few comparable landscape clips, so the shots don't match in content.
