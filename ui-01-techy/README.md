# ui-01-techy
Techy: dark pro-editor view: multi-track timeline, frame timecodes (HH:MM:FF), per-layer panels, raw JSON viewer.

Run: `python3 serve.py` then open http://127.0.0.1:8781/ (`--port N` to change).
Uses the unchanged Layer 13 backend in `../phase-14-layer13-textanim` (or `../../`, or set `RC_BACKEND`). Only this folder's `index.html` + `shared.js` are new; analysis, uploads and caching are the backend's.
Optional: `?reel=NAME&src=reel` auto-loads an uploaded reel. Stdlib Python + plain HTML/JS, needs ffmpeg like the backend.
