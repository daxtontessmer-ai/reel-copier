# Iteration 008: motion target halfway between rank and absolute level (REVERTED)

- **Code commit measured:** `1f2e4fd` (scored 2026-12-04 07:42:15 UTC = 01:42 CT, Dec 4 2026)
- **Copy Fidelity:** 8.79 (iteration 007) → **8.72**
- **Judge (AI opinion, not measured):** 6.8 → **6.6**. Worse by eye on DdttsZCqYA5: calm moments got busier handheld windows (shot 9 and shot 1 shake more than before), which reads less like the steady originals.
- **Kept or reverted:** reverted

## What changed

remake/auto.py _motion_levels(): each shot's motion target was the average of its rank among the reel's shots and its absolute level among the user's footage, instead of the rank alone (capped).

## Why

Motion feel was the weakest part after colour (0.77). Result: worse (8.79 -> 8.72). The template's motion units convert to the media samples' units as an upper estimate, so almost every DdttsZCqYA5 shot came out as busier than 98% of the user's footage, and calm shots were given busy windows (shot 9: copy motion 2.27 -> 6.22 vs the original's 1.02; shot 1: 4.52 -> 9.88 vs 5.37). Rank correlation fell 0.86 -> 0.75. Code reverted (git revert of 1f2e4fd); this folder stays as the record.

## Measured parts (0 to 1)

| Part | Weight | 007 | 008 |
|---|---|---|---|
| Rebuild: cuts | 7 | 1.000 | 1.000 |
| Rebuild: SSIM | 8 | 0.916 | 0.916 |
| Rebuild: text (OCR) | 5 | 0.892 | 0.892 |
| Rebuild: audio | 5 | 1.000 | 1.000 |
| Own clips: cuts | 15 | 0.976 | 0.976 |
| Own clips: motion | 15 | 0.773 | 0.730 ▼ |
| Own clips: look (colour) | 10 | 0.722 | 0.727 ▲ |
| Own clips: caption place | 10 | 0.688 | 0.681 ▼ |
| Own clips: words readable | 10 | 1.000 | 1.000 |
| Own clips: audio | 5 | 1.000 | 1.000 |
| Own clips: self-checks | 5 | 1.000 | 1.000 |
| Own clips: SSIM | 5 | 0.746 | 0.748 |

## Key numbers

DeDA own: cuts 7/7 (+0 extra), motion 0.75, dE 12.5, caption IoU 0.65, words 1.00, checks 11/11  
Ddtt own: cuts 10/10 (+1 extra), motion 0.71, dE 6.8, caption IoU 0.71, words 1.00, checks 11/11  
DeDA rebuild: SSIM 0.9931/0.9913, text F1 1.0  
Ddtt rebuild: SSIM 0.9892/0.985, text F1 0.7846

Job times (s): own_DeDAuufgn2C 268.1, rebuild_DeDAuufgn2C 274.1, own_DdttsZCqYA5 308.1, rebuild_DdttsZCqYA5 370.1

## Files

- `scores.json`: every measured number.
- `compare.jpg`: the app's contact sheets for both own-clip reels (original on top, copy below, one frame per shot).
