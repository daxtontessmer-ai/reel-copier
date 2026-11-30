# Layer 4 notes (photo/video + carousel add-on)

## Status (2026-10-29)

- **Done:**
  - PHOTO/VIDEO labels per slot
  - fill checks: wrong type, too short, bad in-point, looks still
  - per-slot override
  - page badges and live warnings
  - the carousel copier: screenshot crop, text-block detection, template, export, carousel page
- **Tests:** `python3 -m unittest discover -s tests` runs 28 tests, all OK, in about 42 s.
- **Demo:** `python3 make_demo.py` (about 45 s) writes `outputs/`. That folder is gitignored, so
  regenerate it locally.

## Key results on `Story_RiversAndRoads.mp4`

- **Labels:** all 11 slots are VIDEO, with high confidence. The lowest residual is 2.38; the video
  threshold is 1.70. That matches the footage, which is all handheld video.
- **Demo fill check:** it flags exactly the two planted mistakes: slot 3 is too short by 1.50 s, and
  slot 11 has a photo where the original used video.
- **Render:** 789 frames, 26.30 s.
- **Synthetic carousel:**
  - 3 slides, 4:5.
  - The screenshot crop is within 2 px of the real post edge.
  - Font sizes are within 3 px.
  - The export is READY.

## Decisions

- The classifier fits a whole-frame zoom + pan between frames 5 apart. What's left over (the
  residual) separates a moved still from real video. Photo fixtures came out at ≤ 0.82 and the
  reel's shots at ≥ 2.38.
- **No OCR.** Only stdlib + ffmpeg is allowed, so the carousel wording comes from the user: the page,
  `carousel text`, or a `<slide>.txt` file next to the slide. Text blocks with no wording are left out
  of the export, with a warning.
- Layers 1b, 2 and 3 are verbatim copies; a test checks they're byte-identical to phase-04.
  `web/index.html` is the Layer 3 page extended for Layer 4.

## Open items for Daxton / next session

- Try 3–5 real reels that **mix photos and video**. The thresholds have only seen synthetic photos.
- Try 3 real carousels, including at least one set of screenshots. Check slide count, text placement
  and export (see the README's Works-when table).
- Proposed new dependency: **RapidOCR** (pinned, local) for carousel wording. It needs approval under
  spec §2 before it's added.
- Known false positive: dark silhouettes against bright fog or sky get detected as text blocks.
- The live server pages haven't been clicked through in a real browser yet.
