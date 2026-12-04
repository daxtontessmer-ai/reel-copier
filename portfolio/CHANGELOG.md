# Changelog

This covers the version tested for this portfolio: branch `claude`, commit `5f3a46e`.
Entries come from the git history and `CLOUD_LOG.md`. Items marked **(found Nov 13)** were discovered while packaging and testing for this portfolio.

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
