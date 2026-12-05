# Before and after: the first reel, filled with Daxton's own clips

**One reel, one set of clips, the same test every time.** The reel is `DboTvwWBLWT`, the first reel Reel Copier ever
copied (1916x1078, 21.4 s, 19 shots, cut-out and panel transitions, no text). The clips are Daxton's 11 uploaded videos
(C0103 ... C0414), shrunk to 1280 wide, 30 fps so they are quick to work with (hashes in
[clips_sha256.txt](evidence/before-after-reel1/clips_sha256.txt)). Each run does what the Quick fill page does with zero touches: Auto-assign, then
Render, then the app's own self-checks. How the score is worked out: [SCORING.md](evidence/before-after-reel1/SCORING.md).

- **Before** = iteration [000](evidence/before-after-reel1/iterations/000/notes.md), the `claude` branch as it was (commit `b238283`), run at 00:31 CT.
- **After** = iterations [023](evidence/before-after-reel1/iterations/023/notes.md) and [024](evidence/before-after-reel1/iterations/024/notes.md), the final code (commit `48aecc7`), run twice at the
  end. Both runs made a byte-for-byte identical video, the same video iteration [017](evidence/before-after-reel1/iterations/017/notes.md) made.

## The numbers

| | Before (000) | After (024) | Better? |
|---|---|---|---|
| **Copy Fidelity /10** (measured by `score.py`) | **5.96** | **7.92** | yes, +1.96 |
| **Judge /10** (AI opinion from the frames, not a measurement) | 4 | 6.5 | yes |
| Cuts in the right place (F1, 1-frame tolerance) | 0.667 (6 matched, 3 missing, 3 extra) | 0.818 (9 matched, 0 missing, 4 extra) | yes |
| Transitions / events in the right place (F1) | 0.638 | 0.720 | yes |
| Colour difference from the original, Delta E (lower is better) | 24.9 | 4.4 | yes, much |
| Layout likeness (blurred SSIM, 0 to 1) | 0.241 | 0.293 | a little |
| Full-frame SSIM (recorded, not scored) | 0.546 | 0.611 | a little |
| Motion: rank match with the original's shots | 0.65 | 0.83 | yes |
| Motion: average gap (log2, lower is better) | 1.68 | 0.82 | yes |
| Black / frozen frames | 1 / 0 | 0 / 0 | yes |
| App self-checks | 11 / 12 (panel check failed) | 12 / 12 | yes |
| Song lined up with the original (lag / correlation) | 0 ms / 0.9998 | 0 ms / 0.9998 | same |
| Render time on this 4-core cloud machine (not scored) | 176 s | 244 s (237 s on run 023) | **no, slower** |
| Originals gate (the template still copies the original's own footage) | PASS, SSIM 0.9876 | PASS, SSIM 0.9876 | unchanged |

Render time got slower overall because the new shot colour match and smooth slow motion do extra work on every frame.
Iteration 017 already cut that extra cost a lot (345 s down to 235 s on the same machine), but it is still slower than
the start.

## The frames

Same moments in the reel, top to bottom: the original, the copy before, the copy after.

![original, before, after](evidence/before-after-reel1/before_after.jpg)

What you can see:

- **Colour.** Before, the copy was cool and blue while the original is warm golden-hour orange. After, every shot is
  pulled 85 % of the way to its original shot's light and colour, so the reel reads as one warm edit.
- **Right kind of clip.** Before, 9.1 s and 19.0 s were flat blue rock where the original shows people. After, 9.1 s
  is a person (sunglasses close-up) and 19.0 s is people standing in the open, like the original.
- **Still where the original is still.** Three of the original's shots (shots 13, 15 and 18) are photos. After, those
  shots hold one sharp frame of Daxton's clip instead of moving (see [024/app_report.md](evidence/before-after-reel1/app_report_024.md)).

Each iteration folder also has `contact.jpg` (original row over copy row) and `side_by_side.mp4` (original | copy,
with sound). Compare [000/side_by_side.mp4](evidence/before-after-reel1/side_by_side_000_before.mp4) with [024/side_by_side.mp4](evidence/before-after-reel1/side_by_side_024_after.mp4).

### Close-ups of single fixes

- Smooth slow motion (iteration 011): [011/slowmo_frames_141-148_009_top_011_bottom.jpg](evidence/before-after-reel1/slowmo_frames_141-148_009_top_011_bottom.jpg).
  Top row is before: the slow part of a speed ramp showed each frame twice (a stutter). Bottom row is after: in-between
  frames are blended, so motion is even.
- Reframing (iteration 016): [016/reframe_original_013_016.jpg](evidence/before-after-reel1/reframe_original_013_016.jpg). The shot is cropped
  so Daxton's person sits on the same side of the frame as the original's person.
- Panel transition (iteration 010, a reverted try): [010/panes_298-305.jpg](evidence/before-after-reel1/panes_298-305.jpg) shows why the
  panel self-check can fail on a busy texture even when the panes are visible.

## The app doing it (real screenshots, final code, about 03:12-03:15 CT)

Taken with a headless browser on the app running locally (`reelcopier16.py serve`, Quick fill page), using the same 11
clips. Nothing was edited in these images.

| Step | Screenshot |
|---|---|
| 1. Template open, no clips yet | [ui/01_template_open.jpg](screenshots/iteration-run/01_template_open.jpg) |
| 2. 11 clips uploaded into the tray | [ui/02_clips_uploaded.jpg](screenshots/iteration-run/02_clips_uploaded.jpg) |
| 3. Auto-assign done: "19/19 shots have your clips" | [ui/03_auto_assigned.jpg](screenshots/iteration-run/03_auto_assigned.jpg), full page: [ui/03b_auto_assigned_full.jpg](screenshots/iteration-run/03b_auto_assigned_full.jpg) |
| 4. Rendering (38 %) | [ui/04_rendering.jpg](screenshots/iteration-run/04_rendering.jpg) |
| 5. Render done, "Save video" | [ui/05_render_done.jpg](screenshots/iteration-run/05_render_done.jpg) |
| 6. Side by side view | [ui/06_side_by_side.jpg](screenshots/iteration-run/06_side_by_side.jpg) |

In this browser run, uploading the 11 clips plus Auto-assign took about 2 minutes 17 seconds from opening the page, and the render about 1 minute after that.

## What is still not right

- **Layout is still far off** (blurred SSIM 0.29). The clips are different places and people, so the shapes in the
  frame only line up loosely. This is the lowest part of the score.
- **4 extra cuts** (frames 178, 329, 333, 367) that the original does not have. They come from fast changes inside
  Daxton's clips, not from the edit itself.
- **The panel self-check can fail on busy textures** even when the panes are visible (see the iteration 010 image). It
  was left alone on purpose because it is part of the score.
- **Some shots still move more than the original** (motion gap 0.82, not 0).
- **The 6.0 s sunglasses close-up in the original** is still filled with a texture shot. The people finder misses tight
  close-ups.
- **Using more different clips** (a stronger reuse penalty) was tried three times (008, 010, 018). The AI judge liked
  the variety, but the measured score fell each time, so it was reverted.
- **Rendering is slower than before** (see the table).

## Not re-tested in this run

The handoff package (guide, browser tests, demo video) in [the package index](index.html) is **documented at
`5f3a46e`** and was not re-run here, except that the Quick fill flow above was run for real for these screenshots.

## A second reel, same clips (extra evidence)

The same before and after code was also run on a second template, `DeDAuufgn2C` (vertical, video in a band between black bars), with the same 11 clips. Copy Fidelity **4.59 -> 5.31**. Colour got much closer, but this reel exposed a bug: the final code tints the black bars, which made layout worse. Full numbers and caveats: [evidence/before-after-reel2/RESULTS.md](evidence/before-after-reel2/RESULTS.md). Video: [three_way_original_before_after.mp4](evidence/before-after-reel2/three_way_original_before_after.mp4).
