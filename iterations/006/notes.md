# Iteration 006: stronger colour pull

- **Code commit measured:** `8b66086` (scored 2026-12-04 07:24:44 UTC = 01:24 CT, Dec 4 2026)
- **Copy Fidelity:** 8.74 (iteration 005) → **8.79**
- **Judge (AI opinion, not measured):** 6.8 → **6.8**. Only a little lighter and warmer than 005 (look_before_after.jpg); it does not look like a filter, but it is not a visible step up either. The hand-over-lens whip at 7.4 s on DdttsZCqYA5 is still there.
- **Kept or reverted:** kept

## What changed

remake/render.py: LOOK_L 0.6 -> 0.8 (share of the way a clip's mean lightness moves toward the original shot's) and LOOK_AB 0.4 -> 0.55 (same for its tint). The tint cap (12 Lab units) is unchanged.

## Why

Light and colour was still the weakest measured part (0.64). In 005 the copies were still about 6 lightness points darker than the originals and the tint gap was large (green forest and warm light in DeDAuufgn2C). Checked by eye that the stronger pull does not look like a filter. The DdttsZCqYA5 copy's extra detected cut at frame 448 is back: it is the real hand-over-lens whip at the start of that shot (see 004), not a new problem. The plans did not change.

## Measured parts (0 to 1)

| Part | Weight | 005 | 006 |
|---|---|---|---|
| Rebuild: cuts | 7 | 1.000 | 1.000 |
| Rebuild: SSIM | 8 | 0.916 | 0.916 |
| Rebuild: text (OCR) | 5 | 0.892 | 0.892 |
| Rebuild: audio | 5 | 1.000 | 1.000 |
| Own clips: cuts | 15 | 1.000 | 0.976 ▼ |
| Own clips: motion | 15 | 0.773 | 0.773 |
| Own clips: look (colour) | 10 | 0.636 | 0.722 ▲ |
| Own clips: caption place | 10 | 0.688 | 0.688 |
| Own clips: words readable | 10 | 1.000 | 1.000 |
| Own clips: audio | 5 | 1.000 | 1.000 |
| Own clips: self-checks | 5 | 1.000 | 1.000 |
| Own clips: SSIM | 5 | 0.744 | 0.746 |

## Key numbers

DeDA own: cuts 7/7 (+0 extra), motion 0.76, dE 12.6, caption IoU 0.65, words 1.00, checks 11/11  
Ddtt own: cuts 10/10 (+1 extra), motion 0.78, dE 6.7, caption IoU 0.72, words 1.00, checks 11/11  
DeDA rebuild: SSIM 0.9931/0.9913, text F1 1.0  
Ddtt rebuild: SSIM 0.9892/0.985, text F1 0.7846

Job times (s): own_DeDAuufgn2C 268.1, rebuild_DeDAuufgn2C 296.1, own_DdttsZCqYA5 320.1, rebuild_DdttsZCqYA5 386.1

## Files

- `scores.json`: every measured number.
- `compare.jpg`: the app's contact sheets for both own-clip reels (original on top, copy below, one frame per shot).
- `look_before_after.jpg`: the same moments of both copies at iteration 005 and 006 (one frame every 1.6 s).
