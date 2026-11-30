# Reel Format Copier, Layer 7: cover frame

Layer 7 picks the **best cover frame from your render** every time you render, and gives you the
**top 3** to choose from. Each frame is scored on the five things in the spec:

- **sharp:** in focus and not motion-blurred
- **well lit:** not too dark, not washed out, has contrast
- **a face or clear subject**
- **readable text:** only when your template has on-screen text
- **nothing cut off:** no face running off the edge, and everything inside the 3:4 profile-grid crop

The best frame becomes `<render>_cover.jpg`, which is the cover JPG the Render button already
exports. The 3 suggestions are saved next to it, and you can switch to any of them, or to a frame you
pick yourself.

Everything runs locally with the Python 3 standard library plus `ffmpeg`/`ffprobe`. There are no pip
installs, no network calls, and no face-detection or OCR model (see Limitations).

How the earlier layers are reused:

- **Layer 1** (`../phase-01-layer1-cuts`) runs read-only as a subprocess. It finds the shots when you
  run `cover` on a video without a template.
- **Layers 1b–6** are **verbatim copies** of phase-07: `reelcopier1b.py` … `reelcopier6.py`, every
  `layers/*.py` except the new `cover.py`, `web/carousel.html`, and the earlier tests and fixtures.
  A test checks that they're byte-identical.
- `web/index.html` is the Layer 6 page plus the Layer 7 additions. It has one other change: the
  `init()` call moved to the end of the script, so the Layer 7 code is defined before a snapshot loads.

## Files

| Path | What |
|---|---|
| `reelcopier7.py` | Layer 7 CLI and web server. It wraps Layer 6, and every earlier command passes through unchanged. |
| `layers/cover.py` | frame scoring, picking the top 3, writing the JPGs, choosing |
| `web/index.html` | comparison page with a **Cover layer** toggle, a **Cover frame** panel and ★ markers on your timeline (details below) |
| `tests/cover_fixtures.py` | synthetic ffmpeg reel with one good cover shot and five flawed ones |
| `tests/test_layer7.py` | Layer 7 tests |
| `make_demo.py` | builds the demo in `outputs/` (~1.5 min) |

The **Cover frame** panel shows the 3 suggestions. Each one has:

- score bars per criterion
- the reasons it scored well and its problems
- the 3:4 profile-grid crop as dashed lines
- a box around the face or subject it found
- a **Use as cover** button

There is also a "use the frame at __ s" box for picking your own frame.

## How a frame is scored

The video is decoded once at 180x320. About 6 frames per second are candidates. These frames are
never candidates:

- frames within 3 frames of a cut, where transitions and half-changed frames sit
- the brand end card, in overlay mode the last 2 s of the format, and the start dissolve in bridge mode

| Score | Measured as |
|---|---|
| sharp (30 %) | variance of the Laplacian (fine detail), on a log scale; reduced when the frame differs a lot from the previous one (fast movement) |
| light (20 %) | mean brightness near mid-grey, brightness spread (contrast), share of crushed-black or blown-white pixels |
| subject (25 %) | **face:** the biggest skin-tone blob (YCbCr skin rule) that is face-shaped (aspect 0.6–2.6, fills ≥ 35 % of its box) and smooth like skin. **Clear subject:** one compact region of 9×16 cells that stands out from the frame's typical colour and detail. The score is the higher of the two. |
| text (10 %) | only if the template has on-screen text with wording. Uses the text item's place, colour, box and timing (Layer 5): fully on screen and not in its first or last 0.15 s, plus WCAG contrast of the text colour against its box colour or the pixels around it. 4.5:1 or better is full marks; a frame with no text on it scores 0.35. |
| framing (15 %) | starts at 1. **Face touching the frame edge:** −0.5. **Face outside the 3:4 grid crop:** −0.25. **Subject running off 2+ edges:** −0.1 per edge. **Text outside the grid crop:** −0.3. |

The total is the weighted mean. When there's no text, its 10 % is spread over the others. **Top 3:**
the best frame from each of the 3 best slots, so you get three different pictures. A reel with fewer
than 3 shots gets frames at least 1 s apart.

## CLI

Run these from this folder:

```sh
python3 reelcopier7.py template reel.mp4 -o tpl.json            # Layer 6 template + `cover` settings
python3 reelcopier7.py render tpl.json -o out.mp4 [--no-cover-pick] [Layer 6/5/4/3 render options]
      # -> out.mp4, out_cover.jpg (best), out_cover_1..3.jpg, out_cover.json, out_result.json (cover_layer)
python3 reelcopier7.py cover out.mp4 [--template tpl.json] [--dir folder] [--json] [--no-images]
python3 reelcopier7.py cover out_result.json                    # same, using the render's own template/mode
python3 reelcopier7.py cover-choose out.mp4 2                   # make suggestion 2 the cover
python3 reelcopier7.py cover-choose out.mp4 --at 12.4           # or any frame you like
python3 reelcopier7.py serve --open                             # http://127.0.0.1:8772/ (local only)
python3 reelcopier7.py snapshot tpl.json page.html [--render out.mp4]
```

`cover` also works on any reel, the original included. Without a template, Layer 1 finds the shots.
`--dir` writes the JPGs somewhere else. The demo uses it so nothing is written into `test_reels/`.

## Tests

```sh
python3 -m unittest discover -s tests -v       # Layers 5, 6 and 7 tests, ~7 min
python3 -m unittest tests.test_layer7 -v       # Layer 7 only, ~1.5 min
```

**Ground truth (`tests/cover_fixtures.py`).** ffmpeg builds a 1080x1920 reel of six 1.5 s shots:

1. dark
2. heavily blurred
3. **sharp, well lit, a face fully in frame**
4. the same scene with the face half off the left edge
5. blown out
6. a fast motion-blurred whip

| Test | What it checks |
|---|---|
| best cover | it's slot 3, with "sharp" and "face in frame", no problems, score ≥ 0.85 |
| top 3 | 3 different slots, ranked by score |
| flaws | each bad shot is flagged for its own flaw (too dark, soft, face cut off at the left edge, too bright, blurred whip) and scores at least 0.1 below slot 3 |
| face box | within 3 % of where the face was drawn |
| cuts / end card | nothing within 3 frames of a cut. Nothing on the end card. In overlay mode, nothing in the last 2 s of the format. |
| no template | Layer 1's cuts are used, and the best frame is still in slot 3 |
| one-shot video | 3 suggestions spread over time |
| text | white text on dark is readable, white on white is not, the text box colour counts as background, fading text is penalised, text outside the 3:4 crop is flagged, and items without wording are ignored |
| images | full-resolution 1080x1920 JPGs. The exact frame number is extracted (the frame before a cut differs from the one after). Choosing a rank or `--at` works, and bad values are rejected. |
| CLI | `cover`/`cover-choose`/`--json` round trip. Then `template` → fill → `render` gives the best frame in slot 3 and `_cover.jpg` = suggestion 1. `cover-choose` on a `_result.json`, `--no-cover-pick`, a snapshot with suggestions, and pass-through of earlier commands are also checked. |
| server | the page has the layer. `/api/render` returns 3 suggestions whose URLs serve the JPGs. `/api/cover/choose` with a rank or `at` works. Bad rank, path tricks, unknown render or a time outside the video get 400. The layer turned off gives no pick. |
| vendored files | byte-identical to phase-07 |

## Demo (`python3 make_demo.py`) on `Story_RiversAndRoads.mp4`

**"My render"** uses the reel's own template with every slot filled by the same shot from the
reference, as a stand-in for your clips:

- `outputs/rivers_render.mp4`: 1080x1920, 789 frames, 26.30 s, end mode (2 s end card from 24.30 s)
- 135 frames scored, 6 per second
- the latest frame scored is at 24.17 s, so the end card was never scored

| # | Time | Slot | Score | sharp / light / subject / framing | What's in it |
|---|---|---|---|---|---|
| **1 (cover)** | 16.50 s | 8 | **0.91** | 0.95 / 0.85 / 0.93 / 0.90 | silhouettes walking a boardwalk into fog |
| 2 | 23.33 s | 11 | 0.85 | 0.88 / 1.00 / 0.80 / 0.70 | mountain peaks ("subject runs off the frame") |
| 3 | 11.33 s | 5 | 0.82 | 0.57 / 0.84 / 1.00 / 1.00 | face at the table, well lit |

The other slots' best frames, measured on the original (the render scores within 0.004 of it):

| Slot | Score | Why it lost |
|---|---|---|
| 1 | 0.82 | sunglasses close-up, "too dark" |
| 2 | 0.82 | lost to #3 by less than 0.01, so it's a close call |
| 3 | 0.67 | "too dark" |
| 4 | 0.42 | blurred jacket: "soft", skin "cut off" |
| 6 | 0.76 | "too dark" |
| 7 | 0.67 | walking with a fast handheld camera: "motion blur" |
| 9 | 0.68 | dim, "subject runs off the frame" |
| 10 | 0.61 | "subject runs off the frame" |

Run on the original reel, the pick is the same 3 frames, with scores within 0.004.

Demo files:

- `outputs/cover_top3.jpg`: the 3 side by side, with the 3:4 grid crop lines
- `outputs/cover_snapshot.html` and `outputs/page_screenshot.png`: the page
- `outputs/demo_summary.json`: all the numbers

## Limitations (honest)

- **No face detector.** "Face" means a smooth, face-shaped, skin-tone blob.
  - Skin-coloured smooth things count as skin: warm wood, sand, bread, a tan wall.
  - Faces in deep shade, coloured light or very dark or very pale skin can be missed.
  - The skin rule is a standard YCbCr range and isn't tuned for every skin tone, so it should be
    checked on real footage of different people.
  - Close-ups are judged by whether the skin blob touches the frame edge. A face cropped at the
    forehead on purpose is flagged as "cut off".
- **"Clear subject"** is colour/detail contrast against the rest of the frame. It can pick a bright
  window or the sky instead of the person: suggestion 3 in the demo boxes the window behind the face.
  It has no idea what the subject *is*.
- **Sharpness is measured at 180x320.** Slight focus misses that only show at full resolution aren't
  seen. Fast but sharp camera moves get a small penalty, because frame-to-frame change stands in for
  motion blur.
- **Readable text uses the template's text items** (Layer 5: place, colour, timing), not OCR of the
  render. It checks contrast and timing, not font size against the Instagram UI. Text burned into
  your clips themselves isn't known.
- **Nothing cut off** covers faces, the main region, text and cuts. It doesn't check Instagram's own
  UI overlays (username, caption, buttons). That's the "safe-zone warnings" item on the Later list.
- **Nothing is learned from you.** The weights are fixed constants (top of `layers/cover.py`). Taste
  (the "story" of a frame, emotion, composition) isn't measured, which is why there are 3 to choose
  from.
- Not tested in a real browser: the page was only checked as a headless-Chrome snapshot.

## Works when (for Daxton to check)

Spec: *"Pick the best cover frame from my render every time (sharp, well lit, has a face or clear
subject, readable text, nothing cut off), and suggest the top 3 for me to choose from."*

Render 3–5 real Reels from the page (`python3 reelcopier7.py serve --open`). Include one with a person
talking to camera, one landscape-only, one with on-screen text and one with fast cuts. For each,
check:

- [ ] The cover JPG it picked is a frame you'd actually be happy to post as the cover.
- [ ] All 3 suggestions are **sharp** (no motion blur) and **well lit** (not dark, not blown out).
- [ ] Where the Reel has people, at least one suggestion shows a **face fully in frame**.
- [ ] Where you added on-screen text, the suggestions with text have it **fully on and readable**.
- [ ] **Nothing is cut off**: no half faces at the edge. Check the 3:4 dashed lines as well, since
      that's what your profile grid shows.
- [ ] The 3 suggestions are **different shots**, and none is the brand end card or a frame mid-transition.
- [ ] **Use as cover** (and "use the frame at __ s") changes the downloaded cover JPG.
- [ ] Turning the **Cover layer** off still renders, with the old middle-of-slot-1 cover.

On `Story_RiversAndRoads.mp4` the pick is the foggy boardwalk silhouettes (16.50 s), then the
mountains (23.33 s), then the face at the table (11.33 s). Please confirm those are sensible.
