#!/bin/bash
# Install deps if needed, then serve the pill UI on 0.0.0.0:8626.
# Exits once the port accepts connections so the forwarded port can open.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"
bash "$root/.devcontainer/setup.sh"
py=$(cat /tmp/reelcopier-python.txt)
if [ -f /tmp/reelcopier.pid ]; then
  old=$(cat /tmp/reelcopier.pid || true)
  if [ -n "${old}" ]; then
    kill "$old" 2>/dev/null || true
  fi
fi
pkill -f "reelcopier16.py serve" 2>/dev/null || true
sleep 0.3
export RC_HOST=0.0.0.0
nohup "$py" "$root/phase-16-cloud-1/reelcopier16.py" serve --port 8626 \
  > /tmp/reelcopier.log 2>&1 &
echo $! > /tmp/reelcopier.pid
for _ in $(seq 1 60); do
  if "$py" -c "import socket; s=socket.create_connection(('127.0.0.1', 8626), 2); s.close()" 2>/dev/null; then
    echo "Reel Copier listening on 0.0.0.0:8626"
    exit 0
  fi
  if ! kill -0 "$(cat /tmp/reelcopier.pid)" 2>/dev/null; then
    break
  fi
  sleep 0.5
done
echo "Reel Copier did not start. Last log lines:" >&2
tail -40 /tmp/reelcopier.log >&2 || true
exit 1
