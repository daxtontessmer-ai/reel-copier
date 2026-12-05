# Source

The app itself is too big to copy here (Python app, templates, models). It lives in the GitHub repo `daxtontessmer-ai/reel-copier`:

| What | Where |
|---|---|
| The app (the version the guide and tests were made on) | branch `claude`, commit `5f3a46e` |
| The app at the start of the iteration run (baseline) | branch `claude`, commit `b238283` |
| The improved app (iteration run, 10 kept changes in `phase-16-cloud-1/remake/auto.py` and `render.py`) | branch `iterate-dec4-claude`, app code as of commit `48aecc7` (pull request 6 into `claude`, not merged) |
| Second-reel before/after files | branch `second-reel-dec4-claude` |

Files in this folder (copied from `iterations/` on `iterate-dec4-claude`):

| File | What it does |
|---|---|
| `score.py` | the Copy Fidelity score: compares a render with the original (cuts, transitions, audio, layout, colour, motion, clean frames, self-checks, clip variety) |
| `bench.sh` | one benchmark run: Auto-assign + render with the 11 clips, then score |
| `judge.py`, `notes.py`, `log_row.py` | record the AI judge score, write each iteration's notes, add a row to PROGRESS.md |
| `make_progress.py` | builds `progress.html` (chart, table, before/after slider) |

The infographic's source is [../infographic.svg](../infographic.svg) (hand-written SVG). The formula is in [../evidence/before-after-reel1/SCORING.md](../evidence/before-after-reel1/SCORING.md).
