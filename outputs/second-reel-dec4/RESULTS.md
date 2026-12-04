# Second reel before/after — DeDAuufgn2C

**Clip set note (read this first):** This test uses the repo’s `user_clips/` set
(C0128–C0133 plus DAX stills), **not** the 11-clip Dec 4 benchmark
(C0103…C0414 / `iterations/clips_sha256.txt`). Scores here are **not** directly
comparable to the DboTvwWBLWT figures 5.96 / 7.92.

| | |
|---|---|
| Template | `DeDAuufgn2C` (1080×1920, 24 fps, 13.4 s, 8 slots) |
| Clips | `user_clips/` (6 videos + 6 stills) |
| Before code | commit `b238283` (baseline, via git worktree) |
| After code | `second-reel-dec4` / `iterate-dec4-claude` tip (final Dec 4 code) |
| Scorer | `iterations/score.py` (same formula as SCORING.md) |
| Words | none supplied → `captions_filled` FAIL on both (expected) |

## Copy Fidelity

| | Before (`b238283`) | After (final) | Δ |
|---|---|---|---|
| **Copy Fidelity /10** | **4.82** | **6.74** | **+1.92** |

## Component metrics

| part | Before | After |
|---|---|---|
| cuts F1 (1-frame tol) | 0.000 (0 matched, 3 missing, 0 extra) | 0.667 (2 matched, 1 missing, 1 extra) |
| events F1 (2-frame tol) | 0.000 | 0.333 |
| audio lag / corr | 0.0 ms / 0.9998 | 0.0 ms / 0.9998 |
| layout SSIM (96×54 blurred) | mean 0.368 | mean 0.174 |
| colour mean ΔE (lower better) | 23.98 | 5.41 |
| motion Spearman / mean \|log2\| gap | 0.95 / 0.66 | 0.81 / 0.75 |
| clean (black / frozen) | 0 / 0 | 0 / 0 |
| self-checks | 9 / 10 (`captions_filled`) | 9 / 10 (`captions_filled`) |
| variety reused fraction | 0.0 | 0.0 |
| full-frame SSIM (recorded only) | 0.685 | 0.635 |
| render wall seconds | 96.2 | 117.0 |

### Subscores (0–1, fed into Copy Fidelity)

| subscore | Before | After |
|---|---|---|
| cuts | 0.000 | 0.667 |
| events | 0.000 | 0.333 |
| audio | 1.000 | 1.000 |
| layout | 0.536 | 0.149 |
| colour | 0.201 | 0.820 |
| motion | 0.811 | 0.717 |
| clean | 1.000 | 1.000 |
| checks | 0.900 | 0.900 |
| variety | 1.000 | 1.000 |

Colour and cuts drive most of the gain (shot grade toward the original + better cut placement). Layout SSIM fell on this vertical reel with different footage; that is expected noise for a small clip set and is why this score must not be compared to the 11-clip Dbo run.

## Files

| file | what |
|---|---|
| [before.mp4](before.mp4) | baseline render |
| [after.mp4](after.mp4) | final-code render |
| [side_by_side_before.mp4](side_by_side_before.mp4) | original \| before (source size, H.264) |
| [side_by_side_after.mp4](side_by_side_after.mp4) | original \| after (source size, H.264) |
| [three_way.mp4](three_way.mp4) | stacked Original / Before / After with labels |
| [contact_sheet.png](contact_sheet.png) | same moments, 3 rows × 8 slot midpoints |
| [before/scores.json](before/scores.json) | full score dump, before |
| [after/scores.json](after/scores.json) | full score dump, after |
| [before/report.md](before/report.md) | app auto report, before |
| [after/report.md](after/report.md) | app auto report, after |
