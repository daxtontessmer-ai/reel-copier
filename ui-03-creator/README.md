# Reel copier UI 3: Creator app

Mobile-first, Instagram/CapCut-style phone frame with shot chips and vibe tags.

Run from this folder:

```sh
python3 serve.py          # http://127.0.0.1:8783/   (add --open to open a browser; PORT=xxxx to change)
```

It sits on the unchanged 13-layer backend in `../phase-14-layer13-textanim` (same `/api/reels`, `/api/upload`,
`/api/template`, `/media/...` routes and the same analysis cache); only the page at `/` is different. Standard library +
`ffmpeg` only. Export downloads the full edit recipe (the Layer 1b-13 template JSON).
Auto-load a reel: `http://127.0.0.1:8783/?src=test&name=Story_RiversAndRoads.mp4`. The first analysis of a new reel takes ~2 min.
