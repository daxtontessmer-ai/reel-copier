# Reel Format Copier, phase 15: refine 1

Phase 15 is a copy of `phase-14-layer13-textanim/`. It fixes what the real-reel test found
(`/workspace/rc-realtest/RESULTS.md`, 5 TikToks). Everything still runs locally with the Python 3 standard
library plus `ffmpeg`/`ffprobe`. There are no pip installs, no network calls and no models.

The real-reel before/after numbers are in **[REALTEST.md](REALTEST.md)**. The Layer 13 feature docs (template
JSON, page, render hook) are unchanged; they are in `../phase-14-layer13-textanim/README.md`.

## What changed

### 1. Layer 13 no longer crashes, and is fast (`layers/textanim.py`, VERSION 2)

- **The crash.** Phase 14 fetched frames with `select='between(n,a,a)+between(n,b,b)+…'`, one term per
  sampled frame. ffmpeg's expression parser fails past ~100 terms ("Cannot allocate memory", exit 244).
  That happened on any caption that stays up for a few seconds, so r1, r2 and r3 crashed.
- **The fix.** A new `Frames` store does **one sequential decode per analysis size**. It scales only every
  `stride`-th frame (a one-term `select='not(mod(n,K))'`), keeps the frames it needs in a temp file, and
  stops ffmpeg after the last one. There are two decodes for the whole reel: 270x480 for the
  entrance/exit/highlight analysis and 540x960 on a 4-frame grid for outline/shadow. They run at the same
  time, and every text item reads its frames from them. (Phase 14 did about 5 full decodes *per item*.)
- **Sampling ≤ 30 fps.** A 60 fps reel is measured on every 2nd frame. Durations, steps and fades are
  scaled back to real time (`sample_stride` in the section).
- **Faster maths.** The text-colour mask is vectorised with `bytes.translate` and big-integer lane
  arithmetic (no numpy). It matches the per-pixel test to within 0.8 of a colour level. The shift/scale
  search caches each transform's index lists per item.
- **The result.** r4 (the one reel that worked) gives the same picture as before: 28 items, 21 animated
  (phase 14 had 20). r5's text animation now takes about 30 s of analysis; it timed out at 900 s before.

### 2. Faster templates (`layers/fastbuild.py`, `reelcopier15.py`)

- **Analysis cache by file hash.** Every layer's `analyze()` is wrapped. Results go to
  `outputs/cache/analysis/` (or `$REELCOPIER_CACHE`). The key is: layer + VERSION + **SHA-1 of the video's
  bytes** + the slot timing + the sections the layer reads (L8 ← voiceover, L12 ← transitions) + its other
  arguments. A renamed copy still hits. A changed slot list or a new layer version misses. Everything is
  stored as JSON; nothing is pickled. `reelcopier15.py cache-info` / `cache-clear` manage it.
- **Independent layers in parallel.** `reelcopier15.py template` first builds the base template, then runs
  L2, L3, L4, L5, L6, L9, L10 and L11 in a `ProcessPoolExecutor`. L8 starts when L6 is done, L12 when L11 is
  done, and L13 when L5 is done. Then the *unchanged* sequential chain (`reelcopier13.py template`) runs,
  and every analysis is a cache hit. So the JSON is exactly what the chain builds. `--serial` skips the
  pool; `--workers N` sets its size.
- **Layer 5 got faster without changing its output.** Its detector runs over time chunks in parallel
  processes, and frame-exact refinement **seeks** instead of decoding from frame 0. Seeking is only used on
  constant-frame-rate reels, and it is checked against the frame count. On r2 and r5 the items are
  identical to phase 14's. Its multi-range `select` is also chunked (≤ 40 terms), so it can't hit the
  parser limit either.
- **Shared decode.** Layer 13 shares one decode per size across all its items (above). The `textanim`
  command runs the Layer 11 cut scan in another process while Layer 5 runs, and primes the cache so a
  later `template` reuses that Layer 5 result.
- **Not done:** one decode *shared by all layers*. Each earlier layer still decodes at its own size and
  pixel format. Changing that would mean rewriting each one, which risks changing their results.

### 3. Tuning from the real-reel test

| Layer | Problem on real reels | Fix |
|---|---|---|
| **L4** photo/video (`media_type.py` v2) | Black frames and static app screens were called PHOTO | Two new slot types. **`black`**: ≥ 70 % of the slot's sampled frames have mean luma ≤ 25 and ≤ 0.5 % of pixels above 60 (a blackout; the fill check accepts anything there). **`screen`**: a slot that measured as a still and whose sharp 216x384 frame is ≥ 65 % exactly-flat pixels with ≥ 1 % hard edges (app UI, screenshots, still graphics; filled like a photo). Natural footage measures 36–52 % flat; the UI frames from r1/r4 measure 70–96 %. Overrides accept the new types. |
| **L8** sfx (`sfx.py` v2) | Speech plosives/fricatives were counted as clicks/whooshes (30 on r1, 61 on r5) | Inside Layer 6's voice regions, a click or whoosh is kept only if it sits **on a cut** (≤ 0.15 s, confidence ≥ 0.7) or is **≥ 18 dB** over the bed. Booms and risers are kept. Dropped hits go to `rejected` with reason `speech: …`; the section also has `speech_filtered` and `voice_regions`. |
| **L6** voiceover (`voiceover.py` v2) | r4's opener (a man talking over music) was missed | A second pass for **speech under music**. Over 2 s spans, the medians of pitch glide (≥ 0.15 st/20 ms), syllable peaks (≥ 3/s), voiced share (≥ 0.3) and score (≥ −0.6) must all hold. Sections ≥ 1.5 s that the main pass missed are added with `under_music: true` and confidence `low`. The music-only reference reel still has no talking. |
| **L10** layouts (`layout.py` v2) | Screen recordings and phone UI became split screen / PiP (r4: 38 of 43 slots) | A detected split/PiP/clip-over-clip must **(1)** not be a still UI screen with a static panel (L4's flat test, with ≥ 2 % hard edges so a letterboxed clip on plain bars isn't caught), and **(2)** give the **same layout in the first and second half of the slot**: a real border persists, UI lines change as the recording scrolls. A rejected layout becomes `full`, with the reason in `evidence.rejected_layout`. |

### 4. OCR: tesseract is used automatically if it is there

Layer 5 already had an optional tesseract hook. It is kept, and it now applies everywhere. If a `tesseract`
binary is on your `PATH`, every analysis (`text`, `textanim`, `template`, the page) reads each item's
wording from a full-size crop (`--psm 6`) and marks it `wording_source: "ocr"`. Nothing else needs
switching on. The cache key includes whether tesseract was found, so installing it later re-reads the
text. `--no-ocr` (Layer 5 commands) turns it off.

**On this machine tesseract is not installed** (no sudo, no downloads), so wording comes from a
`<reel>.text.txt` sidecar or what you type. On your Mac, `brew install tesseract` (a well-known, pinned
Homebrew formula; please review it before installing, per SPEC §2) is all it takes.

## How to run

From this folder:

```sh
python3 reelcopier15.py textanim reel.mp4 [--json] [-o textanim.json]   # Layer 5 text + Layer 13 animation
python3 reelcopier15.py template reel.mp4 -o tpl.json [--workers 8]     # all layers, parallel + cached
python3 reelcopier15.py render tpl.json -o out.mp4                      # as reelcopier13.py render
python3 reelcopier15.py cache-info | cache-clear
python3 reelcopier15.py <any other reelcopier13.py command>             # passed through (with the cache on)
```

Tests:

```sh
python3 -m unittest discover -s tests          # every layer: 182 tests, ~20 min
python3 -m unittest tests.test_phase15 -v      # phase 15 only (~1 min)
```

`tests/test_phase15.py` has 20 tests, all on ffmpeg-made fixtures:

- Layer 13: a **232-frame sparse decode** (the > 150-term long-caption case), and a 60 fps reel with a 10 s
  caption analysed in < 60 s.
- Seek == sequential decode, byte for byte.
- Vectorised mask == per-pixel mask.
- Cache hits and misses: renamed file, slots, dependencies, default arguments.
- A parallel `template` build, then a `--serial` rebuild with **0 cache misses** and identical sections.
- L4: black / screen / photo slots.
- L8: the speech filter.
- L6: the under-music pass, and the music-only reel still silent.
- L10: a fake phone screen recording is `full`, while a real bordered split stays `split`.
- OCR: a fake `tesseract` on `PATH` is picked up and used.

The earlier layers' "byte-identical to the previous phase" tests skip the files phase 15 changed on purpose
(listed in `tests/phase15_changed.py`).

## Files changed or added (vs phase 14)

| Path | |
|---|---|
| `reelcopier15.py` | new CLI: parallel/cached `template`, `textanim`, `cache-info/clear`; everything else goes to `reelcopier13.py` |
| `layers/fastbuild.py` | new: analysis cache, parallel prefetch |
| `layers/textanim.py` | `Frames` store, stride sampling, vectorised mask, cached transforms |
| `layers/onscreen_text.py` | parallel detection, seeking refinement, chunked selects (same results) |
| `layers/media_type.py` | `black` / `screen` |
| `layers/sfx.py` | speech filter |
| `layers/voiceover.py` | speech under music |
| `layers/layout.py` | persistence + still-screen checks |
| `web/index.html` | colours for the new L4 tags |
| `tests/test_phase15.py`, `tests/phase15_changed.py` | new tests; the vendored-file skip list |
| `REALTEST.md` | real-reel before/after |

## Remaining limits (honest list)

- **Layer 5 is still the slowest part**, about 1.5–4 min on a 110 s 60 fps HEVC reel, depending on machine
  load. It finds text boxes but **no words without tesseract**.
- **The cache is keyed on inputs, not code.** If you edit a layer's code without bumping its `VERSION`,
  run `cache-clear`.
- **Seeking needs constant frame rate.** VFR reels fall back to the from-the-start decode (slower, same
  result).
- **L4 `screen`** also catches still graphics with flat areas (the r4 "before/after" card); for those, a
  photo is the right fill anyway. App screens with a photo filling most of the frame can still read as
  PHOTO.
- **L8**: a real click spoken over (not on a cut, under 18 dB) is now dropped. You can add it back on the
  page or with `sfx-add`.
- **L6 under-music** sections are `low` confidence, and r4 also gets two short extra sections later in the
  reel that we could not confirm by ear.
- **L10** can now miss a split whose panels change shape mid-slot. Its runtime rose (the half-slot check
  re-classifies non-full slots).
- Layer 13's own limits are unchanged (see phase 14's README): one movement per entrance, no OCR-based
  typewriter/word split, thin shadows missed.
