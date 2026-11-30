# Reel Format Copier, Layer 11: transitions

Layer 11 finds the **transition at every boundary between two slots** of a reference Reel and copies it
into your render:

| Type | Icon | What it is | Extra |
|---|---|---|---|
| **cut** | `|` | a hard cut | |
| **crossfade** | ⨯ | the two shots mix | length |
| **dip** | ◐ | fade to a colour (usually black) and back | length, colour |
| **flash** | ✸ | a quick fade to white (or a bright colour) and back | length, colour |
| **whip** | ⇶ | the picture slides fast (with motion blur) out of one shot and into the next | length, direction left/right/up/down |
| **zoom** | ⊕ | the picture scales in fast through the cut, then settles | length, direction in/out |
| **glitch** | ▚ | colour channels split, bands tear sideways, noise, for a few frames | length |

Every transition is **centred on its boundary** (`pre` frames before, `post` frames after), so no slot
moves, the total length stays the same and the song still lines up in Instagram.

Everything runs locally with the Python 3 standard library plus `ffmpeg`/`ffprobe`. There are no pip
installs, no network calls, no OpenCV and no ML (see Limitations).

How the earlier layers are reused:

- **Layers 1b–10** are **verbatim copies** of phase-11: `reelcopier1b.py` … `reelcopier10.py`, every
  `layers/*.py` except the new `transition.py`, every earlier test, `web/carousel.html` and
  `sfx_library/`.
- `reelcopier11.py` wraps Layer 10. Every earlier command passes through unchanged.
- The render hook sits **under** Layer 10's layout hook (which sits under Layer 9's zoom hook). Slots are
  zoomed and laid out first, then joined with their transitions. Text, voiceover, cover, sound effects
  and loop (Layers 3–8) run on top as before.
- `web/index.html` is the Layer 10 page plus the Layer 11 parts.

## It also fixes Layer 1's slots

Layer 1 finds **hard cuts** only. Transitions trip it up in two ways, and Layer 11 fixes both when it
builds a template:

- **A crossfade has no hard cut**, so Layer 1 misses it and two shots end up in one slot. Layer 11 finds
  it and adds the boundary (in the middle of the mix).
- **A flash, dip or whip often gives Layer 1 two or three cuts** (into the white and out of it, at both
  ends of the blur), so one transition becomes 2–3 tiny slots. Layer 11 merges them into one boundary.

`template` uses the fixed cut list. `template --layer1-slots` keeps Layer 1's slots exactly; any
transition that then falls inside a slot is listed under `hidden`. On the real reel nothing changes:
Layer 1's 10 cuts are kept as they are.

## Files

| Path | What |
|---|---|
| `reelcopier11.py` | Layer 11 CLI and web server (port 8776) |
| `layers/transition.py` | detection, the fixed cut list, edits/validation and the ffmpeg render |
| `web/index.html` | the page with a **Transitions layer** toggle, yellow transition marks on both timelines, a **Transitions** panel (type menu, length, direction, colour, *copy*, ▶ see it), a "Transition out" line on every slot card, and a live CSS approximation in the right-side preview |
| `tests/transition_fixtures.py` | ffmpeg-made reel with 7 known transitions |
| `tests/test_layer11.py` | Layer 11 tests (14) |
| `make_demo.py` | builds `outputs/` (~3 min) |

## How it works

1. **Measure.** ffmpeg decodes the reel once to 72×128 gray. For every frame:
   - mean brightness
   - horizontal and vertical detail
   - the change from the frame before

   Around each of Layer 1's cuts, frames are also decoded in colour at 144×256, to measure red/blue edge
   alignment (RGB split) and fine detail (noise).
2. **Classify each cut**, comparing the frames around it with calm frames about 0.4 s before and after.
   The tests run in this order:
   - **flash / dip:** the brightness peaks ≥ 40 levels above both sides and is ≥ 150 (flash), or drops
     ≥ 30 below both and is ≤ 30 (dip). The dark/bright stretch must reach the cut; one that ends before
     it is lighting, not a transition. The colour is the peak frame's colour.
   - **zoom:** consecutive frames fit a ≥ 4 % scale change about the centre, ≥ 30 % better than no
     zoom, at ≥ 2 frames right at the cut. Direction: what the outgoing shot does.
   - **whip:** the whole picture slides ≥ 8 % of the frame per frame (row/column profile matching), and
     that slide explains the change. It must happen on **both sides** of the cut (≥ 2 frames each, same
     direction), or between Layer 1's cuts when it found several. A camera move usually happens on one
     side of a cut only.
   - **glitch:** ≥ 2 frames at the cut where the fine detail jumps to ≥ 1.5× both calm sides (noise), or
     red and blue edges line up better shifted ≥ 3 px apart than in place (RGB split).
   - **crossfade:** the in-between frames are a mix of the two shots. `frame(c) ≈ (frame(c−k) + frame(c+k)) / 2`
     within 30 % of the change between them, no single frame step carries more than half the change, and
     moving frame c−k by its best global shift does not explain frame c+k (so a pan is not a mix).
   - otherwise **cut**.
3. **Hidden transitions.** The same mix test runs over the whole reel, away from Layer 1's cuts. It must
   hold at ≥ 2 distances k within 20 %. Brightness dips/peaks run the same way. A transition's frames
   come from the mix weight of every frame (alpha 0.1 → 0.9, ÷ 0.8) or from the brightness curve.
4. **Merge.** Transitions whose frames overlap become one. The boundary is:
   - Layer 1's cut, for a cut, glitch, zoom or whip with one cut inside
   - otherwise the middle of the transition
5. **Render** (one ffmpeg graph, replacing Layer 1b's final `concat`):
   - **crossfade:** `xfade=fade`. The next clip starts `pre` frames early: its in-point moves back, or
     its first frame is held when there is no footage before the in-point. The clip before runs `post`
     frames longer.
   - **flash / dip:** `fade` out to the colour at the end of one clip, `fade` in from it at the start
     of the next
   - **whip:** `geq` slides the picture with wrap-around, accelerating out and decelerating in, plus
     `gblur` along the slide
   - **zoom:** `geq` scales up from the centre (to ×1.6) into the cut and settles back after it, plus
     `gblur`
   - **glitch:** `rgbashift` (±32 px), `geq` tearing horizontal bands sideways, and `noise`

   A transition longer than a slot can hold is shortened, so every slot keeps ≥ 1 frame of its own.

**Template JSON.** Layer 11 adds a `transitions` section:

- `boundaries[]` with:
  - `index` (1 = slot 1 → 2), `after_slot`, `before_slot`, `frame`, `time`
  - `type`, `label`, `pre`, `post`, `start`, `end`, `duration`, `direction`, `color`
  - `confidence`, `evidence` (Layer 1's cuts inside it, sliding/scaled/noisy frames…), `apply`, `source`
- `hidden[]`: transitions inside a slot (only with `--layer1-slots` or an older template)
- `layer1`: Layer 1's cuts, the ones `merged` into a transition, and the boundaries `added`
- `counts`, `summary`, `enabled`

The render's `_result.json` gets `transitions_placed`, `transitions_warnings` and `transitions_layer`.

## CLI

Run from this folder:

```sh
python3 reelcopier11.py transitions reel.mp4 [--json] [-o transitions.json] [--layer1-slots]   # detect only
python3 reelcopier11.py template reel.mp4 -o tpl.json [--layer1-slots]   # Layers 1b-10 + `transitions`
python3 reelcopier11.py fill tpl.json 5 my_clip.mp4 --in 0.5     # (as before; an in-point gives a crossfade footage to borrow)
python3 reelcopier11.py transition-set tpl.json 3 --type crossfade --duration 0.5
python3 reelcopier11.py transition-set tpl.json 4 --type whip --direction left --duration 0.27
python3 reelcopier11.py transition-set tpl.json 5 --type dip --color '#000000'
python3 reelcopier11.py transition-set tpl.json 6 --skip         # a hard cut in the render (or --copy)
python3 reelcopier11.py transitions-off tpl.json                 # / transitions-on
python3 reelcopier11.py render tpl.json -o out.mp4 [--no-transitions] [Layer 10/9/... render options]
python3 reelcopier11.py show tpl.json
python3 reelcopier11.py serve --open          # http://127.0.0.1:8776/ (local only)
python3 reelcopier11.py snapshot tpl.json page.html
```

On the page:

- Every transition is a yellow mark (with its icon) on both timelines, as wide as the transition.
- The **Transitions** panel has one card per boundary: type menu (changing it loads a default length),
  length, direction (whip/zoom), colour (flash/dip), **copy into my Reel**, **▶ see it**.
- The right-side preview shows a CSS approximation while you scrub or play: a colour overlay for flash
  and dip, a darkening for a crossfade, slide + blur for a whip, scale + blur for a zoom, hue jitter for a
  glitch. The render uses the real ffmpeg effects.
- Render and **Save template** send the edited transitions.

## Tests

```sh
python3 -m unittest discover -s tests          # all layers (5–11), ~14 min
python3 -m unittest tests.test_layer11         # Layer 11 only, ~3 min
```

**Ground truth** (`tests/transition_fixtures.py`): 8 detailed, moving synthetic shots (390 frames,
360×640, 30 fps) joined with:

| Boundary | Frame | Transition | Made with |
|---|---|---|---|
| 1 | 45 | hard cut | `concat` |
| 2 | 99 | crossfade 16 frames | `xfade=fade` |
| 3 | 147 | whip left 8 frames | `xfade=slideleft` + `gblur` |
| 4 | 198 | zoom in 10 frames | `xfade=zoomin` |
| 5 | 243 | white flash 6 frames | `xfade=fadewhite` |
| 6 | 297 | glitch 6 frames | hard cut + `rgbashift` + `noise` |
| 7 | 345 | dip to black 12 frames | `xfade=fadeblack` |

These are deliberately *different* filters from the renderer's (except the crossfade), so the detector
is not only tested on its own output. Layer 1 on this reel finds 10 cuts: it misses the crossfade and
splits the whip, zoom, flash and dip.

| Test | What it checks |
|---|---|
| detection | All 7 found with the right type, the boundary within 2 frames, the length within 4 frames, the whip's direction (left), the zoom's (in), the flash's colour (white) and the dip's (black). No extra transitions. |
| fixed slots | The fixed cut list has exactly the 7 true boundaries (Layer 1 alone does not). |
| camera pan | A fast diagonal pan with no cut gives no transition. |
| real reel | `Story_RiversAndRoads.mp4`: all 10 boundaries are hard cuts, at Layer 1's exact frames. |
| edits | Section, `hidden` with `--layer1-slots`, set type/length/direction/colour/apply, defaults. Rejects a bad index, type, length, direction and colour. Over-long transitions are clamped. |
| CLI | template (slots on the true boundaries) → fill all 8 slots → render. **The render is the same number of frames, and detecting again on it finds the same 7 types at the same boundaries, with the same directions.** Also: `transition-set` (a red dip, re-detected), `--skip`, `--no-transitions`, `transitions-off`, snapshot, pass-through. |
| page | The page has the Layer 11 parts and sends `transitions` with render and save. The script parses (`node --check`). |
| server | The template API has the section. A render with page edits (a 0.3 s crossfade, a skipped whip) renders exactly those and saves them. Layer off: none. Bad edits: 400. |

## Demo (`python3 make_demo.py`)

See `outputs/demo_summary.json` for every number.

**1. The real reel: `Story_RiversAndRoads.mp4`** (`outputs/transitions_result.json`, `rivers_template.json`)

- Result: **all 10 boundaries are hard cuts**, at Layer 1's exact frames (2.50, 4.50, 7.00, 9.00, 11.50,
  13.00, 15.50, 18.00, 19.00, 21.00 s). No Layer 1 cut merged, no boundary added, nothing hidden.
- What was rejected: handheld camera moves right next to cuts (the car window at 2.50 s, the canyon pan
  at 18.00 s, the arm swing at 19.00 s) slide or scale fast on **one** side of the cut only, or don't fit a
  clean zoom. A brief darkening before the 9.00 s cut (a hand over the toast) ends before the cut and
  doesn't reach black.
- That matches the footage: a travel story cut with plain hard cuts.
- `outputs/rivers_render.mp4`: 1080×1920, 789 frames, 26.30 s (24.30 s + the 2 s end card), 0
  transitions rendered (all cuts), slots unchanged.

**2. The synthetic reel with 7 known transitions** (`outputs/transition_reel.mp4`, `transition_template.json`)

Layer 1 alone finds 10 cuts here (it misses the crossfade, and splits the whip, zoom, flash and dip).
Layer 11 gives the 7 true boundaries:

| Truth (time, type, length) | Detected | Detected again on my render |
|---|---|---|
| 1.50 s cut | 1.50 s cut | 1.50 s cut |
| 3.30 s crossfade 0.53 s | 3.27 s crossfade 0.53 s | 3.27 s crossfade |
| 4.90 s whip left 0.27 s | 4.93 s whip left 0.20 s | 4.93 s whip left |
| 6.60 s zoom in 0.33 s | 6.57 s zoom in 0.20 s | 6.57 s zoom in |
| 8.10 s white flash 0.20 s | 8.10 s white flash 0.17 s | 8.13 s white flash |
| 9.90 s glitch 0.20 s | 9.90 s glitch 0.20 s | 9.90 s glitch |
| 11.50 s dip to black 0.40 s | 11.50 s dip to black 0.33 s | 11.50 s dip to black |

- Every boundary is within 1 frame (0.03 s). Lengths are within 0.13 s; fast whips and zooms read short.
- `outputs/transition_render.mp4`: every slot filled with a *different* moving clip, joined with the
  detected transitions. 450 frames, 15.00 s (13.00 s + the end card): the same slot frames as the
  original.
- `outputs/transition_contact.png`: 6 frames around each boundary, the original (top) against my render
  (bottom).

Other files: `outputs/transition_snapshot.html` and `outputs/page_screenshot.png` (the page).

## Limitations (honest)

- **No OpenCV, no ML.** Transitions are found from brightness, detail, global slide and scale, mix
  weights and colour-channel alignment on small frames.
- **Only these 7 types.** Other transitions are called whatever they look closest to, or *cut*:
  - wipes, shape/mask reveals, page turns, spins, 3D cubes, light leaks, "film burn", luma fades
  - a **slide/push** looks like a whip (with little blur)
  - a **blur dissolve** looks like a crossfade
- **Camera moves next to a cut are the main risk.** A whip needs a fast slide on *both* sides of the
  cut, and a zoom needs a strong, clean scale fit right at it. That is how Rivers' handheld pans and arm
  swings are rejected. The flip side:
  - a real whip done on one side only (whip out of A, hard cut into a still B) is called a **cut**
  - so is a zoom transition with heavy radial blur, where the scale doesn't fit
  - a real in-camera whip pan into the next shot *is* a whip, and is reported as one
- **Rotations** (a spinning whip) are not modelled: the slide/scale fit fails, so they read as a cut
  or a glitch.
- **Lengths are approximate:** ±2–4 frames. A transition's soft start and end (eased curves) are hard
  to see. Fast whips and zooms tend to be measured a frame or two short.
- **Crossfades between two very similar shots** (same place, same colours, change < 10 gray levels) are
  missed. **A crossfade inside fast camera motion** may be missed too: the mix test needs fairly steady
  shots.
- **Glitch** is found from noise or an RGB split. A glitch that is only a stutter (repeated frames) or
  pixelation is not, and is called a cut.
- **The render's effects are my versions,** not a copy of the original's exact look:
  - the length, direction and colour match
  - the whip blur, zoom amount (×1.6) and glitch pattern are fixed styles
- **Crossfade handles:**
  - The next clip's footage *before* its in-point is used, so give it an in-point ≥ half the crossfade
    (e.g. `--in 0.3`). Otherwise its first frame is held during the first half (a warning says so).
  - A photo, an empty slot, or a slot that Layer 9 (zoom) or Layer 10 (layout) pre-rendered to exactly
    its own length holds its first/last frame for the handle.
- **The live preview** is a CSS approximation (overlay, translate, scale, blur, hue). The crossfade is
  only a darkening there, not a real mix. The page was checked as a headless-Chrome snapshot plus a node
  syntax check, not in Safari.
- **The server** builds its template with the fixed slots, but Layer 1b–10 caches made by earlier
  phases' servers for the same reel may still hold Layer 1's raw slots. Then extra transitions show up
  under `hidden`.
- **Speed:** about 6 s of analysis for the 24 s 1080p reel, on top of Layer 1.

## Works when (for Daxton to check)

The spec lists Layer 11 as "Cut, crossfade, whip, zoom, flash, and glitch" with no "Works when". Here is
a proposal. Please confirm or change it.

*Works when:* on 3–5 real Reels that use transitions (include at least one crossfade, one whip, one zoom
transition, one white flash or dip to black, and one glitch), plus one Reel with only hard cuts:

- [ ] Every transition you can see is on the right boundary with the right type (yellow mark on the
      timeline): at most 1 wrong or missed per Reel.
- [ ] The hard-cut Reel gets **no** transitions (no whips or zooms from handheld camera moves).
- [ ] A crossfade is its own slot boundary: the two shots are two slots, not one. A flash or dip is one
      boundary, not two or three tiny slots.
- [ ] The length is about right (within ~0.1 s) and the whip direction and flash/dip colour match.
- [ ] Your **render** has the same transition at the same moment, and the slots and total length are
      unchanged (your song still lines up).
- [ ] Changing a transition's type, length, direction or colour, or unticking *copy*, changes the render.
- [ ] Turning the **Transitions layer** off renders hard cuts everywhere, and everything else still works.

On `Story_RiversAndRoads.mp4`, expect **10 hard cuts and no transitions**, with the slots exactly as
Layer 1 found them. Please confirm that every boundary in it is a plain cut when you scrub through it.
