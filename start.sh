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
chmod 600 "$tokenfile" 2>/dev/null || true
lan=$(ipconfig getifaddr en0 2>/dev/null) || lan=$(ipconfig getifaddr en1 2>/dev/null) || lan=$(hostname -I 2>/dev/null | awk '{print $1}') || lan=
ts=$(tailscale ip -4 2>/dev/null | head -n 1) || ts=
echo ""
echo "Phone access is ON."
echo "This Mac:  http://127.0.0.1:8616/quick    (no password)"
echo "Password:  $token"
if [ -n "$lan" ]; then
  echo "Phone URL (same Wi-Fi):  http://$lan:8616/quick"
else
  echo "Phone URL (same Wi-Fi):  http://<this Mac's Wi-Fi address>:8616/quick"
  echo "  Find it in System Settings → Network → Wi-Fi → Details."
fi
if [ -n "$ts" ]; then
  echo "Phone URL (Tailscale):   http://$ts:8616/quick"
else
  echo "Phone URL (Tailscale):   not running. Install Tailscale on this Mac and the iPhone, then: tailscale ip -4"
fi
echo "On the iPhone: open that URL in Safari, type the password, then Share → Add to Home Screen."
echo "The home-screen icon keeps its own login. Type the password once inside the icon too."
echo "Full steps: PHONE_SETUP.md"
echo ""
if command -v caffeinate >/dev/null 2>&1; then
  echo "Keeping this Mac awake until you stop the server (Ctrl-C)."
  exec caffeinate -dimsu -- "$PY" reelcopier16.py serve --port 8616 --remote
fi
echo "Keep this computer awake while the phone is using it. On a Mac that is: caffeinate -dimsu"
exec "$PY" reelcopier16.py serve --port 8616 --remote
