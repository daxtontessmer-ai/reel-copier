# Reel Copier in GitHub Codespaces

Open the pill UI in a browser on a Mac or an iPhone. The codespace installs ffmpeg, tesseract, and the Python packages, starts the server, and opens it. No paid Codespaces feature is required. The port stays private (GitHub sign-in).

## Open it

Sign in to GitHub, then open this branch:

[https://codespaces.new/daxtontessmer-ai/reel-copier?ref=cursor/codespaces-reel-ui-97a2](https://codespaces.new/daxtontessmer-ai/reel-copier?ref=cursor%2Fcodespaces-reel-ui-97a2)

After this is merged into `cloud-2`, open that branch instead:

https://codespaces.new/daxtontessmer-ai/reel-copier?ref=cloud-2

If GitHub asks you to confirm the branch, pick the one in the link. Click **Create codespace**. The machine is a **4-core** codespace (16 GB RAM, 32 GB disk). That is the smallest machine this config allows. Leave it there. Do not pick a larger one unless a render is too slow to wait for.

The first create builds the container and runs `phase-16-cloud-1/setup_env.sh`. That takes several minutes. It installs the venv and refuses OpenCV 5 (OpenCV 5 breaks the person model; the pin is `opencv-python-headless>=4.10,<5`). After that, the UI listens on **port 8626**, on **0.0.0.0** inside the codespace, labeled **Reel Copier**, and the browser opens it.

If the first page does not load, wait until the Ports panel shows **Reel Copier**, then refresh.

On an iPhone, open the same link in Safari while signed in to GitHub. When the page asks you to sign in again, that is the private port. Do not set the port to Public. Public would let anyone with the URL use the UI without signing in.

## What you get

All 9 templates are in the repo, and each one's original Reel is under `targets/`:

DZ-InDltsgq, DZ0du4_x9jX, DboTvwWBLWT, DdTe6VgI2Zh, DdttsZCqYA5, DeDAuufgn2C, De_AqYOTedK, DfBga-4xuEQ, carousel_DdVZdOfkQZX.

Paths that were saved on another machine (`/workspace/...`, `/Users/...`, `/home/...`) are read from this checkout's `targets/` folder. Plates and other derived files are rebuilt from those Reels the first time you render (they are not all stored in git).

Tap a pill. On a phone, tap the dashed clip box and pick videos or photos from the phone. The "folder path" field only sees folders inside the codespace, so use the file picker. When a render finishes, tap **download**. That link sends the file as an attachment, so the phone saves it instead of only playing it.

Verify in the UI, and `regress.py`, use RapidOCR (`OCR_READER=rapidocr`). That is the reader the score table in `CLOUD_LOG.md` uses. Tesseract is installed, but it under-reads these reels, so a regress looks like a failure even when the picture matches.

## Free hours

GitHub Free includes **120 core-hours** and **15 GB-month** of storage per month. Pro includes **180 core-hours** and **20 GB-month**. A 4-core codespace counts as **4 core-hours per hour it is running** ([Codespaces billing](https://docs.github.com/en/billing/concepts/product-billing/github-codespaces)), so the free compute is about **30 hours a month** on Free and about **45 hours** on Pro. A 2-core machine would last longer (about 60 hours on Free) but only has 8 GB of RAM, which is tight for a 1080×1920 render plus the editor. The longest shipped Reel is about 65 seconds.

Core-hours accrue only while the codespace is **running**. The default idle timeout stops it after **30 minutes** with no activity. Storage accrues for as long as the codespace exists, including while it is stopped.

## Stop it

When you are done, stop it so it stops using core-hours:

1. Open https://github.com/codespaces
2. Next to this codespace, open the **...** menu and click **Stop codespace**

Or, in the editor, use the Codespaces menu and choose **Stop Current Codespace**.

Delete it from the same menu if you will not be back soon. A stopped codespace still uses storage quota. You can create a new one from the link above.

## Newer commits

This codespace is created from the branch in the link. To pick up newer commits on that branch:

```sh
git pull
bash .devcontainer/start-server.sh
```

That restarts the UI on port 8626. If `requirements.txt` or `.devcontainer/Dockerfile` changed, run **Codespaces: Rebuild Container** from the command palette instead.

To open a newer branch, use the same link with `?ref=` set to that branch, or change the branch on the create page.
