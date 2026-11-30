# Reel Format Copier, Layer 1b: template and render

Layer 1 (`../phase-01-layer1-cuts/`) finds the cuts. Layer 1b turns them into a **blank template**:
one empty slot per original clip, each exactly the same length to the frame. Drop your own clips
or photos into the slots, watch the result build next to the original, and render a
1080x1920 MP4 at the reference's frame rate with a 2-second brand end card on the end. Because the
slots match the original frame for frame, a song added in Instagram at the same start point lines
up with your cuts the way it did with the original's.

Everything runs locally: Python 3 standard library plus `ffmpeg`/`ffprobe` (5.1+), with no pip
installs and no network. Layer 1 is only called read-only, as a subprocess
(`phase-01-layer1-cuts/reelcopier.py cuts <video> --json`).

## Files

| Path | What |
|---|---|
| `reelcopier1b.py` | CLI and local web server |
| `layers/template.py` | cuts JSON → `template` section (slots in whole frames, fills, end card) |
| `layers/beats.py` | beat markers, tempo, and song start from the reference's audio |
| `layers/render.py` | one-pass ffmpeg render (slots + placeholders + end card + optional audio) |
| `layers/media.py` | ffprobe/ffmpeg helpers (tool lookup, exact fps, fonts, frame decoding) |
| `web/index.html` | side-by-side page (used by `serve` and `snapshot`) |
| `make_demo.py` | builds the demo in `outputs/` |
| `tests/test_layer1b.py` | unittest suite |

## CLI

Run these from this folder:

```sh
# 1. Template from the reference (runs Layer 1), with beat markers + song start
python3 reelcopier1b.py template ../test_reels/Story_RiversAndRoads.mp4 -o outputs/rivers.json --beats \
        --end-text "Rivers & Roads Travel"
#    ...or from a saved Layer 1 cuts JSON (pass --reference for exact fps / beats / the player)
python3 ../phase-01-layer1-cuts/reelcopier.py cuts ../test_reels/Story_RiversAndRoads.mp4 --json > outputs/cuts.json
python3 reelcopier1b.py template outputs/cuts.json -o outputs/rivers.json \
        --reference ../test_reels/Story_RiversAndRoads.mp4 --beats

# 2. Fill slots (video: optional in-point in seconds; photos are held for the whole slot)
python3 reelcopier1b.py fill outputs/rivers.json 1 ~/Movies/beach.mov --in 3.2
python3 reelcopier1b.py fill outputs/rivers.json 5 ~/Pictures/sunset.jpg
python3 reelcopier1b.py clear outputs/rivers.json 5
python3 reelcopier1b.py show outputs/rivers.json

# 3. Render (MP4 + <name>_cover.jpg)
python3 reelcopier1b.py render outputs/rivers.json -o outputs/rivers.mp4 \
        --end-text "Rivers & Roads" --end-color "#0f3d3e" --end-logo logo.png --end-audio jingle.m4a
#    --no-end-card   --beat-guide (click track on the beats, preview only)   --no-labels   --preset/--crf

# Beat markers on their own
python3 reelcopier1b.py beats ../test_reels/Story_RiversAndRoads.mp4

# 4. Web page (127.0.0.1 only) and a static snapshot
python3 reelcopier1b.py serve --open            # http://127.0.0.1:8766/
python3 reelcopier1b.py snapshot outputs/rivers.json outputs/rivers.html
```

### Render rules

- Every slot gets **exactly** its frame count: input → scale and crop to fill W×H → `fps` set to the
  reference rate → hold the last frame if the clip is too short (`tpad`) → `trim=end_frame=N`.
  All slots plus the end card are joined with `concat`, so slot *k* starts on the same frame
  as clip *k* of the original.
- **In-point**: a video slot starts at the frame shown at that time in your clip. If the clip is too
  short from the in-point, the last frame is held and you get a warning.
- **Empty slot**: a generated colour placeholder (`SLOT n / length` label, turn it off with `--no-labels`).
- **End card**: 2.0 s (60 frames at 30 fps), with a brand-colour background, an optional centred logo
  (transparent PNG works), the text auto-sized to fit, and a 0.4 s fade-in.
- **Audio**: silent, except the end-card sound (trimmed to 2 s, 0.3 s fade-out) and the optional
  beat-guide clicks. Music gets added in Instagram.
- H.264 High, yuv420p, CRF 18, maxrate 12 Mb/s, `+faststart`, at the reference's resolution and exact fps.

### Template JSON

Layer 1's `timing` section stays as it is. Layer 1b adds `template` (slots with `start_frame`, `frames`,
`start`/`end`/`length` in seconds derived from frames, a `placeholder` colour, and a `fill` set to null or
`{path, kind, in}`, plus `end_card`), and `beats` (`song_start`, `bpm`, `onsets`, `beats`).

## Web page

`serve` binds to 127.0.0.1 only and rejects requests whose Host header isn't local.

- **Left:** the original playing, with its timeline (clip blocks, red cut lines, yellow beat ticks,
  green song-start line).
- **Right:** the live preview and the template timeline. Each slot card shows its length, frame count,
  and time range. Drag a clip or photo onto a card (or onto the right-hand timeline), or click to pick
  one. You can set the in-point, and the card warns if the clip is too short.
- **Play both** runs the two together, with the original as the master clock. The end card plays on
  the right after the original ends. Space plays and pauses; ← and → step one frame; click a timeline
  to seek.
- **Brand end card:** on/off, text, background and text colours, logo, sound.
- **Render MP4** uploads the clips to `outputs/uploads/`, renders to `outputs/renders/`, and plays the
  result in the page. **Save template** writes `outputs/templates/<name>.json`.

`snapshot` writes the same page as a single HTML file with the template built in. Video paths are
relative, so keep the HTML where it is. In a snapshot you can still drop clips in and preview them
(they stay in the browser), but rendering needs `serve` or the CLI.

## Beat markers (`layers/beats.py`)

ffmpeg decodes the audio at 22.05 kHz and splits it into three bands: full range, under 150 Hz for
kicks, and over 3 kHz for snares and hats. Each band's log energy is measured in 23 ms hops, and every
jump up in energy adds to an onset curve. Onsets are local peaks of that curve that rise above a moving
average. The tempo comes from the strongest autocorrelation lag between 70 and 180 BPM, and the beat
grid is the phase that best matches the onsets. The song start is the first onset. This is a simple
guide, not a beat tracker. On the test reel it reports about 135 BPM, with the song starting at 0.02 s.

## Tests

```sh
python3 -m unittest discover -s tests -v      # ~25 s
```

The tests cover:

- Slot frames, starts, and lengths match the cuts exactly, including on the real reel (11 slots,
  729 frames, 24.30 s) and with NTSC 30000/1001 rates.
- **Frame-accurate boundaries:** every frame of a placeholder render, including a 1-frame slot, is
  classified to the right slot, and the end card is exactly 60 frames.
- **In-points:** a lossless "frame-number" ramp clip proves each slot starts on the requested source
  frame, that short clips hold their last frame, and that 16:9, 25 fps clips and photos fill a 9:16
  slot.
- The **real reel** is rendered with mixed fills and placeholders, then Layer 1 detects the cuts in the
  render again: every slot boundary and the end-card start land on the exact expected frame
  (789 frames, 26.30 s).
- End-card audio is silent before the end card and audible during it. The logo and no-end-card cases
  are covered.
- Beats on a synthetic 120 BPM click track: song start, BPM, and every onset within 30 ms.
- CLI end to end, snapshot (self-contained, safe against `</script>` injection), and the server: the
  page, template API, Range requests, upload, render, path-traversal, Host-header, and upload-type
  guards.

## Demo

```sh
python3 make_demo.py
```

This fills the template of `../test_reels/Story_RiversAndRoads.mp4` with:

- **7 shifted segments** of the same reel, each taken from inside one original shot (for example,
  slot 1 uses 21.40–23.90 s),
- **1 still photo** taken from the reel (slot 5),
- **3 empty slots** as colour placeholders (slots 3, 7, and 11),
- the **2 s end card** with a generated transparent logo and a chime.

It writes `outputs/demo_template_fill.mp4` (24.30 + 2.00 = 26.30 s, 789 frames, 1080x1920 at 30 fps),
`demo_template_fill_cover.jpg`, `demo_template.json`, and `demo_template_snapshot.html`. Running Layer 1
on the demo MP4 finds 11 cuts at 2.50, 4.50, 7.00, 9.00, 11.50, 13.00, 15.50, 18.00, 19.00, 21.00, and 24.30 s.
These are the reference's cuts plus the end card.

## Notes / limits

- `outputs/` is in the repo's `.gitignore`, so the demo files aren't committed.
- The cover JPG is a frame from the middle of slot 1. Layer 7 will choose covers properly.
- Photo vs video labels, text, zoom, layouts, and transitions belong to later layers. Every cut here is
  a hard cut and every fill is full-frame.
- The live page was checked with headless Chrome (layout and data). Daxton should still try drag and
  drop and synced playback in Safari or Chrome on the Mac.
