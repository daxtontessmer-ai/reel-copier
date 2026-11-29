# Reel Format Copier, phase 16 (cloud-1): exact remakes

Phase 16 adds an **exact-remake** path next to the phase-15 template tool. It reads a finished reel, writes
a spec of its edit, renders the edit again from fill clips at the reel's own size and frame rate, and checks
the result against the original frame by frame. Scores per run are in `../CLOUD_LOG.md`.

```sh
python3 reelcopier16.py remake ../targets/DfBga-4xuEQ.mp4 work/dfb          # analyze + plates + render + verify
python3 reelcopier16.py analyze <reel> <workdir>                            # -> <workdir>/spec.json
python3 reelcopier16.py plates <workdir>                                    # fill clips from the reel, text removed
python3 reelcopier16.py render <workdir> -o out.mp4 [--audio-swap song.m4a --swap-offset 0]
python3 reelcopier16.py verify <reel> out.mp4 [-o verify.json]
python3 reelcopier16.py pip <workdir> --path inset.mp4 --corner bottom-right --size 0.3 --margin 0.04 \
        --border 6 --radius 0.08 --start 2 --end 9                         # add a picture-in-picture overlay
```

On a fresh checkout, `python3 reelcopier16.py assets templates/<id>` rebuilds what git does not carry (the
original audio, the slot plates, the overlay plates) from `targets/<id>.mp4`; renders from the server do this
by themselves.

Model file (cloud-2): `models/deeplab_v3.tflite` (Google's DeepLab-v3 MobileNet-v2 person segmentation, published
for MediaPipe, Apache-2.0, 2.7 MB, sha256 ff36e24d40547fe9e645e2f4e8745d1876d6e38b332d39a82f0bf0f5d1d561b3),
read by OpenCV's DNN module: no extra Python package, nothing downloaded at run time. Used to trace people for
cut-out transitions and the game HUD. `tests/test_sabotage.py` proves each permanent check fails on bad input.

Unlike phases 1–15 this phase is **not stdlib-only**: it needs `numpy`, `scipy`, `Pillow`,
`opencv-python-headless` (inpainting) and the `tesseract` binary (OCR), plus ffmpeg ≥ 5.1.

## The spec (`spec.json`)

| key | what |
|---|---|
| `w`, `h`, `fps_num`, `fps_den`, `n_frames` | the reference's own format; the render keeps it |
| `slots[]` | `{index, start, end, fill: {path, in}}`, frame spans of each shot. A fill clip of another size is scaled to cover and centre-cropped |
| `transitions[]` | `{type: "matte", start, end, from_slot, to_slot, frames: [{frame, rect \| raster}]}`: in each frame, shot B shows inside the matte and shot A outside (inset boxes, bands, cut-out subjects). Rect-like mattes are stored as fractions, others as PNGs |
| `fades[]` | `{kind: "out", start, end, gains[]}`: the measured luma gain per frame |
| `text[]` | `{text, start, end, box, colour, rgb, font, size, tracking, shadow?}`: pop-on words; `box` is the ink box in pixels, size/letter spacing are fitted to it |
| `audio` | `{source, offset, gain_db, swap, swap_offset}`: the original song from frame 0 (`offset` 0) unless `swap` names another track |
| `pip[]` | `{path, corner \| x,y, size, margin, border, border_rgb, radius, start, end, in}`: a second video over the main one |

## How the analysis works

- **Cuts** (`remake/cuts.py`): on 160 px frames, a 16x9 grid of block differences. A block changes
  *impulsively* into frame k when its change is > 2.2x the change into k-1 and k+1, so whip pans and motion
  blur are not cuts. Most blocks impulsive → hard cut.
- **Matte transitions**: a partial impulse followed, within 12 frames, by others whose blocks together
  cover the frame. Per frame, the matte is where the picture looks like B's first clean frame rather than
  A's last one (480 px, blurred).
- **Fades**: the luma gain of a shot's tail against its first third drops below 0.25 at the cut.
- **Text** (`remake/text.py`): per shot and colour class (white, black), the stable mask; a word is an
  *onset* blob (pixels that switch on and stay on for ≥ 3 frames) not claimed by a word already on screen;
  it ends when its eroded pixels stop being on. tesseract reads a binary crop; the word is kept only if the
  font rendering of what was read matches the blob's glyph shapes (IoU ≥ 0.35).

## Zero-touch: one command from a folder of clips (cloud-2)

```sh
python3 reelcopier16.py auto DfBga-4xuEQ ../user_clips -o out/dfb --words my_words.txt [--song song.m4a]
python3 regress.py                       # every shipped template, original clips + words: cuts, SSIM, audio, OCR, layers
```

Any Python works to start it (`python3`, `/workspace/venv-rc16/bin/python`, ...): when that Python lacks the
packages or has OpenCV 5 (which segfaults on the person model), the CLI runs `setup_env.sh` and re-runs itself in the
copier's own `.venv` (made on first use from `requirements.txt`). `regress.py` and every test that loads cv2 do the
same (`envguard.py`); tests that never load cv2 (e.g. `test_editing_skills.py`, which needs venv-rc16's playwright)
keep the Python they were started with.

`auto` takes a template (id or folder) and a folder of the user's videos/photos (and optionally a song and a
`words.txt`) and writes `reel.mp4`, `cover.jpg`, `compare.mp4` (original | yours), `contact.jpg`, `plan.json`
and `report.md` (what went where and why, plus self-checks). Nobody picks anything:

| step | how (`remake/…`) |
|---|---|
| what is in each clip | `media.py`: 4 samples/s: brightness, sharpness (vs the clip's own best), motion (vs the folder's typical), faces (OpenCV Haar), subject x-position |
| A-roll (talking head) | `auto.plan`: the clip with the most front-on face from a steady camera; in sync if long enough, else each slot its own best part with the face in view |
| photo slots / photo layers | photos, best first, least cropping, each used once before repeats |
| B-roll | best window per slot at its speed curve (not dark, sharp, some motion, subject), penalties for back-to-back reuse and reusing the same part, so shots vary |
| crops | a landscape clip in a portrait/square slot or box is cropped around the face / motion, not the centre |
| cut-out transitions | `segment.py` + `layers.py`: the person is traced in the user's incoming clip (local DeepLab-v3 person model, snapped to the frame's edges with GrabCut), drawn solid where it is in that shot so it does not jump at the hand-off; a layered reveal adds the template's band; an object reveal (rock, tree), or a traced person far off the original's subject size/place, takes the original's silhouette snapped to the user's frame (`fit_shape`, LESSON 50); no person and no silhouette -> hard cut |
| words | `auto.apply_words`: templates ship with **no** original words (`original_text` is only an editor hint); the user's words go in on-screen order, each row laid out again on the original baseline at the original size; colour emoji supported; text that would vanish on the user's footage gets an opposite-colour outline |
| song | `beats.py`: a swapped song's beats (spectral flux, autocorrelation tempo, DP beat tracking, numpy only); every cut moves to the nearest beat or half beat (≤ ¼ beat); a short song loops |
| self-contained templates | `package.py`: `audio/original.m4a`, `fonts/` (Inter, Noto Color Emoji; OFL), graphics, mattes, glyphs in the template folder |

Text analysis passes added in cloud-2 (run by `copy`): `resplit.split_captions` cuts a caption word where the
line's bright mask changes all at once inside it (De_Aq "more" + "sales" had been one item) and reads each
part; `outline.measure` finds caption outlines (rings around the white glyphs that stay dark, then end;
the reel's median rim goes on every caption word, glyphs are re-captured inside the rim);
`resplit.normalize_line` puts caption words whose measured box is off back on the line's baseline/size.
OCR in `verify` reports the strict transcript F1 and a robust one (pass/fail): a word counted on one side is
found on the other if any sample within 12 frames reads it (spell-normalised the same way on both sides).
Sabotage checks: hiding every 4th caption gives robust F1 0.84, text 1 s late gives 0.12 (both FAIL).

Structure (cloud-2, after ChatGPT review round 1; see `../LESSONS.md`): cuts hidden in fast camera moves
(`cuts.motion_cuts`), short reveals before a cut validated by content, multi-pane tilted quads kept as panes,
dissolves told apart from mattes by a global-alpha fit, cut-out vs shape wipe vs inset vs panels
(`template.classify_transition`), A-roll groups need colour AND structure to match one hub shot, whips in any
direction, in-shot push-in / pull-back as zoom keyframes (crop-zoom on the user's clip). `structure.check`
(run by `regress.py` on every target) measures the original independently: cut-event recall/precision
(short beats included) and, per transition, type, layer count per frame and mask IoU, for the template and
for the render.

Game HUD (`remake/game.py`, only when heart bars are on screen >= 1 s): thrown pearls tracked relative to
the nearest person, teleport (pearl leaves -> cut -> pearls land), nametags with heart bars over the user's
people (faces / upper bodies, smoothed), typewriter location titles with a cursor, a chat line; all drawn
procedurally (pixel art + GNU Unifont). Words: `@name1 = …`, `@title1 = Place | 2,000 m`, `@chat1 = …`.

Photo carousels (`remake/carousel.py`): `reelcopier16.py carousel-copy <folder of slides>` -> a
"<id> Carousel Template" pill (card inset/radius, collage seams, label text/position/font/colour, Lab grade per
panel); `carousel <template> <clips> [--words labels.txt]` fills every panel from photos and video stills
(cropped around faces) and exports numbered 1080x1440 JPGs + a contact sheet; `carousel-regress` re-makes each
slide from its own panels (label painted out and drawn again) and checks seams, label and SSIM.

In the UI, each pill has a top strip: drop all clips (or type a folder path), paste your words, **Auto-fill &
Render**. Plain **Render** auto-fills whatever is still empty. Dropping one clip on a slot picks its best part
and crop (an A-roll drop fills the whole group). The preview shows the side-by-side, the contact sheet and
what went where.

## Edit templates and the pill UI

```sh
python3 reelcopier16.py copy ../targets/De_AqYOTedK.mp4      # -> templates/De_AqYOTedK/template.json (a pill)
python3 reelcopier16.py serve                                # http://127.0.0.1:8616 on this Mac only
# sh start.sh --remote                                         # also the iPhone, on Wi-Fi or Tailscale, with a password
```

`/` is **UI 3 "Creator"** (`web/ui3.html`): a template picker (cards), then per template the preview with
Original / Yours / Side by side, the shot strip + timeline, "the formula" and "this shot" tags, your clips
(multi-file upload, works from a phone's photo library), your words, **Auto-make my reel** / Render / Fill with
original clips with a progress bar, the result (download, side-by-side video, contact sheet, checks, what went
where) and a **Fine-tune** section holding every control listed below. It is responsive: two columns on a
computer, the phone layout under 900 px. All its calls are relative paths, so it works behind any domain.
The previous editor (the "pill UI" described below) is still at `/classic`.

`/simple` is the **upload / replace-clips page** (`web/simple.html`): pick a template, see its shots (original
still next to yours), upload any number of videos/photos, **Auto-assign** (`POST /api/t/<id>/assign`: the auto
planner fills every shot not picked by hand, nothing rendered), change one shot's clip from a menu
(`pick?kind=slot|overlay&id=&file=media/..`: best part of that clip, cropped), **Swap** two shots (`swap?a=&b=`),
remove a clip (`removemedia?file=`), then **Render** exactly what is shown (empty shots are filled first,
`assign` with `keep`). Optional words box when the reel has on-screen text. Clip tiles come from
`GET /api/t/<id>/thumb?file=&t=`. Desktop: preview left, shots right; phone: one column, no sideways scroll.
Test: `python3 tests/test_simple_page.py [--render]`.

`copy` = analyze + typed timeline + slot thumbnails + the original audio + "original clips" (for testing).
Each copied reel is a pill named "<id> Template" (rename it in place). Its dropdown sections:

1. **Audio**: the extracted original song (play), use it or not, offset, drop your own song.
2. **Words & font**: every on-screen word with in/out, x/y, box, font, size, colour, animation
   (none / pop / fade / slide-up), show/hide; plus the candidates the reader was unsure of, with Restore.
3. **Clip timing**: one card per slot with the original's thumbnail, kind (video/photo), orientation,
   in → out, the clip length it needs at its speed curve, the clip's own in-point, and a drop zone.
   Slots of an **A-roll** (footage that keeps coming back, e.g. a talking head) share one clip: drop it
   once and every A-roll slot gets it, in sync with the original.
4. **Edit**: overlay/PiP layers (thumbnail, x, y, w, h, radius, border, opacity, crop, in/out or
   appearances, keyframed jumps, drop zone, + Add a PiP layer); the transitions (cut, whip, inset, tilted
   panels, cut-out reveal, flash, fade) and per-slot speed keyframes (editable `t:rate` lists).
5. **Color & look**: brightness / contrast / saturation / temperature, and "match each slot to the
   original's look" (Lab mean/std transfer).
6. **Aspect & export**: native, 9:16, 1:1, 4:5, 16:9 (cover-crop), quality.
7. **Preview & verify**: the original, the last render (download), "Fill with original clips" (test), and
   Verify: cuts, SSIM, audio, optional OCR, plus the layer report (slot boundaries, each transition's
   frames and matte IoU, each overlay's box IoU and content match).

Then **Render**: the original's own size and frame rate, every clip placed, cropped, sped, overlaid and
transitioned as in the template.
