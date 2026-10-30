# Layer 6 notes (voiceover sections)

## Status (2026-10-29)

**Done:**

- detection (`layers/voiceover.py`)
- sections and slot marks
- takes: auto trim of the leading silence, offset, gain
- edits and checks
- the render mix pass
- CLI (`reelcopier6.py`)
- server: `voice` uploads, `/api/voiceover/take`, render/save with edits
- the page: toggle, VO bars, talking badge, slot marks, cards, Record/upload, live preview, original-sound toggle
- tests, demo, README

**Not committed:** the resumed session said "no git".

## Run

- **Tests:** `python3 -m unittest discover -s tests` runs Layer 5 + Layer 6.
- **Demo:** `python3 make_demo.py` writes `outputs/`, which is gitignored.

## How the weights were fitted

The data and scripts were in /tmp, not kept. Here's how to redo it:

- **Positives:**
  - synthetic speech (`tests/speech_synth.py`, male and female)
  - 30 s of real narration from `/workspace/video/Group Project Video.mp4` (40–70 s; Daxton's own
    file, read locally only, nothing copied into the repo)
  - each clean, and mixed over the reference song at +10 / +4 / 0 dB
- **Negatives:**
  - the reference song (sung vocals)
  - ~100 s of LibreOffice gallery sounds: applause, animals, congas, nature, explosions…
- **Labels:** 1 s windows labelled from the clean voice track's energy.
- **Model:** class-balanced logistic regression on 7 features, folded into unscaled `W`/`BIAS`.

**Held-out check** (trained on synthetic speech only):

| Case | Windows caught |
|---|---|
| real narration, clean | 77 % |
| with the song at +10 dB | 97 % |
| with the song at +4 dB | 88 % |
| with the song at 0 dB | 69 % |

False-positive windows ran 10–14 % on the song and 6–9 % on the sound effects. The section rules
(mean score ≥ 1.2, fragments ≥ 0.6 s) take the song to **0 sections**. The sound effects keep 2
false sections: congas and birds.

## Decisions and why

- **No ML runtime, no Whisper.** The spec says local Whisper is for captions later, and it would be a
  new dependency. Classic cues plus fixed weights are enough to find *where* talking is, which is all
  this layer needs.
- **Centre-panning cue.** It's the strongest cue over stereo music (AUC 0.98 at +10 dB). The track's
  baseline is its least-centred quarter. Mono tracks get 0 for this cue.
- **Edges come from the score crossing, not the loudness.** Over music, the loudness refinement got
  pulled 0.4 s early by the song's own onsets, so it's only used on mono tracks, where it's
  syllable-exact.
- **Weak fragments can't join a section.** Without that rule, a 0.5 s sung bit after a voiceover
  stretched VO1 by 1.5 s.
- **The render always mixes over a real base track.** That's either the render's own audio or
  `anullsrc` of the video's length. Delayed takes mixed alone produced a broken audio stream (garbage
  start_time, ~0 samples).
- **Page state uses `var` and function declarations.** The page's `init()` runs before the Layer 6
  script part, so `let`/`const` were still in the temporal dead zone. That bug was caught by the
  headless screenshot.

## Open items for Daxton / next session

- Try 3–5 real Reels (README *Works when*). Please include a voiceover-over-music Reel, a
  talking-head Reel, and a song with rap or spoken parts.
- Click **● Record** in Safari on the Mac. The recording itself is untested in a real browser.
- If false sections are common on real music, raise `MIN_MEAN` (1.2) or `ENTER` (0.6) in
  `layers/voiceover.py`.
- Possible later improvement: refit `W` on Daxton's real Reels, using his own corrections
  (`vo-remove` / `vo-add`) as labels.
