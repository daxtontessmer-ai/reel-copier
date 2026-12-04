# Iteration 001: find the template's own fonts when laying out words

- **Code commit measured:** `0d0023c` (scored 2026-12-04 06:37:13 UTC = 00:37 CT, Dec 4 2026)
- **Copy Fidelity:** 2.26 (iteration 000) → **8.19**
- **Judge (AI opinion, not measured):** 0.0 → **6.0**. Cuts land on the same beats and the caption has the same font, size and place. But the footage is dark car interiors where the original is bright outdoor scenery, DeDAu's clips sit in a thin 16:9 strip instead of the square, and the word 'hit' is missing from the caption.
- **Kept or reverted:** kept

## What changed

`auto.apply_words` now adds the template's `fonts/` folder to the font search list before it measures and lays out the user's words (one line, in `phase-16-cloud-1/remake/auto.py`). Before, only the renderer added it, and that runs later.

## Why

In iteration 000 both Auto-make runs crashed with `FileNotFoundError: Caladea-Regular` / `InterDisplay-SemiBold`. The fonts ship inside each template, but were looked up too early. Any computer without those fonts installed (a new teammate, this VM) could not make a reel at all. This is the single weakest area possible: 75 of the 100 points scored 0.

## Measured parts (0 to 1)

| Part | Weight | 000 | 001 |
|---|---|---|---|
| Rebuild: cuts | 7 | 1.000 | 1.000 |
| Rebuild: SSIM | 8 | 0.764 | 0.764 |
| Rebuild: text (OCR) | 5 | 0.892 | 0.892 |
| Rebuild: audio | 5 | 1.000 | 1.000 |
| Own clips: cuts | 15 | 0.000 | 1.000 ▲ |
| Own clips: motion | 15 | 0.000 | 0.765 ▲ |
| Own clips: look (colour) | 10 | 0.000 | 0.315 ▲ |
| Own clips: caption place | 10 | 0.000 | 0.679 ▲ |
| Own clips: words readable | 10 | 0.000 | 0.938 ▲ |
| Own clips: audio | 5 | 0.000 | 1.000 ▲ |
| Own clips: self-checks | 5 | 0.000 | 1.000 ▲ |
| Own clips: SSIM | 5 | 0.000 | 0.713 ▲ |

## Key numbers

DeDA own: cuts 7/7 (+0 extra), motion 0.75, dE 31.9, caption IoU 0.64, words 0.88, checks 11/11  
Ddtt own: cuts 10/10 (+0 extra), motion 0.78, dE 18.8, caption IoU 0.71, words 1.00, checks 11/11  
DeDA rebuild: SSIM 0.9641/0.9434, text F1 1.0  
Ddtt rebuild: SSIM 0.9892/0.985, text F1 0.7846

Job times (s): own_DeDAuufgn2C 264.1, own_DdttsZCqYA5 300.1, rebuild_DeDAuufgn2C 314.1, rebuild_DdttsZCqYA5 396.1

## Files

- `scores.json`: every measured number.
- `compare.jpg`: the app's contact sheets for both own-clip reels (original on top, copy below, one frame per shot).
