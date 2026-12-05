# How to make your first reel with Reel Copier

This guide is for someone who has never used Reel Copier. It takes about 15 minutes the first time: 10 to install, then about 2 for each reel.
Every screenshot here was captured from the real app running on Nov 13, 2026.

**What you'll end up with:** an MP4 reel that uses the exact cuts, caption placement and song of a reel you liked, but with *your* clips and *your* words.

---

## Before you start

You need:

- A computer with **Python 3.10+**, **ffmpeg** and **git**
- About 1 GB of free disk space
- Tested for this guide on Linux. The project's owner runs it on a Mac (per `SPEC.md`). Windows hasn't been tested.
- Your clips and photos in one folder (phone videos and JPGs are fine)

Reel Copier runs entirely on your computer. Nothing is uploaded, and it makes no paid or cloud AI calls.

---

## Step 1: Get the code

```bash
git clone https://github.com/daxtontessmer-ai/reel-copier.git
```

```bash
cd reel-copier && git checkout claude
```

> The working app is on the **`claude`** branch. On `main`, the home page currently shows a 2-button "Choose your version" page instead of the app (see Troubleshooting).

## Step 2: Install what it needs (one time)

```bash
cd phase-16-cloud-1 && ./setup_env.sh
```

This makes a private Python environment in `.venv` with numpy, scipy, Pillow and **OpenCV 4**. It prints the path of the Python it set up.

## Step 3: Start it from the terminal

There is nothing to install as an app. Reel Copier is code that runs in your terminal, on your own computer, and you use it through your web browser.

```bash
.venv/bin/python reelcopier16.py serve
```

When you see `edit templates: http://127.0.0.1:8616/`, open that address in your browser. The page only works on this computer. Leave the terminal open while you work: closing it stops Reel Copier.

## Step 4: Pick a template

The home page shows every reel that's already been copied into a template. Each card shows the aspect ratio, length and shot count.

![Template picker](screenshots/guide/01_template_picker.jpg)

Click a card. For your first try, use **DeDAuufgn2C** (13 seconds, 8 shots), since it's short and renders fast.

## Step 5 (optional): Look at "the formula"

You can skip this step. Auto-make (Step 8) works without it. It is only there if you want to see how the original was edited.

The template page shows the original on the left, with the shot strip and a colour-coded timeline under it. On the right, **The formula** sums up the edit: number of shots, cut style, how many words, zooms, speed ramps and the song. **Editing Skills** lets you switch individual effects off.

![Template opened](screenshots/guide/02_template_opened.jpg)

Click any shot in the strip to see what it needs: video or photo, its length, its zoom, and the minimum clip length.

![Shot selected](screenshots/guide/03_shot_selected.jpg)

## Step 6: Add your clips and photos

Scroll down the right side to **1 · Your clips & photos**. Click the box, or drag files onto it, and add all your clips and photos at once. Each file then appears as a chip under the box.

![Clips added](screenshots/guide/04_clips_added.jpg)

Tip: give it **more footage than it needs**. It picks the best few seconds of each clip, so variety (outdoor, action, different places) gives a better match.

## Step 7: Type your words

In **2 · Your words**, type your caption. The grey hint underneath tells you how many words the original shows. **Type about that many.** Extra words are dropped from the end.

> **Known issue:** in a personal test on a Mac, the words box was there and accepted text, but the words did not show up in the finished reel. A dropped extra word was also found in the Nov 13 test (see the test report). Check the finished reel for your words. If they are missing, see Troubleshooting below.

![Words typed](screenshots/guide/05_words_typed.jpg)

## Step 8: Click "Auto-make my reel ✦"

The buttons grey out while it works, and a progress bar shows the elapsed time and percent. On a 13-second template this took about **110 seconds** in testing.

![Rendering at 52 %](screenshots/guide/06_rendering_progress.jpg)

*(This frame is from the demo screen recording, 75 s into the render. The pink dot is the recording's visual cursor.)*

## Step 9: Check and download your reel

When it says **"done ✓ your reel is ready"**, you'll see:

- **⬇ Download reel**: your finished MP4
- **⬇ Side-by-side video**: the original and yours together
- **Contact sheet**: one still per shot, original vs. yours
- Green **PASS** tags: the app's own checks (every slot filled, none of the original footage or words left in, text drawn, and more)
- **What went where**: which clip it used for each shot, and why

![Result](screenshots/guide/07_result.jpg)

Click **Side by side** under the preview to watch both versions play in sync:

![Side by side](screenshots/guide/08_side_by_side.jpg)

Not happy with a shot? Click it in the strip and drop a different clip on **"Use my clip for shot N"**, then click **Render**.

---

## Troubleshooting

<details>
<summary><b>The home page only shows two buttons: "Claude" and "ChatGPT"</b></summary>

You're on the `main` branch, where the app's home page was replaced by a version chooser. Run `git checkout claude`, or run `python warehouse.py` from the repo root and click **Claude**.
</details>

<details>
<summary><b><code>AttributeError: module 'cv2' has no attribute ...</code> or face finding doesn't work</b></summary>

Some other package installed OpenCV 5, or two OpenCV packages are installed together. Fix it with:

```bash
.venv/bin/pip uninstall -y opencv-python opencv-python-headless
```

```bash
.venv/bin/pip install --force-reinstall "opencv-python-headless>=4.10,<5"
```

This happens if you install with plain `pip install -r requirements.txt`, and it happened while packaging this project. `./setup_env.sh` detects and repairs it automatically (verified on a fresh copy), so the easiest fix is to just run `./setup_env.sh` again.
</details>

<details>
<summary><b>One of my words is missing from the reel</b></summary>

The template has a fixed number of word slots, the same as the original. If you type more words than that, the extras at the end are dropped. Check the grey hint under the words box and trim your caption to that count. The report says "N words left over" when this happens.
</details>

<details>
<summary><b>None of my words show up in the reel</b></summary>

This is a known issue found in personal testing: you can type words in step 7, but the finished reel can come out without them. It is not fixed yet. Make sure you typed in the words box before clicking Auto-make, and check that the template actually has words on screen (the grey hint says how many). If the words are still missing, add your caption in Instagram when you post.
</details>

<details>
<summary><b>"Fill with original clips" did nothing visible</b></summary>

It only fills the slots. It doesn't render. Click **Render** afterwards, then use **Verify against the original** to compare.
</details>

<details>
<summary><b>The render is taking a very long time</b></summary>

The first render of a template ("cold") has to rebuild cached files from the original reel, and long templates take longer. The project log records 104 minutes cold vs. 7.7 minutes warm for the 46.8-second De_AqYOTedK template on a busy machine. Start with a short template. Close other heavy apps.
</details>

<details>
<summary><b>The page won't load / "connection refused"</b></summary>

The server isn't running. Start it again with `.venv/bin/python reelcopier16.py serve` and keep that terminal open. If port 8616 is busy, add `--port 8620` and open that port instead.
</details>

## FAQ

**Does it copy someone else's video?**
No. It copies the *structure* of the edit: timing, layout, text positions and effects. Its own checks fail a render that still contains any original footage or original words ("no original footage", "no original words").

**Can I use my own song?**
Yes. **Fine-tune → Song** has a file picker for your own track. From the command line, `auto … --song my.m4a` also moves each cut to the nearest beat of the new song (per the README; not re-tested for this guide).

**Can I use it on my phone?**
The page has a phone layout, but the server has to run on a computer. Start it with `--host 0.0.0.0` and open the computer's address from a phone on the same Wi-Fi. That's documented in the README but wasn't tested for this guide.

**How do I copy a new reel I found?**
Click **＋ New**, choose the reel's MP4 file, and click **Copy**. It becomes a new card on the home page. This is the slowest step and wasn't re-tested for this guide.

---

## Personal validation (done by Daxton, on his Mac)

Daxton followed this guide himself as a new user. His results:

| Step | Worked? | What was different |
|---|---|---|
| 1. Get the code | Yes | |
| 2. Install | Yes | His AI agent found the right packages and installed them. |
| 3. Start it | Yes | There is no app to install. It is code running in the terminal, locally on his Mac. (Step 3 now says this.) |
| 4. Pick a template | Yes | |
| 5. The formula | Not needed | He didn't have to read it to make a reel. (Step 5 is now optional.) |
| 6. Add clips | Yes | |
| 7. Type your words | Partly | The words box is there, but the words didn't show up in the reel. (Known issue added to Step 7 and Troubleshooting.) |
| 8. Auto-make | Yes | |
| 9. Download | Yes | |

How the app copies a reel, step by step (what it measures, how the template is built, how it renders and checks): see [how-it-copies.html](how-it-copies.html).
