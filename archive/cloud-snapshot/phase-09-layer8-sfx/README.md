# Reel Format Copier, Layer 8: sound effect markers

Layer 8 finds **where sound effects hit** in a reference Reel and **what type** each one is:

- 〰 **whoosh**
- 💥 **boom**
- • **click**
- ↗ **riser**

Each one is marked on both timelines and **filled from a built-in library of CC0 sound effects**. Your
render gets those sounds mixed in at the same moments. You can change any effect's sound, type, time
or loudness, use your own sound file, remove it, or add one the detector missed.

Everything runs locally with the Python 3 standard library plus `ffmpeg`/`ffprobe`. There are no pip
installs, no network calls and no audio model (see Limitations). The spec's "later and optional"
part (pulling the exact effect out of the reference with an audio separator) is **not** built.

How the earlier layers are reused:

- **Layers 1b–7** are **verbatim copies** of phase-08:
  - `reelcopier1b.py` … `reelcopier7.py`
  - every `layers/*.py` except the new `sfx.py` and `sfx_library.py`
  - `web/carousel.html`
  - the earlier tests and fixtures

  A test checks that they're byte-identical.
- `reelcopier8.py` wraps Layer 7. Every earlier command passes through unchanged.
- `web/index.html` is the Layer 7 page plus the Layer 8 parts, with snapshot hints that now say
  `reelcopier8.py`.

## Files

| Path | What |
|---|---|
| `reelcopier8.py` | Layer 8 CLI and web server (port 8773) |
| `layers/sfx.py` | detection, typing, edits, placement and the ffmpeg mix |
| `layers/sfx_library.py` | the built-in library: 13 sounds synthesised by code, CC0 |
| `sfx_library/` | the generated WAVs, `library.json` (type, length, anchor) and `LICENSE.txt` (CC0 1.0) |
| `web/index.html` | the page, with an **SFX layer** toggle, effect markers on both timelines, a **Sound effects** panel and a live preview |
| `tests/sfx_fixtures.py` | ffmpeg-made effects at known times over a synthetic song, the real song, or silence |
| `tests/test_layer8.py` | Layer 8 tests (25) |
| `make_demo.py` | builds `outputs/` (~2 min) |

## How it works

1. **Decode.** ffmpeg decodes the audio at 24 kHz into five bands: sub < 150 Hz, low 150–500, mid
   500–2k, high 2k–6k and air > 6k. The loudness of each band is measured every 10 ms.
2. **Bed.** Per band, the **bed** is the rolling median over ±1.5 s, which is the music under
   everything. Effects are measured as **excess over the bed**. This is done separately for
   - the **low group** (sub + low), where booms live
   - the **high group** (mid + high + air), where whooshes, clicks and risers live

   That way a kick drum can't swallow a whoosh.
3. **Candidates.** A candidate is wherever a group's power jumps ≥ 5 dB over its bed. It is split
   where a sharp new onset lands on a decaying tail.
4. **Type rules:**
   - **riser:** climbs steadily (100 ms average, correlation ≥ 0.75) for ≥ 0.5 s, by ≥ 6 dB, to
     ≥ 8 dB over the bed. It then stops hard, with an 8 dB cliff within 30 ms while still within
     3 dB of its peak. The cliff is the riser's end.
   - **boom:** ≥ 50 % of its low energy is below 150 Hz. It reaches its sub peak within 60 ms, is
     ≥ 12 dB over the bed and rings ≥ 0.25 s.
   - **click:** a core ≤ 60 ms (the time within 10 dB of its peak) and ≥ 8 dB over the bed. It
     covers mid, high and air (or is ≥ 12 dB in both high and air).
   - **whoosh:** 0.15–1.6 s long, swelling in (≥ 50 ms to its peak) and **noise-like**. A small FFT
     of what the event adds over the 0.4 s before it decides that: a strum or sung note puts its
     energy in sharp harmonic peaks, a whoosh doesn't.
5. **Music filters.**
   - **Drum pattern:** a boom or click with 3+ look-alikes on a regular rhythm is the song's drum.
   - **Level change:** a rise that stays loud afterwards means the music started or got louder.
   - **Boom attack:** a click or whoosh starting with a boom is the boom's own attack.

   Every rejected sound is listed with its reason (`sfx --rejected`).
6. **Fill.** Each hit gets the library sound of its type with the nearest length and brightness.
   Each sound has an **anchor**, which is lined up with the hit:
   - a whoosh's loudest point
   - a boom's or click's onset
   - a riser's end

   That is also what "hits at" means everywhere.
7. **Render.** After Layer 7's render, the sounds are mixed over the render's own audio (end card
   audio and voiceover takes stay). The mix uses `adelay` + `amix` + a limiter, and the video stream
   is copied. Effects are only placed inside the copied format, never on the end card. A riser
   never starts before its climb does.

**Template JSON.** Layer 8 adds a `sfx` section with:

- `hits[]`: type, start, peak, end, slot, nearest cut, confidence, band balance and the chosen `sound`
- `rejected[]`, with reasons
- `counts` and `summary`

The render's `_result.json` gets `sfx_placed` and `sfx_layer`.

**Note on the spec's audio rule.** Section 2 says output is silent except the end card. Layer 8's
own spec entry asks to fill the effects, so renders now carry them. Use `--no-sfx`, `sfx-off` or the
page toggle for a silent render.

## The library (CC0)

There are 13 sounds:

- whoosh: soft, fast, air, deep
- boom: deep, punch, thud
- click: tick, pop, shutter
- riser: noise, tone, short

They are made by `layers/sfx_library.py` from filtered noise, swept sines and envelopes with fixed
seeds, so they're byte-reproducible. No recording or download went into them, so they're dedicated
to the public domain (`sfx_library/LICENSE.txt`). They're free for your page and for client work.
`sfx-library --build` rewrites them.

## CLI

Run these from this folder:

```sh
python3 reelcopier8.py sfx reel.mp4 [--rejected] [--json] [-o sfx.json]   # detect only
python3 reelcopier8.py sfx-library                                       # list the CC0 sounds
python3 reelcopier8.py template reel.mp4 -o tpl.json                     # Layers 1b-7 + `sfx`
python3 reelcopier8.py sfx-set tpl.json 2 --sound boom_deep --gain -3    # or --file my.wav, --type, --at, --auto
python3 reelcopier8.py sfx-add tpl.json --type whoosh --at 4.5           # one the detector missed
python3 reelcopier8.py sfx-remove tpl.json 3
python3 reelcopier8.py sfx-off tpl.json      # / sfx-on
python3 reelcopier8.py render tpl.json -o out.mp4 [--no-sfx] [Layer 7/6/5/4/3 render options]
python3 reelcopier8.py show tpl.json
python3 reelcopier8.py serve --open          # http://127.0.0.1:8773/ (local only)
python3 reelcopier8.py snapshot tpl.json page.html
```

On the page, each effect card has:

- type
- "hits at"
- library sound, with a ▶ button to listen
- gain
- **your file…**
- **remove**

**+ add** puts a new effect at the playhead. Play both plays the chosen sounds in sync with your
preview. Effect markers on the timelines jump to each hit.

## Tests

```sh
python3 -m unittest discover -s tests          # all layers (5, 6, 7, 8), ~10 min
python3 -m unittest tests.test_layer8          # Layer 8 only, ~2.5 min
```

**Ground truth.** Five ffmpeg-made effects are placed on the reel's cuts:

- whoosh at 4.50 s
- boom at 7.00 s
- click at 8.20 s
- riser ending at 11.50 s
- whoosh at 13.00 s

They're laid over three backgrounds:

- **(a)** a synthetic song: kick and strum on every beat, off-beat hats, a vibrato melody
- **(b)** the reference reel's own folk song
- **(c)** silence

None of them is a library sound.

| Test | What it checks |
|---|---|
| detection | All 5 found with the right type on (a) at 0 dB and +6 dB, on (b) at +6 dB, and on (c). Times are within 0.03 s (boom, click), 0.05 s (riser end) and 0.15 s (whoosh peak). Each is filled with a library sound of its type. |
| no false hits | the synthetic song alone (kicks, strums, melody all rejected with reasons), the real reel, a video with no audio track |
| music pattern | six identical booms on a 1 s grid are a drum (rejected); two booms are effects |
| slots | slot and on-cut for every hit; a riser belongs to the slot it leads out of |
| library | 13 sounds, all 4 types, CC0 licence file, WAV format, anchors, byte-reproducible. Each sound alone is detected as its own type. Matching by length and brightness. |
| edits | type, time (anchor), sound, gain, add, remove, page edits; bad values rejected |
| placement | every sound's anchor lands on its hit; risers never start before their climb; nothing past the format |
| CLI | template → fill → render. **Re-detecting on the render finds the same 5 types at the same times.** Also: `--no-sfx`, `sfx-off`, edit commands (own file too), `--rejected`, `sfx-library`, snapshot with library URLs, pass-through. |
| server | page, `/api/sfx/library`, the WAVs served. A render with page edits (remove, new sound, uploaded file, new effect at 2.4 s) is re-detected. Layer off gives none. Bad edits and path tricks get 400. |
| vendored | byte-identical to phase-08 |

## Demo (`python3 make_demo.py`)

**1. The real reel: `Story_RiversAndRoads.mp4`**

- Result: **no sound effects found** (`outputs/sfx_result.json`).
- 46 candidate sounds were checked and all were rejected as music:
  - tonal strums and sung notes
  - low notes at 150–500 Hz
  - "the music gets louder" level changes
  - shaker/pick ticks too narrow to be clicks
- That matches the footage: the reel's audio is a folk song only (Layer 6 also found no talking).
- `outputs/rivers_render.mp4`: 1080x1920, 789 frames, 26.30 s, 0 effects mixed in.

**2. The same reel's footage and song with the 5 known effects (+6 dB), `outputs/fx_reel.mp4`**

| Truth | Found | Error | Filled with |
|---|---|---|---|
| whoosh 4.50 s | whoosh 4.36 s | −0.14 s | Air swish |
| boom 7.00 s | boom 7.00 s | 0.00 | Punch hit |
| click 8.20 s | click 8.20 s | 0.00 | Tick |
| riser → 11.50 s | **missed** | | |
| whoosh 13.00 s | whoosh 13.05 s | +0.05 s | Fast whoosh |

- No false hits.
- The riser is missed in this AAC-encoded version: under the song it climbs only 4.6 dB, below the
  6 dB rule. The uncompressed WAV version of the same mix passes in the tests.
- `outputs/fx_render.mp4` (1080x1920, 18.0 s) has 4 library sounds mixed in. Detecting again on the
  render finds whoosh 4.38, boom 6.99, click 8.19 and whoosh 13.06, so they sit where the original's
  effects were.

Other files:

- `outputs/sfx_snapshot.html` and `outputs/page_screenshot.png`: the page
- `outputs/demo_summary.json`: all the numbers

## Limitations (honest)

- **No audio model or source separation.** Types come from fixed rules on loudness, band balance,
  envelope and a noisiness measure. Effects outside the four types (dings, swipes with pitch,
  record scratches, camera-shutter samples with tone, vocal "pops") are typed by whichever rule
  they resemble, or missed.
- **Effects must sit on top of the music.** They're found reliably when mixed at about the music's
  level or louder (+6 dB in the real-song test). Quieter ones, or ones hidden under a loud drop, are
  missed. At −6 dB under the synthetic song, the click was missed.
- **Risers under dense music are the weakest type.** The quiet start is buried, so the climb looks
  short, and the demo misses one. The start time of every riser is approximate (the end is exact).
- **Music that behaves like an effect can be flagged.** A cymbal swell or reverse cymbal looks like a
  whoosh. A sub-bass drop at a chorus looks like a boom. A noisy build-up that stops dead looks like a
  riser. Hits with confidence < 0.5 get an "is this music?" note.
- **The drum-pattern filter cuts both ways.** It removes booms and clicks that repeat 4+ times on a
  regular grid. So an editor's click on *every* beat-synced cut is also removed (add it back with
  `sfx-add` or **+ add**). Whooshes and risers are never filtered this way, so whooshes on every
  transition are kept.
- **A strong sound effect can confuse earlier layers.** On the demo reel, Layer 6 marked the
  synthetic riser as 0.8 s of "voiceover".
- **The library is synthetic.** Its sounds are clean and generic, not "Hollywood" samples. You can
  use your own file per effect (`--file` / **your file…**), but this code doesn't check its licence.
- Not tested in a real browser. The page was checked as a headless-Chrome snapshot, so the ▶ preview
  and live sync are unverified on Safari.

## Works when (for Daxton to check)

The spec gives no "Works when" for Layer 8. Here is a proposal. Please confirm or change it.

*Works when:* on 3–5 real Reels that use sound effects (include one with whooshes on transitions,
one with a boom or impact on a title, and one with a riser into a drop), plus one music-only Reel:

- [ ] Every effect you can hear is marked: at most 1 missed per Reel.
- [ ] Each marker is at the right moment: the timeline jump lands on it within about 0.1 s.
- [ ] Each marker has the right type: whoosh, boom, click or riser.
- [ ] No more than 1 marker per Reel is really part of the music. On the music-only Reel there are none.
- [ ] In your render (`serve --open`, Render), every effect plays at the same moment as in the
      original, with a library sound of the same kind.
- [ ] Changing the sound, gain or time, or removing or adding an effect on the page, changes the
      render.
- [ ] Turning the **SFX layer** off renders without effects, and everything else still works.

On `Story_RiversAndRoads.mp4` there should be **no** markers, since it's a song with no effects.
Please confirm you hear none.
