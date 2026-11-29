# Working on Reel Copier (ChatGPT / Codex and other agents)

- Work on branch `chatgpt` (ChatGPT) — Claude sessions use `claude`. Never commit, push, or merge to `main`/`master` (Daxton merges `main` himself), never force-push.
- **Push every finished change to `origin chatgpt` before you stop** (`git status --porcelain` and
  `git log origin/chatgpt..HEAD` must both be empty at the end). If the push is rejected, `git pull --no-edit origin chatgpt`
  and push again.
- Why: Daxton's Mac auto-pulls the served branch (`claude` by default, switchable to `chatgpt`) every 5 minutes into `~/ALL GROKBOT/Reel copier/reel-copier-live` and serves it at
  http://127.0.0.1:8616/. Anything not pushed never shows up there.
- The app is `phase-16-cloud-1` (`reelcopier16.py serve`). Keep paths relative to the repo (no `/workspace/...` paths the Mac
  can't resolve), keep `targets/` and `hooks/` at the repo root, and keep OpenCV < 5 (`setup_env.sh`).
