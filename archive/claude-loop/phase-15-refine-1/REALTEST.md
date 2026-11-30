# Phase 15 real-reel test (Oct 31, 2026)

These are the same 5 TikToks as `/workspace/rc-realtest/RESULTS.md` (`/workspace/rc-realtest/inputs/r1..r5`).

**Before** means phase 14, from `/workspace/rc-realtest/out/status.tsv` and the `tpl.json` files there. That
run used a 900 s timeout, and its seconds column is blank (`bc` was missing).

**After** means this folder. For each reel I ran, in order, with `timeout 600` and a **fresh analysis
cache** (`REELCOPIER_CACHE=/tmp/rt15/cache`):

```sh
python3 reelcopier15.py textanim $reel -o textanim.json
python3 reelcopier15.py template $reel -o tpl.json
python3 reelcopier15.py render tpl.json -o render.mp4
```

So `template` reused only what `textanim` had just computed (the cut list, Layer 5 and Layer 13). The
machine is a shared 8-core box that other jobs were also using (load average 10–23 during the run), so the
times are pessimistic and noisy.

## Exit codes and seconds

| reel | textanim before | textanim after | template before | template after | render before | render after |
|---|---|---|---|---|---|---|
| r1 blackout (38 s, 30 fps) | **1** (ffmpeg exit 244) | **0**, 24.5 s | 0 | 0, 78.3 s | 0 | 0, 10.4 s |
| r2 captions (19 s, 29.97 fps) | **1** (exit 244) | **0**, 23.9 s | 0 | 0, 22.4 s | 0 | 0, 12.3 s |
| r3 zoom (35 s, 30 fps) | **1** (exit 244) | **0**, 29.2 s | 0 | 0, 43.1 s | 0 | 0, 34.8 s |
| r4 color (60 s, 23.976 fps) | 0, > 10 min | **0, 36.3 s** | 0 | 0, 588.7 s | 0 | 0, 66.6 s |
| r5 talking (110 s, 60 fps HEVC) | **124** (timeout 900 s) | **0, 291.0 s** | **124** (timeout 900 s) | **0, 497.9 s** | 0 (L13 skipped) | 0, 56.9 s |

All 15 commands succeeded (before: 3 crashes and 2 timeouts).

- **Layer 13 itself** (with Layer 5's items given) takes 10–33 s per reel: r1 9.8 s, r2 12.9 s, r3 9.5 s,
  r4 11.7 s, **r5 32.7 s**.
- The r5 `textanim` command's 291 s is almost all **Layer 5**, finding the 65 text boxes in 6,615 frames of
  1080x1920 HEVC. With the host idle it measured 139 s; phase 14's Layer 5 took 329 s.
- `template` on r4 and r5 is bounded by **L10 layouts** (r4: 578 s under load, 332 s alone) and **L9 zoom**
  (r5: 468 s). Both ran in parallel with the other layers. The sum of the layer times was 1219 s (r4) and
  777 s (r5), so the process pool roughly halved the wall time. L9 is unchanged phase-14 code.
- **A second build is fast:** with everything cached, a rebuild is just the sequential chain (`misses 0`,
  checked in `tests/test_phase15.py`).

## Counts per layer (before → after)

| layer | r1 | r2 | r3 | r4 | r5 |
|---|---|---|---|---|---|
| L1b slots | 16 → 16 | 5 → 5 | 5 → 5 | 43 → 43 | 31 → 31 |
| L4 types | photo 2, video 14 → **video 14, screen 2** | photo 1, video 4 → same | video 5 → same | photo 11, video 32 → **photo 4, video 32, screen 7** | photo 9, video 22 → **photo 5, video 22, screen 4** |
| L5 text items | 9 → 9 | 21 → 21 | 19 → 19 | 28 → 28 | 65 → 65 (identical boxes/frames) |
| L6 talking | 1.0–37.2 → same | 0.1–15.7, 16.6–18.4 → same | 0.5–34.8 → same | **none → 1.0–4.7** (opener, under music), 11.5–13.4, 53.8–55.7 (low confidence) | 0.5–109.7 → same |
| L8 sfx hits | **30 → 12** | 8 → 2 | 18 → 4 | 13 → 11 | **61 → 14** |
| L10 non-full slots | 13 → **5** | 2 → 1 | 3 → 2 | **38 → 14** | **19 → 2** |
| L10 detail after | full 11, pip 1, clip-over-clip 4 | full 4, clip-over-clip 1 | full 3, clip-over-clip 2 | full 29, split 9, pip 2, clip-over-clip 3 | full 29, pip 2 |
| L13 textanim | **crash** → 9 items, 9 animated | **crash** → 21 items, 19 animated | **crash** → 19 items, 18 animated | 28 items, 20 animated → 28, 21 animated | **timeout** → 65 items, 46 animated |

Notes:

- **L4.** The PHOTO slots that became `screen` are the CapCut/app UI screens (checked by eye on frames of r1
  slots 3 and 9, and r4 slots 1, 13, 15 and 37). r4 slot 42, a still "before/after" graphic, is also
  `screen`. The 4 photos left on r4 (slots 20, 30, 31, 34) are app screens showing a photo or a grid of
  thumbnails. They are borderline and still read as PHOTO. No slot in these reels is black for its whole
  length (the blackouts in r1 sit inside longer slots), so `black` is only exercised by the synthetic test.
- **L8.** Speech-filtered hits are kept in `sfx.rejected` with the reason `speech: …`. r4 (no talking
  detected before) lost 2 hits that fall in its new under-music sections.
- **L10.** The 9 remaining r4 "splits" are screen-recording slots whose UI layout really does persist
  (editor panels). Rejected layouts record why in `evidence.rejected_layout`.
- **Render.** Every render places 0 animated text items. That is because the items have **no wording**
  (no tesseract here, no sidecar). Phase 14 behaved the same way. With wording (OCR, a sidecar or
  `text set`) the animated drawtext is used; the synthetic tests cover that path.
- I also tried a cheaper L10 check (6 frames per half, skipped for short slots). It was not faster on r4
  (L10 took 488 s alone, under load) and let 20 layouts through instead of 14, so it was reverted. The
  numbers above are from the shipped version.

## After the run

The full unit suite (182 tests) found one regression: a synthetic letterboxed clip over plain bars tripped
L10's still-screen rule (hard edges 0.010). L10 now needs ≥ 0.02 hard edges for that rule; the real UI
frames measure 0.022–0.098. I re-ran L10 alone on r1–r5 with the final code: the counts are **identical** to
the table above.
