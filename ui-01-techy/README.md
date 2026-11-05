# ui-01-techy
Techy: dark pro-editor view: multi-track timeline, frame timecodes (HH:MM:FF), per-layer panels, raw JSON viewer.

Run: `python3 serve.py` then open http://127.0.0.1:8781/ (`--port N` to change).
Backend: `phase-15-refine-1` if it is found (next to this worktree, or in the main checkout `../reel-copier/`), else `phase-14-layer13-textanim`; or set `RC_BACKEND`. Only this folder's `index.html` + `shared.js` are new; analysis, uploads, caching and rendering are the backend's.

**Render:** after a Reel is analysed, the *Render* panel takes your clips and photos (`/api/upload?kind=clip`), assigns them to the slots (photos to photo/screen/short slots, clips to the rest; change any slot in its menu), takes your caption wording, and calls the Layer 13 render (`POST /api/render`). It shows the 1080x1920 MP4, the cover and the render's warnings. With the phase-15 backend every clip fills the frame (scaled + center-cropped), captions are wrapped/shrunk into the safe area, and the render carries the original Reel's audio (the song, from its first frame, so your cuts land on the beat). Tick *+ sound effects* to add Layer 8's synthetic hits (off by default); untick *original audio* for a silent render.
Optional: `?reel=NAME&src=reel` auto-loads an uploaded reel. Stdlib Python + plain HTML/JS, needs ffmpeg like the backend.
