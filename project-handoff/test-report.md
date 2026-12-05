# Proof it works: two real tasks

**Tested:** Nov 13, 2026, 00:55–01:13 UTC
**Build under test:** branch `claude`, commit `5f3a46e` ("Hook library…"), app folder `phase-16-cloud-1/`
**Machine:** Linux cloud container, 4 CPU cores, 15 GB RAM, Python 3.13, ffmpeg from the OS, OpenCV 4.14 (headless). Tesseract wasn't installed, so the app's fallback OCR reader was available.
**How it was driven:** I started the real server (`reelcopier16.py serve`, http://127.0.0.1:8616) and clicked through it in a real Chromium browser, automated with Playwright so every step is repeatable. Every screenshot below was captured from that browser during the run. Nothing is mocked or edited.

---

## Test 1: Make a reel from my own clips and words (the main use case)

**Goal:** A first-time user picks a template, adds their own footage and caption, and gets a finished reel with the same edit.

| # | Step | What should happen | What actually happened | Result |
|---|---|---|---|---|
| 1 | Open `/` and click the **DeDAuufgn2C** card | The template opens with a preview, a shot strip and "the formula" | Opened. Formula: 8 shots, 13.4 s, all hard cuts, 7 words on screen, 1 photo shot, zoom on 2 shots, speed ramp on 1, original song | ✅ PASS |
| 2 | Click shot 5 in the strip | Its details show (type, length, zoom, text) | Showed "#5 · 2.50s · video · portrait · cut in · zoom 112→100% · needs ≥ 2.5s" | ✅ PASS |
| 3 | Add 6 videos + 6 photos from `user_clips/` | All 12 files are listed under "Your clips & photos" | All 12 listed (C0128–C0133.mp4, 6 × DAX….jpg) | ✅ PASS |
| 4 | Type the words "me and the boys before finals week hit" (8 words) | Words replace the original caption. The page warns that the original has 7 words | Warning shown: "the original shows 7 words … type about as many (extra words may be dropped)" | ✅ PASS |
| 5 | Click **Auto-make my reel ✦** | A progress bar runs, then a finished reel appears with checks | It rendered in **109.8 s** (the app's report says 105.5 s of processing). "done ✓ your reel is ready", 100 % | ✅ PASS |
| 6 | Read the self-checks | All checks pass | **12 / 12 PASS:** all slots filled, all layers filled, no original footage, no original words, captions filled, text drawn, frames ok, cutouts trace person, no invented mattes, layers as template, under 45 MB, in all videos | ✅ PASS |
| 7 | Check the caption in the output | My words appear where the original's words were | It shows "me and the / boys before finals week" in the same serif font and position. **The 8th word "hit" was dropped** (the report says "1 words left over") | ⚠️ PASS with a defect (see below) |
| 8 | Click **Side by side** | Original and remake play next to each other in sync | Both played side by side. The cuts line up (contact sheet below) | ✅ PASS |

**Overall: PASS.** The reel was produced and every automated check passed.
**Defect found:** extra words beyond the template's word count are silently dropped. The page does warn about this in general, but it never says *which* word won't fit. This is logged in the [changelog](changelog.md) under "still broken".

**Evidence:**

| Template opened | Clips added |
|---|---|
| ![](screenshots/tests/t1_02_template_opened.jpg) | ![](screenshots/tests/t1_04_clips_added.jpg) |
| **Words typed** | **Result + 12 PASS checks** |
| ![](screenshots/tests/t1_05_words_typed.jpg) | ![](screenshots/tests/t1_07_result.jpg) |

Side by side (original left, mine right):
![](screenshots/tests/t1_08_side_by_side.jpg)

Output files from this exact run are in [`../evidence/task1/`](evidence/task1/): `reel.mp4` (6.5 MB, 1080×1920), `compare.mp4`, `contact.jpg`, `cover.jpg`, and `report.md` (which clip went into which shot and why).

![contact sheet](evidence/task1/contact.jpg)

---

## Test 2: Rebuild a reel from its own clips and verify it matches the original

**Goal:** Prove the copied template really captures the edit. If you fill it with the reel's own footage and render, the result should match the original, cut for cut.

| # | Step | What should happen | What actually happened | Result |
|---|---|---|---|---|
| 1 | Open the **DdttsZCqYA5** template | 12.7 s, 10 cuts, 11 shots shown | Shown: "⏱ 12.7s ✂ 10 cuts", 11 shots in the strip | ✅ PASS |
| 2 | Click **Fill with original clips** | Every shot gets the reel's own clip | Filled. The template file was updated. Note: this button only fills, it doesn't render, so step 3 is needed | ✅ PASS |
| 3 | Click **Render** | A progress bar runs, then "rendered ✓" and a download link | Rendered in **161.4 s**. Output `render_20261113_011122.mp4` (1080×1920) | ✅ PASS |
| 4 | Open **Verify against the original** and click **Verify last render** (OCR off) | Cuts, picture similarity and audio match the original | Took 27.2 s. Output below | ✅ PASS |

Verify output, copied exactly from the app (also saved in [`../evidence/task2/verify_output.txt`](evidence/task2/verify_output.txt)):

```
PASS (rendered with the original clips)
cuts  PASS  ref 10, test 10, matched 10 (max err 0 fr), missing [], extra []
ssim  PASS  mean 0.9892, p5 0.985, min 0.9822
audio PASS  lag 0.0 ms, corr 1.0
OVERALL PASS
shot boundaries: all match
```

What those numbers mean, in plain words: all **10 of 10 cuts** landed on **exactly the same frame** as the original. The picture is **98.9 % structurally similar** on average (SSIM, where 1.0 is identical), and never below 98.2 % on any frame. The song lines up with **0 ms** delay.

**Overall: PASS.**

| Template | Filled with original clips |
|---|---|
| ![](screenshots/tests/t2_01_template.jpg) | ![](screenshots/tests/t2_02_filled.jpg) |
| **Rendering** | **Rendered ✓** |
| ![](screenshots/tests/t2_03_rendering.jpg) | ![](screenshots/tests/t2_04_render_done.jpg) |
| **Verifying** | **Verify report: PASS** |
| ![](screenshots/tests/t2_05_verifying.jpg) | ![](screenshots/tests/t2_06_verify_report.jpg) |

---

## Small issues noticed while testing (not failures)

- After "Fill with original clips", the "Every shot" header still says "11 shots · 0 with your clips". That's technically true, since they aren't *your* clips, but it reads as if nothing was filled.
- On DdttsZCqYA5, the hint that lists the original's words shows them out of order and with an OCR misspelling: `""bro, need girfriend" a bro" same what really need: we"`.
- A plain `pip install -r requirements.txt` leaves a broken OpenCV: a dependency (rapidocr) pulls in a second OpenCV package, so I had to uninstall it and force-reinstall `opencv-python-headless<5` by hand. **The project's `setup_env.sh` handles this by itself.** It was re-checked in loop iteration 1 on a fresh copy: its check caught the broken OpenCV, it reinstalled, and it finished in 14.5 s with `cv2 4.14.0`. So follow the guide and use `setup_env.sh`.

## How to re-run these tests

```bash
cd phase-16-cloud-1 && ./setup_env.sh && .venv/bin/python reelcopier16.py serve
```

Then follow the steps in the tables above, or run the same checks headless from the command line:

```bash
.venv/bin/python reelcopier16.py auto DeDAuufgn2C ../user_clips -o out/t1 --words words.txt
```
