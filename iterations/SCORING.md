# How each iteration is scored

## The benchmark (the same for every iteration)

- **Reel:** `targets/DboTvwWBLWT.mp4`, the first reel Reel Copier copied (CLOUD_LOG.md, Run 1 and Run 2).
  1916x1078, 23.976 fps, 21.4 s, 19 shots, 12 cut-out / layered / panel / inset transitions, no on-screen words.
- **Template:** `phase-16-cloud-1/templates/DboTvwWBLWT` (shipped, not rebuilt).
- **Clips:** Daxton's 11 Sony camera clips (C0103, C0124, C0141, C0172, C0177, C0191, C0192, C0260, C0297,
  C0364, C0414), uploaded to the project on Dec 4. They are 1920x1080 59.94 fps with PCM audio, 34 to 155 MB each,
  too big to keep in git, so each was shrunk once with:

  ```sh
  ffmpeg -i C0103.MP4 -vf scale=1280:-2,fps=30 -c:v libx264 -preset veryfast -crf 22 -c:a aac -b:a 128k \
         -movflags +faststart bench_clips/C0103.mp4
  ```

  The shrunk files are not committed (they are Daxton's raw footage). `clips_sha256.txt` lists their hashes
  so a later run can prove it used the same inputs.
- **What runs:** `sh iterations/bench.sh NNN` =
  1. `reelcopier16.py auto DboTvwWBLWT bench_clips` (the zero-touch path: Auto-assign, render, the app's own
     self-checks), with `RC_NO_PUBLISH=1` so nothing is copied into `ALL VIDEOS/`;
  2. at the same time, `regress.py DboTvwWBLWT --no-ocr` (the same template rendered with the reel's own footage,
     checked against the original). This is a **gate**: if it stops passing, the change is reverted;
  3. `iterations/score.py`, which measures the render against the original reel.

## The measurements (all from `score.py`, never typed in by hand)

| key in scores.json | what it measures |
|---|---|
| `cuts` | ffmpeg scene score > 0.3 on both videos; cuts matched within 1 frame; F1, missing, extra |
| `events` | the repo's own edit-event finder (`structure.reference_events`: hard cuts, cuts hidden in motion, reveals) on both, matched within 2 frames; F1 |
| `audio` | cross-correlation of the two soundtracks: lag in ms and correlation |
| `layout_ssim` | SSIM of every frame pair at 96x54, blurred: does the copy put light, dark and shapes where the original does |
| `ssim_full` | ffmpeg SSIM at full size (recorded, not scored: the footage is different by design) |
| `colour` | per shot, the CIELAB distance (Delta E) between the original's average colour and the copy's, frame-weighted |
| `motion` | per shot, average frame-to-frame change in both; rank correlation across shots and the average size gap (log2 ratio) |
| `clean` | black frames (copy black where the original is not) and frozen frames (copy still for 4+ frames where the original moves) |
| `checks` | the app's own self-checks in `report.json` (passed / total; `in_all_videos` left out because publishing is off) |
| `variety` | share of video seconds that replay a part of a clip another shot already used |
| `render_seconds` | the app's own wall time for the auto run (recorded, not scored) |
| `originals_gate` | regress.py result: cuts, SSIM, audio of the originals render (must stay PASS) |

## Copy Fidelity (out of 10)

Each part is turned into a 0-1 sub-score, then

```
Copy Fidelity = 10 x ( 0.20 cuts + 0.10 events + 0.10 audio + 0.15 layout + 0.15 colour
                     + 0.10 motion + 0.05 clean + 0.10 checks + 0.05 variety )

cuts    = cut F1 (within 1 frame)
events  = event F1 (within 2 frames)
audio   = min(1, corr / 0.9) x (1 if |lag| <= 1 ms else max(0, 1 - |lag| / 50))
layout  = clamp((layout SSIM mean - 0.10) / 0.50)
colour  = clamp(1 - mean Delta E / 30)
motion  = 0.5 x clamp(rank correlation) + 0.5 x clamp(1 - mean |log2 ratio| / 2)
clean   = clamp(1 - (black + frozen frames) / (5 % of all frames))
checks  = self-checks passed / self-checks run
variety = 1 - reused fraction
```

The weights and ranges were fixed at iteration 0, before any code changed. One range was set after seeing the
baseline: the layout range was first 0.30-0.85, which gave the baseline 0 (its blurred SSIM is 0.24, because
the footage is different); it was moved to 0.10-0.60 so this part can show change. No range changed after that.

## Judge score (out of 10): AI judgment, not a measurement

For every iteration Claude (the AI doing this run) looks at the contact sheet (original row over the copy row,
the middle of 12 shots) and the side-by-side clip, and rates how close the copy *looks and feels* to the
original edit, with one sentence of reasons. It is an opinion. It is kept apart from Copy Fidelity and is
labelled "Judge (AI opinion)" everywhere.
