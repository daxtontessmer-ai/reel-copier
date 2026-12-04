# Iteration 004: round crop edges to the nearest pixel

- **Code commit measured:** `bee7ac7` (scored 2026-12-04 07:06:14 UTC = 01:06 CT, Dec 4 2026)
- **Copy Fidelity:** 8.44 (iteration 003) → **8.54**
- **Judge (AI opinion, not measured):** 6.6 → **6.6**. Own-clip copies look the same as 003. The rebuild fix (no 1-pixel stretch) is real in the numbers (SSIM 0.964 -> 0.993) but too small to see at contact-sheet size, so no visual credit.
- **Kept or reverted:** kept

## What changed

cover() in remake/render.py cut the crop box with int(), which rounds down. DeDAuufgn2C's 16:9 strip (box 0.2188-0.7812 of 1920 rows) came out 1079 rows tall and was stretched back to 1080. Edges now round to the nearest pixel, so the strip is copied 1:1.

## Why

The rebuild of DeDAuufgn2C had the lowest picture match of the rebuilds (SSIM 0.964). Every frame was resampled by one pixel. Side effect: the DdttsZCqYA5 copy gets one extra detected cut at frame 448. The plan is identical to 003; that shot opens with a hand over the lens that whips to the sky, and the 1-pixel change tipped the detector over its threshold. The shot looked the same in 003 (checked frames 445-450 of both).

## Measured parts (0 to 1)

| Part | Weight | 003 | 004 |
|---|---|---|---|
| Rebuild: cuts | 7 | 1.000 | 1.000 |
| Rebuild: SSIM | 8 | 0.764 | 0.916 ▲ |
| Rebuild: text (OCR) | 5 | 0.892 | 0.892 |
| Rebuild: audio | 5 | 1.000 | 1.000 |
| Own clips: cuts | 15 | 0.962 | 0.938 ▼ |
| Own clips: motion | 15 | 0.765 | 0.765 |
| Own clips: look (colour) | 10 | 0.547 | 0.547 |
| Own clips: caption place | 10 | 0.686 | 0.691 |
| Own clips: words readable | 10 | 1.000 | 1.000 |
| Own clips: audio | 5 | 1.000 | 1.000 |
| Own clips: self-checks | 5 | 1.000 | 1.000 |
| Own clips: SSIM | 5 | 0.728 | 0.728 |

## Key numbers

DeDA own: cuts 6/7 (+0 extra), motion 0.74, dE 19.5, caption IoU 0.67, words 1.00, checks 11/11  
Ddtt own: cuts 10/10 (+1 extra), motion 0.79, dE 10.9, caption IoU 0.71, words 1.00, checks 11/11  
DeDA rebuild: SSIM 0.9931/0.9913, text F1 1.0  
Ddtt rebuild: SSIM 0.9892/0.985, text F1 0.7846

Job times (s): own_DeDAuufgn2C 276.1, rebuild_DeDAuufgn2C 296.1, own_DdttsZCqYA5 330.1, rebuild_DdttsZCqYA5 398.1

## Files

- `scores.json`: every measured number.
- `compare.jpg`: the app's contact sheets for both own-clip reels (original on top, copy below, one frame per shot).
- `frames445-450_ddtt_copy.jpg`: frames 445-450 of the DdttsZCqYA5 copy (60 fps). The cut is at 446; the hand-over-lens whip at 447-448 is what the detector counted as an extra cut.
