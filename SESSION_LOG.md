# Session log

## 2026-10-29: Layer 1 (MVP): cut timestamps on a basic timeline

**Built**
- `layers/timing.py`: hard-cut detector, stdlib only, with ffmpeg/ffprobe via subprocess
  (looked up on PATH, then `~/bin`). It decodes a 36×64 rgb24 pipe and scores each frame with
  motion-compensated luma MAD plus 3×3 regional histograms. It then picks cuts with a side-aware
  adaptive threshold and rejects single-frame flashes. Cut time = PTS of the first frame of the new clip.
- `reelcopier.py`: CLI `cuts [--json]`, `serve` (127.0.0.1:8765, Range support for video
  seeking, uploads, results cache), and `snapshot` (self-contained HTML).
- `web/index.html`: player, timeline (clip blocks with thumbnails, cut markers, playhead),
  cut and clip tables, click-to-seek, frame stepping, and the Timing layer on/off toggle.
  No external assets.
- `tests/test_timing.py`: reference-reel accuracy, CLI and snapshot checks, and synthetic
  threshold cases.

**Result on `test_reels/Story_RiversAndRoads.mp4`** (30 fps, 729 frames, 24.30 s): 10 cuts at
2.50, 4.50, 7.00, 9.00, 11.50, 13.00, 15.50, 18.00, 19.00, 21.00 s. I checked them frame by frame
against contact sheets: every one is frame-exact, and there are no false cuts. The 13.00 to 15.50 s
clip is one continuous whip-pan shot, which was the main false-cut trap. The weakest real cut
(19.00 s, next to a fast pan) scores 3.7× its baseline. The strongest non-cut scores 2.2×.
The threshold is 2.8×.

**Notes / not verified**
- I could not screenshot the live server page with headless Chrome in this sandbox (it hung on
  every http:// URL). I checked the API, Range responses, upload and path-traversal guards with
  curl. A headless screenshot of the static snapshot, which uses the same rendering code,
  looked right. Daxton still needs to check the live page in Safari or Chrome on the Mac.
- `-fps_mode` needs ffmpeg 5.1 or newer.
- Tuned on one reel so far. Run more reference Reels through it before relying on the thresholds.

**Gate:** waiting for Daxton to check the "Works when" list. After that, tag `layer-1-done`.
No new dependencies.
