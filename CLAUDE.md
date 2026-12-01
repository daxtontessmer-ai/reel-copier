# Working on Reel Copier (any Claude session: box loop, cloud server, or Claude Code)

- Work on branch `claude`. Never commit, push, or merge to `main`/`master` (Daxton merges `main` himself), never force-push.
- **Push every finished change to `origin claude` before you stop** (`git status --porcelain` and
  `git log origin/claude..HEAD` must both be empty at the end). If the push is rejected, `git pull --no-edit origin claude`
  and push again.
- Why: Daxton's Mac auto-pulls `claude` every 5 minutes into `~/ALL GROKBOT/Reel copier/reel-copier-live` and serves it at
  http://127.0.0.1:8616/. Anything not pushed never shows up there.
- The app is `phase-16-cloud-1` (`reelcopier16.py serve`). Keep paths relative to the repo (no `/workspace/...` paths the Mac
  can't resolve), keep `targets/` and `hooks/` at the repo root, and keep OpenCV < 5 (`setup_env.sh`).

## The project at a glance (read this first; the full tour is `HOW_IT_WORKS.md`)

**What it is.** Reel Copier copies the *edit* of a finished Instagram reel (cuts, shot lengths, speed ramps, whips,
matte / cut-out transitions, overlays, on-screen text boxes and timing, the song) into a **template**, then renders that
same edit with Daxton's own clips and words. It measures the original; it never reuses the original's pixels or words.

**Pipeline** (`phase-16-cloud-1/`):
1. `reelcopier16.py copy <reel.mp4>` → `copy_reel`: `analyze.py` (cuts.py: shots, mattes, fades; text.py / stacked.py /
   captions.py / statictext.py: words) → `template.py build` (slot kind, speed, zoom/pan, whips, groups, canvas,
   overlays, audio, thumbs) → insets / cards / glyphs / outline / resplit / textroles → original words stripped →
   `package.py` (self-contained: song, fonts, mattes, glyphs) → `templates/<id>/template.json`.
2. Fill: `media.py` scans clips (4 samples/s: bright, sharp, motion, face, subject x; cached in
   `<template>/.cache/media_cache.json`, pre-scanned in the background after upload); `auto.plan` = Auto-assign;
   `auto.fit_one` = one clip dropped on one shot; `apply_words`; `hooks.py`.
3. `render.py render`: per frame: slot clip (speed, crop / canvas box; on a canvas template the user's clip keeps its
   own shape: horizontal = full-width 16:9 box, vertical = that box flipped, no crop, `render._clip_box`; original
   footage keeps the original box; `tests/test_canvas_clip_box.py`) → matte transition → zoom/pan → colour → whip /
   flash / fade → overlays → game HUD → text sprites → grade → ffmpeg. Audio = original song or swap (beat-snapped).
4. Checks: `verify.py`, `structure.py`, `ownclips.py`, `regress.py` (all 8 shipped templates), `tests/test_sabotage.py`.

**App.** `reelcopier16.py serve --port 8616` → `remake/server.py` (stdlib http.server). Pages in `web/`:
`/` = ui3.html (full editor), `/quick` = quick.html (**Quick fill**, the page Daxton uses most), `/simple` = simple.html
(trim editor, ChatGPT-built), `/classic` = editor.html. Key APIs: `/api/t/<id>` (template JSON + media_files),
`upload?kind=media` (streams to disk, returns at once; thumbnail, clip scan, browser preview run in the background),
`pick`, `swap`, `clear`, `assign` (job), `render` (job), `thumb`, `peaks` (waveform), `hook`.

**Quick fill page (`web/quick.html`, Nov 25 2026).** Step 1 upload (3 files at a time) · Hook · Step 2 Auto-assign ·
Step 3: a **clip tray** pinned above the shot cards; drag clip → shot (pick), shot → shot (swap), shot → tray (clear);
touch = hold ~0.25 s then drag (pointer events, `data-drag` / `data-drop` attributes); dropdowns kept as fallback; no
Swap buttons. Bottom: an **OpenCut-style timeline** (toolbar, ruler scrub, red playhead, tracks Text / Original /
Your clips / Overlays / Audio waveform; blocks are drop targets; ctrl+wheel zoom; space / arrows; plays the stage
video, or its own player on phones). Tested by `tests/test_simple_browser.py` (desktop + phone touch, 18 checks) and
`tests/test_simple_page.py` (API, 21 checks).

**Templates shipped:** DZ-InDltsgq, DZ0du4_x9jX, DboTvwWBLWT, DdTe6VgI2Zh, DdttsZCqYA5, DeDAuufgn2C (8 shots, video in a
band between black bars, static caption on the bars), De_AqYOTedK, DfBga-4xuEQ, plus a photo carousel. Originals are in
`targets/`, Daxton's test footage in `user_clips/`.

**Running tests here.** `PY=$(sh phase-16-cloud-1/setup_env.sh)`; API tests run with `$PY tests/<test>.py`; browser
tests need Python Playwright (`pip install playwright==<node playwright version>`, then
`PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers python3 tests/test_simple_browser.py`); they look for the venv at the repo
root (`ln -s phase-16-cloud-1/.venv .venv`).

**Other history.** `phase-01…15` are earlier versions (not used). `main` is only a launcher ("warehouse") that runs the
`claude` and `chatgpt` branches side by side; never merge it into `claude`. Decisions and lessons: `LESSONS.md`,
`CLOUD_LOG.md`, `SPEC.md` (the original product spec).
