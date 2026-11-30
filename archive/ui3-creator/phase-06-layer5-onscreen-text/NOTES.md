# Layer 5 notes (on-screen text)

## Status (2026-10-29)

**Done:**

- detection, with a static-edge gate on Layer 4's carousel detector
- colour-mask tracks and frame-exact refinement
- style aggregation
- sidecar wording, plus an optional tesseract hook
- edit, add and remove (CLI and page)
- checks
- the render text pass
- the page: toggle, T-boxes, live preview, timeline bars, editor cards
- server render/save with your edits

**Tests:** `python3 -m unittest discover -s tests` runs 15 tests in about 2 min.

**Demo:** `python3 make_demo.py` takes about 70 s and writes `outputs/`, which is gitignored.

## Key results

- **Real reel:** no text, so no false items.
- **Fixture:** all 3 items are frame-exact (frames 15–84, 90–150, 126–192), with size within 5 % and
  the correct colour, box, weight and alignment.
- **Round trip:** the rendered text re-measures the same as the original.

## Decisions and why

- **Static-edge gate.** The raw carousel detector, run per frame, merged white text with bright
  reflections and missed low-contrast yellow. Gating edges to pixels that stay the same ±4 frames
  fixed the merging.
  - I tried flattening moving pixels to grey first. That was worse: the grey patches create false
    edges.
- **Presence mask** (M = text-coloured pixels, B = clearly not). The score is
  `share of M matching − share of B matching`, so it normalises itself against busy backgrounds.
  - It bridges the frames where the detector misses.
  - It splits items when the wording changes in the same place.
- **Geometry:** edge-mode, not a median or a vote. Partial detections move only one edge.
- **Label-box items:** only the detections that found the box are used. The others read the box
  itself as text (a 78 px reading against the true 64).
- **Render:** a separate ffmpeg pass after Layer 4's render, so no earlier layer is edited. Times
  map 1:1 because the loop modes never shift slot 1.

## Open items for Daxton / next session

- Try 3–5 real Reels with text (README *Works when* table). The thresholds have only seen synthetic
  text: `PRESENT=0.5`, `MASK_IN=40`, `MASK_OUT=110`, `STATIC_DIFF=20`.
- **OCR:** approve tesseract (or RapidOCR) as a pinned dependency to fill in wording automatically.
  Then test `ocr_item` with the real binary. Only a stand-in script has been tested.
- **Known misses:**
  - text the same colour as the background behind it (late start)
  - animated or moving text (Layer 13)
  - text in the footage itself gets reported as an item
- Click through the live page in Safari or Chrome.
