# Reel Format Copier, Layer 9: zoom and motion

Layer 9 finds the **zoom and motion on every slot** of a reference Reel:

- ⊕ **punch-in** / ⊖ **punch-out**: a fast zoom (≥ ×1.06 in ≤ 0.5 s), inside a shot or **at a cut** (a "zoom cut")
- ↗ **slow zoom in** / ↙ **slow zoom out**: a steady zoom of ≥ ×1.04 over ≥ 0.5 s
- ⇄ **pan / tilt**: the view travels ≥ 6 % of the frame
- ≈ **shake**: frame-to-frame jitter of ≥ 0.6 % of the frame for ≥ 0.2 s

Each move gets its **timing, amount and easing** (linear, ease in, ease out, ease in-out). It is also
sorted into one of two kinds:

- **editing move**: the whole frame moves rigidly, the way an editing app moves it. These are **copied
  onto your clips** in the live preview and the render.
- **camera move**: the original's own handheld or moving camera. These are shown, but not copied unless
  you tick *copy*.

Everything runs locally with the Python 3 standard library plus `ffmpeg`/`ffprobe`. There are no pip
installs, no network calls and no OpenCV (see Limitations).

How the earlier layers are reused:

- **Layers 1b–8** are **verbatim copies** of phase-09: `reelcopier1b.py` … `reelcopier8.py`, every
  `layers/*.py` except the new `zoom.py`, `web/carousel.html`, `sfx_library/`, and the earlier tests. A
  test checks that they're byte-identical.
- `reelcopier9.py` wraps Layer 8. Every earlier command passes through unchanged.
- Layer 2's cut classifier (`layers/hook.py` `classify_cut`) is reused on **every** cut to find punch-ins
  and punch-outs at cuts.
- `web/index.html` is the Layer 8 page plus the Layer 9 parts.

## Files

| Path | What |
|---|---|
| `reelcopier9.py` | Layer 9 CLI and web server (port 8774) |
| `layers/zoom.py` | motion measurement, moves, edits, the render path and the zoompan pre-render |
| `web/index.html` | the page, with a **Zoom layer** toggle, move bands on both timelines, a **Zoom & motion** panel, a motion line on every slot card, and the moves applied live in the right-side preview |
| `tests/zoom_fixtures.py` | ffmpeg-made reel with 8 known moves |
| `tests/test_layer9.py` | Layer 9 tests (22) |
| `make_demo.py` | builds `outputs/` (~5 min) |

## How it works

1. **Measure.** ffmpeg decodes the reel to 90×160 gray. For each pair of frames inside a slot, a
   two-level (45×80 → 90×160) **robust Lucas–Kanade fit** finds one global move: a zoom about the
   centre, a shift and a brightness offset.
   - The sample points are the strongest edges in each of 40 cells of the frame.
   - Residuals are Huber-weighted, so a walking person doesn't drag the fit.
   - The fit starts from the previous pair's move, from no move, and from a row/column-projection shift
     search.
   - If the result is still poor (a shake, a whip, an instant punch-in), a grid of scales and shifts is
     tried.
2. **Path.** The moves are chained into each slot's camera path: zoom S(t) and view centre C(t), in
   frames of the slot's first frame. It is stored in the JSON at 10 samples/s.
3. **Moves.** The path is smoothed over ±0.1 s.
   - Runs of steady zoom or travel become zooms, punches or pans.
   - Their span is where 3 %–97 % of the change happens.
   - The easing is the best fit of four curves.
   - The jitter left around the smoothed path is shake.
   - Punches at cuts come from Layer 2's cut classifier, refined by the fit.
4. **Editing or camera?**
   - A digital move keeps the fit at the noise level: a median error ≤ 1.2 gray levels.
   - Its path follows one easing closely (RMS ≤ 0.08) with confidence ≥ 0.8.
   - Handheld footage (parallax, a face close to the lens, wobble) doesn't.
   - In the tests, digital moves measured 0.3–0.4 and the real reel's handheld shots 1.2–5.6.
5. **Render.** Each filled slot with copied moves is pre-rendered:
   - from a 2× copy of your clip, so zoompan's whole-pixel crop is smooth
   - with ffmpeg `zoompan` expressions of the same path, normalised so the zoom never drops below 1
   - with a base zoom that leaves room for the pans and shake (the view never leaves your clip)
   - exactly the slot's frames long

   Then the Layer 1b–8 render runs as before. This hooks `layers/render.build_command`, so it works with
   every loop mode, text, voiceover, cover and sfx. A punch-in at a cut renders as that slot zoomed by the
   same factor throughout. Fill it with the same clip as the slot before, continuing, to copy the zoom cut.

**Template JSON.** Layer 9 adds a `zoom` section:

- `slots[]`: the measured path (`curve`), the share of frames measured, and a one-line `motion`
- `moves[]`: `id`, `slot`, `type`, `start`, `end`, `scale` | `dx`,`dy` | `amplitude`,`frequency`,
  plus `easing`, `at_cut`, `origin` (edit/camera), `confidence`, `apply`, `label`
- `counts`, `summary`, `enabled`

The render's `_result.json` gets `zoom_placed` (slots, moves, max zoom), `zoom_warnings` and `zoom_layer`.

Units:

- `scale` ×1.20 means the picture ends 20 % bigger; below 1 is a zoom out.
- `dx`/`dy` are how far the *camera* travels, in frame widths/heights (+dx = pan right, +dy = tilt down).
- Shake `amplitude` is the RMS offset in frame widths.

## CLI

Run from this folder:

```sh
python3 reelcopier9.py zoom reel.mp4 [--json] [-o zoom.json]          # detect only
python3 reelcopier9.py template reel.mp4 -o tpl.json                   # Layers 1b-8 + `zoom`
python3 reelcopier9.py zoom-set tpl.json 2 --copy                      # copy a camera move anyway
python3 reelcopier9.py zoom-set tpl.json 3 --scale 1.3 --easing ease_out [--skip] [--start/--end/--dx/--dy/--amplitude]
python3 reelcopier9.py zoom-add tpl.json --slot 4 --type punch_in --start 9.6 --end 9.8 --scale 1.3
python3 reelcopier9.py zoom-remove tpl.json 5
python3 reelcopier9.py zoom-off tpl.json      # / zoom-on
python3 reelcopier9.py render tpl.json -o out.mp4 [--no-zoom] [Layer 8/7/6/5/4/3 render options]
python3 reelcopier9.py show tpl.json
python3 reelcopier9.py serve --open          # http://127.0.0.1:8774/ (local only)
python3 reelcopier9.py snapshot tpl.json page.html
```

On the page:

- Each move shows as a blue band on both timelines. Camera moves are dashed, and moves not copied are faded.
- Each move card has its amount, from/to, easing, **copy into my Reel**, **▶ see it** and **remove**.
- **+ add** adds a move to the slot at the playhead.
- The right-side preview applies the moves live (CSS transform, the same maths as the render; a test
  checks they match). Empty slots show a moving grid so you can see the motion.

## Tests

```sh
python3 -m unittest discover -s tests          # all layers (5, 6, 7, 8, 9), ~12 min
python3 -m unittest tests.test_layer9          # Layer 9 only, ~1.5 min
```

**Ground truth** (`tests/zoom_fixtures.py`): 8 slots cut out of large ffmpeg-made textures with ffmpeg's
own zoompan expressions:

- still
- slow zoom in ×1.20
- punch-in ×1.35 in 0.2 s, ease out
- pan right 30 %
- shake 2.5 %
- slow zoom out ×0.80
- tilt up 20 %, ease in-out
- a ×1.40 punch-in at the last cut

| Test | What it checks |
|---|---|
| detection | All 8 found with the right type. Scale within 4 %, pan within 0.03, shake amplitude within 30 %, start/end within 0.15 s, the right easing. No false moves. Slot 1 "still". All marked *editing*. |
| estimator | A synthetic ×1.08 + (3, −2) px pair recovered to 0.005 / 0.3 px. Identical frames give ×1.00. |
| handheld | The real reel's first 2.5 s (a handheld selfie) has moves, all marked *camera* and not copied. |
| path maths | The view never leaves your clip (every move alone and all together). Zoom ratio and pan travel are kept. An at-cut punch is a fixed zoom. Still slots are untouched. Easing classification. |
| edits | Validation: bad type, slot, scale, number, amplitude, times or easing are rejected. Ids are kept. |
| CLI | template → fill (a still textured clip) → render. **Detecting again on the render finds the same 7 in-slot moves with the same amounts.** Slot 8 is the clip ×1.40, slot 1 is untouched. Also: `--no-zoom`, `zoom-off`, `zoom-set/add/remove`, `zoom`, snapshot, pass-through. |
| page | The page script parses (node --check). The page's live-preview path equals the Python render path to 6 decimals. |
| server | template API. A render with page edits (one move removed, one zoom changed to ×1.5) is applied and saved. Layer off gives none. Bad edits get 400. |
| vendored | byte-identical to phase-09 |

## Demo (`python3 make_demo.py`)

**1. The real reel: `Story_RiversAndRoads.mp4`** (`outputs/zoom_result.json`, `rivers_template.json`)

- Result: **0 editing moves, so nothing is copied into the render.** 29 **camera** moves are marked in 8 of
  the 11 slots:
  - 12 shake
  - 9 pans
  - 3 slow zoom ins and 2 slow zoom outs
  - 3 "punch-outs" (fast pull-backs of the handheld camera)
- Every one of them fits like handheld footage: median fit error 1.2–5.6 gray levels, against 0.3–0.4 for
  digital moves. They're shown dashed on the page and are not copied.
- Slots 6, 7 and 9 (fog / fast-changing picture) are "not measurable".
- That matches the footage: a handheld travel vlog (selfie close-ups, the car, the boardwalk in fog, a
  mountain view) with no digital punch-ins or Ken Burns zooms.
- `outputs/rivers_render.mp4`: 1080×1920, 789 frames, 26.30 s, 0 slots zoomed.

**2. The synthetic reel with 8 known moves, at 1080×1920** (`outputs/zoom_reel.mp4`, `zoom_template.json`)

| Truth | Detected (all *editing*, all copied) |
|---|---|
| slow zoom in ×1.20, 2.00–4.00 s | ×1.20, 2.03–3.93 s, linear |
| punch-in ×1.35, 4.60–4.80 s, ease out | ×1.34, 4.60–4.77 s, ease out |
| pan right 30 %, 6.00–8.00 s | pan right 28 %, 6.03–7.93 s, linear |
| shake 2.5 %, 8.00–9.50 s | shake 2.6 %, 8.00–9.47 s |
| slow zoom out ×0.80, 9.50–11.50 s | ×0.80, 9.53–11.43 s, linear |
| tilt up 20 %, 11.50–13.00 s, ease in-out | tilt up 19 %, 11.63–12.87 s (labelled linear) |
| punch-in ×1.40 at the 13.00 s cut | ×1.40 at the cut |

- No false moves, and slot 1 is "still".
- `outputs/zoom_render.mp4` (1080×1920, 16.0 s): every slot is filled with a **still photo** taken from the
  real reel, and the moves are copied onto 7 slots.
- Detecting again on the render finds:
  - zoom in ×1.23
  - punch-in ×1.34 (ease out)
  - pan right 29 %
  - shake 2.6 %
  - zoom out ×0.79
  - tilt up 17 %

  So the photos move like the original.
- On the photo, the shake was classed as a *camera* move: the upscaled JPEG fits less cleanly than the
  synthetic texture. That shows the editing/camera line is a heuristic (see Limitations).
- The slot-8 zoom cut isn't re-detected, because each slot has a different photo. The test suite checks
  that slot 8 really is the clip ×1.40.

Other files:

- `outputs/zoom_snapshot.html` and `outputs/page_screenshot.png`: the page
- `outputs/demo_summary.json`: all the numbers

## Limitations (honest)

- **No OpenCV, no optical-flow library.** The motion model is one global zoom + shift per frame pair
  (no rotation, no perspective, no local motion). Rolls and Dutch-angle rotations, 3-D camera moves
  (dolly with parallax), split screens and zooms on just part of the frame (Layer 10) are measured
  approximately or not at all.
- **Editing vs camera is a heuristic.** A digital zoom over footage with lots of subject motion, heavy
  grain or a strong grade can look like a "camera" move (it's then shown but not copied: tick *copy*).
  A very steady gimbal or drone push-in on a flat, distant scene can look like an "editing" move. The
  thresholds were set on the synthetic moves and one real handheld reel.
- **Flat frames can't be measured** (fog, sky, a plain colour, a black frame). Those pairs count as "no
  move" and lower the move's confidence. Fades and flashes are handled by the brightness term, unless
  they are extreme.
- **Moves are timed on the smoothed path:** expect ±0.1 s on start/end of slow moves. Punches are
  frame-close. Whip pans shorter than 0.15 s are left to Layer 11 (transitions).
- **The render copies the move, not the exact wobble.** Shake is rebuilt as a deterministic jitter of
  the same amplitude and duration, not the original's exact path. Easing is one of four curves.
- **Zooming needs pixels.** Big zooms (> ×2) into a 1080×1920 clip get soft; the page and CLI warn. Pans
  need room: the render zooms in just enough that the view never leaves your clip.
- **A punch-out at a cut** can't be rendered into the new slot (it would need picture outside your
  clip). It's shown, and you get the effect by filling the slot *before* it with a tighter shot.
- **Layer 3's loop dissolve** uses the un-zoomed start of slot 1 for its pre-roll.
- **Speed:** about 75 s to analyse a 24 s 1080p reel with lots of handheld motion (pure Python). Still or
  digital-only reels are faster.
- **Not tested in a real browser.** The page was checked as a headless-Chrome snapshot plus a node syntax
  check; the live CSS-transform preview is unverified in Safari.

## Works when (for Daxton to check)

The spec gives no "Works when" for Layer 9. Here is a proposal. Please confirm or change it.

*Works when:* on 3–5 real Reels that use zoom and motion edits (include one with punch-ins on the beat or
zoom cuts, one with slow Ken Burns zooms on photos, one with a shake on a drop), plus one Reel shot
handheld with no edits:

- [ ] Every punch-in, slow zoom, pan and shake you can see is marked on the right slot: at most 1 missed
      per Reel.
- [ ] Each mark is at the right moment (the band starts within about 0.1 s of the move) and has the right
      type and direction.
- [ ] The amount is about right: the zoom within about 10 % (×1.3 shows as ×1.25–1.35), pan distance and
      direction as you see them.
- [ ] Editing moves are copied (solid bands); the original's handheld camera is marked dashed and not
      copied. No more than 1 per Reel is in the wrong group.
- [ ] In the live preview and in your render (`serve --open`, Render), your clips zoom, pan and shake like
      the original, and never show a black edge.
- [ ] Changing a move's amount, timing or easing, unticking *copy*, removing or adding a move changes the
      preview and the render.
- [ ] Turning the **Zoom layer** off renders your clips without moves, and everything else still works.

On `Story_RiversAndRoads.mp4`, expect **no editing moves**. It is handheld vlog footage (selfie close-ups,
a car, walking in fog, mountain views). The camera moves are marked but not copied, and the render has
no added zooms. Please confirm you see no digital punch-ins or Ken Burns zooms in it.
