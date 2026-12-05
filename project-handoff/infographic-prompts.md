# Infographic: how it was made, saved prompts, and label fact-check

Files: [infographic.svg](infographic.svg) (vector, the source) and [infographic.png](infographic.png) (1600x1060 export).

## How it was made (AI-assisted)

The infographic was drawn by **Claude Code** during the Nov 13 packaging session (see [tool-log.md](tool-log.md)). Claude wrote the SVG by hand from the app's own code and test results, then exported the PNG with a headless browser. No image-generation model was used, so every word in it is real text that can be checked.

**Honest note:** the exact prompt text typed in that Nov 13 session was not saved in the repo. The prompt below is the repeatable version, written to produce the same diagram again. If you still have the original chat, paste it here: [DAXTON INPUT]

## Saved prompt (repeatable)

> Make a one-page infographic, "How Reel Copier works", as a hand-written SVG (1600x1060, dark purple background, the app's orange-pink-purple gradient, Inter font). Show the 4 stages left to right with arrows: 1 COPY (`reelcopier16.py copy reel.mp4`: what it measures), 2 AUTO-FILL ("Auto-make my reel": how clips are scored and picked), 3 RENDER (what is copied exactly), 4 CHECK (self-checks and Verify). Show the inputs (a finished reel, your clips, photos and words) and each stage's output file (template.json, plan.json, reel.mp4 + cover.jpg, compare.mp4 + report). Add an "Under the hood" strip: runs locally, no cloud AI calls, the libraries used, and one measured speed. Use only facts you can point to in the code or in a real test run. Then export a PNG.

## Label fact-check

Every label was checked against the code on branch `claude` (same app code that the iteration run started from) or a real test result.

| Label in the infographic | Checked against | Result |
|---|---|---|
| Cuts found on a "16x9 block-change grid" | `remake/cuts.py` line 15: `BX, BY = 16, 9` | correct |
| "motion blur and whip pans are not cuts" | `remake/cuts.py` docstring lines 5-6 and the whip/hidden-cut handling at line 251 | correct |
| Words read with "local OCR" | `remake/text.py`: tesseract on a clean binary crop | correct |
| Output "template.json: slots, text, layers, audio" | `templates/DeDAuufgn2C/template.json` keys | correct |
| "Scores each clip 4x/second" | `remake/media.py` line 28: `SAMPLE_FPS = 4.0` | correct |
| "faces (OpenCV)" | `remake/media.py` line 36-40: OpenCV Haar face cascade | correct |
| Output "plan.json" | written by every auto run (`evidence/task1/plan.json`) | correct |
| "song (or yours, cuts snapped to its beats)" | `remake/render.py` line 597-598 (`snap_beats`, `remake/beats.py`) | correct (song swap not re-tested) |
| Self-checks "all slots filled / no original footage / no original words / text drawn" | `remake/autorun.py` lines 313-326 | correct |
| Browser UI at "http://127.0.0.1:8616" | `reelcopier16.py` line 247: `serve` default port 8616 | correct |
| "a 2.7 MB person-segmentation model" | `models/deeplab_v3.tflite`, 2,780,176 bytes | correct |
| "about 110 s" for a 13.4 s template with 6 videos + 6 photos | [test-report.md](test-report.md) Test 1 step 5: 109.8 s | correct |
| "No cloud AI or paid API calls when it runs" | no network AI client in `phase-16-cloud-1/remake/` | correct for rendering; Daxton to confirm [DAXTON INPUT] |
