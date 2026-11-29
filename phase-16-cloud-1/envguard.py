"""Make any entry point (CLI, UI server, tests) run under a Python that can run the copier (LESSON 61, 64).

/workspace/venv-rc16 carries opencv-python-headless 5.0 (pulled in by rapidocr), which segfaults on the person
model; `reexec_if_needed(__file__)` re-runs the calling script under setup_env.sh's Python in that case.
"""
import os
import sys


def usable_env():
    """True when this Python has the copier's packages and an OpenCV 4 (OpenCV 5 segfaults on the person model)."""
    try:
        import cv2, numpy, scipy, PIL  # noqa: F401,E401
    except ImportError:
        return False
    return cv2.__version__.startswith("4.") and hasattr(cv2, "CascadeClassifier")


def reexec_if_needed(script):
    """Re-exec `script` (with this process's arguments) under setup_env.sh's Python when this one cannot run the
    copier, so `<any python> <script> ...` works without anyone picking the env."""
    if os.environ.get("RC_REEXEC") or usable_env():
        return
    import subprocess
    here = os.path.dirname(os.path.abspath(__file__))
    py = subprocess.run(["sh", os.path.join(here, "setup_env.sh")], capture_output=True, text=True,
                        env=dict(os.environ, RC_PYTHON=sys.executable)).stdout.strip().splitlines()
    if not py or not os.path.exists(py[-1]):
        sys.exit(f"{os.path.basename(script)}: this Python lacks OpenCV 4 / numpy / scipy / Pillow "
                 "and setup_env.sh failed")
    print(f"note: {sys.executable} cannot run the copier; using {py[-1]} (setup_env.sh)", file=sys.stderr)
    os.environ["RC_REEXEC"] = "1"
    os.execv(py[-1], [py[-1], os.path.abspath(script)] + sys.argv[1:])
