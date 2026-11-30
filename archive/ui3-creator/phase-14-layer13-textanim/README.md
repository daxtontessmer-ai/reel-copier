# Reel Format Copier, Layer 13: text animation

Layer 13 finds **how each on-screen text item moves and is styled** in a reference Reel. It then animates
your wording the same way in the render.

| What | How it is found | How it is rendered |
|---|---|---|
| **pop** (scale in/out, with overshoot) | the text matches a *scaled* copy of its settled glyphs, growing to 1 | drawtext `fontsize` expression (ease-out-back), scaled about the block centre |
| **slide** (from left/right/up/down) | the text matches a *shifted* copy, the shift shrinking to 0 | drawtext `x`/`y` expression (ease-out) |
| **fade** | the glyphs are in place but faint (partial contrast), rising to full | drawtext `alpha` expression (linear) |
| **typewriter** | only some glyph pixels are there, and always the first ones in reading order, in many small steps (about one per letter) | one drawtext per prefix, timed |
| **word-by-word** | the same, in about one step per word | one drawtext per word prefix, timed with the original's steps |
| **word-by-word highlight**, recoloured word | a compact group of glyph pixels in a second colour, moving forward in reading order | the word redrawn in the accent colour, timed per word |
| **word-by-word highlight**, box behind the word | a compact patch of one saturated colour behind the glyphs, moving forward | `drawbox` behind the word, timed per word |
| **outline** | rings 1–6 px around the glyphs share one colour, while the background further out doesn't. If Layer 5 took the outline for the text, the colour enclosed by it is the fill. | drawtext `borderw` / `bordercolor` |
| **drop shadow** | one colour only below-right of the glyphs | drawtext `shadowx/y` / `shadowcolor` |
| **box** (label box) | Layer 5's `box` | Layer 5's `box=1` (a typewriter grows the box with the text) |

Entrances and exits are found the same way (an exit is an entrance played backwards). Every item also gets its
**true first and last visible frame**. Layer 5 starts an item once half of it is there; Layer 13 walks back to
the first frame of the animation (`visible_start`, `lead`).

Everything runs locally with the Python 3 standard library plus `ffmpeg`/`ffprobe`. There are no pip installs,
no network calls, no ML and no OCR.

How the earlier layers are reused:

- **Layers 1b–12** are **verbatim copies** of phase-13: `reelcopier1b.py` … `reelcopier12.py`, every
  `layers/*.py` except the new `textanim.py`, every earlier test, `web/carousel.html` and `sfx_library/`. A
  test checks they are byte-identical.
- `reelcopier13.py` wraps Layer 12. Every earlier command passes through unchanged.
- **Render hook:** Layer 5 burns the text in with `onscreen_text.drawtext_filters`. While a render runs with
  this layer on, `reelcopier13.py` puts `textanim.drawtext_filters` in its place, which writes the same text
  with animated drawtext. With the layer off (or for an item you untick), Layer 5's static text is drawn
  byte-for-byte as before.
- `web/index.html` is the Layer 12 page plus the Layer 13 parts.

## Files

| Path | What |
|---|---|
| `reelcopier13.py` | Layer 13 CLI and web server (port 8778) |
| `layers/textanim.py` | detection (entrance/exit, highlight, outline/shadow/fill), editing, and the animated drawtext chains |
| `web/index.html` | the page, with these Layer 13 parts: <ul><li>a **Text animation layer** toggle</li><li>purple entrance/exit marks on both timelines</li><li>a **Text animation** panel, with one card per text item: its labels, in/out type, duration and direction selects, highlight/outline/shadow switches, and **▶ see it**</li><li>a live CSS preview on the right side (scale/translate/opacity, typed prefixes, highlighted word, text stroke, shadow)</li></ul> |
| `tests/textanim_fixtures.py` | an ffmpeg-made 19 s reel (real footage) with 7 text items, each with a known animation |
| `tests/test_layer13.py` | Layer 13 tests (16) |
| `make_demo.py` | builds `outputs/` (~12 min, most of it Layer 5 finding the text) |

## Template JSON

Layer 13 adds a `textanim` section:

- `enabled`, `fps`, `summary`
- `items[]`, one per Layer 5 item (same `id`). Each has:
  - `start`, `end`, `visible_start`, `visible_end`, `lead`, `tail`, `slot`, `apply`, `confidence`, `labels`
  - `entrance` / `exit`:
    - `type`: `cut`, `pop`, `slide`, `fade`, `typewriter` or `word_by_word`
    - `duration`, `frames`
    - for a slide: `direction`, `distance`
    - for a pop: `from_scale`, `overshoot`
    - for typewriter and word-by-word: `steps`, `reveal_steps`
  - `highlight`: `style` (`color`/`box`), `color`, `steps[]` (`word`, `position`, `start`, `end`), `per_word`, `apply`
  - `outline` (`color`, `width` in 1080p px), `shadow` (`color`, `offset`), `box` (`color`), `fill_color`

The render's `_result.json` gets `textanim_placed` (per item: what was animated), `textanim_warnings` and
`textanim_layer`.

## CLI

Run from this folder:

```sh
python3 reelcopier13.py textanim reel.mp4 [--json] [-o textanim.json]       # find the text and its animation
python3 reelcopier13.py template reel.mp4 -o tpl.json                       # Layers 1b-12 + `textanim`
python3 reelcopier13.py text set tpl.json 1 "my words"                      # (Layer 5, as before)
python3 reelcopier13.py textanim-set tpl.json --item 1 --in pop --in-duration 0.3
python3 reelcopier13.py textanim-set tpl.json --item 2 --in slide --in-direction right --out fade
python3 reelcopier13.py textanim-set tpl.json --item 3 --outline '#000000:6' --no-highlight   # --shadow '#000000:6'
python3 reelcopier13.py textanim-set tpl.json --item 4 --skip               # static text for this item (--copy undoes)
python3 reelcopier13.py textanim-off tpl.json                               # / textanim-on
python3 reelcopier13.py render tpl.json -o out.mp4 [--no-textanim] [Layer 12/11/... render options]
python3 reelcopier13.py show tpl.json
python3 reelcopier13.py serve --open          # http://127.0.0.1:8778/ (local only)
python3 reelcopier13.py snapshot tpl.json page.html
```

Tests: `python3 -m unittest discover -s tests` (all layers, ~30 min), or
`python3 -m unittest tests.test_layer13 -v` (~8 min).

## Demo (`outputs/`, from `python3 make_demo.py`)

**Real reel `Story_RiversAndRoads.mp4`** (`textanim_result.json`): Layer 5 finds **no on-screen text**, so
there is **no text animation** ("no on-screen text, so no text animation"). That is correct: the reel has
footage and a song only.

**Synthetic reel `anim_reel.mp4`.** It has 19 s of the real reel's footage with 7 ffmpeg-drawn text items
(`anim_textanim.json`). **7/7 are classified right:**

| | Truth | Detected |
|---|---|---|
| T1 "POP IN" | pop in 0.30 s from 20 %, overshoot; 8 px shadow | pop in 0.27 s from 55 %, overshoot 0.05 (shadow missed) |
| T2 "slide over" | slide in from left 0.40 s; fade out 0.30 s | slide in from left 0.30 s; fade out 0.35 s |
| T3 "type it out" | typewriter, 9 letters, complete at 0.71 s, on a white box | typewriter 0.70 s, 9 steps; box #fdfdfd |
| T4 "one word at a time" | word-by-word, 5 words 0.20 s apart (complete at 0.80 s) | word-by-word 0.80 s, 5 steps |
| T5 "fade in" | fade in 0.40 s, fade out 0.40 s | fade in 0.30 s, fade out 0.40 s |
| T6 "these words light up" | yellow word highlight 0.60 s/word from 13.30 s; 6 px black outline | yellow highlight #fbd304, 4 steps from 13.33 s, 0.60 s/word; outline #0d0c0c 5 px, fill #fcf9f4 |
| T7 "boxed word pop" | red box behind each word, 0.60 s/word from 16.50 s | box highlight #ed3033, 3 steps from 16.50 s, 0.60 s/word |

Every item's true first frame was found, even when Layer 5 started it later. Examples:

- T1: 0.533 s (true 0.50; Layer 5 had 0.60)
- T2: 2.90 s (true 2.80; Layer 5 had 3.17)

**Render** (`anim_render.mp4`): the same wording over plain footage of the same reel (a stand-in for your
clips), animated by Layer 13. Running Layer 13 again on the render (`anim_render_textanim.json`) gives the same
types for **6/7** items: pop, slide + fade, typewriter on its box, word-by-word, fade + fade, and the box
highlight with 3 steps at 0.60 s/word. T6 is the exception: Layer 5 read the outlined text's size from the
outline, so your wording renders bigger and wraps to 2 lines. The re-detection then doesn't line up with the
original's box (see Limitations).

`anim_contact.png` shows the same 8 moments: original (top) and my render (bottom). `demo_summary.json` has all
the numbers.

## Limitations (honest list)

- **It needs Layer 5 to find the text first.** Text Layer 5 misses has no animation. Layer 5 is also slow (about
  4–5 min for a 19 s reel); that is most of the analysis time. Layer 13 itself takes about 1 min for 7 items.
- **No OCR.** Typewriter and word-by-word are told apart by counting reveal steps against Layer 5's word estimate.
  A typewriter that types whole words at once looks like word-by-word.
- **One movement per entrance.** Combinations (pop *and* fade, slide *and* fade, a bounce, a rotation, a
  letter-by-letter pop, a mask wipe) are reported as their main part, or as a fade. A slide that comes in from off
  screen is measured only once it is on screen, so its distance and duration come out short (the demo: 0.30 s and
  33 % for a 0.40 s slide over 74 %).
- **Pop** is measured about the box centre. A pop that grows from a corner may be read as a slide or a fade. The
  start scale of a fast pop comes out too big (0.55 vs 0.2): the smallest frames are too small to match.
- **Fade durations** are extrapolated from the faint frames (±0.1 s in the tests).
- **Outlined text:** Layer 5 reads text with a dark outline as dark text, with the outline's size and weight.
  Layer 13 finds the real fill colour inside the outline and renders fill + outline. But the font size and weight
  still come from Layer 5 and are too big (the demo's T6 wraps to 2 lines). Fix the size on the page or with
  `text edit`.
- **Shadow:** a thin, soft or blurred shadow is not found (the demo's 8 px shadow on T1 was missed). You can add one
  by hand (`--shadow`).
- **Highlights** need a recoloured word or a *saturated* box behind it. A white or grey box behind the word, a
  bold/size change, or an underline are not found. A highlight's word count comes from where it sits. If your
  wording has a different number of words, the highlight is spread evenly over your words.
- **Busy backgrounds in the text's own colour** (white text over white fog) make the in-place match weaker.
  Layer 13 also accepts "all glyph pixels there" as settled, but a fade over such a background can be read as a
  cut.
- **The live preview** is a CSS approximation (it uses the stage's text lines, so centred typewriter text grows
  from the centre in the preview but from the left in the render). The page was checked with a node syntax check
  and a unit test of its parts, not in Safari.
- **The real test reel has no on-screen text**, so the real-reel result is empty. The detection numbers come from
  the synthetic reel (real footage underneath, ffmpeg-drawn text).

## Works when (for Daxton to check)

The spec lists Layer 13 as "Pop, typewriter, slide, word-by-word highlights, outlines, and boxes" with no
"Works when". Here is a proposal. Please confirm or change it.

*Works when:* on 3–5 real Reels with animated text (include one with popping titles, one with typewriter or
word-by-word captions, one with karaoke-style word highlights, and one with outlined or boxed text):

- [ ] Every text item's labels on its card (pop / slide from … / fade / typewriter / word-by-word, plus
      highlight, outline, shadow, box) match what you see, with at most 1 wrong per Reel.
- [ ] Entrance and exit times look right when you scrub (within about 2 frames). The purple marks sit where the
      text animates.
- [ ] Word-by-word highlights step through the words at the same pace as the original, in the right colour or box.
- [ ] After you type your own wording and render, your text comes in, gets highlighted and goes out like the
      original's, side by side. Changing an item's type on the page (or `textanim-set`) changes the render.
- [ ] A Reel with static text gets "static (cut in, cut out)" on every item. The slots and total length are
      unchanged. Turning the **Text animation layer** off renders Layer 5's static text with everything else still
      working.

On `Story_RiversAndRoads.mp4`, expect **no text items, so no text animation**. Please confirm by eye that the reel
has no on-screen text.
