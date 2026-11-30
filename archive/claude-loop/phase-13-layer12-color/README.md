# Reel Format Copier, Layer 12: colour grade and overlays

Layer 12 measures the **look of every slot** of a reference Reel and copies it onto your clips in the render:

| What | Measured as | Rendered with |
|---|---|---|
| **brightness** | mean luma, and 5 luma quantiles (2/25/50/75/98 %) | `lutyuv`: your clip's luma quantiles mapped piecewise-linearly onto the reference's |
| **contrast** | the 2–98 % luma range; black point (lifted = "matte") | (same luma map) |
| **colour tone** | mean Cb/Cr → **warmth** (Cr − Cb, orange vs blue) and **tint** (green vs magenta) | `lutyuv`: Cb/Cr shifted onto the reference's |
| **saturation** | spread of the chroma around its mean | `lutyuv`: chroma spread scaled to the reference's |
| **vignette** | 1 − outer-ring luma / centre luma | ffmpeg `vignette`, angle from a measured calibration |
| **grain** | Immerkær noise estimate on 256×256 full-resolution crops (flattest 20 % of blocks) | ffmpeg `noise` (temporal), amount from a measured calibration through x264 |
| **light leaks** | a warm, bright patch that fades in and out | a soft warm glow screen-blended in at the same moment, side and colour |

Every slot keeps its exact frame count, so the song still lines up in Instagram. The grade only touches
**filled** slots. The overlays (vignette, grain, leaks) go on every slot of the format, never on the end card.

Everything runs locally with the Python 3 standard library plus `ffmpeg`/`ffprobe`. There are no pip
installs, no network calls and no ML.

How the earlier layers are reused:

- **Layers 1b–11** are **verbatim copies** of phase-12: `reelcopier1b.py` … `reelcopier11.py`, every
  `layers/*.py` except the new `color.py`, every earlier test, `web/carousel.html` and `sfx_library/`.
- `reelcopier12.py` wraps Layer 11. Every earlier command passes through unchanged.
- The render hook sits **under** Layer 11's transitions (and so under Layer 10's layouts and Layer 9's
  zoom). Slots are zoomed and laid out, then **graded and overlaid**, then joined with their transitions.
  Text, voiceover, cover, sound effects and loop (Layers 3–8) run on top as before.
- `web/index.html` is the Layer 11 page plus the Layer 12 parts.

## Files

| Path | What |
|---|---|
| `reelcopier12.py` | Layer 12 CLI and web server (port 8777) |
| `layers/color.py` | measuring, look labels, edits, calibration, and the per-slot ffmpeg chains |
| `web/index.html` | the page with a **Color layer** toggle, a strip of each slot's average colour under both timelines, orange light-leak marks, a **Color grade and overlays** panel, a "Colour:" line on every slot card, and a live CSS approximation in the right-side preview |
| `tests/color_fixtures.py` | an ffmpeg-made reel of 5 known looks, and one with a known vignette, grain and light leak |
| `tests/test_layer12.py` | Layer 12 tests (17) |
| `make_demo.py` | builds `outputs/` (~6 min); the stand-in clips stay in `outputs/clips/` so the templates and the snapshot page keep working |

## How it works

1. **Measure the reference.** ffmpeg decodes it once at 72×128 in YUV (the numbers the H.264 file
   stores). For each slot, up to 8 inner frames give the look (the median of each number). Every second
   frame is also checked for light leaks. 2 full-resolution crops per slot give the grain.
2. **Decide for the whole reel.**
   - **Vignette:** the corners must be ≥ 12 % darker in ≥ 60 % of the slots. Content rarely does that in
     every shot; a real vignette sits on every shot.
   - **Grain:** the median slot noise must be ≥ 2.2 levels (8-bit).
   - **Light leak:** a run of ≥ 3 frames where the share of bright, warm pixels jumps ≥ 5 % of the frame
     above the shot's baseline. The run has to **fade in and fade out** inside the shot, or carry on
     over a cut into the next shot. A warm subject that fills the frame from the shot's first frame (the
     toast in the real reel) is not a leak.

   A leak can look like a crossfade to Layer 11, which then adds an extra boundary. Layer 12 joins slots
   across Layer 11's *added* boundaries when it looks for leaks, and names the boundary in the leak's
   `overlaps_transitions`. Both the CLI and the page show this.
3. **Render**, in each slot's chain:
   1. vignette (only what your clip lacks)
   2. grade: your clip is measured the same way, after the vignette, so the reference's vignette is not
      counted twice. The luma map, chroma shift and saturation gain then go into one `lutyuv`.
      - **strength** (default 0.8) blends toward no change.
      - every luma slope is clamped to 0.4–2.5 and the saturation gain to 0–2.5, so a very different clip
        is never pushed to an ugly extreme.
      - **mode** `slot` (default) matches each slot's own look; `reel` matches the whole reel's median
        look (the grade without the content).
   3. grain (√(reference² − yours²), so a grainy clip gets less)
   4. light leaks: a glow made at 108×192 with `geq`, scaled up and screen-blended, with a sin² fade
      across the leak's time

**Template JSON.** Layer 12 adds a `color` section:

- `enabled`, `grade`, `mode` (`slot`/`reel`), `strength`
- `reel`: `target` (raw numbers) and `look` (brightness %, contrast %, black/white point, saturation,
  warmth, tint, vignette, average colour, labels)
- `slots[]`: `index`, `start`, `end`, `target`, `look` (+ `grain`), `apply`
- `vignette`: `detected`, `strength`, `share_of_slots`, `median`, `apply`, `amount`
- `grain`: `detected`, `sigma`, `per_slot`, `apply`, `amount`
- `light_leaks`: `events[]` (`index`, `start`/`end` (+ frames), `slots`, `side`, `x`, `y`, `color`, `peak`,
  `overlaps_transitions`, `apply`), `apply`
- `summary`

The render's `_result.json` gets the following. `compare` measures any render against the reference,
slot by slot.

- `color_placed`: per slot, what was applied, with the before and predicted-after look
- `color_warnings`
- `color_layer`

## CLI

Run from this folder:

```sh
python3 reelcopier12.py color reel.mp4 [--json] [-o color.json]     # measure only
python3 reelcopier12.py template reel.mp4 -o tpl.json                # Layers 1b-11 + `color`
python3 reelcopier12.py fill tpl.json 3 my_clip.mp4 --in 0.5         # (as before)
python3 reelcopier12.py color-set tpl.json --mode reel --strength 0.6
python3 reelcopier12.py color-set tpl.json --vignette 0.25 --grain 4  # add overlays the original lacks
python3 reelcopier12.py color-set tpl.json --no-leaks --skip-slot 4  # (--copy-slot 4 undoes the skip)
python3 reelcopier12.py color-off tpl.json                           # / color-on
python3 reelcopier12.py render tpl.json -o out.mp4 [--no-color] [Layer 11/10/... render options]
python3 reelcopier12.py compare tpl.json out.mp4                     # my render's look vs the original, per slot
python3 reelcopier12.py show tpl.json
python3 reelcopier12.py serve --open          # http://127.0.0.1:8777/ (local only)
python3 reelcopier12.py snapshot tpl.json page.html
```

On the page:

- **Timelines:** under both, a strip shows each slot's average colour. Orange marks are light leaks
  (click one to jump to it).
- **Color grade and overlays panel:**
  - match the colour of *each slot* / *the whole reel*, with a strength slider
  - vignette, grain and light-leak switches, with their amounts
  - one card per slot: the look's labels and numbers, **grade my clip to this look**, and **▶ see it**
- **Live preview:** the page reads the visible clip's pixels on a small canvas and sets a CSS filter
  (contrast, brightness, saturate) plus a soft-light colour wash toward the target. It also shows a
  radial vignette, an SVG grain layer and a radial glow for leaks.
- **Render:** the panel's settings go with the render, and the result lists how many slots were graded.

Tests: `python3 -m unittest discover -s tests` (all layers, ~20 min), or
`python3 -m unittest tests.test_layer12 -v` (~2.5 min).

## Demo (`outputs/`, from `python3 make_demo.py`)

**Real reel `Story_RiversAndRoads.mp4`** (`color_result.json`, `demo_summary.json`):

- **Reel look:** neutral overall (brightness 35 %, contrast 86 %, saturation 11.5, warmth +3.0).
- **Slots:**
  - slot 4 (toast) is *dark, warm* (warmth +32)
  - slots 5–6 (indoor) are *warm*
  - slots 7 and 9 are *bright, matte*
  - slot 8 is *muted*
  - slot 11 (mountains) is *high contrast, cool* (warmth −15)
- **Overlays:** no vignette (corners darker in only 27 % of slots), no grain (0.11 levels, phone
  footage), no light leaks.
- **Render test:** each slot was filled with a *different* shot of the same reel (slot k got shot k+5),
  then rendered with and without the colour layer. Summed over the 11 slots, the look distance to the
  original went from **799.9 without the colour layer to 242.7 with it** (−70 %). Every slot got closer.
  - Look distance is |Δ brightness %| + ½·|Δ contrast %| + |Δ saturation| + |Δ warmth| + |Δ tint|.
  - `rivers_contact.png` shows the middle frame of every slot: original (top), my clips as they are
    (middle), and graded (bottom).
  - The render is 789 frames (729 + 60 end card).

**Synthetic overlays** (`overlay_reel.mp4`):

| | Vignette | Grain | Leak |
|---|---|---|---|
| Truth | 0.34 | 6.0 | 3.20–4.27 s, right-top |
| Detected | 0.30 | 6.2 | 3.53–4.07 s right-top |
| Detected again on my render | 0.27 | 5.8 | 3.80–3.90 s right-top |

The leak made Layer 11 add a crossfade boundary at 3.57 s. Layer 12 joins the two slots for its leak
search and flags that boundary as the leak.

## Limitations (honest list)

- **The look is statistics, not understanding.** Per-slot matching (the default) copies brightness,
  contrast, tone and saturation of what was *in* that shot. A warm toast close-up makes your clip in that
  slot warm too. If you want the editor's grade but not the content's colours, use `--mode reel` (or
  *the whole reel* on the page) or lower the strength.
- **No curves per channel and no LUT export.** The grade is one luma curve plus a chroma shift and
  scale. It cannot copy split toning (warm highlights with cool shadows) or a hue-specific change (only
  the greens made teal).
- **Grain** is measured after Instagram's compression, which removes most fine grain. A lightly grainy
  original may read as clean. Below 2.2 levels the grain is not copied, but you can add it by hand
  (`--grain`).
- **Vignette** needs most shots to darken their corners. A vignette on only one or two shots is
  reported per slot but not copied.
- **Light leaks** are found by colour (bright and warm) and timing (fading in and out). They are missed
  in these cases:
  - white or blue leaks
  - a leak that stays for a whole shot
  - a leak at the very start or end of the reel

  A warm light that pulses (a flickering fire, a car's lights) can be taken for a leak. Untick it on the
  page or run `color-set --no-leaks`. The rendered leak is a generic soft glow on the same side and at
  the same moment, not the original's shape.
- **Layer 11 can take a light leak for a crossfade** (an extra boundary). Layer 12 flags this but does
  not change Layer 11's slots.
- **The live preview** is a CSS approximation. In a `file://` snapshot the browser may not let the page
  read the clip's pixels; the preview then shows the clip ungraded (overlays only). The render is exact. The page was
  checked as a headless-Chrome screenshot plus a node syntax check, not in Safari.
- **Speed:** about 3.5 s of analysis for the 24 s 1080p reel. A render measures each filled clip (about
  0.5 s per slot) before ffmpeg runs.

## Works when (for Daxton to check)

The spec lists Layer 12 as "Match brightness, contrast, color tone, grain, light leaks, and vignettes"
with no "Works when". Here is a proposal. Please confirm or change it.

*Works when:* on 3–5 real Reels with a clear look (include one warm/golden, one cool/teal or moody, one
faded/matte, one with a visible vignette or grain, and one with light leaks), plus one ungraded phone
Reel:

- [ ] The labels on each slot card (warm/cool, bright/dark, high/low contrast, matte, muted/vivid) match
      what you see, with at most 1 wrong per Reel.
- [ ] The vignette, grain and light leaks the Reel really has are found (leaks at the right moment and
      side). The ungraded phone Reel gets **none**: no vignette, no grain, no leaks.
- [ ] After you fill the slots with your own clips and render, your Reel looks like the same edit next to
      the original: brightness, contrast and colour feel matched slot by slot. `compare` shows every slot
      closer than without the layer (`--no-color`).
- [ ] *Whole reel* mode and the strength slider give a gentler, consistent look. Unticking a slot, the
      vignette, grain or leaks changes the render.
- [ ] The slots and total length are unchanged (your song still lines up), and turning the **Color
      layer** off renders your clips' own colour with everything else still working.

On `Story_RiversAndRoads.mp4`, expect these results. Please confirm by eye that the reel has no
vignette, grain or light leaks, and that slot 4 looks warm and slot 11 cool.

- **Labels:** slot 4 (toast) *dark, warm*; slot 11 (mountains) *high contrast, cool*
- **Overlays:** none (no vignette, grain or light leaks)
