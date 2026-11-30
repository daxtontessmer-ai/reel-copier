# Reel Format Copier, Layer 10: layouts

Layer 10 finds the **layout of every slot** of a reference Reel and copies it into your render:

- ▤ **split screen**: 2–4 panels, stacked (top/bottom), side by side or a grid, with the border between them
  (thickness and colour)
- ◳ **picture-in-picture**: a small clip (< 30 % of the frame) over a full-screen clip, with its box and
  when it is on screen
- ⧉ **clip over a clip**: a bigger clip over a background, which is one of:
  - **another clip**
  - a **blurred copy of itself** (the classic horizontal clip on a blurred vertical background)
  - a **plain colour** (e.g. a 16:9 clip letterboxed on black)
- ▢ **full screen**: everything else

For every panel you get its box (`rect` = x, y, w, h as fractions of the frame, and `px` in reference
pixels). For splits you also get:

- **cuts inside one panel only**
- at a cut between two slots with the same layout, **which panels change and which continue** (for
  example "only P1 cuts here, P2 continues": keep using the same clip in P2)

Everything runs locally with the Python 3 standard library plus `ffmpeg`/`ffprobe`. There are no pip
installs, no network calls and no OpenCV (see Limitations).

How the earlier layers are reused:

- **Layers 1b–9** are **verbatim copies** of phase-10: `reelcopier1b.py` … `reelcopier9.py`, every
  `layers/*.py` except the new `layout.py`, every earlier test, `web/carousel.html` and `sfx_library/`. A
  test checks that they're byte-identical.
- `reelcopier10.py` wraps Layer 9. Every earlier command passes through unchanged.
- The render hook sits **under** Layer 9's zoom hook. A slot's own clip is zoomed/panned first (Layer 9),
  then placed into its panel. Text, voiceover, cover, sound effects and loop (Layers 3–8) run on top as
  before.
- `web/index.html` is the Layer 9 page plus the Layer 10 parts.

## Files

| Path | What |
|---|---|
| `reelcopier10.py` | Layer 10 CLI and web server (port 8775) |
| `layers/layout.py` | detection, edits/validation, presets and the ffmpeg composite |
| `web/index.html` | the page, with a **Layout layer** toggle, pink layout bands on both timelines, pink panel boxes on the original, a **Layouts** panel (mini diagram, type menu, *copy*, drop zones for P2/P3…), a layout line on every slot card, and the layout applied live in the right-side preview |
| `tests/layout_fixtures.py` | ffmpeg-made reel with 8 known layouts |
| `tests/test_layer10.py` | Layer 10 tests (19) |
| `make_demo.py` | builds `outputs/` (~4 min) |

## How it works

1. **Measure.** ffmpeg decodes the reel to 135×240 YUV, and about 8 frames/s of each slot are sampled.
   - For every pixel boundary we count how often there is a sharp step across it: ≥ 10 levels in luma,
     or in chroma ×2, so a green/pink boundary of equal brightness counts.
   - A panel or inset edge stays on the same row/column in every frame while the picture moves.
2. **Lines and boxes.**
   - A **line** is a row (column) where the step persists across ≥ 60 % of the width (height).
   - A **box** (inset) is made from shorter persistent runs: at least 3 persistent sides, or 2 when it is
     flush with the frame edge.
   - Positions are refined to sub-pixel from the step profile: about ±2 px at 1080×1920.
3. **Is it really a layout?** Each line must pass two tests:
   - **Motion:** the picture next to it moves, or it borders a plain bar. A still shot of a straight
     edge is not a split.
   - **Not one picture:** strips on both sides are block-matched between frames. If they move together,
     and the line itself moves with them across it, it is one camera, not two clips. A flat horizon
     during a pan is rejected with "one picture: both sides move together" in `evidence.rejected`.
4. **Classify.** Bands between lines are a **bar** (plain, still), **blur** (< 40 % of the main clip's
   detail) or **content**.
   - 1 content band over bars → clip over colour.
   - 1 content band over blur → clip over blurred copy.
   - 2+ content bands → split. A bar between panels is the border; the outer bars are the background.
   - A box over moving content → picture-in-picture, or clip over a clip if ≥ 30 % of the frame.
5. **Panel cuts.** For each panel, the per-frame change (Y+U+V) is checked:
   - a jump in one panel while the others don't change is a cut inside that panel
   - the same check at a slot's first frame gives "which panels change here"
6. **Render.** For each filled slot with a copied layout, ffmpeg composites the slot:
   - Each panel's clip is scaled and cropped to fill its box, then overlaid on the background (colour,
     `boxblur` copy, or a clip) at the same pixels.
   - A PiP overlay is shown only while it was on screen.
   - Empty panels are grey boxes.
   - It is exactly the slot's frames long, so Layer 1b's timing is unchanged. Slots with no clip of yours
     stay Layer 1b placeholders.

**Panels.** P1 is always the slot's own fill (`fill tpl.json K clip`):

- the full-screen clip under a PiP
- the featured clip of a clip-over-clip
- the top/left panel of a split

P2, P3… are filled in the layout section (`layout-fill`, or drop zones on the page).

**Template JSON.** Layer 10 adds a `layout` section:

- `slots[]` with:
  - `slot`, `start`, `end`, `type`, `label`, `orientation`
  - `panels[]`: `id`, `role` (panel/background/overlay), `rect`, `px`, `fill`
  - `background` (`kind` clip/blur/color, `color`), `border` (`size`, `px`, `color`), `visible`
  - `panel_cuts`, `changes_at_start`, `continues_from_previous`
  - `confidence`, `evidence` (lines found and lines rejected, with why), `apply`, `source`
- `counts`, `summary`, `enabled`

The render's `_result.json` gets `layout_placed`, `layout_warnings` and `layout_layer`.

## CLI

Run from this folder:

```sh
python3 reelcopier10.py layouts reel.mp4 [--json] [-o layouts.json]      # detect only
python3 reelcopier10.py template reel.mp4 -o tpl.json                     # Layers 1b-9 + `layout`
python3 reelcopier10.py fill tpl.json 5 my_main_clip.mp4                  # P1 (as before)
python3 reelcopier10.py layout-fill tpl.json 5 2 my_inset_clip.mp4 [--in 1.5]   # P2 of slot 5
python3 reelcopier10.py layout-clear tpl.json 5 2
python3 reelcopier10.py layout-set tpl.json 3 --skip                      # render slot 3 full screen (or --copy)
python3 reelcopier10.py layout-set tpl.json 3 --type split --panels 3 --orientation stacked --border 0.01 --color '#ffffff'
python3 reelcopier10.py layout-set tpl.json 8 --type pip --rect 0.6,0.06,0.34,0.24
python3 reelcopier10.py layout-set tpl.json 6 --type clip_over_clip --rect 0,0.34,1,0.31 --background blur
python3 reelcopier10.py layout-off tpl.json      # / layout-on
python3 reelcopier10.py render tpl.json -o out.mp4 [--no-layout] [Layer 9/8/7/6/5/4/3 render options]
python3 reelcopier10.py show tpl.json
python3 reelcopier10.py serve --open          # http://127.0.0.1:8775/ (local only)
python3 reelcopier10.py snapshot tpl.json page.html
```

On the page:

- Each slot with a layout shows a pink band on both timelines and pink panel boxes (P1, P2…) over the
  original while it plays.
- Its card in **Layouts** has:
  - a mini diagram
  - the type menu (changing it loads a preset)
  - **copy into my Reel**
  - **▶ see it**
  - a drop zone for each extra panel
- The right-side preview places your clips in their boxes live, with the background colour or a blurred
  copy. Layer 9's zoom on P1 stays inside its box.
- Render and **Save template** send the edited layouts.

## Tests

```sh
python3 -m unittest discover -s tests          # all layers (5–10), ~15 min
python3 -m unittest tests.test_layer10         # Layer 10 only, ~2.5 min
```

**Ground truth** (`tests/layout_fixtures.py`): 8 slots, each composited by ffmpeg from moving textures,
every clip panning at its own speed:

- full
- split stacked 50/50
- the same split where only the top panel cuts
- side by side with a 12 px white border
- PiP 128×228 px at (200, 40)
- 16:9 clip over a blurred copy of itself
- 16:9 clip letterboxed on black
- full

| Test | What it checks |
|---|---|
| detection | All 8 slots get the right type, orientation and background. Every panel box is within 1.2 % of the frame. The border is 12 px and white. The PiP is exactly `[200, 40, 128, 228]` px and visible 7.0–9.0 s. Only the top panel cuts at 3.5 s, and the bottom continues. |
| one camera | A picture with a sharp, straight horizon panning sideways is **full** (rejected as "one picture"). |
| real reel | `Story_RiversAndRoads.mp4` gives 0 layouts. |
| edits | Presets (splits with borders, grid, pip, clip over clip). Validation rejects: a bad type, slot, rect outside the frame, role, background, colour, border or orientation, and a pip without an overlay. |
| CLI | template → fill all 8 slots + 4 extra panels (moving clips) → render. **Detecting again on the render finds the same layouts in the same boxes.** Also: `--no-layout`, `layout-off` (all full), `layout-set/fill/clear` with bad input rejected, `layouts --json`, snapshot, pass-through. |
| page | The page has the Layer 10 parts and sends `layout` with render and save. The script parses (node --check). |
| server | The template API has the layout section. A render with page edits (P2 of the PiP filled with an uploaded clip, the split not copied) composites exactly slot 5 with P1+P2 and saves the edits. Layer off gives none. A bad rect or a missing panel clip gives 400. |
| vendored | byte-identical to phase-10 |

## Demo (`python3 make_demo.py`)

See `outputs/demo_summary.json` for every number.

**1. The real reel: `Story_RiversAndRoads.mp4`** (`outputs/layout_result.json`, `rivers_template.json`)

- Result: **every one of its 11 slots is full screen.** No split screens, insets or clips over clips.
- Candidates were found in one slot only, and rejected: 4 straight lines at 45–52 % of the height
  along the flat valley horizon in slot 10 (19.0–21.0 s), during a steady pan. Both sides moved
  together, so it's one camera. The evidence is in `layout_result.json`.
- That matches the footage: a handheld travel vlog, every shot full frame.
- `outputs/rivers_render.mp4`: 1080×1920, 26.30 s (24.30 s + the 2 s end card), 0 slots composited.

**2. The synthetic reel with 8 known layouts** (`outputs/layout_reel.mp4`, `layout_template.json`)

- All 8 found, with boxes within 1–2 px (see the table in `demo_summary.json`).
- `outputs/layout_render.mp4`: every slot and every extra panel is filled with *different* moving
  clips.
- `outputs/layout_contact.png`: the original (top) against my render (bottom), one frame per slot.
- Detecting again on the render gives the same layouts in the same boxes.
  - Exception: slot 6's background. A blurred copy of a slower, smoother clip can read as a plain colour
    band. The box is the same.

Other files: `outputs/layout_snapshot.html` and `outputs/page_screenshot.png` (the page).

## Limitations (honest)

- **No OpenCV, no ML.** Layouts are found from straight, persistent edges.
  - Insets with **rounded corners**, soft or feathered edges, a drop shadow, or that **move or scale**
    (an animated PiP) are found approximately or not at all.
  - So are diagonal splits, circles and masks.
  - The box of an inset with a thin outline is the outline's outer edge.
- **Only one inset box per slot.** Two PiPs in one slot: the stronger one is kept.
- **An inset must be on screen for at least ~60 % of its slot** to be found. Its `visible` span is
  measured, but an inset that only flashes in briefly is missed.
- **Still slots can't be told apart from a still photo of a straight edge.** If nothing moves next to a
  line and it borders no plain bar, it is not called a split. So two *photos* stacked with no border are
  reported as full screen; use `layout-set`.
- **Two clips that move exactly alike** (same direction and speed, along the boundary) look like one
  picture and are reported as full screen. In practice independent clips almost never do this.
- **Blur vs colour background** is a detail threshold. A heavily blurred, slow background can read as a
  plain colour (the box is still right). A dark, grainy background can read as another clip.
- **Layer 1's cuts decide the slots.** A cut inside one panel may or may not become a new slot:
  - If it does, the new slot says which panels changed and which continue.
  - If it doesn't, it is listed under `panel_cuts`. Your P1 clip should then change at that moment;
    there is no separate sub-slot timing per panel yet.
- **Zoom moves on layout slots.** Layer 9 measures moves on the whole frame, which mixes panels. In the
  render they are applied to P1 inside its box. Check them, or turn them off (`zoom-set … --skip`).
- **The live preview** approximates the blur with a CSS blur, not `boxblur`. Extra panels are synced
  approximately (to 0.25 s). The page was checked as a headless-Chrome snapshot plus a node syntax check,
  not in Safari.
- **Speed:** about 8 s to analyse a 24 s 1080p reel (pure Python on 135×240 frames).

## Works when (for Daxton to check)

The spec gives no "Works when" for Layer 10. Here is a proposal. Please confirm or change it.

*Works when:* on 3–5 real Reels that use layouts (include a top/bottom split screen, a side-by-side or
grid split with a border, a picture-in-picture or "reaction" inset, and a horizontal clip on a blurred
background), plus one ordinary full-screen Reel:

- [ ] Every split screen, inset and clip-over-clip you can see is marked on the right slot (pink band on
      the timeline): at most 1 missed per Reel.
- [ ] The full-screen Reel gets **no** layouts (no false splits from horizons, doorways or car windows).
- [ ] The pink panel boxes on the original sit on the real panel edges, within about 1–2 % of the frame
      (≈ 20–40 px at 1080×1920), and the type and background (blur / colour / clip) are right.
- [ ] For a split where only one side cuts, the card says which panel cuts and which continues.
- [ ] Dropping your clips into P1 and P2… shows them in the same boxes in the live preview, and your
      **render** has the same layout with your clips: same boxes, border and background.
- [ ] Changing a slot's type, or unticking *copy*, changes the preview and the render.
- [ ] Turning the **Layout layer** off renders every slot full screen, and everything else still works.

On `Story_RiversAndRoads.mp4`, expect **no layouts**: every slot is full screen. Please confirm you see no
split screens or insets in it.
