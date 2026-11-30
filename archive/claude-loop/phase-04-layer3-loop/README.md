# Reel Format Copier, Layer 3: loop point

Layer 3 checks whether a reference Reel's **end flows back into its start**, so that Instagram's
auto-replay feels seamless. It then **builds your render so it loops the same way**, with the 2 s
brand end card placed so it doesn't break the loop.

It looks for the three kinds of loop the spec names:

| Kind | How it's measured (ffmpeg + Python stdlib only) |
|---|---|
| **frame match** | The last frame is compared with the first frame. The comparison is motion-compensated: it does a pan/tilt shift search and then takes the mean luma difference. The result is measured against the reel's own ordinary frame-to-frame step and against its real hard cuts (from Layer 1). It's a loop when the seam is ≤ 3× an ordinary step, < 0.5× a hard cut, and the structure still correlates (≥ 0.75). |
| **motion match** | The camera speed and direction at the end are compared with those at the start: global shift over the last and first 8 frames, in frame widths per second. It matches if both ends move ≥ 0.25 frame widths/s, the direction agrees (cos ≥ 0.8) and the speeds are within 2× of each other. |
| **sentence wrap (audio)** | *Heuristic only, since there's no speech recognition here.* It checks that the sound is still running at both ends (no fade-out or silence), that it sounds the same across the seam (loudness, zero-crossing rate and brightness of 400 ms blocks, compared with the track's normal block-to-block change), and that it has a speech-like 2–8 Hz syllable rhythm. Audio alone can only give **possible loop**, never **loops**. |

There's also a weak **match cut (same scene)** check: same colours and framing, but not frame-exact.
It gives **possible loop**.

The result is a verdict: **loops**, **possible loop** or **no loop**. You also get the loop types,
all the numbers, thumbnails of the last and first frame, a **render plan**, and tips. It's all stored
as a new `loop` section in the template JSON and shown on the comparison page. **Your call beats the
heuristic**: `assume loop` / `assume no-loop` (CLI or page) overrides the verdict, and `auto` goes
back to the detected one.

Everything runs locally with the Python 3 standard library plus `ffmpeg`/`ffprobe` (5.1+). There are
no pip installs, no network calls and no new dependencies. Earlier layers are reused, never edited:

- **Layer 1** (`../phase-01-layer1-cuts/reelcopier.py cuts --json`) runs as a read-only subprocess.
- **Layers 1b and 2** are **verbatim copies**: `reelcopier1b.py`, `reelcopier2.py`, and
  `layers/{media,template,beats,render,hook,hook_check}.py`. A test checks they're byte-identical to
  `phase-03`. Layer 3 only *extends* them: a `loop` section, a second render pass, and wrapped server
  handlers.
- `web/index.html` is the Layer 2 page plus the Loop additions. With the **Loop layer** checkbox
  off, it behaves exactly like the Layer 2 page.

## Files

| Path | What |
|---|---|
| `reelcopier3.py` | Layer 3 CLI and web server (wraps the Layer 2 / 1b server) |
| `layers/loop.py` | **loop detection**: seam, motion, audio wrap, verdict, override, render plan, tips, seam check of any MP4 |
| `layers/loop_render.py` | **loop-aware render**: Layer 1b base pass, then the loop pass (overlay card, dissolve into slot 1) |
| `layers/loop_check.py` | side-by-side seam check video (original \| my render) |
| `web/index.html` | comparison page with the **Loop** panel, timeline markers and wrap preview |
| `make_demo.py` | builds the demo in `outputs/` |
| `tests/test_loop.py` | unittest suite (synthetic ffmpeg fixtures plus the reference reel) |

## CLI

Run these from this folder:

```sh
# Loop analysis of a reel (runs Layer 1 for the cuts)
python3 reelcopier3.py loop ../test_reels/Story_RiversAndRoads.mp4
python3 reelcopier3.py loop reel.mp4 --json -o loop.json

# Full template: Layer 1b slots (+ beats, end card) + Layer 2 hook + Layer 3 loop
python3 reelcopier3.py template reel.mp4 -o tpl.json --beats --end-text "Rivers & Roads"
python3 reelcopier3.py add some_template.json          # add or refresh `loop` on an existing template
python3 reelcopier3.py assume tpl.json loop            # override: loop | no-loop | auto
python3 reelcopier3.py show tpl.json

# Fill slots as in Layer 1b. For the smoothest wrap give slot 1 an in-point >= the dissolve (0.5 s)
python3 reelcopier1b.py fill tpl.json 1 ~/Movies/opener.mov --in 0.6

# Render (MP4 + cover JPG), measure the loop seam, and say if it loops smoothly
python3 reelcopier3.py render tpl.json -o out.mp4                   # --mode auto
python3 reelcopier3.py render tpl.json -o out.mp4 --mode bridge --blend 0.5 --result out.json \
        --end-logo logo.png --end-audio chime.wav
python3 reelcopier3.py seam out.mp4                                  # SMOOTH / NOT smooth
python3 reelcopier3.py check reel.mp4 out.mp4 -o check.mp4           # watch both wraps side by side

# Comparison page
python3 reelcopier3.py serve --open           # http://127.0.0.1:8768/  (local only)
python3 reelcopier3.py snapshot tpl.json page.html
```

### Render modes: how the end card is handled

| `--mode` | Length | What happens at the wrap |
|---|---|---|
| `auto` (default) | | `overlay` if the original **loops**, otherwise `end` |
| `overlay` | reference length | The brand card (panel in the brand colour, logo, text) is laid **over the last 2 s** of the copied format instead of being an extra slot. It fades in over 0.4 s and fades out before the wrap. The end-card sound plays under it. The last `--blend` seconds dissolve into slot 1, so the original's loop seam (last slot → first slot) stays where it was. |
| `bridge` | + 2 s | The **2 s end slot is kept** (spec 3b), and its last `--blend` seconds dissolve into slot 1's opening. |
| `end` | + 2 s | Plain Layer 1b: the end card, then a hard cut back to the start (for reels that don't loop) |
| `off` | reference length | No end card; the last slot dissolves into slot 1 |

**The dissolve** (`--blend`, default 0.5 s, 0 = hard wrap) goes into slot 1's **lead-in**. If slot 1
has a video with an in-point of at least the dissolve length, the lead-in is the footage **just
before** the in-point (its pre-roll). The final frame of the render is then the frame right before
frame 0, so the wrap is one ordinary step of real motion. Without pre-roll (an empty slot, a photo,
or an in-point too small), it dissolves into a hold of the first frame, with a warning. That's still
seamless, but the motion pauses for a moment.

**The seam check**: after every render, the output's last-to-first frame difference is measured with
the same code used on the reference. `SMOOTH` means it's ≤ 2.5× an ordinary frame step. The value
without the loop pass is printed too, so you can see what the layer fixed.

## The comparison page

Layer 3 adds these things to the Layer 2 page. They can all be switched off with **Loop layer**.

- **Loop panel**:
  - the verdict, the loop types, the last and first frame side by side, and the numbers
  - a **verdict override** (as detected / it loops / it doesn't loop)
  - the **end card mode** (auto / overlay / bridge / end / off) and the **dissolve** length
  - the resulting plan and total length, and **tips for making yours loop**
- **Timelines**:
  - a cyan `↺` seam marker: `↺ loops`/`↺ no loop` on the original, `↺ loops`/`↺ hard wrap` on yours
  - a cyan gradient over the dissolve zone
  - in overlay mode, a striped band where the brand overlay sits. The end-card block disappears and
    the total drops by 2 s.
- **Live preview**:
  - over the dissolve zone, slot 1's lead-in fades in on top. It uses the pre-roll before its
    in-point, the same as the render.
  - in overlay mode, the brand panel fades in and out over the last 2 s.
  - **loop playback** wraps both players back to 0 at the end, like Instagram, so you can watch the
    seam over and over.
- **Render** sends the mode, dissolve and override. The result line shows the seam check, for
  example `mode overlay: loop seam 1.03× an ordinary frame step → loops smoothly (without the loop
  pass: 35.81×)`.
- **Save template** stores the override and the chosen plan.

### Template JSON: the `loop` section

```jsonc
"loop": {
  "version": 1, "verdict": "no loop", "loops": false, "types": [], "primary": "no loop",
  "detected": {"verdict": "no loop", "types": []}, "override": null,      // "loop" | "no-loop"
  "seam": {"time": 24.3, "diff": 65.97, "step": 3.79, "ratio": 17.42, "cut_level": 60.85, "vs_cut": 1.08,
           "structure": -0.19, "colour": 0.23, "shift": [-5, -9], "last_frame": 728, "first_frame": 0},
  "motion": {"end": {"vx": 2.40, "vy": -1.05, "speed": 2.62}, "start": {...}, "cos": -0.995, "speed_ratio": 6.26},
  "audio": {"has_audio": true, "end_active": false, "start_active": true, "continuous": false,
            "speech_like": false, "wrap": false, "ends": "fades out / silent", ...},
  "thumbs": {"last": "data:image/jpeg;base64,...", "first": "..."},
  "plan": {"mode": "end", "requested": "auto", "blend": 0.0, "loops": false, "description": "..."},
  "summary": "...", "tips": ["..."]
}
```

Renders done from the page also save a `loop_render` section next to the template: the mode, the
dissolve, the lead-in, and the seam before and after.

## Tests

```sh
python3 -m unittest discover -s tests -v      # 29 tests, ~45 s
```

The synthetic fixtures are made by ffmpeg in a temp folder. The "scene" is a blurred Mandelbrot
still; a flipped, hue-shifted copy is a second, different scene. Each one has a known answer:

| Fixture | Expected |
|---|---|
| camera moving in a full circle (frame 90 = frame 0) | **loops**, frame match (seam < 2× a step), plan `overlay` |
| pan right on A, hard cut to B panning left | **no loop**, seam > 5× a step, plan `end` |
| A and B both panning left fast | **loops**, motion match (not frame match), direction cos > 0.9 |
| A panning left, B panning right | **no loop**, cos < −0.9 |
| slideshow A, B, A | frame match (seam diff < 2) |
| speech-like rhythm running through the seam | audio wrap → **possible loop**, plan stays `end` |
| the same, faded out | end not active, no wrap |
| tone at the start, speech-like noise at the end | not continuous, no wrap |
| steady tone | not speech-like, **no loop** |

They also cover:

- **Render**:
  - `end` = plain 1b (150 frames, not smooth)
  - `bridge` (150 frames, smooth, 15-frame dissolve, and the **last frame equals the clip frame just
    before slot 1's in-point**)
  - `overlay` (90 frames: no extra slot; red brand panel visible mid-card, gone by the last frame;
    sound only under the card)
  - `off` with an empty slot 1 (hold of the first frame: last frame equals first frame)
  - short pre-roll warning, and the dissolve clamped to a short last slot
- **The reference reel**: no loop, 729 frames, seam > 10× a step and > 0.8× a real cut, audio not
  active at the end.
- **The CLI**: `template` (with Layer 1 finding the fixture cut, plus `hook` + `loop`), `loop --json -o`,
  `assume`, `show`, `render --result`, `seam`, and error exits.
- **The page**: the snapshot contains the Loop panel and is safe against `</script>` injection; the JS
  `loopMode` rules match Python's `resolve_mode` across all 40 combinations (run in node).
- **The server**, on a temp reel folder:
  - `/` and `/api/template` (with `loop`)
  - `/api/loop-assume` there and back
  - `/api/render` in bridge (150 frames, smooth), and with the Loop layer off (plain 1b)
  - `/api/save-template` keeps the override and the plan
- The vendored copies are byte-identical to phase-03.

## Demo

```sh
python3 make_demo.py          # ~80 s
```

The demo fills the reel's template like the Layer 1b demo did: 7 slots get *shifted* segments of the
reel, each taken from inside one original clip. Slot 1 starts 0.6 s early, so the dissolve has
pre-roll. Slot 11 gets a still photo, and slots 3, 5 and 7 stay empty. The logo and chime come from
the Layer 1b demo assets.

Outputs in `outputs/`:

| File | What |
|---|---|
| `loop_result.json` | **the loop analysis** (`reelcopier3.py loop -o`) |
| `rivers_template.json` | 1b template + beats + `hook` + `loop` (blank slots) |
| `rivers_filled.json` / `rivers_filled_forced_loop.json` | filled; the second has `assume loop` |
| `rivers_render.mp4` (+ `_cover.jpg`, `_result.json`) | `auto` mode → `end`, because the original doesn't loop |
| `rivers_render_bridge.mp4` (+ cover, result) | forced loop, `bridge` |
| `rivers_render_overlay.mp4` (+ cover, result) | forced loop, `overlay` |
| `loop_check.mp4` | 1080x960: the original's wrap \| the overlay render's wrap, each played twice |
| `seam_frames.jpg` | the original's last 6 frames \| first 6 frames |
| `rivers_loop_snapshot.html` | open it in a browser. It finds the reel at `../../test_reels/` by relative path. |
| `demo_summary.json` | the key numbers below |

**Result on `test_reels/Story_RiversAndRoads.mp4`: NO LOOP**

```
seam 24.30 s -> 0.00 s: difference 66.0 = 17.4x an ordinary frame step, 1.08x a hard cut;
structure -0.19, colours 0.23; camera at the end 2.62, at the start 0.42 frames/s
(direction match -0.99); audio fades out / silent.
```

That matches the frames. The reel ends on a fast pan across mountains and opens on a close-up of a
face in sunglasses. The wrap is as big a jump as the reel's real hard cuts (60.9), the camera moves
in opposite directions, and the music has faded to −50 dB by the last frame (the median is −17 dB).
So `auto` keeps the normal end card at the end.

| Render | Mode | Frames / length | Loop seam (× ordinary step) | Without loop pass |
|---|---|---|---|---|
| `rivers_render.mp4` | end (auto) | 789 / 26.30 s | 31.67 → NOT smooth (as intended: the original doesn't loop) | — |
| `rivers_render_bridge.mp4` | bridge (forced) | 789 / 26.30 s | **1.02 → SMOOTH** | 31.64 |
| `rivers_render_overlay.mp4` | overlay (forced) | 729 / 24.30 s | **1.03 → SMOOTH** | 35.81 |

## Works when (for Daxton to check)

*Spec: "looping Reels are flagged correctly, and my render loops smoothly."*

**1. Flagging.** Do this on 5 or more reference Reels, ideally 2 or 3 that loop on purpose (a
seamless match, a continuous camera move, a sentence that wraps) and 2 or 3 that don't.

- Run `python3 reelcopier3.py serve --open`, pick the reel, and look at the **Loop point** panel.
  Or run `python3 reelcopier3.py loop <reel>`.
- Tick **loop playback** and press play to watch the original wrap a few times.

| Check | Reel 1 | Reel 2 | Reel 3 | Reel 4 | Reel 5 |
|---|---|---|---|---|---|
| Verdict (loops / possible / no loop) matches what you see | | | | | |
| Loop type is right (frame match / motion match / sentence wrap) | | | | | |
| No looping reel is called "no loop", and no plain reel is called "loops" | | | | | |
| Last-frame and first-frame thumbnails are the real last and first frames | | | | | |

**2. Your render loops.** For one looping reel:

- Fill slot 1 with an in-point of about 0.6 s or more, then render with `auto`.
- Play the MP4 on loop: QuickTime **View → Loop**, or upload it as a draft.
- Run `python3 reelcopier3.py check <reel> <render> -o check.mp4` and watch the two wraps side by side.

| Check | ✓ |
|---|---|
| The CLI or page says `SMOOTH` for the render | |
| By eye, the wrap doesn't jump or flash. It feels like the original's wrap. | |
| The brand overlay (or the bridge end card) is readable, and gone or dissolved by the wrap | |
| The end-card sound plays only under the card | |
| For a reel that **doesn't** loop, `auto` gives the plain end card at the end | |

For `Story_RiversAndRoads.mp4` the expected answer is **no loop**, and that's what the demo shows. It's
the only real reel I had, so **I couldn't check a real looping reel**. The looping cases are only
proven on synthetic fixtures. Please run 2 or 3 genuinely looping Reels through it before calling
the gate.

**Open choice for you:** spec 3b says a fixed 2 s end slot goes on every Reel. For looping originals,
`auto` uses `overlay` instead: the card goes *over* the last 2 s, so the reel keeps the original's
length and its loop seam. If you'd rather keep the separate 2 s slot every time, use `--mode bridge`
(or pick it on the page). It also wraps smoothly; the card dissolves into slot 1. I can change the
default once you decide.

## Limitations (honest list)

- **No speech recognition, so "a sentence that wraps around" isn't actually heard.**
  - Layer 3 only knows that the sound runs through the seam without a fade or gap, sounds alike on
    both sides, and has a speech-like rhythm. Music with a 2–8 Hz pulse can look speech-like, and a
    wrap-around sentence over a music bed that fades out will be missed.
  - So audio never gives more than **possible loop**: use `assume loop` when you know it wraps.
  - The render is silent anyway (spec rule), so a spoken wrap is something you record yourself
    (Layer 6 / Instagram). The tips say so.
- **Motion is translation only.** Pan and tilt are measured; zoom and rotation at the seam aren't.
  A loop built on a matching zoom (push-in at the end, push-in at the start) is only caught if it
  also frame-matches. Whip pans faster than about 11 % of the frame per frame, or heavy blur, saturate
  the shift search.
- **Frame match is judged on 72x128 grey frames.** A match that relies on fine detail or colour
  only, like a colour flash at the wrap, isn't seen. Fades to or from black at both ends would
  frame-match (both black), and that's arguably right.
- **Motion match can fire by coincidence** when two unrelated shots happen to pan the same way fast.
  The verdict panel shows the numbers; override it if needed.
- **The render dissolves; it doesn't re-cut your footage.** Your clips aren't the original's, so a
  frame-exact match isn't possible automatically. The 0.5 s dissolve into slot 1's pre-roll makes the
  wrap smooth, not identical. If you filmed a true match yourself, use `--blend 0` for a hard wrap.
- **Overlay mode differs from spec 3b's separate 2 s slot** (see the open choice above). The overlay
  styling is simple: a flat brand-colour panel, logo and text, with no animation beyond the fades.
- **Two encode passes** for loop renders: a near-lossless base (CRF 10) and then the final encode at
  CRF 18. That's slightly slower (about 15 s for this reel) but visually the same.
- Thresholds were tuned on synthetic fixtures and **one** real, non-looping reel. Expect to retune
  them after the 5-reel check.
- The live page was checked by API tests, a node test of the mode rules, and headless-Chrome
  screenshots of the static snapshot (normal and forced-loop). Playback, the dissolve preview and loop
  playback weren't clicked through in a real browser here. Please try them in Safari or Chrome on the
  Mac.
