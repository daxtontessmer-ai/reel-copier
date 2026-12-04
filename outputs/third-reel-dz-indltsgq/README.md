# Third reel — DZ-InDltsgq

**These scores are not comparable to the benchmark set.** The benchmark is
`DboTvwWBLWT` filled with the 11-clip set (`iterations/clips_sha256.txt`),
which scored 5.96 then 7.92. This run uses the repo’s `user_clips/` set
(C0128–C0133 plus the DAX stills), the same clip set as
`outputs/second-reel-dec4/`. Do not line the numbers up.

| | |
|---|---|
| Reel | `targets/DZ-InDltsgq.mp4` (Instagram `DZ-InDltsgq`) |
| Detected | 11 shots, 422 frames, 14.067 s, 30 fps, 1916×1078. The cut detector and the shipped template agree on the same 11 frame spans. |
| Template | `phase-16-cloud-1/templates/DZ-InDltsgq` (shipped, not rebuilt) |
| Clips | `user_clips/` |
| Scorer | `iterations/score.py` |
| Before | commit `b238283`, muted reel-wide grade |
| After | this branch: each shot matched 100% to the original shot’s colour. Other templates stay at the benchmark’s 85%. |

## Copy Fidelity

| run | Copy Fidelity /10 | kept? |
|---|---|---|
| Before, baseline `b238283` | **6.88** | the before video |
| Dec 4 code, still the muted reel-wide grade | **6.72** | no |
| Per-shot colour match at 85% | **7.61** | no, the next try scored higher |
| Per-shot colour match at 100% (muted reels only) | **7.73** | yes, the after video |

Before to after: **6.88 → 7.73** (+0.85). The Dec 4 assignment with the old muted grade did not improve on the baseline, so it is not the after video. Turning that muted reel onto the same per-shot match the other templates use, then taking it all the way (100%) instead of 85%, is what raised the score. 100% was reverted on the Dbo benchmark (7.92 → 7.84); here it went 7.61 → 7.73, and only a muted reel takes 100%. `DZ-InDltsgq` is the only shipped template that meets the muted test.

## Component metrics

| part | Before (6.88) | After (7.73) |
|---|---|---|
| cuts F1 (1-frame tol) | 0.909 (10 matched, 0 missing, 2 extra) | 0.818 (9 matched, 1 missing, 3 extra) |
| events F1 (2-frame tol) | 0.815 | 0.800 |
| audio lag / corr | 0.0 ms / 0.9996 | 0.0 ms / 0.9996 |
| layout SSIM (96×54 blurred) | mean 0.182 | mean 0.284 |
| colour mean ΔE (lower better) | 15.89 | 1.90 |
| motion Spearman / mean \|log2\| gap | 0.52 / 1.76 | 0.40 / 1.46 |
| clean (black / frozen) | 0 / 1 | 0 / 0 |
| self-checks | 11 / 11 | 11 / 11 |
| variety reused fraction | 0.0 | 0.0 |
| full-frame SSIM (recorded only) | 0.643 | 0.712 |
| render wall seconds | 143.2 | 109.2 |

Colour is the gain (ΔE 15.89 → 1.90). Cuts are a bit worse: two extra cuts are inside the user clips on both renders, and the full colour match moves one more.

The two tries that were not kept are in [trials/dec4-muted-scores.json](trials/dec4-muted-scores.json) (6.72) and [trials/pershot-85-scores.json](trials/pershot-85-scores.json) (7.61).

## Files

| file | what |
|---|---|
| [before.mp4](before.mp4) | baseline render, Copy Fidelity 6.88 |
| [after.mp4](after.mp4) | kept render, Copy Fidelity 7.73 |
| [side_by_side_before.mp4](side_by_side_before.mp4) | original \| before, source size, H.264 |
| [side_by_side_after.mp4](side_by_side_after.mp4) | original \| after, source size, H.264 |
| [three_way.mp4](three_way.mp4) | stacked Original / Before / After with labels |
| [contact_sheet.png](contact_sheet.png) | same moments, 3 rows × 11 slot midpoints |
| [before/scores.json](before/scores.json) | full score dump, before |
| [after/scores.json](after/scores.json) | full score dump, after |
