#!/bin/sh
# Start the latest Reel Copier on this computer, then open http://127.0.0.1:8616 in your browser.
#   sh start.sh            # pull the newest claude branch, set up Python once, serve
#   sh start.sh --no-pull  # just serve what is here
# Needs: git, python3 (3.10+), ffmpeg + ffprobe on the PATH. The first run installs the Python packages (a few minutes).
set -e
here=$(cd "$(dirname "$0")" && pwd)
cd "$here"
if [ "$1" != "--no-pull" ]; then
  git fetch -q origin claude && git checkout -q claude && git pull -q --ff-only origin claude || echo "(pull skipped: local changes or no network; serving what is here)"
fi
for t in ffmpeg ffprobe python3; do command -v "$t" >/dev/null || { echo "missing $t: install it first (brew install ffmpeg)"; exit 1; }; done
cd phase-16-cloud-1
if lsof -i :8616 >/dev/null 2>&1; then
  echo "something is already on port 8616 (an older copy?). Stopping it."
  lsof -t -i :8616 | xargs kill 2>/dev/null || true
  sleep 1
fi
PY=$(sh setup_env.sh)
echo "Reel Copier: http://127.0.0.1:8616   (quick fill: /quick, trim editor: /simple, classic: /classic)"
( sleep 2; open "http://127.0.0.1:8616" 2>/dev/null || xdg-open "http://127.0.0.1:8616" 2>/dev/null ) &
exec "$PY" reelcopier16.py serve --port 8616
