# Reel Format Copier — Product Spec (v0.4)

Owner: Daxton Tessmer · Mac (Apple silicon, macOS 26) · Updated Oct 29, 2026
Claude: read this file at the start of every session. Build ONLY the current layer (section 4). Never start the next layer until Daxton
confirms the current one works.

## 1. What it is
A local Mac app. I upload a downloaded viral Reel. The app copies the Reel's edit format
completely and gives me a **blank template**: every slot from the original, with its
exact timing, layout, text, zoom, and transition, but empty so I can drop in my own clips.
As I fill the slots, I see my new Reel build up live next to the original.

It's for my own travel Instagram page and for client videos for small travel and
hospitality businesses, equally.

## 2. Hard rules (non-negotiable)
- **No AI or API usage when it runs.** Claude only writes the code. Running it uses local
  libraries only (ffmpeg, PySceneDetect, librosa, OpenCV, local OCR, and later local
  Whisper for captions). It works offline and costs nothing per video.
- **Everything stays on my Mac.** No uploads, publishing, or telemetry.
- **Security:** every third-party package must be well known, version-pinned, and
  reviewed before it's installed. No `curl | sh` installs. List new dependencies and why
  before adding them.
- Reference Reels come in as downloaded files I provide, with no Instagram scraping. The
  app copies the structure of an edit, never someone else's footage, into my output.
- Output is silent, or has a beat-guide track for preview only, except for the brand end card audio (see 3b). I add music in Instagram.

## 3. The main screen: comparison page
A local web app that opens in my browser.
- **Left side:** the Reel I uploaded, playing, with its timeline underneath showing every
  slot (clip boundaries, text blocks, zooms, transitions).
- **Right side:** the blank template with the same timeline. Each empty slot shows:
  - **PHOTO or VIDEO**: what the original used there, so I know what to drop in
  - its length (for example 1.4 s), and for video, the minimum clip length needed
  - layout: full screen, or a smaller cropped clip over another
  - text: the original wording as an editable placeholder, in the same place, size,
    style, and on-screen timing
  - zoom or motion on that slot, and the transition into the next slot
- I drag my photos and clips into slots. The right-side preview updates as I add them,
  so I can watch my Reel take shape and compare it with the original side by side.
  Playback is synced: hitting play runs both together.
- For each video slot I can pick which part of my clip to use (trim or in-point).
- **Render** button: exports 1080x1920 MP4 plus a cover JPG to an output folder.
- Save the copied format as a named template (for example "sunset reveal") to reuse later.


## 3b. Brand end card (every Reel)
A fixed **2-second end slot** gets added after the copied format, on every Reel.
- Upload a brand logo or picture (PNG or JPG; transparent PNG supported), shown full screen
  or centered on a brand-color background, with a subtle zoom or fade in.
- Upload a short audio file (MP3, WAV, or M4A), like a sound logo, jingle, or tagline, that plays
  only during those 2 seconds, trimmed or faded to fit. This is the one place the output
  has audio.
- Brand kits are saved per client (logo, color, audio), so I pick a client and the end card
  fills in automatically. The end card can be turned off for my own page.
- Shown as its own slot on the right-side template and in the live preview.
- Build it in Phase 1 (simple version: image + audio), then improve the styling later.

## 4. Build layers (one at a time, each gated)
Each layer is a separate section of the build. Claude builds **only the current layer**.
Rules for every layer:
- Lives in its own module (for example `layers/timing.py`) and adds its own section to the
  template JSON. Earlier layers aren't rewritten, only extended.
- Ships with a test: run it on the same 3 to 5 reference Reels in `test_reels/` and compare
  against the real Reel (numbers plus a side-by-side check).
- **Gate:** Daxton tries it on real Reels and checks the "Works when" list. Only after he
  says it works does Claude tag it in git (for example `layer-1-done`) and move on.
  If it doesn't work, fix it before moving on.
- Each layer can be turned on or off in the app, so a broken later layer never breaks
  earlier ones.

**Layer 1 (MVP): cut timestamps on a basic timeline. ONE simple thing only.**
Upload a Reel. The app detects every point where one clip flips to the next and shows:
- a very basic, editing-software-style horizontal timeline of the Reel, with each clip as a
  block and a marker at every cut,
- the exact time of every cut to 1/100 of a second (for example 0.83, 1.33, 2.53), plus each
  clip's length, as a list next to the timeline,
- the video player above it, so clicking a cut jumps to that moment.
Nothing else in this layer: no slots, drop-in clips, end card, beat markers, or render. Those
move to later layers (side-by-side template, drop-in clips, brand end card, beat markers,
and render become Layer 1b, right after this works).
*Works when:* on `test_reels/Story_RiversAndRoads.mp4` (1080x1920, 30 fps, 24.30 s), every
real cut is found, there are no false cuts, and each time is within 1 frame (0.03 s) of the
true cut when Daxton scrubs through it.

**Layer 1b: template and render.** Side-by-side page with empty slots matching the cut
lengths exactly, drop-in clips, live preview, the 2-second brand end card, beat markers and
the song start, and render. Because the slots are the same lengths, the song lines up when
added in Instagram at the same start point.

**Layer 2: hook pattern.** Break down the first 1 to 3 seconds: how many cuts, text-first
or visual-first, a question or bold statement, a before-and-after, or a fast zoom. Label it in
the template and give me tips for filling that slot.
*Works when:* the hook labels match what I see on 5 Reels.

**Layer 3: loop point.** Detect whether the end flows back into the start (a matching
first and last frame, a sentence that wraps around, or matching motion), and build my version
so it loops the same way, with the brand end card handled so it doesn't break the loop.
*Works when:* looping Reels are flagged correctly, and my render loops smoothly.

**Layer 4: photo or video.** Label each slot PHOTO or VIDEO. Warn me about the wrong
type or a too-short clip.
**Layer 4 add-on: carousel posts (swipe-left photo posts).** Copy Instagram carousels, the
posts where you swipe left to see the next picture. Upload screenshots or the downloaded
slides of a carousel. The app reads the text on each slide (local OCR), copies its wording,
position, size, and style as editable placeholders, and makes a blank template with the same
number of slides and the same aspect ratio (4:5 or 1:1). I drop in my photos, edit the text,
and export numbered JPGs/PNGs ready to post as a carousel.
*Works when:* on 3 test carousels, the slide count, text placement, and wording match the
original, and the exported slides post correctly as a carousel.

**Layer 5: on-screen text.** Wording, position, size, color, style, and timing, as editable
placeholders.

**Layer 6: voiceover sections.** Detect where someone is talking and mark those slots
"record voiceover here" with the length. Let me upload or record my own voiceover.

**Layer 7: cover frame.** Pick the best cover frame from my render every time (sharp,
well lit, has a face or clear subject, readable text, nothing cut off), and suggest the top 3
for me to choose from.

**Layer 8: sound effect markers.** Detect where sound effects hit (whooshes, booms,
clicks, risers) and what type each one is. Fill each one from a built-in library of free,
royalty-free sound effects (CC0). Later and optional: pull the exact sound effect out of
the reference with a local audio separator, for personal use only.

**Layer 9: zoom and motion.** Punch-ins, slow zooms, pans, and shake.

**Layer 10: layouts.** A clip over a clip, split screens, and picture-in-picture.

**Layer 11: transitions.** Cut, crossfade, whip, zoom, flash, and glitch.

**Layer 12: color grade and overlays.** Match brightness, contrast, color tone, grain,
light leaks, and vignettes.

**Layer 13: text animation.** Pop, typewriter, slide, word-by-word highlights, outlines,
and boxes.

**Later list:** speed and slow-mo ramps, Instagram safe-zone warnings, auto captions
from my voice (local Whisper), reposition or crop handle for horizontal clips, graphic
stickers, and export to OpenCut or CapCut.

## 5. Output
- 1080x1920, matching the reference's frame rate (usually 30 fps), H.264 MP4 at an
  Instagram-safe bitrate
- Cover JPG
- Template JSON saved to the template library

## 6. Tech guidance (Claude may propose better options with reasons)
Python backend, using ffmpeg for all rendering, PySceneDetect for cuts, OpenCV for
photo/video detection, zoom, and layout detection, and RapidOCR for text. Simple local web UI
(FastAPI plus a lightweight front end, or Streamlit if the side-by-side preview works well
in it). A single template JSON is the source of truth for every slot.

## 7. Timeline and budget
Aim for Layers 1 to 3 working by **Nov 3, 2026**, using the $100 Claude Code credit, which expires
Nov 5. Later layers come next as time and credit allow. Keep each session focused on
one layer, with tests and a short SESSION_LOG.md entry at the end.

## 8. Open questions
- Where finished videos save (default: ~/Movies/Reels)
- Whether to render 1 version or 2 to 3 variations per template
