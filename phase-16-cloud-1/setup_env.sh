#!/bin/sh
# Make (or reuse) the copier's own Python env next to this file and print the python to use.
# Reuses $RC_PYTHON (e.g. /workspace/venv-rc16/bin/python) when it already has everything with face finding.
set -e
here=$(cd "$(dirname "$0")" && pwd)
# cv2 must be OpenCV 4 (headless): rapidocr pulls in opencv-python 5, whose DNN module segfaults on the person
# model (cloud session 4). The check runs the person model once, so a broken cv2 is never reused.
check='import numpy, scipy, PIL, cv2; assert hasattr(cv2, "CascadeClassifier"); assert cv2.__version__.startswith("4.")
import sys, os; sys.path.insert(0, os.environ["RC_HERE"]); from remake import persons
persons.person_prob(numpy.zeros((64, 36, 3), numpy.uint8)); assert persons._litert() is not None'
export RC_HERE="$here"
if [ -n "$RC_PYTHON" ] && "$RC_PYTHON" -c "$check" 2>/dev/null; then echo "$RC_PYTHON"; exit 0; fi
if [ ! -x "$here/.venv/bin/python" ]; then python3 -m venv "$here/.venv" >&2; fi
if ! "$here/.venv/bin/python" -c "$check" 2>/dev/null; then
  "$here/.venv/bin/pip" install -q -r "$here/requirements.txt" >&2
  "$here/.venv/bin/pip" uninstall -y -q opencv-python >&2 2>/dev/null || true
  "$here/.venv/bin/python" -c "$check" || { "$here/.venv/bin/pip" uninstall -y -q opencv-python opencv-python-headless >&2; "$here/.venv/bin/pip" install -q --force-reinstall "opencv-python-headless>=4.10,<5" >&2; }
fi
echo "$here/.venv/bin/python"
