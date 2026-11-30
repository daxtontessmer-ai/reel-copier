# GAPS — DfBga-4xuEQ (1080x1080, 24 fps, 64.79 s, 17 shots)
Original: /workspace/reel-targets/DfBga-4xuEQ.mp4. The remake was built by hand-scripted ffmpeg (build1.py, text1.py), NOT by the Reel copier CLI. Each item below is something the tool should do by itself.

What the remake matched: all 16 cuts land on the same frame (0,6.167,10.458,14.333,17.167,20.625,24.708,28.208,32.042,36.375,39.583,43.208,47.333,50.833,55.292,59.292,62.0). All 175 caption words match word for word with the same start and end times (captions.json). The original audio is aligned from t=0.

## Gaps the tool can't handle yet
1. **No OCR.** There's no tesseract or easyocr on the box (apt has no tesseract-ocr package here). The words were read by an agent from crop contact sheets. The tool needs real OCR plus word-level timing.
2. **Word-by-word caption segmentation.** One word at a time, about 0.2–0.5 s each, white heavy sans, centered (y≈50%), cap height ≈ 9% of the frame, with a faint shadow. Layer 5 can't detect "one word per change" timing. Here it was done with a white-pixel diff in the center band (seg.py). That diff also over-splits on bright backgrounds (it produced duplicates like "why why" and "how how how", merged by hand).
3. **Kinetic typography intro (0–6.17 s).** Black, mixed-size words (the sizes go roughly 40 to 112 px) build up word by word in two blocks: "if somebody else trained the way you train, would you fear them?" (top-left) and "if somebody else prepared the way you prepare, would you respect them?" (lower-middle). The remake's positions, sizes, and reveal times are hand estimates (±0.2 s, ±20 px). It needs a per-word bbox, size, and reveal-time extractor, plus a renderer for it.
4. **Font matching.** The original looks like Helvetica Neue / SF Bold with tight tracking. The remake uses Archivo Black, so the glyphs are slightly wider.
5. **Color grade.** The original has a warm, teal-orange film grade. The remake has no grade.
6. **Black intro text is unreadable** on dark user footage. The tool should auto-pick text color or add a stroke.
