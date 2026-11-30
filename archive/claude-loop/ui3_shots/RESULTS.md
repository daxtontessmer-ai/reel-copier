# UI 3 "Creator" on the phase-16 app: verification results (2026-11-04)

## What changed
- `phase-16-cloud-1/web/ui3.html` (new): the UI 3 design (dark, gradient logo/CTA, tag pills, shot-chip strip, bottom sheet), rewired to the phase-16 API. It is now served at `/`.
- `remake/server.py`: `/` serves `ui3.html`, and `/classic` serves the unchanged `editor.html`. `/api/templates` now also returns a `thumb` per template (for the picker cards). `X-Filename` is URL-decoded, so phone file names with non-ASCII characters can be sent. `serve()` takes an optional `host`.
- `reelcopier16.py serve` has a new `--host` flag (default stays `127.0.0.1`).
- README: a short section on the new UI.
- **No rendering, detection, analysis or auto-fill code was touched.** The diff is limited to the files above.

## Feature map (classic → UI 3)
| Classic editor | UI 3 |
|---|---|
| Template pills (all 9) | Picker grid of cards with thumbnail, aspect badge, duration, shots, words. All 9 shown (screenshots). |
| Copy a reel (targets dropdown / drop an .mp4) | "＋ New" dialog: upload a reel or pick one from `targets/`, plus a "read on-screen text" toggle. Calls `/api/copy-upload` and `/api/copy`, polls the job, then opens the new template. |
| Your clips (multi drop) | Step 1 "Add your clips & photos": `<input type=file accept="video/*,image/*" multiple>` with no `capture` attribute, plus drag-drop and per-file upload progress (XHR). |
| Your words | Step 2 textarea (saved as `words_script`) |
| Auto-fill & Render | **Auto-make my reel ✦** (`POST /api/t/<id>/auto`, the same body as classic) |
| Render (auto-fills empty slots first) | Render button (same logic as classic) |
| Fill with original clips | Same button |
| Progress bar | Gradient bar with % and elapsed time, from `/api/job/<id>` `progress` |
| Preview original / last render / side by side / contact sheet / what went where / checks / download | Stage with Original / Yours / Side by side (two synced players). The result card has Download reel, Side-by-side video (`compare.mp4`), Contact sheet, PASS/FAIL check tags and "What went where". |
| Per-slot drop zone, clip in-point, Clear | "This shot" panel (tap a shot chip or timeline segment: the preview seeks there) and Fine-tune → Every shot |
| Audio (original, use original, offset, own song, remove, snap to beats, last snap) | Fine-tune → Song |
| Words & font table (+ restore rejected candidates) | Fine-tune → Words & font (same table, scrolls sideways on a phone) |
| Overlays/PiP (all fields, drop, + Add PiP), transitions table, speed keyframes | Fine-tune → Overlays, PiP, transitions, speed |
| Color sliders + match look | Fine-tune → Color & look |
| Aspect & export (aspect, CRF) | Fine-tune → Aspect & export |
| Verify (+OCR), per-transition / overlay tables | Fine-tune → Verify against the original |
| Rename template | Editable title |
| Clips folder path (server-side) | Fine-tune → Every shot ("clips folder on the server") |
| Carousel: slides, per-panel photo drop, labels, Auto-fill & Export, checks, contact sheet, slide downloads | Carousel view: slide strip, original / exported / side by side, panel drops, labels, **Auto-fill & export ✦**, checks, JPG downloads |
| `?t=<id>` deep link | Same, plus browser back/forward between the picker and a template |

## Responsive / hosting
- Desktop (≥ 900 px): two columns. The preview, shot strip and timeline are on the left (sticky). The name, formula, this shot, clips, words, buttons, result and Fine-tune are on the right. Landscape (16:9) templates get a wider left column (`desktop_template_landscape.png`).
- Phone (< 900 px): the UI 3 single-column layout (stage, shot chips, then the bottom sheet). There are bigger touch targets, safe-area insets, no horizontal overflow (`scrollWidth` = 390 at 390 px) and a 2-column picker.
- The frontend has no `localhost` or `127.0.0.1`. Every call is a relative path (`api/...`, `files/...`, `ref/...`, `classic`), so it also works under a sub-path. The only `http://` string in the file is the SVG namespace inside the inline favicon.

## Screenshots (headless Google Chrome via Playwright, server on port 8656)
- `desktop_picker.png`, `desktop_template.png` (1440×900)
- `phone_picker.png`, `phone_template.png` (390×844, DPR 2, mobile + touch emulation, iPhone UA)
- `picker.png` and `template.png` are copies of the desktop ones (the names from the original task)
- Extras: `desktop_result.png` (after the real render: side by side, result card, checks), `desktop_template_landscape.png` (DboTvwWBLWT), `phone_carousel.png`, `desktop_classic.png` (`/classic` still works and shows 9 pills), `render_frame_6s.jpg` (a frame of the rendered reel)
- Automated checks during the shots: 9 template cards on both sizes. The media input has `accept="video/*,image/*"` and `multiple`, and no `capture`. Zero page errors and zero failed HTTP requests on the final run. On the phone, De_AqYOTedK's Fine-tune shows all 59 word rows and 11 overlay cards with no page overflow.

## Real render of DeDAuufgn2C, driven through the new UI
Playwright opened `/?t=DeDAuufgn2C` and put 6 files into the page's own file input: `user_clips/` C0128, C0130, C0131 and C0133 (.mp4), plus DAX09309 and DAX09571 (.jpg). It typed the words "with my best friends before life gets busy" and clicked **Auto-make my reel ✦**. These are the API calls the page made, as recorded from the browser:
```
GET  /api/templates
GET  /api/t/DeDAuufgn2C
POST /api/t/DeDAuufgn2C/upload?kind=media   (x6, X-Filename C0128.mp4 … DAX09571.jpg)
GET  /api/t/DeDAuufgn2C
PUT  /api/t/DeDAuufgn2C
POST /api/t/DeDAuufgn2C/auto                {"clips":"","words":"with my best friends before life gets busy"}
GET  /api/job/71ba702a02                    (polled every 0.7 s until done)
GET  /api/t/DeDAuufgn2C
```
- The job finished in **49 s**. The UI showed "done ✓ your reel is ready" at 100 %, switched to Side by side, and both players loaded (readyState 4: original 13.45 s, yours 13.42 s).
- All 12 auto checks shown in the UI were **PASS**: all slots filled, all layers filled, no original footage, no original words, text drawn, frames ok, cutouts trace person, no invented mattes, layers as template, under 45 MB, pass, in all videos.
- Output: `phase-16-cloud-1/templates/DeDAuufgn2C/renders/auto_20261104_183657/reel.mp4` (gitignored, so not committed). ffprobe: **h264 1080×1920, 24 fps, 322 frames, AAC audio, 13.417 s, 7.2 MB**. A full `ffmpeg -f null` decode finished with no errors. `compare.mp4` (1080×960, 13.40 s) also decodes cleanly. The UI's download link (`files/DeDAuufgn2C/renders/.../reel.mp4`) returns HTTP 200 with the full 7,233,911 bytes.
- The frame at 6 s (`render_frame_6s.jpg`) shows the user's own footage inside the template's box layout, with the typed words in the original's serif font.

## Not working or not verified (honest list)
- **Word count:** I typed 8 words, but DeDAuufgn2C has 7 on-screen word slots, so the render shows "with my best friends before life gets" and **"busy" was dropped**. That is the existing auto-fill behaviour, which I was told not to change. The UI now shows the original's word count and text under the words box, so users can match it.
- **Real devices:** I did not test on a real iPhone or on Safari/macOS. The phone checks used Chromium mobile emulation. The file input has no `capture` restriction, so iOS should offer the Photo Library, but that was not tried on a device. iOS converts HEIC photos to JPEG for `accept="image/*"` inputs (and `.heic` is also in the backend's photo list).
- **Not run end to end in this session:** carousel Auto-fill & export, copying a new reel ("＋ New"), Verify, own-song upload, and the Fine-tune edits. These use exactly the same endpoints and payloads as the classic editor, and the screens render without errors, but I did not run those jobs.
- `/classic` still uses absolute `/api/...` paths (it is unchanged), so it only works when the app is served at the domain root.
- Hosting: the server still binds `127.0.0.1` by default (use `--host 0.0.0.0` or a reverse proxy). It has no login. Anyone who can reach it can upload, render, and copy a reel from any server-side path via `/api/copy` and the clips-folder field. Add authentication before exposing it on a public domain.
- Port 8626 was already used by another checkout's server (`/workspace/rc-ui-view`), and port 8646 by a server running the pre-change code. I left both running and tested on **8656**.
- Test side effects were cleaned up. The auto run also writes copies into `ALL VIDEOS/` and updates `template.json` (existing backend behaviour). Those were reverted to HEAD, and the 4 published copies were moved to `/tmp/ui3test/allvideos_from_test/`. The uploaded clips are still in `templates/DeDAuufgn2C/media/` and the render is in `renders/`, both gitignored.
