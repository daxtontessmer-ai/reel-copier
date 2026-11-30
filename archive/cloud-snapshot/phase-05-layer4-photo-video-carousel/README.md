# Reel Format Copier, Layer 4: photo or video (+ carousel add-on)

**Layer 4** labels every slot of a reference Reel as **PHOTO** or **VIDEO**. It then warns you when what
you drop in doesn't fit: the wrong type, a clip that's too short, an in-point past the end of the
clip, or a "video" that's really a still.

**The add-on** copies an Instagram **carousel** (a swipe-left photo post). You give it the slides or
phone screenshots of them. It finds the post area and measures every text block: position, size,
line count, colour, label box, weight and alignment. From that it makes a blank template with the
same number of slides at the same aspect ratio. You drop in your photos, type your wording and
export numbered JPGs/PNGs.

Everything runs locally with the Python 3 standard library plus `ffmpeg`/`ffprobe` (5.1+). There
are no pip installs, no network calls and no new dependencies. **There's no OCR** (see Limitations).

How the earlier layers are reused:

- **Layer 1** (`../phase-01-layer1-cuts`) runs read-only as a subprocess.
- **Layers 1b, 2 and 3** are **verbatim copies**: `reelcopier1b.py`, `reelcopier2.py`,
  `reelcopier3.py` and `layers/{media,template,beats,render,hook,hook_check,loop,loop_render,loop_check}.py`.
  A test checks they're byte-identical to phase-04.
- `web/index.html` is the Layer 3 page plus the Layer 4 additions.

## Files

| Path | What |
|---|---|
| `reelcopier4.py` | Layer 4 CLI and web server (wraps the Layer 3 server) |
| `layers/media_type.py` | **PHOTO/VIDEO classifier** and the fill checks |
| `layers/carousel.py` | **carousel copier**: screenshot crop, text-block detection, template, export, comparison sheet |
| `web/index.html` | reel comparison page with PHOTO/VIDEO badges, per-slot label override and live warnings |
| `web/carousel.html` | carousel page (`/carousel`): originals \| your slides with synced swipe, photo drop, wording, export |
| `make_demo.py` | builds the demo in `outputs/` (~45 s) |
| `tests/test_layer4.py` | 28 unittest tests (synthetic ffmpeg fixtures plus the reference reel) |

## How PHOTO vs VIDEO is decided

A photo in a Reel is a still image. It's either frozen or moved as a whole (a Ken Burns zoom or pan),
so each frame is just an earlier frame zoomed and shifted. Video always has something a whole-frame
zoom/shift can't explain: parallax, people or water moving, blur, grain.

For 6 frame pairs per slot (frames 5 apart, 54 px wide, lightly blurred), Layer 4 fits the best
**zoom + pan** (sub-pixel Gauss-Newton with bilinear sampling) and measures what's left over (the
**residual**). It uses the median over the 6 pairs:

| Rule | Label |
|---|---|
| frozen in ≥ 80 % of the pairs | PHOTO, still |
| residual ≤ 1.10 | PHOTO (high confidence ≤ 0.90). Its fitted motion is shown: "slow zoom in", "pan right", ... |
| residual ≥ 1.70 | VIDEO (high confidence ≥ 2.20) |
| in between | the closer side, **low confidence** |
| looks like a photo, but changes without moving (grain or flicker) | VIDEO, low confidence (a locked-off shot) |
| looks like a photo, but one 7×7 block changes ≥ 10× more than the frame | VIDEO, low confidence (a subject moving in a still frame) |

How that calibrated: synthetic photos (still, zoom, pan, fast zoom, CRF 30) came out at ≤ 0.82. The
reference reel's 11 shots came out at ≥ 2.38.

**Your call beats the heuristic.** Use `assume SLOT photo|video|auto` on the CLI, or the "label"
dropdown on each slot card.

**Fill checks** (CLI `fill`/`check`/`render`, the page and the server):

- `wrong_type`: a photo in a VIDEO slot, or a video in a PHOTO slot.
- `too_short`: the clip from its in-point is shorter than the slot. The warning says by how much and
  gives the minimum clip length.
- `bad_in`: the in-point is past the end of the clip.
- `looks_still` (info): the part of your video that would be used is nearly a still, in a VIDEO slot.

## CLI

Run these from this folder:

```sh
# Reels
python3 reelcopier4.py types ../test_reels/Story_RiversAndRoads.mp4            # PHOTO/VIDEO per slot
python3 reelcopier4.py template reel.mp4 -o tpl.json --beats --end-text "Rivers & Roads"  # 1b + hook + loop + media_type
python3 reelcopier4.py fill tpl.json 3 ~/Movies/clip.mov --in 0.5             # fills, then checks the slot
python3 reelcopier4.py assume tpl.json 4 photo                                # override one label (auto = as detected)
python3 reelcopier4.py check tpl.json [--json] [--quick]                      # check every filled slot
python3 reelcopier4.py render tpl.json -o out.mp4 [--strict] [--result r.json] [Layer 3 --mode/--blend, end card options]
python3 reelcopier4.py serve --open          # http://127.0.0.1:8769/ (reel) and /carousel (local only)
python3 reelcopier4.py snapshot tpl.json page.html

# Carousels
python3 reelcopier4.py carousel make slide1.png slide2.jpg ... -o c.json [--crop X,Y,W,H] [--name "top 5"]
python3 reelcopier4.py carousel text c.json 1 1 "3 LAKES WORTH\nTHE DETOUR"   # slide 1, block 1
python3 reelcopier4.py carousel add-text c.json 3 "swipe →" --x 0.7 --y 0.9 --size 40
python3 reelcopier4.py carousel fill c.json 2 ~/Pictures/lake.jpg
python3 reelcopier4.py carousel export c.json -o out_dir [--png] [--sheet compare.jpg]   # 01.jpg, 02.jpg, ...
python3 reelcopier4.py carousel show c.json
python3 reelcopier4.py carousel snapshot c.json page.html
```

`carousel make` also accepts a folder, sorted by file name, so name your slides in swipe order.

**Typing the wording for you:** put a `slide.txt` next to `slide.png`, with one paragraph per text
block from top to bottom and a blank line between paragraphs. Layer 4 fills the wording in from it.

**Text blocks with no wording are left out of the export**, with a warning. `--placeholders` writes
`TEXT n` in them instead.

`render --strict` refuses to render while any slot has a warning.

## The pages

**Reel page (`/`)**: the Layer 3 page plus a **Photo/video layer** toggle:

- A PHOTO/VIDEO badge on every slot in both timelines. It's dashed when confidence is low and turns
  red on your timeline when that slot has a problem.
- Each slot card shows the label, "needs a clip ≥ X s" (or the photo's motion), a label override,
  and live warnings. Wrong type, too short and bad in-point are checked in the browser. "Looks still"
  comes from the server after upload.
- Empty slots in the preview say `PHOTO (slow zoom in)` or `VIDEO ≥ 2.50 s`.
- The render result lists the photo/video warnings.
- Save template keeps your overrides.
- There's a link to the carousel page.

**Carousel page (`/carousel`)**:

- Upload slides or screenshots, then **Copy format**.
- Left: the originals, cropped to the post, with the detected text boxes (T1, T2...).
- Right: your carousel. Drop a photo on a slide, and type into the slide cards. The preview uses the
  same wrap/size/position rules as the export (a node test checks they match).
- **◀ swipe ▶** moves both sides together.
- **Export** gives the numbered slides plus a "ready to post" check. **Save template** stores it.

Screenshots of both static snapshots: `outputs/page_screenshot_reel.png` and
`outputs/page_screenshot_carousel.png`.

## Tests

```sh
python3 -m unittest discover -s tests -v      # 28 tests, ~40 s, all pass
```

**Reel fixtures (ffmpeg):**

| Fixture | Expected |
|---|---|
| still photo | PHOTO, still |
| Ken Burns zoom | PHOTO, zoom in |
| pan | PHOTO, pan right, at the right speed |
| two layers moving with parallax + grain | VIDEO, high confidence |
| red box moving over a still | VIDEO (local rule) |
| a 3-slot reel (zoom photo, parallax video, still photo) | photo, video, photo, including through `template` with Layer 1 finding both cuts |

They also cover:

- the fit recovering a known zoom and shift
- overrides
- every fill check
- the reference reel: all 11 slots VIDEO with high confidence

**Carousel fixtures:**

- white two-line title on a solid colour
- black text in a white label box on a fractal "photo"
- 1:1 slide with a regular-weight, left-aligned 3-line paragraph and a right-aligned bold title
- a photo with no text
- a phone screenshot of slide 1, with a username and a likes row as app chrome

Checks include:

- slide count, aspect, block positions (±2 %), font size (±7–10 px), line pitch, lines, words per
  line, colour, box, bold vs regular, alignment
- the screenshot crop (±8 px), and no false text on the photo or in the app chrome
- sidecar wording, wrap
- export: numbered files, 1080x1350, ready
- round trip: the exported slides measure like the originals

**CLI, server and page:** the CLI end to end (`--strict` blocks the render), the server API (media
assume/check, render warnings, carousel analyze/export/save, path guard), snapshot injection safety,
JS-vs-Python layout parity (node), and the vendored copies being byte-identical.

## Demo (`python3 make_demo.py`)

**Reel: `test_reels/Story_RiversAndRoads.mp4`.** All 11 slots are **VIDEO**, all with high confidence:

| Slot | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Residual | 2.38 | 5.37 | 7.20 | 18.4 | 4.87 | 6.88 | 33.7 | 6.80 | 23.2 | 10.8 | 6.02 |
| Needs ≥ | 2.50 s | 2.00 s | 2.50 s | 2.00 s | 2.50 s | 1.50 s | 2.50 s | 2.50 s | 1.00 s | 2.00 s | 3.30 s |

That matches the footage: every shot is handheld phone video (face close-up, car, food, drinking,
dinner, walking, geyser boardwalk, canyon, plains, mountains). The reel has **no photo slots**, so it
can't show a PHOTO label working on real footage. The photo cases are only proven on synthetic
fixtures.

The demo fills slots with Layer 3's demo clips plus two deliberate mistakes. The check flags exactly
those two:

- slot 3: **too short** (1.00 s clip, slot needs 2.50 s, short by 1.50 s)
- slot 11: **wrong type** (a photo where the original used video)

The render still goes through: `rivers_render.mp4`, 789 frames, 26.30 s, 1080x1920, mode `end`,
with the warnings saved in `rivers_render_result.json`.

**Carousel.** There's no real carousel in `test_reels`, so the demo builds a 3-slide 4:5 one from reel
frames:

- slide 1: a title slide, given as a **phone screenshot**
- slide 2: a photo with a white label
- slide 3: a plain photo

| Measured | Detected | Truth |
|---|---|---|
| Slides / aspect | 3, 4:5 | 3, 4:5 |
| Screenshot post area | y = 328, 1170x1462 | y = 330 |
| Title | centred, 2 lines, bold, 101 px, `#f8f0c4`, y 0.313 | 100 px, y 0.311 |
| Label | left, 1 line, bold, 67 px, black on box `#ffffff`, x 0.096, y 0.842 | 64 px, x 0.093, y 0.841 |
| Plain photo | no text | no text |

The export (`outputs/carousel_demo/export/01–03.jpg`) is **READY: 3 slides, all 1080x1350 JPG,
numbered in swipe order**. Look at `compare.jpg` (originals on top, mine below) and
`carousel_snapshot.html`.

Outputs in `outputs/`:

- `media_type_result.json`
- `rivers_template.json`, `rivers_filled.json`
- `check_result.json`
- `rivers_render.mp4` (+ `_cover.jpg`, `_result.json`)
- `rivers_layer4_snapshot.html`
- `carousel_demo/` (slides, `carousel.json`, `export/`, `compare.jpg`, `export_result.json`, `export_reanalysed.json`, snapshot)
- `demo_summary.json`
- the page screenshots

## Works when (for Daxton to check)

*Spec, Layer 4: "Label each slot PHOTO or VIDEO. Warn me about the wrong type or a too-short clip."*
(The spec gives no "Works when" for this part; this is the check I suggest.)

Run `python3 reelcopier4.py serve --open` and use 3–5 reels, ideally ones that **mix photos and
video** (photo slideshows, Ken Burns reels).

| Check | Reel 1 | Reel 2 | Reel 3 |
|---|---|---|---|
| Every slot's PHOTO/VIDEO badge matches what you see | | | |
| Low-confidence (dashed) badges are the genuinely ambiguous slots | | | |
| Dropping a photo in a VIDEO slot (and the other way round) shows a warning | | | |
| A clip shorter than the slot shows "too short by X s" | | | |
| The override dropdown fixes a wrong label and the warnings follow it | | | |

*Spec, carousel add-on: "on 3 test carousels, the slide count, text placement, and wording match the
original, and the exported slides post correctly as a carousel."*

Open `/carousel` and upload 3 real carousels (downloaded slides, and at least one set of
screenshots). Then **Copy format**.

| Check | Carousel 1 | Carousel 2 | Carousel 3 |
|---|---|---|---|
| Slide count and aspect (4:5 / 1:1) match | | | |
| Every text block is found (T1, T2... boxes sit on the original's text), with no extra boxes | | | |
| Line count, size, colour, box, alignment look the same in the preview | | | |
| **Wording**: you have to type it (no OCR). It matches the original once typed or loaded from `slide.txt`. | | | |
| Exported `01.jpg…` post as one carousel on Instagram (post as a draft or to a private test account) | | | |

## Limitations (honest list)

- **No OCR, so the carousel's wording isn't read.** No local OCR engine is allowed in this phase:
  stdlib + ffmpeg only, and the spec's RapidOCR isn't installed. What you get instead:
  - Each text block gets a placeholder like `line 1: ~3 words`, with the word count estimated from
    gaps.
  - You type the wording, or drop a `slide.txt` next to the slide.
  - **The spec's "wording matches" check can't pass automatically until OCR (e.g. RapidOCR) is
    added.** I'd propose it as a new, pinned dependency in a later session.
- **Text detection is a heuristic.** It looks for two-tone, consistent-colour, stroke-dense rows.
  - It works on clean graphic text (solid backgrounds, label boxes, white or black type).
  - **High-contrast silhouettes against a bright sky or fog can be mistaken for text.** The demo's
    re-analysis of the exported photo slides found such false blocks on the people walking into
    fog. They're harmless on export (blocks without wording are skipped) but show up as extra T
    boxes.
  - Thin, script, outlined or low-contrast text over busy photos may be missed. Use
    `carousel add-text` for those.
  - Font *family* isn't identified. The export uses DejaVu Sans (Arial or Helvetica on the Mac);
    only size, weight, colour, alignment and box are copied.
- **Font size** is calibrated on DejaVu Sans, to about ±5 %. Fonts with unusual proportions will be
  off by more. Text wrapping in the export estimates glyph width (0.6 em), so very wide or narrow
  fonts may wrap differently from the original.
- **Screenshot crop** relies on the post reaching the screen edges while the app chrome has margins
  and a solid background. If the post's own edges match the app background (a white post on light
  mode), it falls back to the whole image with a warning. Use `--crop X,Y,W,H`.
- **PHOTO/VIDEO**:
  - A **locked-off video of a still scene** with heavy compression and no grain can't be told from a
    photo. It reads as PHOTO; then again, a photo would work there too.
  - A **photo with animated stickers or text** may read as VIDEO.
  - Very fast whip-zooms on photos (more than ~15 %/s) leave a higher residual and may come out as
    low-confidence video.
  - Thresholds are tuned on synthetic photos and **one** real reel that has no photo slots. **Please
    try real photo-slideshow reels before the gate.**
- The live server pages were tested through the API and headless screenshots of the static
  snapshots. Drag-and-drop, live warnings and synced swipe weren't clicked through in a real browser.
  Please try them in Safari or Chrome.
