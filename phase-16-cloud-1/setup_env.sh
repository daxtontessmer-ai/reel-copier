#!/bin/sh
# Make (or reuse) the copier's own Python env next to this file and print the python to use.
# Reuses $RC_PYTHON (e.g. /workspace/venv-rc16/bin/python) when it already has everything with face finding.
set -e
here=$(cd "$(dirname "$0")" && pwd)
check='import numpy, scipy, PIL, cv2; assert hasattr(cv2, "CascadeClassifier")'
if [ -n "$RC_PYTHON" ] && "$RC_PYTHON" -c "$check" 2>/dev/null; then echo "$RC_PYTHON"; exit 0; fi
if [ ! -x "$here/.venv/bin/python" ]; then python3 -m venv "$here/.venv" >&2; fi
if ! "$here/.venv/bin/python" -c "$check" 2>/dev/null; then
  "$here/.venv/bin/pip" install -q -r "$here/requirements.txt" >&2
  "$here/.venv/bin/python" -c "$check" || { "$here/.venv/bin/pip" uninstall -y -q opencv-python >&2; "$here/.venv/bin/pip" install -q --force-reinstall -r "$here/requirements.txt" >&2; }
fi
echo "$here/.venv/bin/python"
