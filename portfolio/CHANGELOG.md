# Changelog

The Nov 13 entries cover the version tested for this portfolio: branch `claude`, commit `5f3a46e`. The iteration-run entry
covers the 5-hour iteration run on branch `iterate-dec4-claude` (based on `claude` @ `b238283`). The guide, tests and
video below are **documented at `5f3a46e`** and were not re-run on the iteration-run code.
Entries come from the git history and `CLOUD_LOG.md`. Items marked **(found Nov 13)** were discovered while packaging and testing for this portfolio.

## [Iteration run] (branch `iterate-dec4-claude`, 00:31 to 03:15 CT)

One fixed test: the first reel copied (`DboTvwWBLWT`) filled with Daxton's own 11 clips by Auto-assign, then rendered
and scored by `iterations/score.py`. **Copy Fidelity 5.96 -> 7.92 / 10** (measured), Judge 4 -> 6.5 / 10 (AI opinion).
10 changes kept, 12 tried and reverted. Every row: `iterations/PROGRESS.md`. Before / after with frames:
`iterations/BEFORE_AFTER.md`. Chart: `iterations/progress.html`.

### Added
- `iterations/`: `score.py` (the benchmark score), `SCORING.md`, `bench.sh`, one folder per iteration with notes,
  scores, contact sheet and side-by-side video, plus real app screenshots in `iterations/ui/`.
- Shot colour match: each of your shots is pulled toward the original shot's own light and colour (`096b232`, iter 001;
  85 % strength `8e67f0b`, iter 012). Colour difference Delta E 24.9 -> 4.4.
- Auto-assign picks clips with people where the original shot has people, and empty scenery where it has none
  (`92a5cc2`, iter 003).
- Auto-assign prefers clip moments with the original shot's light layout, like bright sky over dark ground
  (`c834ab5`, iter 004).
- A photo shot filled from a video holds one sharp frame as a still (`3caab5c`, iter 013). Biggest single gain, +0.38.
- Reframing: a shot is cropped a little so your person sits where the original's person does (`721d8bf`, iter 016).
- Panel transition guard: the shot shown in tilted panels gets a clip that stands out from the clip under it
  (`9265c4a`, fixed in `79db45a`, iter 009). The panel self-check now passes (11/12 -> 12/12).

### Fixed
- Each original shot's motion is now measured in the clip scan's own units instead of estimated; the estimate ran
  3-7x high (`bfdeb2c`, iter 006).
- Slow parts of speed ramps no longer stutter: in-between frames are blended instead of shown twice (`45f951b`, iter 011).
- The shot colour match is about 18x faster per frame (0.25 -> 0.014 s), benchmark render 345 -> 235 s (`47abc54`, iter 017).

### Tried and reverted (kept on record in `iterations/`)
- One grade per shot (002), colour-cast clip choice (005), person-size match (007), stronger clip-reuse penalty three
  times (008, 010, 018), 3x3 light grid (014), heavier motion weight (015), hard-cut contrast (019), heavier light
  layout weight (020), full 100 % colour match (021), heavier people weight (022). Each one lowered the score.

## [Portfolio package] - 2026-11-13

### Added
- `portfolio/`: how-it-works diagram, one-page interactive site, how-to guide (8 real screenshots plus troubleshooting and FAQ), demo video with captions, test report (2 real tasks), AI tools log, reflection, and an index page.
- Real evidence from this session's runs: `evidence/task1/` (reel, side-by-side, contact sheet, report) and `evidence/task2/` (verify output).

### Fixed (environment only, no app code changed)
- The Python environment for the test box. The first install put two OpenCV builds side by side (`cv2` had no `__version__`). I uninstalled both and force-reinstalled `opencv-python-headless<5`.

## [App] - 2026-11-12
### Added
- **Hook library:** 42 starter word hooks in 9 styles, plus every template's opening measured as a "video hook". New `auto --hook` / `--hook-video` options and `hook_drawn` / `hook_readable` / `hook_joined` checks (`tests/test_hooks.py` 28/28).
- Merged the ChatGPT branch: Trim First editor (`/simple`), Phone Editor, Sony PCM audio previews, scene delete with undo, and the **Editing Skills** on/off switches shown on every template page.

## [App] - 2026-11-10
### Added
- Phone media is shown upright: rotation flags and EXIF orientation are respected (13 of 27 test photos were rotated).
- Object reveals trace the user's own object instead of reusing the original's outline.
### Fixed
- The CLI refuses a Python that has OpenCV 5 (it segfaulted and lost face finding) and re-runs itself under `setup_env.sh`'s Python.
- Reframed person reveals now span the original's height (DboT 11.60 s breakout box IoU 0.25 → 0.40).

## [App] - 2026-11-06 to 11-07
### Added
- Phone Editor pill, automatic browser previews for camera files, and mixed-orientation clips rendered with a blurred fill.
### Fixed
- iPhone playback seeking, audio and viewport issues.
- Scenes that were extended without being re-trimmed are now rejected server-side.

## [App] - 2026-11-04 to 11-05
### Fixed (after ChatGPT review round 1)
- DZ-InDltsgq: split screen goes full frame at 10.50 s (HIGH).
- DdTe6VgI2Zh: dropped items after the death are found and drawn (MED).
- DZ0du4_x9jX caption OCR F1 went from 0.831 to 0.928 (PASS).
- Merge damage from the Nov 5 merges (`captions_filled`, `card_text`, `best_font`) that broke every auto run was restored.

---

## Still broken / known issues

| Issue | Severity | Source |
|---|---|---|
| Typing more words than the template holds silently drops the extra words. The warning is generic and doesn't say which word | Medium | **found Nov 13**, Test 1 |
| On `main`, `web/ui3.html` (in both `app-latest/` and `phase-16-cloud-1/`) is the 2-button "Choose your version" page, so `serve` on main doesn't show the app | High for new users | **found Nov 13** |
| A plain `pip install -r requirements.txt` ends up with conflicting OpenCV packages. `setup_env.sh` repairs this automatically (verified on a fresh copy), so it only bites people who skip the script | Low | **found Nov 13** |
| The word hint under "Your words" shows the original's words out of order, with OCR typos (DdttsZCqYA5: "girfriend") | Low | **found Nov 13**, Test 2 |
| "Every shot" says "0 with your clips" after "Fill with original clips", which reads as if nothing was filled | Low | **found Nov 13**, Test 2 |
| "Fill with original clips" doesn't render. You have to click Render after it, and nothing on the page says so | Low | **found Nov 13**, Test 2 |
| Shot content and motion can differ a lot from the original when your footage doesn't have similar action (ChatGPT review: HIGH on DeDAu 3.37–4.37 s) | Footage-dependent | `reviews/DeDAuufgn2C_chatgpt_2026-11-04.md` |
| Some captions over white water or bright rock are missed (DZ0du) | Medium | `CLOUD_LOG.md` open gaps |
| Brown or leather dropped items are rejected on DdTe6VgI2Zh | Low | `CLOUD_LOG.md` |
| Cold first renders of long templates can be very slow (104 min logged for De_Aq under memory pressure) | Medium | `CLOUD_LOG.md` run 30 |
| Only runs locally. There's no hosted version to share with a link | By design for now | `README.md` |
| Copied shots line up only loosely in shape with the original (layout SSIM 0.29 on the iteration-run test) | Footage-dependent | **found in the iteration run**, `iterations/024` |
| 4 extra cuts on the iteration-run test come from fast changes inside the clips, not the edit | Low | **found in the iteration run**, `iterations/024` |
| The panel self-check can fail on busy textures even when the panes are visible | Low | **found in the iteration run**, `iterations/010/panes_298-305.jpg` |
| Tight face close-ups (DboT 6.0 s sunglasses) still get a texture clip: the people finder misses close-ups | Medium | **found in the iteration run**, `iterations/007`, `022` |
| Rendering the iteration-run test is slower than before the run (176 s -> 244 s) because of the shot colour match and smooth slow motion | Low | **found in the iteration run**, `iterations/000`, `024` |

---

## How to update this changelog (repeatable prompt)

Paste this into Claude Code on the repo when there is new work to log:

> Update `portfolio/CHANGELOG.md`. Read `git log --date=short` on branch `claude` and on `iterate-dec4-claude` (and
> any newer `iterate-*` branch) since the newest entry here, plus `CLOUD_LOG.md` and `iterations/PROGRESS.md`. Add one
> dated entry per day with Added / Fixed / Tried and reverted, each line with its short commit hash. Only use numbers
> from real output in the repo (scores.json, test logs). Mark anything not re-run as "in repo, not re-tested". Add new
> problems to "Still broken" with where they were found. Plain, simple words. Do not touch REFLECTION.md or the AI tool
> ratings.
