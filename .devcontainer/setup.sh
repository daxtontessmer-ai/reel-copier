#!/bin/bash
# Create the copier's venv (OpenCV 4 headless, never 5). Safe to re-run.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"
py=$(bash "$root/phase-16-cloud-1/setup_env.sh")
printf '%s\n' "$py" > /tmp/reelcopier-python.txt
echo "Reel Copier Python: $py"
ROOT="$root" "$py" - << 'PY'
import os, sys
import numpy
import cv2
assert cv2.__version__.startswith("4."), cv2.__version__
assert hasattr(cv2, "CascadeClassifier"), "OpenCV has no CascadeClassifier (OpenCV 5 breaks the person model)"
sys.path.insert(0, os.path.join(os.environ["ROOT"], "phase-16-cloud-1"))
from remake import persons
persons.person_prob(numpy.zeros((64, 36, 3), numpy.uint8))
assert persons._litert() is not None, "person model did not load under LiteRT"
print("opencv", cv2.__version__, "person model ok")
PY
