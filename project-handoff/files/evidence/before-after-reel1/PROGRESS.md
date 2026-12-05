# Progress: Reel Copier copy fidelity, 5-hour run

Benchmark and formula: [SCORING.md](SCORING.md). Each row links to its folder. Copy Fidelity is measured by `score.py`; Judge is Claude's own opinion from the frames.

| Iter | Time (CT) | Change | Copy Fidelity /10 | Judge /10 (AI opinion) | Cuts F1 | Events F1 | Layout SSIM | Colour dE | Motion rho | Checks | Render s | Gate | Result |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| [000](iterations/000/notes.md) | 00:37 | Baseline: unchanged claude head b238283 | **5.96** | 4.0 | 0.667 | 0.638 | 0.241 | 24.9 | 0.65 | 11/12 | 176.2 | PASS | baseline |
| [001](iterations/001/notes.md) | 00:44 | Each shot pulled 70 % toward the original shot's light and colour | **6.76** | 5.0 | 0.609 | 0.566 | 0.279 | 8.1 | 0.66 | 11/12 | 268.1 | PASS | kept |
| [002](iterations/002/notes.md) | 00:49 | One grade per shot + gentler contrast (worse colour) | **6.65** | 5.0 | 0.583 | 0.641 | 0.274 | 10.2 | 0.63 | 11/12 | 236.4 | PASS | reverted |
| [003](iterations/003/notes.md) | 00:56 | Auto-assign matches people / no people to the original shot | **7.07** | 5.5 | 0.737 | 0.549 | 0.271 | 7.6 | 0.63 | 12/12 | 317.2 | PASS | kept |
| [004](iterations/004/notes.md) | 01:03 | Auto-assign matches each shot's light layout (top / middle / bottom) | **7.31** | 5.5 | 0.800 | 0.583 | 0.281 | 8.2 | 0.74 | 12/12 | 322.4 | PASS | kept |
| [005](iterations/005/notes.md) | 01:09 | Auto-assign prefers clips near each shot's colour (worse overall) | **7.05** | 5.5 | 0.667 | 0.694 | 0.280 | 6.6 | 0.55 | 11/12 | 322.4 | PASS | reverted |
| [006](iterations/006/notes.md) | 01:18 | Original shot motion measured in the clip scan's units | **7.36** | 5.5 | 0.842 | 0.600 | 0.283 | 7.9 | 0.54 | 12/12 | 348.3 | PASS | kept |
| [007](iterations/007/notes.md) | 01:25 | Auto-assign matches how much of the frame people fill (no gain) | **7.34** | 5.5 | 0.800 | 0.588 | 0.282 | 8.2 | 0.67 | 12/12 | 348.9 | PASS | reverted |
| [008](iterations/008/notes.md) | 01:32 | Higher clip-reuse penalty (better motion/events, but cuts + panel check fell) | **7.24** | 6.0 | 0.727 | 0.667 | 0.287 | 7.9 | 0.74 | 11/12 | 350.5 | PASS | reverted |
| [009](iterations/009/notes.md) | 01:42 | Panel transition: next shot must stand out from the one under it (same render as 006) | **7.36** | 5.5 | 0.842 | 0.600 | 0.283 | 7.9 | 0.54 | 12/12 | 350.2 | PASS | kept |
| [010](iterations/010/notes.md) | 01:49 | Higher clip-reuse penalty again (same result as 008) | **7.24** | 6.0 | 0.727 | 0.667 | 0.287 | 7.9 | 0.74 | 11/12 | 357.0 | PASS | reverted |
| [011](iterations/011/notes.md) | 01:57 | Smooth slow motion: blend neighbouring frames in speed ramps | **7.37** | 6.0 | 0.842 | 0.612 | 0.284 | 7.9 | 0.54 | 12/12 | 339.0 | PASS | kept |
| [012](iterations/012/notes.md) | 02:04 | Stronger shot colour match (70 % -> 85 %) | **7.53** | 6.0 | 0.762 | 0.720 | 0.291 | 4.6 | 0.56 | 12/12 | 341.3 | PASS | kept |
| [013](iterations/013/notes.md) | 02:11 | Photo shots filled from a video hold one sharp frame still | **7.91** | 6.5 | 0.818 | 0.720 | 0.290 | 4.6 | 0.84 | 12/12 | 343.6 | PASS | kept |
| [014](iterations/014/notes.md) | 02:18 | Light-layout match on a 3x3 grid (layout got worse) | **7.81** | 6.5 | 0.818 | 0.654 | 0.287 | 4.5 | 0.83 | 12/12 | 342.1 | PASS | reverted |
| [015](iterations/015/notes.md) | 02:24 | Stronger motion-matching weight (motion did not improve) | **7.83** | 6.5 | 0.783 | 0.769 | 0.282 | 4.2 | 0.79 | 12/12 | 337.2 | PASS | reverted |
| [016](iterations/016/notes.md) | 02:32 | Reframe people toward where the original's person stands | **7.92** | 6.5 | 0.818 | 0.720 | 0.292 | 4.5 | 0.83 | 12/12 | 345.2 | PASS | kept |
| [017](iterations/017/notes.md) | 02:37 | Faster colour match (render 345 s -> 235 s) | **7.92** | 6.5 | 0.818 | 0.720 | 0.292 | 4.4 | 0.83 | 12/12 | 234.8 | PASS | kept |
| [018](iterations/018/notes.md) | 02:42 | Higher clip-reuse penalty, third try (same trade-off) | **7.68** | 6.5 | 0.696 | 0.775 | 0.293 | 4.3 | 0.89 | 11/12 | 247.7 | PASS | reverted |
| [019](iterations/019/notes.md) | 02:47 | Avoid look-alike clips across the original's hard cuts (no gain) | **7.92** | 6.5 | 0.818 | 0.720 | 0.292 | 4.4 | 0.83 | 12/12 | 234.9 | PASS | reverted |
| [020](iterations/020/notes.md) | 02:52 | Stronger light-layout weight (layout up, motion down) | **7.82** | 6.5 | 0.783 | 0.760 | 0.298 | 4.3 | 0.72 | 12/12 | 231.5 | PASS | reverted |
| [021](iterations/021/notes.md) | 02:57 | Full colour match, 100 % (cuts blur, looks painted) | **7.84** | 6.0 | 0.727 | 0.640 | 0.299 | 1.3 | 0.83 | 12/12 | 231.4 | PASS | reverted |
| [022](iterations/022/notes.md) | 03:02 | Stronger people-matching weight (no visible gain) | **7.91** | 6.5 | 0.818 | 0.720 | 0.288 | 4.5 | 0.83 | 12/12 | 228.6 | PASS | reverted |
| [023](iterations/023/notes.md) | 03:11 | Final confirmation run 1 (no code change) | **7.92** | 6.5 | 0.818 | 0.720 | 0.292 | 4.4 | 0.83 | 12/12 | 236.6 | PASS | final |
| [024](iterations/024/notes.md) | 03:11 | Final confirmation run 2 (no code change) | **7.92** | 6.5 | 0.818 | 0.720 | 0.292 | 4.4 | 0.83 | 12/12 | 243.8 | PASS | final |
