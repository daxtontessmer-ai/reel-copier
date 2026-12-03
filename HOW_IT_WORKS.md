# How Reel Copier works

A plain-language tour of the code: what each part does, and exactly what happens when you copy a reel into a
template, fill it with your clips and render it. The running example is the reel **DeDAuufgn2C** (8 shots, the
video in a band between black bars, with the caption "Loremaxxing with bro / before marriage nerfes us:" on the bars).

---

## 0. The idea in one picture

```
 a finished reel (.mp4)                                   your clips + your words
        │                                                          │
        ▼                                                          ▼
 ┌──────────────┐   template.json   ┌───────────────────┐   ┌──────────────┐   ┌──────────┐
 │ 1. COPY      │ ───────────────▶  │ 2. TEMPLATE       │ ◀─│ 3. FILL      │   │ 5. CHECK │
 │ measure every│   (the edit, as   │ numbered shots,   │   │ which clip,  │   │ against  │
 │ cut, effect, │    numbers; no    │ transitions, text │   │ which part,  │   │ the      │
 │ word, sound  │    pixels of the  │ boxes, the song   │   │ which crop   │   │ original │
 └──────────────┘    original kept) └─────────┬─────────┘   └──────────────┘   └────▲─────┘
                                              │ 4. RENDER (frame by frame)          │
                                              ▼                                     │
                                       your reel .mp4  ─────────────────────────────┘
```

The copier never edits the original video. It **measures** it: where the cuts are, how long each shot is, how
each transition moves, where every word sits and when, what the song is. Those numbers are the *template*.
Rendering draws the same edit again, frame by frame, with your footage in the shots and your words in the
text boxes.

---

## 1. Where things live

| Folder / file | What it is |
|---|---|
| `phase-16-cloud-1/` | **The app.** Everything that runs today is in here. |
| `phase-16-cloud-1/reelcopier16.py` | The command line: `copy`, `auto`, `render`, `verify`, `serve`, … (one command per job) |
| `phase-16-cloud-1/remake/` | The engine: ~45 Python modules, one job each (listed in section 7) |
| `phase-16-cloud-1/web/` | The pages: `ui3.html` (full editor, `/`), `quick.html` (Quick fill, `/quick`), `simple.html` (trim editor, `/simple`), `editor.html` (classic, `/classic`) |
| `phase-16-cloud-1/templates/<reel id>/` | One folder per copied reel: `template.json` + thumbnails, audio, fonts, mattes, glyphs |
| `phase-16-cloud-1/tests/`, `regress.py` | Automatic checks (section 6) |
| `targets/` | The original reels that were copied (the "answer key") |
| `user_clips/` | Your test footage (C0128.mp4 … DAX09630.jpg) |
| `hooks/` | The hook library: opening lines and each template's measured opening |
| `ALL VIDEOS/` | Every original, remake and side-by-side in one flat folder |
| `phase-01…phase-15/` | Earlier versions, kept for history. Not used by the app. |
| `start.sh` | One command on the Mac: pull the `claude` branch, set up Python, serve on port 8616 |

---

## 2. Copying a reel → a template, step by step

Command: `python3 reelcopier16.py copy targets/DeDAuufgn2C.mp4` (the server's copy button runs the same
function, `copy_reel` in `reelcopier16.py`). It runs these steps in order.

### Step 1: Find the shots (`remake/cuts.py`, called by `analyze.py`)

The reel is decoded small (160 px wide), every frame. Each frame is split into a 16 × 9 grid of blocks.

* **Hard cut** at frame *k*: most blocks change *suddenly* into frame *k*, much more than into the frame
  before or after. A whip pan or motion blur changes a lot too, but over several frames, so it isn't counted
  as a cut.
* **Matte transition** (an inset box, a band, a person cut-out that reveals the next shot): for a few frames
  only *part* of the picture switches to the next shot. For each of those frames the code stores the *matte*,
  meaning which pixels already show shot B. Box-shaped mattes are stored as rectangles and odd shapes as PNG
  masks (`matte_00177/…png`).
* **Fades**: how dark each frame of a shot's tail gets compared with the shot's start.
* **Dissolves**: the next shot blended over a fading ghost of the last one (a 0–1 blend per frame, not a mask).

The result is the list of **slots**, one per shot, in frames: DeDAu has 8 (2.3 s, 1.0 s, 1.0 s, 1.1 s, …).

### Step 2: Turn shots into fillable slots (`remake/template.py` → `build`)

For every slot the template records what a replacement clip must do:

* **kind**: `video` or `photo` (a shot whose picture barely changes from frame to frame is a photo slot, like DeDAu #4).
* **speed curve**: normal, slow-mo or a speed ramp, measured from how fast the picture moves.
* **zoom / pan**: a slow push-in or a camera slide, measured and redrawn on your clip.
* **whips and flashes**: the blur and direction of a whip pan, frame by frame; white flash frames.
* **groups (A-roll)**: footage that keeps coming back (a talking head) is one group, so one clip fills all of
  its shots, in sync.
* **canvas** (`canvas.py`): if the video plays inside a box on plain bars (DeDAu: the video fills the middle
  band, 22 %–78 % of the height, with black bars above and below), the box is found. Pixels that change from shot to shot are footage; pixels that never change are
  the card.
* **overlays** (`overlays.py`): picture-in-picture boxes, screenshots and graphics laid over the shot, each
  tracked frame by frame (position, size, corner radius, border).
* **audio**: the song is pulled out to `audio/original.m4a`.
* **thumbnails**: `thumbs/slot01.jpg` … (the "original" pictures on the shot cards).

### Step 3: Find the words (`text.py`, `stacked.py`, `captions.py`, `statictext.py`)

Four detectors, because reels put text on screen in four different ways:

| Detector | Catches | How |
|---|---|---|
| `text.py` | pop-on words | pixels of one flat colour that switch *on* in one frame and stay on; grouped into word blobs; read with OCR (tesseract) |
| `stacked.py` | build-up text (words that pile up into a sentence) | per pixel, the frame from which it stays text-coloured; letters with the same reveal frame form a word |
| `captions.py` | one word at a time in a fixed band | inside one horizontal band the white mask changes all at once when the word changes |
| `statictext.py` | text that never changes (DeDAu's caption on the bars) | pixels that stay the same across every shot while the footage changes |

A word is kept only if the font, drawn with what OCR read, matches the shape on screen. That throws away OCR
junk. Then:

* `glyphs.py` captures each word's **real letter shapes** from the reel (the reel's font is rarely installed).
* `outline.py` measures caption outlines (white text with a dark rim).
* `resplit.py` splits words the detector merged ("more sales" → "more", "sales").
* `textroles.py` labels each text item: **main** (the reel's words, which your words replace in order),
  **label** (a label on a graphic), **ui** (a view count inside an embedded post) or **speck** (noise).
* `auto.strip_original_words` **removes the original words** from the template. Only their position, size,
  colour, font and timing stay. Your render never shows the original creator's text.

### Step 4: Special structures

* `insets.py`: an embedded post (a screen-recorded reel) over a talking head that keeps playing around it.
* `cards.py`: stat cards, charts and profile cards are **rebuilt** (background, panels, bars), not copied,
  so your words and photo go on them.
* `layers.py` + `persons.py`: a "cut-out" transition (the next shot appears in the shape of a person) is
  split into layers: the subject, the band, and the side it comes from. `persons.py` runs a small
  person-finding model (DeepLab-v3, shipped in `models/`, runs offline).
* `game.py`: game-HUD effects (hearts, nametags, chat lines) are measured and redrawn, never copied.

### Step 5: Plates and packaging

* `plates.py` cuts each shot out of the original reel with the text painted out. These are the
  **original clips**, used only to test that the template can rebuild the original exactly.
* `package.py` makes the template **self-contained**: the song, the fonts (Inter, open licence), the
  graphics, mattes and glyphs all live in the template folder, so it renders on any computer.

The result is `templates/DeDAuufgn2C/template.json`, the whole edit as numbers.

### What's inside `template.json` (simplified)

```jsonc
{
  "w": 1080, "h": 1920, "fps": 24, "n_frames": 322, "duration": 13.4,
  "slots": [
    {"id": 1, "start": 0, "end": 56, "t0": 0.0, "duration": 2.3, "kind": "video",
     "speed": [{"t": 0, "rate": 1.0}], "thumb": "thumbs/slot01.jpg",
     "fill": {"path": "media/…_C0128.mp4", "in": 14.0, "crop": [0.25, 0, 0.57, 1]}}
  ],
  "timeline":  [{"type": "cut", "cut": 56}, …],          // DeDAu is all hard cuts; DboT has e.g.
                                                         // {"type": "whip", "start": 119, "end": 122, "direction": "left", "shifts": […]}
  "transitions": [],                                     // DboT: {"type": "matte", "start": 177, "end": 183, "frames": [{"frame": 177, "raster": "matte_00177/…"}]}
  "text":     [{"text": "", "box": [272, 941, 808, 981], "start": 0, "end": 322, "font": "original",
                "rgb": [255,255,255], "role": "main"}],
  "overlays": [],  "canvas": {"box": [0.0, 0.219, 1.0, 0.781], "rgb": [0, 0, 0]},   // the footage band between the black bars
  "audio":    {"original": "audio/original.m4a", "swap": null, "offset": 0.0},
  "hook":     {"text": "Nobody told me this part about traveling alone", "seconds": 2.1}
}
```

`fill` is the only part that changes when you put your clips on: which file, from which second (`in`), and
which part of the picture (`crop`, as fractions of the width and height).

---

## 3. Filling the template with your clips

### Scanning your clips (`remake/media.py`)

Each video is sampled 4 times a second at 320 px. Per sample:

| measure | meaning |
|---|---|
| `bright` | how light the frame is (too dark is bad) |
| `sharp` | focus / motion blur, compared with the clip's own sharpest frames |
| `motion` | how much the picture moves, compared with your other clips (some is good, wild shake is bad) |
| `face` | the biggest face (OpenCV face finder): size and position |
| `cx` | where the subject is across the frame (used for cropping) |

These combine into a `score` from 0 to 1 per sample. Photos get one sample. **New in this session:** every
clip is scanned once, in the background, right after it uploads, and the result is cached in
`.cache/media_cache.json`. Dropping a clip on a shot then takes 0.06 s instead of about 14 s.

### Auto-assign (`remake/auto.py` → `plan`; button "Auto-assign my videos")

1. **A-roll** (a talking head that returns): the clip with the most front-on face from a steady camera.
2. **Photo slots**: photos, best first, each used once before any repeats.
3. **Everything else**: for every slot, the best stretch of any clip *at that slot's length and speed*. It
   prefers not dark, sharp, some motion and a subject in view, and avoids reusing the same clip or the same
   part back to back.
4. **Crop**: a landscape clip in a portrait slot is cropped around the face or the motion, not the centre.
5. **Cut-out transitions**: your incoming clip's person is traced (`segment.py`), so the reveal follows
   *your* subject.

### Drag and drop on one shot (`auto.fit_one`)

When you drag a clip onto a shot (or pick it in the shot's dropdown) the server runs `fit_one`: it uses the
cached scan, finds the best stretch of *that* clip for *that* shot's length, and crops it. Dragging one shot
onto another runs `swap`: the two shots trade clips and each re-picks the best part for its own length.

### Your words and the hook

* `auto.apply_words`: your lines go into the **main** text items in on-screen order, laid out on the
  original baseline at the original size. If your text would vanish on your footage (white on a white
  sky), it gets an outline.
* `hooks.py`: the hook is a line on screen from frame 0, optionally with another template's opening in
  front.

---

## 4. Rendering (`remake/render.py` → `render`)

For every output frame *t* (322 frames for DeDAu: 13.4 s at 24 fps), in this order:

1. **Which shot**: the slot that owns frame *t*. Its clip is read at `in + (t - slot start)`, through the
   speed curve, scaled to cover and cropped (`Source`), or into the canvas box on the card (`Boxed`). On a
   canvas template **your** clip keeps its own shape: a horizontal clip plays full width at 16:9 (DeDAu:
   1080 × 608, right under the caption), a vertical one in that box flipped on its side (608 × 1080), with
   nothing cropped. The original reel's own footage keeps the original box (DeDAu's 1080 × 1080 square), so
   the exact-remake checks still match. A template can keep the original box for everyone with
   `"canvas": {"fit": "box"}`.
2. **Matte transition**: if *t* is inside one, shot B is drawn inside the matte and shot A outside. For
   cut-outs the matte is traced again on *your* clip, then the outline stroke is added.
3. **Zoom / pan** measured from the original, applied to your footage.
4. **Colour**: match the original shot's look, or the reel's overall look.
5. **Effects on this frame**: whip-pan motion blur (the measured shift per frame), white flash, fade to black.
6. **Overlays**: each picture-in-picture box at its tracked position, corner radius, border and opacity,
   with rebuilt cards and drawn social-app chrome on top.
7. **Game HUD** if the template has it.
8. **Text**: each word on screen at *t*, as a sprite in its font (or captured glyphs), fitted to the
   measured ink box, with fade, slide, zoom or typewriter animation and an outline if needed.
9. **Grade and export size**, then the frame goes to ffmpeg.

Audio: the template's copy of the original song from frame 0, or a swapped song. With "snap to beats" the
cuts move to the new song's beats (`beats.py`, `beatgrid.py`).

---

## 5. The app (server + pages)

`reelcopier16.py serve` starts `remake/server.py`, a small web server (Python's standard `http.server`) on
port 8616.

| URL | Page |
|---|---|
| `/` | UI 3 "Creator", the full editor |
| `/quick` | **Quick fill**: pick a template → upload → put clips on shots → check the timeline → Render |
| `/simple` | Trim editor: choose the exact moment of each clip |
| `/classic` | The older editor |

The pages talk to the server through `/api/…`:

| API | Does |
|---|---|
| `GET /api/templates`, `GET /api/t/<id>` | list templates; one template's JSON (+ your uploaded files) |
| `POST /api/t/<id>/upload?kind=media` | store a clip (see below) |
| `POST /api/t/<id>/pick?kind=slot&id=3&file=media/x.mp4` | put one clip on one shot (drag and drop, dropdown) |
| `POST /api/t/<id>/swap?a=2&b=3` | two shots trade clips |
| `POST /api/t/<id>/clear?slot=3` | empty a shot (drag it back to the tray) |
| `POST /api/t/<id>/assign` | Auto-assign (background job) |
| `POST /api/t/<id>/render` | render (background job, progress in `GET /api/job/<id>`) |
| `GET /api/t/<id>/thumb?file=…&t=1.0` | a small still of a clip (cached) |
| `GET /api/t/<id>/peaks` | the song's loudness outline for the timeline's waveform (cached) |
| `POST /api/t/<id>/hook`, `GET /api/hooks` | the hook line / opening |

### What happens when you upload (rebuilt this session)

1. The page sends **3 files at a time** (it used to send them one by one).
2. The server writes the bytes straight to disk, 1 MB at a time, into `media/<time>_<name>.part`, then
   renames the file, so a half-finished upload never shows up as a clip.
3. A quick `ffprobe` checks that it really is a video, and the server **answers right away**.
4. In the background: the tray thumbnail is made at once; then the clip is **scanned** (faces, sharpness,
   motion) for drops and Auto-assign; then a **browser preview** is made for the trim page. Previews are
   capped at 1920 px; renders always use your original file.

Measured on a 10-second 4K iPhone-style clip: the upload used to block for **31 s**. Now it returns in
**1.1 s**, the tray thumbnail is ready in 0.01 s, and the preview finishes 7 s later in the background.

### The Quick fill page (`web/quick.html`)

* **Step 1**: upload box (drop files, or tap to pick from the camera roll).
* **Step 2**: Auto-assign.
* **Step 3**: the **clip tray**, your uploads in a strip pinned at the top of the screen while you scroll
  through the shot cards. Drag a clip onto a shot to put it there. Drag one shot onto another to swap them.
  Drag a shot back to the tray to empty it. On a phone: hold a clip ~¼ s, then drag. The dropdown on each
  card still works.
* **Timeline** (bottom), laid out like OpenCut's editor timeline: a toolbar (to start, play/pause, to end,
  timecode, the selected shot, zoom), a time ruler you can drag to scrub, a red playhead, and tracks:
  **Text** (the hook and the reel's text), **Original** (the reel's shots), **Your clips** (what will render;
  drop clips here too), **Overlays** (if any) and **Audio** (the song's waveform). Ctrl/⌘ + scroll zooms,
  space plays, ←/→ step one frame. It plays the video on the left (on a phone, its own player at the top of
  the timeline).

---

## 6. How we know it works (the checks)

| Check | What it proves |
|---|---|
| `verify.py` | a remake against the original: every cut within 1 frame, picture similarity (SSIM) per frame, the words (OCR), the audio lined up |
| `structure.py` | measures the original *again* with different methods and checks the template has the same cuts and layers |
| `ownclips.py` | renders with fake coloured barcode clips, then checks every pixel came from the right clip (nothing of the original leaks through) |
| `regress.py` | all 8 shipped templates, rebuilt from their own clips, must pass |
| `tests/test_sabotage.py` | breaks things on purpose and proves each check notices |
| `tests/test_simple_browser.py` | clicks through the Quick fill page in a real browser, desktop and phone: upload, Auto-assign, drag clip → shot, drag shot → shot, tray → shot on a phone by touch, timeline click, hook (18 checks) |
| `tests/test_simple_page.py` | the same steps through the API (21 checks) |

---

## 7. Every engine module in one line

| Module | Job |
|---|---|
| `analyze.py` | reel → spec: shots, transitions, fades, text, audio |
| `cuts.py` | hard cuts, matte transitions, fades, dissolves |
| `template.py` | spec → template: slot kinds, speed, zoom/pan, whips, flashes, groups, overlays, audio, thumbnails |
| `canvas.py` | footage in a box on plain bars / a card |
| `overlays.py` | picture-in-picture boxes and graphics, tracked frame by frame |
| `insets.py` | embedded posts over a continuing talking head; split screens |
| `cards.py` | stat cards / charts / profile cards, rebuilt |
| `layers.py`, `persons.py`, `segment.py` | cut-out transitions: subject, band, person mask on the original and on your clip |
| `panes.py`, `layouts.py` | tilted-window transitions; a reusable catalog of window layouts |
| `text.py`, `stacked.py`, `captions.py`, `statictext.py` | the four text detectors |
| `glyphs.py`, `outline.py`, `resplit.py`, `textroles.py` | real letter shapes, caption outlines, word splitting, text roles |
| `textrender.py` | draws one text item fitted to its measured box |
| `game.py`, `social.py` | game HUD; social-app chrome (drawn, never copied) |
| `plates.py`, `package.py`, `assets.py` | original clips with text removed; self-contained templates; rebuilding missing files |
| `media.py` | scanning your clips (with the cache and background pre-scan) |
| `auto.py`, `autorun.py` | who goes where (Auto-assign, drops), words, the one-command `auto` run and its self-checks |
| `beats.py`, `beatgrid.py` | moving cuts onto a swapped song's beats |
| `hooks.py` | the hook library and adding a hook to a render |
| `render.py` | the frame-by-frame renderer |
| `verify.py`, `structure.py`, `ownclips.py`, `compare.py` | the checks; cover / side-by-side / contact sheet |
| `browser_preview.py` | the H.264 preview copy of each upload for the browser |
| `server.py` | the web server and API |
| `skills.py` | on/off switches for editing features per render |
| `carousel.py` | photo carousels (Instagram photo posts) |
| `allvideos.py` | fills the `ALL VIDEOS/` folder |

---

## 8. Running it

On the Mac: `sh start.sh`, then open http://127.0.0.1:8616/quick. It pulls the newest `claude` branch,
installs the Python packages once, and starts the server. That listens only on this Mac and asks for
no password.

To use it from the iPhone, stop that and run `sh start.sh --remote`. The click-by-click steps, including
Add to Home Screen and keeping the Mac awake, are in `PHONE_SETUP.md`. The Mac at 127.0.0.1 still opens
with no password. The phone, on the same Wi-Fi or on Tailscale, opens the Phone URL the script prints
and types the password (saved in `phase-16-cloud-1/.reel-token`). A reel copy will only
read a file in `targets/` or an upload, and an upload over 2 GB is refused.

By hand:

```sh
cd phase-16-cloud-1
PY=$(sh setup_env.sh)                                        # makes .venv once, prints its python
$PY reelcopier16.py serve --port 8616                         # the app
$PY reelcopier16.py copy ../targets/<reel>.mp4               # copy a new reel into a template
$PY reelcopier16.py auto DeDAuufgn2C ../user_clips -o out    # fill + render with no clicks
```

Needs ffmpeg and Python 3.10+ (numpy, scipy, Pillow, opencv-python-headless < 5, rapidocr, ai-edge-litert).
