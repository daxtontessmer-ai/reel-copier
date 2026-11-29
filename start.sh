#!/bin/sh
# Start the latest Reel Copier on this computer, then open http://127.0.0.1:8616 in your browser.
#   sh start.sh                     # pull the newest claude branch, set up Python once, serve on this Mac only
#   sh start.sh --no-pull           # just serve what is here
#   sh start.sh --remote            # also let the iPhone in (same Wi-Fi or Tailscale) and print a password
#   sh start.sh --no-pull --remote
# Needs: git, python3 (3.10+), ffmpeg + ffprobe on the PATH. The first run installs the Python packages (a few minutes).
# Plain `sh start.sh` still binds to this Mac only and asks for no password. The phone steps are printed
# only when you pass --remote.
set -e
here=$(cd "$(dirname "$0")" && pwd)
cd "$here"
pull=1
remote=0
for arg in "$@"; do
  case "$arg" in
    --no-pull) pull=0 ;;
    --remote) remote=1 ;;
    *) echo "unknown option: $arg"; echo "use: sh start.sh [--no-pull] [--remote]"; exit 1 ;;
  esac
done
if [ "$pull" = 1 ]; then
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
if [ "$remote" != 1 ]; then
  exec "$PY" reelcopier16.py serve --port 8616
fi

tokenfile="$here/phase-16-cloud-1/.reel-token"
if [ -n "$REEL_TOKEN" ]; then
  token="$REEL_TOKEN"
elif [ -f "$tokenfile" ]; then
  token=$(tr -d '[:space:]' < "$tokenfile")
else
  token=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')
  umask 077
  printf '%s\n' "$token" > "$tokenfile"
  echo "Saved a new password in phase-16-cloud-1/.reel-token"
fi
if [ -z "$token" ]; then
  echo "The password file is empty. Delete phase-16-cloud-1/.reel-token and start again."
  exit 1
fi
export REEL_TOKEN="$token"
lan=$(ipconfig getifaddr en0 2>/dev/null) || lan=$(ipconfig getifaddr en1 2>/dev/null) || lan=$(hostname -I 2>/dev/null | awk '{print $1}') || lan=
ts=$(tailscale ip -4 2>/dev/null | head -n 1) || ts=
echo ""
echo "Phone access is ON. This Mac at http://127.0.0.1:8616 does not ask for a password."
echo "Password: $token"
echo ""
echo "On the iPhone, same Wi-Fi as this Mac:"
echo "  1. Leave this window open, and keep the Mac awake. If macOS asks, allow incoming connections for Python."
if [ -n "$lan" ]; then
  echo "  2. Open Safari and go to http://$lan:8616/quick"
else
  echo "  2. Open Safari and go to http://<this Mac's Wi-Fi address>:8616/quick"
  echo "     The address is in System Settings → Network → Wi-Fi → Details."
fi
echo "  3. Type the password above. The phone remembers it."
echo "  4. Use Quick fill. When the render finishes, tap Save video. It goes to Files → Downloads."
echo ""
if [ -n "$ts" ]; then
  echo "Away from home (Tailscale is on this Mac). Install Tailscale on the iPhone, same account, then:"
  echo "  Safari → http://$ts:8616/quick    and the same password."
else
  echo "Away from home: install Tailscale on this Mac and on the iPhone (free, same account)."
  echo "Then run: tailscale ip -4"
  echo "On the iPhone, Safari → http://<that address>:8616/quick    and the same password."
fi
echo ""
exec "$PY" reelcopier16.py serve --port 8616 --remote
