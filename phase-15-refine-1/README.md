# Reel Format Copier, phase 15: refine 1

Phase 15 is a copy of `phase-14-layer13-textanim/`. It fixes what the real-reel test found
(`/workspace/rc-realtest/RESULTS.md`, 5 TikToks) and what came up when rendering Daxton's own footage into
those templates. Everything still runs locally with the Python 3 standard library plus `ffmpeg`/`ffprobe`.
There are no pip installs, no network calls and no models.

The real-reel before/after numbers are in **[REALTEST.md](REALTEST.md)**. The Layer 13 feature docs (template
JSON, page, render hook) are unchanged; they are in `../phase-14-layer13-textanim/README.md`.

## What changed

### 1. Layer 13 no longer crashes, and is fast (`layers/textanim.py`, VERSION 2)

- **The crash.** Phase 14 fetched frames with `select='between(n,a,a)+between(n,b,b)+…'`, one term per
  sampled frame. ffmpeg's expression parser fails past ~100 terms (exit 244). That happened on any caption
  that stays up for a few seconds, so r1, r2 and r3 crashed.
- **The fix.** A `Frames` store does **one sequential decode per analysis size**. It scales only every
  `stride`-th frame (a one-term `select='not(mod(n,K))'`), keeps the frames it needs in a temp file, and
  stops ffmpeg after the last one: two decodes per reel (270x480 for the animation, 540x960 on a 4-frame grid
  for outline/shadow), run at the same time, shared by every text item. Phase 14 did ~5 decodes *per item*.
- **Sampling ≤ 30 fps.** A 60 fps reel is measured on every 2nd frame; durations are scaled back.
- **Faster maths.** The text-colour mask is vectorised with `bytes.translate` and big-integer lane
  arithmetic (no numpy); the shift/scale search caches each transform's index lists per item.

### 2. Faster templates (`layers/fastbuild.py`, `reelcopier15.py`)

- **Analysis cache by file hash.** Every layer's `analyze()` is wrapped. Results go to
  `outputs/cache/analysis/` (or `$REELCOPIER_CACHE`), keyed by layer + VERSION + **SHA-1 of the video** + the
  slot timing + the sections it reads + its arguments. JSON only; `cache-info` / `cache-clear`.
- **Independent layers in parallel.** `template` runs L2–L6, L9, L10, L11 in a process pool (L8 after L6,
  L12 after L11, L13 after L5), then the unchanged sequential chain runs on cache hits.
- **Same results, less time**, checked against the previous output on the real reels:
  - Layer 5: parallel detection + seeking refinement (constant-frame-rate reels), chunked selects.
  - Layer 10: the block matcher (`_shift2`) sums rows with C-level iteration: r4 332 s → 89 s.
  - Layer 9: the Gauss-Newton fit is unrolled, and slots are tracked in parallel processes: r5 584 s → 57 s.

### 3. Tuning from the real-reel test

| Layer | Problem on real reels | Fix |
|---|---|---|
| **L4** photo/video (`media_type.py` v2) | Black frames and static app screens were called PHOTO | New slot types **`black`** (a blackout) and **`screen`** (app UI, screenshot, still graphic: ≥ 65 % exactly-flat pixels with hard edges). |
| **L8** sfx (`sfx.py` v2) | Speech plosives counted as clicks/whooshes (30 on r1, 61 on r5) | Inside Layer 6's voice regions a click/whoosh must sit on a cut or be ≥ 18 dB over the bed. |
| **L6** voiceover (`voiceover.py` v2) | r4's opener (talking over music) was missed | A second pass for speech under music (pitch glide, syllable peaks, voiced share over 2 s spans), `under_music: true`, low confidence. |
| **L10** layouts (`layout.py` v3) | Screen recordings / phone UI became split screen or PiP (r4: 38 of 43 slots) | A layout must give the same panels in both halves of the slot and not be a still UI screen. Its **confidence** is now detection score × persistence × panel motion. |

### 4. Your footage fills the frame (`layers/fullframe.py`)

The example renders put Daxton's 16:9 clips into the original's detected boxes, so they came out as small
insets over a blurred copy or a grey placeholder, at the reference's size (720x1280 for r1). Now:

- **Always 1080x1920** (SPEC §5): every render is a 1080x1920 copy of the template (layout panels re-placed
  from their fractions). Every fill is scaled to cover and **center-cropped**, so a 16:9 clip or a landscape
  photo fills the 9:16 frame with no bars. This is hooked into every render path, including the loop modes.
- **Full frame unless the layout is really copied.** A slot gets its detected layout only if Layer 10 is
  confident (≥ 0.9) **and** it isn't a single clip in a box (over its own blur or a colour) **and** every
  panel that shows a clip has one of yours. Otherwise your clip renders full frame, and the render result
  lists why (`layout_fullframe`). A layout you choose yourself (page or `layout-set`) is always copied.
  Detected layouts that don't qualify get `apply: false` in the template (shown "not copied" on the page).
- **Big photos are pre-scaled** to just cover 1620x2880 (1.5x the output, never upscaled) before the render.
  Twenty-seven 20 MP camera JPEGs in one filter graph exhausted memory on r4.

### 5. Captions fit the safe area (`layers/captionfit.py`)

Layer 5 (static) and Layer 13 (animated) text used to be sized with a 0.6 em glyph estimate, shrunk at most to
half size and only kept 10 px inside the frame, so longer wording ran off the screen. Now both renders use
`captionfit`:

- words are **measured** with the real font (drawtext's own widths), and the final lines are checked exactly;
- the wording is **wrapped** to the safe-area width (balanced lines) and **shrunk** until the block fits:
  first one more line at ≤ 15 % smaller, then up to 5 lines, down to 30 px; the block stays at most 2.5x the
  original box's height (or 22 % of the screen); a word longer than a line is broken only at 30 px;
- the block keeps the original's alignment and top/middle/bottom anchoring, then moves **inside the safe
  area** (6 % of the width each side, 8 % top, 16 % bottom for the Reels header, caption and buttons);
- captions on screen **at the same time don't overlap**: each takes the free band nearest its own place,
  shrinking if needed.

The page's preview uses a JS mirror of the same rules (checked against Python in `test_layer5`).

### 6. The render carries the original song; synthetic sound effects are opt-in

**Every render now carries the reference reel's own audio track by default**, starting at the reference's
first video frame and trimmed to the copied format. Slot 1 starts on the reference's frame 0, so at output
time *t* you hear the reference at time *t*: your cuts land on the same beats. If the reference's audio
starts later than its video, the render keeps that gap. After the format, the end card plays its own audio
(if any). Your clips' own sound is never used. Layer 6 voiceover takes still mix on top.

- **Layer 8's synthetic sound effects are OFF by default.** Opt in with `render --sfx` or the page's
  *SFX layer* toggle (now unticked by default).
- `render --no-source-audio` (or untick *Original audio in render*) gives a silent render; `--source-gain DB`
  sets its level.
- The render result has `source_audio` (`{enabled, path, offset, gain_db}`) and `sfx_on`.
- Proof (`tests/test_phase15.py::TestSourceAudio`): the rendered audio cross-correlates with the source at
  **lag 0** with r > 0.95 (and again mid-clip, so no drift); a reference whose audio starts 0.25 s late plays
  late by the same amount; a fill clip's own song is not heard.

> SPEC §2 says renders are silent apart from the end card, and the music is added in Instagram. Daxton asked
> for the original audio by default on Nov 2, 2026, for previews and lining up cuts. Treat renders with
> someone else's song as private previews; when posting, add the song from Instagram's library.

### 7. OCR: tesseract is used automatically if it is there

If a `tesseract` binary is on your `PATH`, every analysis reads each text item's wording from a full-size
crop (`--psm 6`, `wording_source: "ocr"`). Nothing needs switching on, and the cache key includes whether
tesseract was found. **It is not installed on this machine** (no sudo, no downloads), so wording comes from a
`<reel>.text.txt` sidecar or what you type. On the Mac: `brew install tesseract` (review it first, SPEC §2).

### 8. Render button in the UI variants (`/workspace/reel-copier-ui`, branch `ui-variants`)

All five variants (`ui-01-techy` … `ui-05-storyboard`) get a **Render** panel. You can:

- add clips and photos (uploaded to the backend);
- let it assign them to the slots (photos to photo/screen/short slots, clips to the rest), or pick per slot;
- type the captions;
- tick original audio (on), sound effects (off) and the end card.

Pressing Render calls the backend's `POST /api/render` and shows the 1080x1920 MP4, the cover and the
warnings. `serve.py` now prefers this phase-15 backend (it falls back to phase 14), with the
cache, full-frame and audio rules installed. The `ui-variants-b` branch has no checked-out worktree, and
git was off-limits, so it is unchanged.

## How to run

From this folder:

```sh
python3 reelcopier15.py textanim reel.mp4 [--json] [-o textanim.json]   # Layer 5 text + Layer 13 animation
python3 reelcopier15.py template reel.mp4 -o tpl.json [--workers 8]     # all layers, parallel + cached
python3 reelcopier15.py render tpl.json -o out.mp4 [--sfx] [--no-source-audio] [--source-gain DB]
python3 reelcopier15.py serve [--port 8778] [--open]                    # the page, with the phase-15 rules
python3 reelcopier15.py cache-info | cache-clear
python3 reelcopier15.py <any other reelcopier13.py command>             # passed through (with the cache on)
```

A UI variant: `cd /workspace/reel-copier-ui/ui-03-creator && python3 serve.py`.

Tests:

```sh
python3 -m unittest discover -s tests          # every layer (~25 min)
python3 -m unittest tests.test_phase15 -v      # phase 15 only (~6 min)
```

`tests/test_phase15.py` covers every fix on ffmpeg-made fixtures:

- **Layer 13 decoding:** the >150-term long caption, seek == decode, and the vectorised mask.
- **Cache and parallel build:** cache keys, a parallel build, and a rebuild with 0 misses.
- **Layer tuning:** L4 black/screen, the L8 speech filter, L6 under music and L10 persistence.
- **OCR:** a fake tesseract on `PATH` is picked up.
- **Full frame:** the layout decision rules, 1080x1920 output, and a render whose PiP and blurred-box slots
  come out as your clip cover-cropped.
- **Captions:** every word kept and inside the safe area, exact widths, simultaneous captions not
  overlapping, and the drawn pixels inside the safe area.
- **Render audio:** the source song at lag 0, late audio kept late, `--no-source-audio`, `--sfx` opt-in, the
  page defaults, and the graph order needed by transitions.
- **Photo pre-scale.**
- **UI:** all five variants mount the panel, the JS passes `node --check`, the slot assignment is right, and
  the backend choice is right.

The earlier layers' "byte-identical to the previous phase" tests skip the files phase 15 changed on purpose
(`tests/phase15_changed.py`). `test_layer10` now expects single-clip insets to need an explicit opt-in, and
`test_layer5` checks the page against `captionfit`.

## Files changed or added (vs phase 14)

| Path | |
|---|---|
| `reelcopier15.py` | new CLI: parallel/cached `template`, `textanim`, `render` (audio/sfx flags), `serve`, cache commands |
| `layers/fastbuild.py` | new: analysis cache, parallel prefetch |
| `layers/fullframe.py` | new: 1080x1920, full-frame layout rule, photo pre-scale, source-audio settings, page hooks |
| `layers/captionfit.py` | new: measured wrap/shrink into the safe area, no overlaps |
| `layers/render.py` | the source song in Layer 1b's audio mix; the video concat stays the graph's last chain |
| `layers/textanim.py` | `Frames` store, stride sampling, vectorised mask; text via `captionfit` |
| `layers/onscreen_text.py` | parallel detection, seeking refinement, chunked selects; text via `captionfit` |
| `layers/media_type.py`, `sfx.py`, `voiceover.py` | L4 black/screen, L8 speech filter, L6 under music |
| `layers/layout.py` | persistence/still-screen checks, confidence, default `apply`, faster `_shift2` |
| `layers/zoom.py` | faster fit, slots tracked in parallel (same numbers) |
| `web/index.html` | L4 tag colours; caption preview = `captionfit`; *Original audio* toggle; SFX off by default |
| `tests/test_phase15.py`, `tests/phase15_changed.py`, `tests/test_layer5.py`, `tests/test_layer10.py` | tests |
| `REALTEST.md` | real-reel before/after |

## Remaining limits (honest list)

- **Layer 5 is still the slowest analysis** (r5, 110 s of 60 fps HEVC: ~2–4 min depending on machine load),
  and it finds text boxes but **no words without tesseract**. Some boxes on r1 are spurious, so typed
  captions there may sit in odd places (they stay on screen and don't overlap).
- **Source audio is the reference's song.** Fine for private previews; for posting, use Instagram's music.
  If your edit has a different length from the reference (e.g. a trimmed template), the song is cut at the
  format's end.
- **Captions copy the original's colour**, which can be low-contrast over your footage (r1's dark text).
  Change it on the page or with `text edit`.
- **L10** only copies a layout when every panel has your clip; a detected PiP shows your clip full frame until
  you give it a second clip (page or `layout-fill`).
- **The cache is keyed on inputs, not code**: after editing a layer without bumping its `VERSION`, run
  `cache-clear`. Seeking needs constant frame rate (VFR falls back to the slower decode).
- **L4 `screen`** also catches flat still graphics; **L8** may drop a real click spoken over; **L6**
  under-music sections are low confidence.
- `ui-variants-b` was not edited (no worktree; git not allowed).
