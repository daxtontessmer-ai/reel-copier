# Reel Format Copier, Layer 6: voiceover sections

Layer 6 finds where someone is **talking** in a reference Reel, as opposed to music (sung vocals
included), ambience or sound effects. Each stretch of talking becomes a **voiceover section**:

- its start, end and length
- which slots it covers. Each of those slots is marked **"record voiceover here: 2.0 s of this 2.0 s slot (VO1)"**
- a confidence, and whether it sits over music

You can then **upload or record your own voiceover** for each section. Your take starts at the
section start (the silence before you speak is skipped automatically). It plays in the live preview
and is mixed into the render.

Everything runs locally with the Python 3 standard library plus `ffmpeg`/`ffprobe`. There are no
pip installs, no network calls and no speech recognition model.

How the earlier layers are reused:

- **Layer 1** (`../phase-01-layer1-cuts`) runs read-only as a subprocess.
- **Layers 1b–5** are **verbatim copies** of phase-06: `reelcopier1b.py` … `reelcopier5.py`, every
  `layers/*.py` except the new `voiceover.py`, and `web/carousel.html`. A test checks they're
  byte-identical.
- `web/index.html` is the Layer 5 page plus the Layer 6 additions.
- `tests/test_layer5.py` is phase-06's test with one line changed: the page header now says
  "Layer 6".

## Files

| Path | What |
|---|---|
| `reelcopier6.py` | Layer 6 CLI and web server (wraps Layer 5; any earlier command passes through unchanged) |
| `layers/voiceover.py` | detection, sections, slot marks, takes, edits, checks, render mix |
| `web/index.html` | comparison page with a **Voiceover layer** toggle, 🎙 bars on both timelines, a "talking" badge on the original, slot marks, and a card per section with **Record** / **upload take** |
| `tests/speech_synth.py` | small formant speech synthesizer (test ground truth; there's no recorded speech or TTS here) |
| `tests/fixtures.py` | Layer 5 fixtures, plus reels with talking at known times, and takes |
| `tests/test_layer6.py` | Layer 6 tests |
| `make_demo.py` | builds the demo in `outputs/` (~1–2 min) |

## How detection works

1. ffmpeg decodes the audio at 16 kHz into three bands:
   - the **speech band** (250–3500 Hz) of the mid signal (L+R)
   - the same band of the side signal (L−R)
   - a 180–1000 Hz pitch band
2. **Per 10 ms:** loudness of mid and side. **Per 20 ms:** pitch and periodicity (autocorrelation,
   60–400 Hz).
3. **Per 1 s window, every 0.1 s**, seven cues of talking go into one weighted score:

   | Cue | What it measures |
   |---|---|
   | syllable peaks | loudness peaks ≥ 4 dB above the dips on either side |
   | loudness range | gaps between syllables and words |
   | modulation | share of the loudness envelope's modulation at 3–8 Hz |
   | voiced share | how much of the window is voiced |
   | short voiced runs | spoken vowels are short; sung notes are long |
   | centre-panning | stereo tracks only: a voiceover sits mono in the middle, music is usually wide |
   | pitch glide | how much the pitch moves inside voiced runs |

   The weights are plain constants. They were fitted offline (see NOTES.md); nothing is learned at
   run time.
4. **Sections.** A section needs a stretch of windows whose smoothed score reaches 0.6, stays above
   0.3, lasts at least 0.6 s and averages at least 1.2. Pauses shorter than 1 s stay inside a
   section. Sections shorter than 0.8 s are dropped.
5. **Edges.** An edge is where the smoothed score crosses 1.0, which is about ±0.3 s over music.
   Mono tracks without a wide music bed are then snapped to the first and last syllable at 10 ms.

## Your takes

**On the page (`serve`).** Each section card has three controls:

- **● Record.** The browser asks for the microphone. The page then plays your Reel from 1 s before
  the section, records while it plays, and stops 0.3 s after the section ends.
  - Watch the 🎙 badge and the playhead to talk to the picture.
  - Safari records m4a; Chrome records webm/opus. Both are fine.
- **upload take…** for any audio file: m4a, mp3, wav, webm, ogg, and so on.
- **offset** and **gain**.

The server measures each take: its length, and where the talking in it starts and ends. Your take
then plays in the live preview at the right moment. Warnings show when your talking is longer than
the section (it would be cut with a fade) or much shorter.

**In the render.** Takes are placed at `section start + offset`:

- The leading silence is skipped.
- Each take is cut 0.25 s after its section ends, with a 20 ms fade-in and a 120 ms fade-out.
- Takes are mixed over the render's own audio (end-card sound or beat guide). The video stream is
  copied, not re-encoded.

> Spec §2 says the output is silent apart from the end card. Your own voiceover is the exception
> this layer asks for. `--no-voiceover`, or the **Voiceover layer** checkbox, renders without it.

## CLI

Run these from this folder:

```sh
python3 reelcopier6.py voice ../test_reels/Story_RiversAndRoads.mp4      # list the talking sections
python3 reelcopier6.py template reel.mp4 -o tpl.json                     # L5 template + voiceover
python3 reelcopier6.py add tpl.json                                      # (re)analyse an existing template
python3 reelcopier6.py vo-take tpl.json 1 ~/Desktop/vo1.m4a [--offset 0.2] [--gain -3] [--trim-in auto|S]
python3 reelcopier6.py vo-clear tpl.json 1
python3 reelcopier6.py vo-edit tpl.json 2 --start 8.9 --end 13.4
python3 reelcopier6.py vo-add tpl.json --start 17 --end 19.5              # a section the detector missed
python3 reelcopier6.py vo-remove tpl.json 3                               # not actually talking
python3 reelcopier6.py vo-check tpl.json
python3 reelcopier6.py render tpl.json -o out.mp4 [--no-voiceover] [Layer 5/4 render options]
python3 reelcopier6.py serve --open             # http://127.0.0.1:8771/ (local only)
python3 reelcopier6.py snapshot tpl.json page.html
```

## Tests

```sh
python3 -m unittest discover -s tests -v        # Layer 5 + Layer 6 tests, ~5 min
```

**Ground truth.** The tests use synthetic talking from `tests/speech_synth.py`, mixed at known times
over the reference reel's **real song**, which has sung vocals. A male voice at 1.5–5.5 s and a
female voice at 9.0–13.5 s go over the reel's first 16 s.

| Test | What it checks |
|---|---|
| talking 8 dB over the song | both sections found, edges within 0.35 s, marked as over music |
| talking alone (room tone) | both sections, edges within 0.10 s, high confidence |
| talking only 4 dB over the song | both sections, each covering more than half the truth |
| **the real reference reel** | a song with singing and nobody talking: **no sections** |
| no audio track | handled, with a clear summary |
| slot marks | slots 1–3 and 5–7 marked, with seconds per slot that add up to the section lengths |
| take analysis | 0.6 s of silence before you talk is detected and skipped |
| edits and checks | validation errors, add/remove, "no take yet", "your talking gets cut" |
| CLI round trip | template → `vo-take` ×2 → render → Layer 6 on the render finds talking where the takes went (within 0.12 s, offset honoured); `--no-voiceover`; snapshot |
| server | page has the layer; a webm "browser recording" uploads and is measured; bad edits, unknown take names and path tricks get 400; render with an edited take and a removed section; save keeps it |
| vendored files | byte-identical to phase-06 |

## Demo (`python3 make_demo.py`)

- **Real reel (`Story_RiversAndRoads.mp4`):** "no talking found (music/sound only)". The song's sung
  parts reach a window score of 2.1, but no stretch of them averages the 1.2 a section needs.
- **Voiceover reel (`outputs/demo_vo_reel.mp4`, talking 8 dB over the song):**

  | | Truth | Detected | Slots |
  |---|---|---|---|
  | VO1 | 1.50–5.50 s | 1.40–5.82 s, high confidence, over music | 1, 2, 3 |
  | VO2 | 9.00–13.50 s | 8.80–13.60 s, high confidence, over music | (4 by 0.2 s), 5, 6, 7 |

- **My takes:** two synthetic recordings with 0.8 s and 0.4 s of silence before the talking. They're
  detected at 0.81 s and 0.41 s and skipped.
- **The render:** `outputs/vo_render.mp4` is 540 frames, 18.0 s (16 s plus the 2 s end card), with 2
  takes mixed in. Layer 6 run on the render finds talking at **1.43 s** and **8.83 s**, where the
  sections start (1.40 s and 8.80 s).
- **The page:** `outputs/vo_snapshot.html`, and its screenshot `outputs/page_screenshot.png` at
  2.5 s.

## Works when (for Daxton to check)

*Spec, Layer 6: "Detect where someone is talking and mark those slots 'record voiceover here' with
the length. Let me upload or record my own voiceover."*

Run `python3 reelcopier6.py serve --open` with 3–5 real Reels: some with voiceover over music, one
talking-head, and one music-only (with singing).

| Check | Reel 1 | Reel 2 | Reel 3 |
|---|---|---|---|
| Every stretch of talking gets a 🎙 VO bar, and nothing else does (singing, drums, crowd noise) | | | |
| Each section's start/end matches when the talking starts/stops (tick "original sound" and scrub; ±0.3 s over music) | | | |
| The slots under it say "record voiceover here" with the right seconds | | | |
| ● Record (Safari): mic prompt, the Reel plays from 1 s before, it stops at the section end, and your take plays back in the preview at the right moment | | | |
| Upload a take: same | | | |
| Render: your voice in the MP4 at the right times, cut cleanly at section ends | | | |

## Limitations (honest list)

- **Tested on synthetic speech plus one real narration.**
  - The tests use a formant synthesizer, because this machine has no recorded speech and no TTS.
  - The weights were fitted on that synthetic speech and checked on one real narration (your Group
    Project Video's audio). Trained on synthetic speech only, the score caught that narration's
    windows 77 % of the time on its own, 97 % with the song 10 dB under it, and 88 % at 4 dB under.
    That's a single speaker, so **please try real Reels before the gate.**
- **Music that is only a little quieter than the talking** (4 dB or less) gives shorter sections or
  splits them at pauses. Talking *under* louder music is often missed.
- **False sections:**
  - The real song gave none.
  - Of 100 s of mixed sound effects, a conga solo and a bird recording became sections. They have
    syllable-like pitched bursts.
  - Expect the same from some percussion-heavy tracks and from animals.
  - Remove false ones with `vo-remove` or on the page.
- **Rap or spoken-word music** will likely count as talking.
- **Edges over stereo music** are about ±0.3 s; on talking without music, about ±0.1 s.
  - Over **mono** music, centre-panning can't help, so detection relies on the other cues.
- **The word estimate undercounts**, especially over music. Treat it as "at least".
- **The original's voice isn't removed.** You record a new voiceover for your render; the
  reference's audio is never used in the output.
- **Recording is untested in a real browser here.**
  - The page's recording code (MediaRecorder) parses, but has never actually recorded.
  - The server side was tested with a webm/opus file like Chrome's.
  - Safari's m4a uploads are accepted but untested. Please click through it on the Mac.
- **Speed:** about 2 s per 24 s of audio. It's cached per reel on the server.
