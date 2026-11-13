# Demo video: `reel-copier-demo.mp4` (68 s, 1280×720, silent, captions burned in plus a `.srt` file)

| Time | What you see | Source (all real) |
|---|---|---|
| 0:00–0:06 | **The problem:** the reel we want to copy | The original reel `targets/DeDAuufgn2C.mp4` from the repo |
| 0:06–0:10 | How it works | `diagram/how-it-works.png` |
| 0:10–0:34 | **Someone using it:** pick a template, see the formula, add 6 videos + 6 photos, type words, click Auto-make | Screen recording of the real app (Chromium driven by Playwright; the pink dot is a visual cursor added so viewers can follow the clicks), Nov 13, 2026, 01:16 UTC |
| 0:34–0:40 | Rendering, **sped up 16×** (labelled on screen) | Same recording: 105 s of real wall time. The app's own report says 102.9 s of processing |
| 0:40–1:02 | **The result:** 12/12 self-checks PASS, then the original and the new reel side by side | Same recording |
| 1:02–1:08 | Real test numbers and the known bug | From `tests/TEST_REPORT.md` |

Transitions (fade, slide, wipe, circle-open) and captions were added with ffmpeg. Nothing in the app footage was edited except speed and crossfades.
