# Iteration 003: pull each clip toward its shot's light and colour in the original

- **Code commit measured:** `52795c5` (scored 2026-12-04 06:57:19 UTC = 00:57 CT, Dec 4 2026)
- **Copy Fidelity:** 8.27 (iteration 002) → **8.44**
- **Judge (AI opinion, not measured):** 6.2 → **6.6**. Clearly brighter and warmer than 002, so the light is closer to the sunny outdoor originals and the shots no longer look murky. Still car interiors against scenery, and DeDAu's clips still sit in a 16:9 strip.
- **Kept or reverted:** kept

## What changed

New in `render.py`: before rendering, `original_looks` measures each original shot's mean colour (Lab) inside the footage box only, from the reference reel (every 3rd frame, small size). `shot_look` measures the user's clip over the part that will be used, then builds one colour step per shot: a gamma curve on lightness that closes 60% of the gap (blacks stay black, highlights do not clip) and a tint shift of 40% of the a/b gap, capped at 12. `Source.get` applies it to every decoded frame (and to photos once), so it also works inside transitions and only touches the footage, never the bars or the words. It runs only on the user's own clips (not the original's footage in a rebuild, not plain cards), only when the "Color match and grade" skill is on, and not on reels that already use the muted reel grade.

## Why

In 002 the weakest measured part was colour/look (0.31): Daxton's clips were 10 to 33 lightness points darker than the original shots (car interiors against sunny outdoor scenes). The template already stored a per-shot `look`, but it included the black bars (DeDAu lightness spread 93), and the existing full colour transfer was off by default because it repaints the whole frame.\n\n**Side effect, counted against the score:** on DeDAu the app's own shot detector no longer finds the cut at frame 191 (shot 5 to 6). The cut is still plain to the eye (`cut191_before_after.jpg`: frames 189 to 192, 002 on top, 003 below). The two car shots now have closer brightness, which lowers the detector's jump. Own-clip cuts went 1.00 → 0.96.

## Measured parts (0 to 1)

| Part | Weight | 002 | 003 |
|---|---|---|---|
| Rebuild: cuts | 7 | 1.000 | 1.000 |
| Rebuild: SSIM | 8 | 0.764 | 0.764 |
| Rebuild: text (OCR) | 5 | 0.892 | 0.892 |
| Rebuild: audio | 5 | 1.000 | 1.000 |
| Own clips: cuts | 15 | 1.000 | 0.962 ▼ |
| Own clips: motion | 15 | 0.765 | 0.765 |
| Own clips: look (colour) | 10 | 0.315 | 0.547 ▲ |
| Own clips: caption place | 10 | 0.690 | 0.686 |
| Own clips: words readable | 10 | 1.000 | 1.000 |
| Own clips: audio | 5 | 1.000 | 1.000 |
| Own clips: self-checks | 5 | 1.000 | 1.000 |
| Own clips: SSIM | 5 | 0.713 | 0.728 ▲ |

## Key numbers

DeDA own: cuts 6/7 (+0 extra), motion 0.74, dE 19.5, caption IoU 0.67, words 1.00, checks 11/11  
Ddtt own: cuts 10/10 (+0 extra), motion 0.79, dE 10.9, caption IoU 0.71, words 1.00, checks 11/11  
DeDA rebuild: SSIM 0.9641/0.9434, text F1 1.0  
Ddtt rebuild: SSIM 0.9892/0.985, text F1 0.7846

Job times (s): own_DeDAuufgn2C 300.1, rebuild_DeDAuufgn2C 320.1, own_DdttsZCqYA5 350.1, rebuild_DdttsZCqYA5 424.1

## Files

- `scores.json`: every measured number.
- `compare.jpg`: the app's contact sheets for both own-clip reels (original on top, copy below, one frame per shot).
- `cut191_before_after.jpg`: frames 189 to 192 of DeDAu, 002 (top) vs 003 (bottom).
