# Reel Format Copier, Layer 2: hook pattern

Layer 2 breaks down the **first 1 to 3 seconds** of a reference Reel (3 s by default). It reports:

- **How many cuts** fall in that window, the pace they set, and what kind each cut is: a plain
  cut, a punch-in or punch-out, a before-and-after, or a jump cut.
- **Text-first or visual-first**: whether on-screen text is there from the first frames.
- **Question or bold statement**: how the hook wording reads, once you type it in. See the limitations.
- **Before-and-after**: same framing, new look.
- **Fast zoom**: a digital zoom effect or a punch-in cut. Fast camera push/pull moves and slow
  push-ins and pull-outs are labelled separately.
- **Camera and motion**: a moving or steady camera on the opener, and a still, moving or high-energy open.

The result is one **primary label** (for example `visual-first single shot`, `text-first question`,
`before-and-after`, `fast zoom`, `punch-in`, `visual-first rapid-fire montage`), a list of all
labels, and **tips for filling the hook**. There are tips for the hook overall and for each slot
that falls inside the hook window. All of it is stored as a new `hook` section in the template JSON
and shown on the comparison page.

Everything runs locally with the Python 3 standard library plus `ffmpeg`/`ffprobe` (5.1+). There are
no pip installs and no network calls. Earlier layers are reused and never edited:

- **Layer 1** (`../phase-01-layer1-cuts/reelcopier.py cuts --json`) runs as a read-only subprocess.
  `PYTHONDONTWRITEBYTECODE` is set, so nothing is written into that folder.
- **Layer 1b** is a **verbatim copy** in this folder: `reelcopier1b.py` and
  `layers/{media,template,beats,render}.py`. A test checks that the copies are byte-identical to
  `phase-02`. Layer 2 only *extends* it: it adds a `hook` section and wraps the 1b server.

## Files

| Path | What |
|---|---|
| `reelcopier2.py` | Layer 2 CLI, and the web server (wraps the 1b server, adds the hook) |
| `layers/hook.py` | **the hook analysis**: cuts, cut types, text, zoom, camera, labels, tips, wording classifier |
| `layers/hook_check.py` | side-by-side check video (original \| labels, with live callouts) |
| `web/index.html` | the 1b comparison page plus the **Hook** panel, timeline band, slot tags, and text boxes |
| `reelcopier1b.py`, `layers/{media,template,beats,render}.py` | Layer 1b, copied unchanged |
| `make_demo.py` | builds the demo in `outputs/` |
| `tests/test_hook.py` | unittest suite (synthetic ffmpeg fixtures plus the reference reel) |

## CLI

Run these from this folder:

```sh
# Hook breakdown of a reel (runs Layer 1 for the cuts)
python3 reelcopier2.py hook ../test_reels/Story_RiversAndRoads.mp4
python3 reelcopier2.py hook ../test_reels/Story_RiversAndRoads.mp4 --json -o outputs/hook_result.json
python3 reelcopier2.py hook reel.mp4 --window 2 --wording "Would you live here?"

# Full template (Layer 1b slots + beats + end card) with the hook section
python3 reelcopier2.py template ../test_reels/Story_RiversAndRoads.mp4 -o outputs/rivers_template.json \
        --beats --end-text "Rivers & Roads"
python3 reelcopier2.py add some_1b_template.json          # add or refresh `hook` on an existing 1b template
python3 reelcopier2.py wording outputs/rivers_template.json "Why does nobody drive this road?"
python3 reelcopier2.py show outputs/rivers_template.json

# Check by eye: 1080x960 video, original on the left, labels and live callouts on the right
python3 reelcopier2.py check outputs/rivers_template.json -o outputs/hook_check.mp4

# Comparison page
python3 reelcopier2.py serve --open                       # http://127.0.0.1:8767/  (local only)
python3 reelcopier2.py snapshot outputs/rivers_template.json outputs/rivers_hook_snapshot.html

# Fill and render work exactly as in Layer 1b (the hook section is ignored by the renderer)
python3 reelcopier1b.py fill outputs/rivers_template.json 1 ~/Movies/opener.mov
python3 reelcopier1b.py render outputs/rivers_template.json -o outputs/rivers.mp4
```

## The comparison page

Layer 2 adds four things to the Layer 1b page. They can all be switched off with the **Hook layer**
checkbox; with it off, the page is the plain 1b page.

- **Hook band** on both timelines: an amber band over 0 to 3 s labelled with the primary label.
  Cuts with a special type get a lettered tag: P(unch-in), B(efore-after), J(ump cut).
- **Hook panel** under the players:
  - the primary label and label chips
  - the cut list with types, zoom/camera per shot, and on-screen text (when and where)
  - a **wording box**: type the original's hook text and it is labelled straight away
    (*question* / *bold statement* / *statement*). With `serve`, the tips are rebuilt as well.
  - **Tips for filling the hook**.
- **Slot cards** inside the hook get a `HOOK` tag, their role (opener / hook / payoff), and slot tips.
- **Yellow dashed boxes** on the original player show where on-screen text was found, while it's visible.

**Save template** (with `serve`) stores the wording you typed in the saved template.

## How it works (`layers/hook.py`)

All the analysis uses tiny frames decoded by ffmpeg: 90x160 RGB, a 180x320 grey copy, and 270x480
grey for text. A 3 s hook analyses in about 2 s.

- **Cuts**: taken from Layer 1, limited to the window. The pace is set by the count:
  0 cuts = `single shot`, 1 = `one cut`, 2–3 = `quick cuts`, 4 or more = `rapid-fire montage`.
- **Cut type**: the frames on each side of the cut are aligned (a pan/tilt shift search on
  brightness-normalised profiles) and compared block by block.
  - **Framing** is the median block correlation: high means the same framing.
  - **Look change** is the mean colour shift plus the saturation change.
  - Same framing + new look = **before-after**. Same framing + same look = **jump cut**.
  - If the new frame matches the old frame zoomed ×1.1–×2.5 (or the reverse), it's a **punch-in**
    (or **punch-out**).
- **Zoom**: frames 0.1 s apart are matched over scales ×0.78–×1.28, with any pan/tilt allowed.
  The frame is sampled from the 2× copy for sub-pixel accuracy.
  - A scale change lasting ≥ 0.3 s and totalling ≥ ×1.16 is a **fast zoom** when the zoom explains
    ≥ 50 % of the frame change. A digital zoom has no parallax, so it fits well.
  - Otherwise it's a **fast camera push-in / pull-back**: a real camera move with parallax.
  - **Slow push-in / pull-out** comes from chaining 0.5 s comparisons over the whole shot (≥ 4 %/s).
- **Camera**: the pan/tilt per second where there's no zoom. 10 % of the frame per second or more
  counts as a `moving camera`.
- **Text**: it finds rows with several short, sharp strokes that are light on dark or dark on light,
  grouped into horizontal bands that are text-sized. A band only counts if the same cells stay in
  place for **0.4 s (4 samples at 10/s)**. Burned-in text holds still. Text that's part of the scene
  (like the Ray-Ban logo on the glasses in the test reel) drifts as the camera moves.
  - Text by 0.5 s = **text-first**.
  - A flat background around the text = **title card**.
- **Wording**: `classify_wording` labels the text you typed:
  - **question**: it has a `?`, or opens with how/why/what/would/ever/…
  - **bold statement**: it has `!`, numbers, ALL CAPS words, or words like best/never/stop/nobody/secret/…
  - otherwise a plain **statement**.

  The page gets the same word lists from the template JSON, and a test runs the JS port against
  Python to check they agree.
- **Primary label**, in this priority order:
  before-and-after › text-first question/bold statement › fast zoom / punch-in/out ›
  text-first (title card) › visual-first quick cuts/montage › visual-first single shot.

### Template JSON: the `hook` section

```jsonc
"hook": {
  "version": 1,
  "window": {"start": 0.0, "end": 3.0, "frames": 90},
  "primary": "visual-first single shot",
  "labels": ["visual-first", "no on-screen text", "1 cut in 3 s", "moving camera on the opener", "moving open"],
  "summary": "...", "tips": ["..."],
  "cuts": {"count": 1, "times": [2.5], "pace": "one cut", "per_second": 0.33,
           "list": [{"time": 2.5, "frame": 75, "type": "cut", "framing": 0.025, "look_change": 72.8, ...}]},
  "opening": "visual-first",
  "text": {"detected": false, "first_seen": null, "title_card": false, "boxes": [],
           "wording": null, "wording_type": null, "wording_cues": [], "wording_rules": {...}},
  "zoom": {"fast": false, "shots": [{"start": 0.0, "end": 2.5, "zoom": "none", "scale_change": 1.0,
           "fast_zooms": [], "camera": "moving camera", "camera_move": 0.383}, ...]},
  "before_after": {"detected": false},
  "motion": {"open": 0.0174, "label": "moving open"},
  "slots": [{"index": 1, "start": 0.0, "end": 2.5, "length": 2.5, "in_window": 2.5,
             "role": "hook opener", "tips": ["..."]}, ...]
}
```

## Tests

```sh
python3 -m unittest discover -s tests -v      # 26 tests, ~50 s
```

The synthetic fixtures are made by ffmpeg in a temp folder. The "scene" is a blurred Mandelbrot
still, which is smooth like real footage and has detail in both directions. Each one has a known answer:

| Fixture | Expected |
|---|---|
| text drawn from frame 1 over a moving picture | text-first, top box at y ≈ 0.18; with wording → `text-first question` |
| text appearing at 1.5 s | visual-first, text first seen at 1.5 s (±0.1), bottom |
| text on a flat blue background | `text-first title card`; with "STOP scrolling" → `text-first bold statement` |
| moving cellular-automaton picture, pan, zoom | **no** text found |
| testsrc2 (has a tiny timecode top-left) | finds exactly that small overlay |
| digital zoom ×e^(0.015 n) | `fast zoom`, starts < 0.2 s, effect = true, ×1.094 over 6 frames (±0.03) |
| slow pull-out (×0.887 over 2 s) | `slow pull-out`, scale 0.887 ± 0.05, not fast |
| pure pan | no zoom, `moving camera` |
| cut to the centre zoomed ×1.5 | `punch-in`, scale 1.5 ± 0.12 |
| same shot graded B&W + brighter at 1.5 s | `before-after` at 1.5 s, primary `before-and-after`, before/after slot tips |
| locked-off shot, subject jumps | `jump cut` |
| 5 hard cuts (0.5 … 2.5 s), **run through Layer 1** | 5 cuts within 1 frame, `rapid-fire montage`, 6 hook slots, the last is a 0.5 s payoff |

They also cover:

- **The reference reel**: the primary label, 1 cut at 2.50 s, no text (the Ray-Ban logo is not
  counted), no fast zoom, a moving camera, and all **10** of the reel's cuts classified as plain cuts
  (a false-positive check).
- The CLI (`template`, `wording`, `show`, `check`, `snapshot`).
- The check video (1080x960, 90 frames).
- The snapshot page: it contains the hook panel and is safe against `</script>` injection.
- The server: page, `/api/template` includes `hook`, `/api/hook-wording`, and save-template keeps the wording.
- The window limits (1–3 s), and that the JS wording classifier matches Python.

## Demo

```sh
python3 make_demo.py          # ~8 s
```

Outputs in `outputs/`:

- `hook_result.json`: the hook breakdown.
- `rivers_template.json`: Layer 1b template + beats + `hook`.
- `rivers_hook_snapshot.html`: open it in a browser. It finds the reel at `../../test_reels/` by relative path.
- `hook_check.mp4`: side-by-side check video of the first 3 s. 1080x960, 30 fps, 90 frames, silent.
- `hook_frames.jpg`: every 5th frame of the first 3 s.

**Result on `test_reels/Story_RiversAndRoads.mp4`:**

```
Hook (0.00–3.00 s): VISUAL-FIRST SINGLE SHOT
  labels: visual-first, no on-screen text, 1 cut in 3 s, moving camera on the opener, moving open
  cuts: 1 (one cut)   2.50 s  cut   (framing 0.03: a different shot)
  shot 0.00–2.50 s: no zoom; moving camera      shot 2.50–3.00 s: no zoom; moving camera
  slot 1 = hook opener (2.50 s), slot 2 = hook payoff (0.50 s of it inside the hook)
```

That matches the frames. The first 2.5 s are one shot of a face in profile. The camera drifts, tilts
up, then pulls back and arcs round the head (around 2.0–2.4 s). Then there's a hard cut to a
passenger that starts with a blurred whip. There's no on-screen text: the only text is the Ray-Ban
logo printed on the glasses, which was correctly not counted as text.

## Works when (for Daxton to check)

*Spec: "the hook labels match what I see on 5 Reels."*

For each of 5 reference Reels (put them in `test_reels/`, or upload them on the page):

1. Run `python3 reelcopier2.py serve --open`, pick the reel, and look at the **Hook pattern** panel.
   Or run `python3 reelcopier2.py check <reel> -o check.mp4` and watch it.
2. Scrub the first 3 seconds and tick each line below if it matches what you see:

| Check | Reel 1 | Reel 2 | Reel 3 | Reel 4 | Reel 5 |
|---|---|---|---|---|---|
| Number of cuts in the first 3 s (and their times) | | | | | |
| Text-first vs visual-first | | | | | |
| On-screen text found when there is text, and not when there isn't (yellow box in the right place) | | | | | |
| Question / bold statement, after typing the wording into the box | | | | | |
| Before-and-after flagged only when there is one | | | | | |
| Fast zoom / punch-in flagged only when there is one | | | | | |
| Primary label is a fair one-line description of the hook | | | | | |
| Tips make sense for filling slot 1 (and the other hook slots) | | | | | |

For `Story_RiversAndRoads.mp4` the expected answers are 1 cut (2.50 s), visual-first, no text,
no before-and-after, no fast zoom, primary `visual-first single shot`. This is the only real reel
I had. It ships in the tests, but the gate needs **5**, so please run it on 4 more, ideally with a
text-first hook, a fast-cut montage, a before-and-after, and a zoom/punch-in.

## Limitations (honest list)

- **No OCR, so the wording is not read from the picture.** Layer 2 knows *whether, when, and where*
  text is on screen. It can't know *what it says*, so it can't tell a question from a bold statement
  by itself. You type the wording (page box, `--wording`, or `wording` command) and it gets classified
  with simple English word rules. Layer 5 (local OCR) can fill the wording in later.
- **No speech recognition**: a hook that is *spoken* ("Did you know…") isn't detected or labelled.
  Voiceover is Layer 6.
- **Text detection is a heuristic.**
  - It's tuned for typical Reel captions: white or dark text, often outlined, at least about 1 % of
    the frame height (5 px at the 480-px analysis size).
  - Very thin or small text, low-contrast coloured text, and text that slides or animates the whole
    time (it never holds still for 0.4 s) can be missed.
  - Large in-scene text on a perfectly still shot (a sign filmed on a tripod, a still photo) can be
    counted as on-screen text.
- **Zoom vs camera move.** A digital zoom and a real dolly/orbit can look alike. Layer 2 calls it
  a *zoom* only when a pure scale change explains most of the frame change. Strong parallax or blur
  lowers that, so some real fast camera moves are only labelled `moving camera`. The reel's 2.0–2.4 s
  pull-back is borderline and isn't flagged in the final tuning. Zoom amounts are approximate (about
  ±20 %). Whip pans or motion blur longer than 0.1 s per comparison can't be measured.
- **Cut types depend on Layer 1 finding the cut.** A before-and-after that uses a **wipe or slider**
  instead of a hard cut, or a split-screen before/after, isn't detected (transitions are Layer 11,
  layouts Layer 10). A very subtle grade change can fall under the "new look" threshold and be called
  a jump cut.
- Thresholds were tuned on synthetic fixtures and **one** real reel. Expect to retune them after the
  5-reel check.
- The window is fixed at 1–3 s from the start. It doesn't snap to slot boundaries; slots that start
  inside it are listed with how much of them is in the hook.
- The live page (drag and drop, synced playback, wording relabel with `serve`) was checked through
  the API tests plus a headless-Chrome screenshot of the static snapshot. Daxton should still try it
  in Safari or Chrome on the Mac.
