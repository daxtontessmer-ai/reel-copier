# Iteration 005: colour step also matches contrast

- **Code commit measured:** `7f3d217` (scored 2026-12-04 07:15:41 UTC = 01:15 CT, Dec 4 2026)
- **Copy Fidelity:** 8.54 (iteration 004) → **8.74**
- **Judge (AI opinion, not measured):** 6.6 → **6.8**. Copies are visibly lighter and less harsh, closer to the bright outdoor originals (look_before_after.jpg). The darkest shots get slightly lifted blacks but do not look washed out. Still clearly car-interior footage against mountain originals.
- **Kept or reverted:** kept

## What changed

shot_look() in remake/render.py: after the gamma that moves a clip's mean lightness 60% toward the original shot, the lightness curve now also stretches or squeezes the clip's contrast half of the way toward the original's (factor kept between 0.75 and 1.25), and an offset makes sure the planned lightness is really reached. _lab_stats() now also returns the mean per-frame lightness spread, for the original shots and the user's clips.

## Why

Light and colour was the weakest measured part (0.55). The per-shot numbers in 004 showed the copies about 10 lightness points darker than the originals and often much harsher (spread 34 vs 19 on DdttsZCqYA5 shot 7, 34 vs 17 on DeDAuufgn2C shot 8). The gamma limit (0.55) also kept some shots from reaching their planned lightness. Side effect: both cut detections are now perfect (frame 191 on DeDAuufgn2C is found again, and the false cut at frame 448 on DdttsZCqYA5 is gone). The plans did not change, so this comes from the detector seeing the new brightness; I did not check further why.

## Measured parts (0 to 1)

| Part | Weight | 004 | 005 |
|---|---|---|---|
| Rebuild: cuts | 7 | 1.000 | 1.000 |
| Rebuild: SSIM | 8 | 0.916 | 0.916 |
| Rebuild: text (OCR) | 5 | 0.892 | 0.892 |
| Rebuild: audio | 5 | 1.000 | 1.000 |
| Own clips: cuts | 15 | 0.938 | 1.000 ▲ |
| Own clips: motion | 15 | 0.765 | 0.773 ▲ |
| Own clips: look (colour) | 10 | 0.547 | 0.636 ▲ |
| Own clips: caption place | 10 | 0.691 | 0.688 |
| Own clips: words readable | 10 | 1.000 | 1.000 |
| Own clips: audio | 5 | 1.000 | 1.000 |
| Own clips: self-checks | 5 | 1.000 | 1.000 |
| Own clips: SSIM | 5 | 0.728 | 0.744 ▲ |

## Key numbers

DeDA own: cuts 7/7 (+0 extra), motion 0.77, dE 16.6, caption IoU 0.66, words 1.00, checks 11/11  
Ddtt own: cuts 10/10 (+0 extra), motion 0.78, dE 9.5, caption IoU 0.72, words 1.00, checks 11/11  
DeDA rebuild: SSIM 0.9931/0.9913, text F1 1.0  
Ddtt rebuild: SSIM 0.9892/0.985, text F1 0.7846

Job times (s): own_DeDAuufgn2C 260.1, rebuild_DeDAuufgn2C 296.1, own_DdttsZCqYA5 318.1, rebuild_DdttsZCqYA5 386.1

## Files

- `scores.json`: every measured number.
- `compare.jpg`: the app's contact sheets for both own-clip reels (original on top, copy below, one frame per shot).
- `look_before_after.jpg`: the same moments of both copies at iteration 004 and 005 (one frame every 1.6 s), to check the colour change by eye.
