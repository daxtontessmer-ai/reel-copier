# GAPS — De_AqYOTedK (1080x1920, 30 fps, 46.8 s) — talking head + picture-in-picture inserts
Original: /workspace/reel-targets/De_AqYOTedK.mp4. Gap report only; no remake was attempted.

## Format, measured at t=1 s (full-res px)
- Base: a full-frame talking head (selfie camera, wall/painting behind).
- **Two PiP insets side by side at the top:** left box x=106–460, y=112–740 (≈354x628, 9:16); right box x=600–954, y=112–740 (same size). Corners are square, with no border or shadow. They're screenshots/recordings of other TikToks, with their view-count overlays ("11.7M", "46.5K") baked in.
- Word-by-word captions: white bold sans with a thin black outline, centered at y≈1275 (66%), size about 60–70 px.
- Scene changes at 2.7, 15.4, 16.07, 21.63, 25.8, 28.1, 32.57, 38.07, 43.6 s. From 2.7–15.4 s it goes full-screen B-roll (screen recordings with the TikTok UI). From about 25 s the talking head is back with overlays: two insets joined by a red arrow (~29–32 s), analytics cards ("11,146,693 views / 46,506") at the top, bar-chart graphics, and a profile-card screenshot at the end.

## Gaps
1. **Layer 10 layout** detects PiP but over-detects it (see examples/README.md). There's no measured multi-inset template (2 boxes with exact x/y/w/h), and no per-inset timing (in/out).
2. There's no "A-roll talking head + B-roll inset" slot model. The insets need their own media slots separate from the base clip.
3. Graphic overlays (the red arrow, analytics cards, bar charts) have no support. There's no static image overlay with position and timing.
4. Word captions with an outline style (the same OCR gap as DfBga-4xuEQ). Plus the pop-in timing.
5. Full-screen ↔ PiP switching at scene boundaries.
