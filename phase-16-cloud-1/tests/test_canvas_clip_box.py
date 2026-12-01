#!/usr/bin/env python3
"""Canvas templates (footage in a box on plain bars, e.g. DeDAuufgn2C's 1080 x 1080 box on a 1080 x 1920 black card):
the user's own clip keeps its shape instead of being cut to the original's box.

* a horizontal clip plays full width, 16:9 (1080 x 608), hanging from the box's top edge, nothing cropped;
* a vertical clip gets that box flipped on its side (608 x 1080);
* a clip already shaped like the box, and the original reel's own footage, keep the original box (regress / ownclips);
* canvas "fit": "box" keeps the original box for the user's clips too.

  python3 tests/test_canvas_clip_box.py      # exit 0 when every check passes
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import envguard  # noqa: E402
envguard.reexec_if_needed(__file__)
import numpy as np  # noqa: E402
from remake import render as rd  # noqa: E402

W, H = 1080, 1920
CANVAS = {"box": [0.0, 0.21875, 1.0, 0.78125], "rgb": [0, 0, 0]}     # DeDAu: rows 420..1500, a 1080 x 1080 square
results = []


def expect(name, cond, info=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f"  ({info})" if info else ""), flush=True)


def clip(d, name, w, h):
    p = os.path.join(d, name)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=red:s={w}x{h}:r=24:d=1",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", p], check=True)
    return name


def box(b):
    return b.x0, b.y0, b.x1, b.y1


with tempfile.TemporaryDirectory() as d:
    wide, tall, sq = clip(d, "wide.mp4", 1280, 720), clip(d, "tall.mp4", 720, 1280), clip(d, "sq.mp4", 640, 640)
    b = rd.Boxed({"path": wide, "in": 0, "crop": [0.2, 0, 0.8, 1]}, W, H, 24, d, "s", None, CANVAS)
    expect("horizontal clip: full-width 16:9 box under the caption", box(b) == (0, 420, 1080, 1028), box(b))
    expect("horizontal clip: the planner's square crop is dropped (whole picture shown)", not b.src.crop, b.src.crop)
    f = b.get(0)
    expect("horizontal clip: picture inside the box, plain card outside",
           f[700, 540, 0] > 200 and f[300, 540].max() == 0 and f[1200, 540].max() == 0)
    b = rd.Boxed({"path": tall, "in": 0}, W, H, 24, d, "s", None, CANVAS)
    expect("vertical clip: the box flipped on its side (608 x 1080), centred across", box(b) == (236, 420, 844, 1500), box(b))
    b = rd.Boxed({"path": sq, "in": 0}, W, H, 24, d, "s", None, CANVAS)
    expect("square clip: the original box", box(b) == (0, 420, 1080, 1500), box(b))
    b = rd.Boxed({"path": wide, "in": 0, "original": True}, W, H, 24, d, "s", None, CANVAS)
    expect("the original reel's own footage: the original box (exact remake)", box(b) == (0, 420, 1080, 1500), box(b))
    b = rd.Boxed({"path": wide, "in": 0}, W, H, 24, d, "s", None, dict(CANVAS, fit="box"))
    expect('canvas fit "box": the original box for the user\'s clip too', box(b) == (0, 420, 1080, 1500), box(b))
    b = rd.Boxed(None, W, H, 24, d, "Slot 1", None, CANVAS)
    expect("empty slot: the original box", box(b) == (0, 420, 1080, 1500), box(b))

print(f"{sum(results)}/{len(results)} pass")
sys.exit(0 if all(results) else 1)
