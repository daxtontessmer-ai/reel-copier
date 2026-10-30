# Reel Format Copier, Layer 5: on-screen text

Layer 5 finds every piece of **on-screen text** in a reference Reel. For each one it measures:

- **timing**: first and last frame
- **position**: box, top/middle/bottom, alignment
- **size**: font size at 1080x1920, line count, line spacing
- **colour**, plus the colour of any **label box** behind it
- **style**: bold or regular

Each piece becomes an **editable placeholder** on your template. Type your wording, change anything
else if you like, and the render burns it in with the same place, size, style and timing.

Everything runs locally with the Python 3 standard library plus `ffmpeg`/`ffprobe` (5.1+). There
are no pip installs and no network calls. **No OCR engine is installed or bundled** (see
*Wording*).

How the earlier layers are reused:

- **Layer 1** (`../phase-01-layer1-cuts`) runs read-only as a subprocess.
- **Layers 1b–4** are **verbatim copies** of phase-05: `reelcopier1b.py` … `reelcopier4.py`, all of
  `layers/*.py` except the new `onscreen_text.py`, and `web/carousel.html`. A test checks they're
  byte-identical.
- `web/index.html` is the Layer 4 page plus the Layer 5 additions.

## Files

| Path | What |
|---|---|
| `reelcopier5.py` | Layer 5 CLI and web server (wraps Layer 4; any Layer 4 command passes through unchanged) |
| `layers/onscreen_text.py` | detection, tracking, frame-exact timing, editing, checks, render text pass |
| `web/index.html` | comparison page with a **Text layer** toggle, T-boxes on the original, live text on your preview, text bars on both timelines, and an editor card per item |
| `make_demo.py` | builds the demo in `outputs/` (~70 s) |
| `tests/fixtures.py` | builds the text reel with known ground truth |
| `tests/test_layer5.py` | 15 unittest tests (~2 min) |

## How it works

1. **Coarse pass.** Every 4th frame is decoded at 540x960. Every 8th frame goes through Layer 4's
   carousel text detector, and only *static* edges count: edge pixels that are unchanged 4 frames
   before or after. Overlay text sits still while the footage moves, so a moving background can't
   form fake lines or break real ones.
2. **Tracks.** Each detected block gets a colour mask: the pixels in its box that have the text's
   colour (M), and the ones that clearly don't (B). On every 4th frame the item counts as
   **present** when `share of M still text-coloured − share of B now text-coloured ≥ 0.5`.
   - This keeps an item alive through frames where the detector misses it.
   - It ends the item when the wording changes in the same spot, because the old mask stops
     matching. Two captions back to back become two items, split at the change.
3. **Frame-exact timing.** The same presence test runs on every frame around each start and end, at
   native fps.
4. **Style** comes from each item's detections:
   - the most common left and right edges (a detection that drops a word or takes in background
     only moves one edge)
   - the median size and colour
   - the majority for weight, line count and box
   - when the text sits on a label box, only the detections that found the box
5. Weak duplicates (a bad merge of text with the background) are dropped. So are items shorter than
   0.3 s, and items under 1 s that were detected only once.

The **render** first renders with Layer 4 (slots, loop, end card). It then runs one more ffmpeg pass
that draws each item with `drawtext`, timed with `enable=`, using the carousel's layout rules
(`carousel.layout`). Audio is copied and the cover is redone. The page's preview uses a JS copy of
the same layout, and a node test checks they match.

## Wording (no OCR by default)

The spec allows "local OCR if available". None is installed here, so the wording is filled in this
order:

1. A **sidecar** file `<reel>.text.txt` next to the reel: one paragraph per item, in time order,
   with a blank line between items.
2. **tesseract**, only if a local `tesseract` binary is already on your PATH. Layer 5 calls it on a
   crop of the middle frame. It never downloads anything. **This path is only tested with a stand-in
   script**, because there's no tesseract in this environment.
3. **You**: type it on the page or use `text-set`.

Until then, each item shows a placeholder like `line 1: ~3 words`. Items with no wording are left
out of the render (or drawn as `TEXT n` with `--placeholders`).

## CLI

Run these from this folder:

```sh
python3 reelcopier5.py text ../test_reels/Story_RiversAndRoads.mp4          # list the text items
python3 reelcopier5.py template reel.mp4 -o tpl.json                         # L4 template + onscreen_text
python3 reelcopier5.py add tpl.json                                          # (re)analyse an existing template
python3 reelcopier5.py text-set tpl.json 1 "2 LAKES\nNOBODY KNOWS"           # your wording (\n = new line)
python3 reelcopier5.py text-edit tpl.json 2 --color "#ff0000" --size 80 --start 3.2 --box none
python3 reelcopier5.py text-add tpl.json "swipe →" --start 5 --end 7 --x 0.6 --y 0.85 --size 48
python3 reelcopier5.py text-remove tpl.json 3
python3 reelcopier5.py text-check tpl.json      # wording missing, wraps to more lines, or has to shrink
python3 reelcopier5.py fill tpl.json 1 ~/Movies/clip.mov                     # Layer 4 commands work as before
python3 reelcopier5.py render tpl.json -o out.mp4 [--no-text] [--placeholders] [Layer 4 render options]
python3 reelcopier5.py serve --open             # http://127.0.0.1:8770/ (local only)
python3 reelcopier5.py snapshot tpl.json page.html
```

How editing works:

- Positions (`--x`/`--y`) are shares of the frame (0–1). Sizes are pixels at 1080x1920.
- Every edit is validated: a colour must be `#rrggbb`, end must come after start, a value can't be
  off-frame, and so on.
- When your wording is longer than the original's, it wraps to the original's width. If it still
  doesn't fit, it shrinks, and `text-check` tells you.

## The page

On the page (`serve`):

- **Text layer** checkbox: turns the whole layer off, and the render then has no text.
- **Original**: a pink `T1`, `T2`… box wherever the original has text, at that moment.
- **Your Reel**: your wording, drawn live at the original's place, size, colour, weight, alignment
  and label box. Items without wording show their placeholder, faded.
- **Timelines**: one pink bar per item, stacked when items overlap. Click a bar to jump to it.
- **On-screen text panel**: one card per item. It shows the original's style, a wording box, and
  start, end, x, y, size, colour, weight, align and box controls. It also has jump (▶) and remove
  buttons, live warnings, and **+ Add text** for text the detector missed.
- **Render** and **Save template** send your edits. The server checks them again before using them.

## Tests

```sh
python3 -m unittest discover -s tests -v        # 15 tests, ~2 min
```

**Ground truth.** `tests/fixtures.py` takes the first 7 s of the reference reel, which is real moving
footage with cuts at 2.50 and 4.50 s, and burns in three known items:

- a white bold 2-line title
- black bold text on a white label box
- a yellow regular line, over a grey car interior where its contrast is low

The tests check:

- **All 3 items found**, with no extras, and **frame-exact timing**: frames 15–84, 90–150, 126–192.
- Position within 2 % of the frame, size within 10 %, plus colour, box, weight, alignment and line
  count.
- **The real reference reel**: no text found, so no false items on real footage.
- **A wording change in the same spot** splits into two items at the right frame.
- The sidecar wording, and the tesseract plumbing (with a stand-in script).
- Editing, validation, add/remove and page edits; the checks (no wording, more lines, shrunk); and
  JS-vs-Python layout parity (node).
- **A round trip through the CLI**: template → `text-set` → fill with text-free clips → render.
  Layer 5 is then run on the render, and it measures the same timing, place and style as the
  original. `--no-text` renders without the text.
- **The server**: the template carries `onscreen_text`; a bad edit gets a 400; a render with edited,
  removed and added items draws exactly those; and save keeps the edits.
- Snapshot escaping, and that Layer 4 commands still pass through.
- The vendored files are byte-identical to phase-05.

## Demo (`python3 make_demo.py`)

**Real reel (`Story_RiversAndRoads.mp4`):** "no on-screen text found". That matches the footage and
Layer 2's hook result.

**Text reel (`outputs/demo_text_reel.mp4`):**

| | Truth | Detected |
|---|---|---|
| T1 | 0.50–2.80 s, white bold 96 px, 2 lines, centred, top | 0.50–2.80 s, `#fafafa` bold 99 px, 2 lines, centred, top |
| T2 | 3.00–5.00 s, black bold 64 px on a white box, left | 3.00–5.00 s, `#090909` bold 67 px on a `#fdfdfd` box, left, bottom |
| T3 | 4.20–6.40 s, `#ffd400` regular 72 px, centred | 4.20–6.40 s, `#eecd1a` regular 75 px, centred, middle |

**My version:**

- My wording: "2 LAKES / NOBODY KNOWS", "ask the ranger", "worth every mile", over text-free clips.
- The render `outputs/text_render.mp4` is 270 frames, 9.00 s, with 3 items drawn and no warnings.
- Re-running Layer 5 on the render finds the same 3 items at the same frames, positions and styles,
  plus the end-card text from 7.37 s (it fades in).
- The page: `outputs/text_snapshot.html`, and its screenshot `outputs/page_screenshot.png`.

`outputs/` is gitignored, so regenerate it locally.

## Works when (for Daxton to check)

*Spec, Layer 5: "Wording, position, size, color, style, and timing, as editable placeholders."*
(The spec gives no "Works when" for this layer; this is the check I suggest.)

Run `python3 reelcopier5.py serve --open` with 3–5 real Reels that have on-screen text.

| Check | Reel 1 | Reel 2 | Reel 3 |
|---|---|---|---|
| Every text block in the original gets a T box, and there are no extra boxes | | | |
| Each item's start/end matches when the text appears and disappears (scrub, ±1 frame) | | | |
| Your preview text sits in the same place at the same size, colour, weight and box | | | |
| Editing wording, size, colour or timing updates the preview, and the render matches the preview | | | |
| Wording: typed, or from `reel.text.txt` (no OCR unless tesseract is installed) | | | |

## Limitations (honest list)

- **No OCR here.** Wording comes from you, from a sidecar file, or from tesseract if you install it
  yourself. That's a new dependency, so it needs your approval under spec §2. Suggested:
  `brew install tesseract`, pinned. The tesseract path is untested against a real tesseract.
- **Tuned on one synthetic text reel plus one real reel with no text.** Please try real Reels with
  text before the gate.
- **What it misses:**
  - Text that's the same colour as what's behind it, like white text over white clouds. It starts
    late or isn't found (seen in development).
  - Thin script fonts, outlined-only text, and heavy drop shadows.
  - Text that moves or animates: pops, slides, typewriter. A track only follows still text, so
    animated text may split into pieces or be missed. That's Layer 13.
  - Text shown for less than 0.3 s.
- **Real text in the footage** (signs, logos, a watermark) is reported as an item too. Remove it
  with `text-remove`, or on the page.
- **Measurements:**
  - Font size is within about 5–10 %, calibrated on DejaVu Sans.
  - The font *family* isn't identified. The render uses DejaVu Sans, or Arial/Helvetica on the Mac.
  - Word counts in the placeholders are estimates.
- Non-9:16 references are analysed stretched to 9:16.
- Speed: about 35 s for the 24 s reference reel. It's cached per reel on the server.
- The live server page was tested through the API and a headless screenshot of the static snapshot.
  Typing, dragging and playback weren't clicked through in a real browser.
