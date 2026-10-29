# Reel Format Copier

A local Mac app that copies the edit format of a Reel. See `SPEC.md` for the full plan.

**Current build: Layer 1 (MVP), cut timestamps on a basic timeline.** You upload a Reel (or pick
one from `test_reels/`). The app finds every hard cut and shows:

- the video player,
- an editing-software-style timeline with one block per clip and a red marker at every cut,
- a list of cut times (to 0.01 s) and each clip's length.

Clicking a block, a marker, a cut time, or a table row jumps the player to that moment.

## Requirements (Mac, Apple silicon)

- Python 3.12 (the stdlib is enough; nothing to `pip install`)
- `ffmpeg` and `ffprobe` 5.1 or newer, either on your `PATH` or in `~/bin/` (both work, no Homebrew needed)

Check:

```sh
python3 --version
~/bin/ffmpeg -version | head -1     # or: ffmpeg -version
```

## Run

From the project folder:

```sh
cd ~/path/to/reel-copier

# 1. Web app (local only: binds to 127.0.0.1, no internet needed)
python3 reelcopier.py serve            # then open http://127.0.0.1:8765/
python3 reelcopier.py serve --open     # same, and opens your browser
python3 reelcopier.py serve --port 9000

# 2. Print the cut list in the terminal
python3 reelcopier.py cuts test_reels/Story_RiversAndRoads.mp4
python3 reelcopier.py cuts test_reels/Story_RiversAndRoads.mp4 --json   # template JSON

# 3. Static snapshot: one self-contained HTML file with the timeline and cut list
python3 reelcopier.py snapshot test_reels/Story_RiversAndRoads.mp4 outputs/rivers.html
open outputs/rivers.html
```

Stop the server with Ctrl+C.

In the web page you can pick a reel from the dropdown or click **Upload video…**. Uploads are saved
to `outputs/uploads/` and results are cached in `outputs/cache/`. Keys: ← / → step one frame,
space plays and pauses. The **Timing layer** checkbox turns the layer on and off.

The snapshot embeds small thumbnails. Its player loads the video by relative path, so keep the
HTML in the same place relative to the video, or the timeline and list still work without playback.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

The tests check `test_reels/Story_RiversAndRoads.mp4` against hand-checked ground truth: 10 cuts,
no false cuts, every cut within 1 frame. They also run the CLI and the snapshot.

## How the cut detection works (`layers/timing.py`)

1. ffmpeg decodes each frame once and pipes it out as a tiny 36×64 RGB image (rawvideo).
2. Each frame gets a score against the previous frame. The score is the average of two measures:
   - a motion-compensated luma difference: the global shift is estimated from row and column
     profiles, so pans and tilts don't look like cuts,
   - 3×3 regional colour-histogram differences.
3. Adaptive threshold: a frame counts as a cut only if its score is a clear spike (2.8×) above the
   local activity of the calmer side around it. Fast whip pans are uniformly "busy", so they don't
   trigger, but a cut right next to a pan still does. Single-frame flashes are rejected.
4. The cut time is the presentation timestamp of the **first frame of the new clip**.

Output goes into the `timing` section of the template JSON.
