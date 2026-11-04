#!/usr/bin/env python3
"""Sabotage tests: every permanent check must FAIL on a known-bad input (and pass on the good one).

  python3 tests/test_sabotage.py            # exit 0 when every check behaves

1. structure cut recall:   the DboT template from 305159f (before the fixes) misses the hidden cut and reveals.
2. pane layer count:       the same old template has 1 pane where the original shows 3.
3. pane corner geometry:   the current template's panes refitted as rotated rectangles (the round-2 bug).
4. cut-out traces person:  a cut-out matte replaced by an oval of the same area, vs the person in the frame.
5. dissolve vs matte:      a synthetic 50 % blend is classified `dissolve`, a synthetic subject paste is not.
"""
import json
import os
import subprocess
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
REPO = os.path.dirname(HERE)

from remake import structure as st  # noqa: E402
from remake import cuts  # noqa: E402

VIDEO = os.path.join(REPO, "targets", "DboTvwWBLWT.mp4")
TPL = os.path.join(HERE, "templates", "DboTvwWBLWT")
results = []


def expect(name, cond):
    results.append((name, bool(cond)))
    print(f"{'ok  ' if cond else 'FAIL'} {name}")


good = json.load(open(os.path.join(TPL, "template.json")))
old = json.loads(subprocess.run(["git", "show", "305159f:phase-16-cloud-1/templates/DboTvwWBLWT/template.json"],
                                cwd=REPO, capture_output=True, text=True, check=True).stdout)
ref = st.reference_events(VIDEO)

c_good, c_old = st.cut_check(good, VIDEO, ref), st.cut_check(old, VIDEO, ref)
expect("cut recall passes on the current template", c_good["pass"])
expect(f"cut recall FAILS on the old template (missed {c_old['missed']})", not c_old["pass"])

t_old = st.transition_check(old, VIDEO, TPL)
panes_old = [r for r in t_old["transitions"] if r["frames"] == [296, 308]][0]
expect("pane layer count FAILS on the old template", not panes_old["layers_ok"])

bad = json.loads(json.dumps(good))
for T in bad["transitions"]:
    if T["type"] == "panels":
        for f in T["frames"]:
            if "polys" in f:
                WH = np.array([bad["w"], bad["h"]], np.float32)
                f["polys"] = [[[float(x), float(y)] for x, y in cv2.boxPoints(cv2.minAreaRect(
                    (np.array(p, np.float32) * WH).astype(np.float32))) / WH] for p in f["polys"]]
t_good = st.transition_check(good, VIDEO, TPL)
t_bad = st.transition_check(bad, VIDEO, TPL)
g = [r for r in t_good["transitions"] if r["template_type"] == "panels"][0]
b = [r for r in t_bad["transitions"] if r["template_type"] == "panels"][0]
expect(f"pane corners pass on the current template ({g['pane_corner_error']})", g["pass"])
expect(f"pane corners FAIL on rotated rectangles ({b['pane_corner_error']})", not b["pass"])

# 4. a person traced vs an oval of the same area
from remake import persons  # noqa: E402
from remake.frames import read_frames  # noqa: E402
f = next(read_frames(os.path.join(REPO, "user_clips", "C0133.mp4"), start=15.0, count=1))
f = cv2.resize(f, (240, 135))
pm = persons.person_mask(f)
oval = np.zeros(f.shape[:2], np.float32)
area = float((pm > 0.5).mean()) * oval.size
a = np.sqrt(area / np.pi / 1.6)
cv2.ellipse(oval, (120, 75), (int(a), int(1.6 * a)), 0, 0, 360, 1.0, -1)
iou = lambda x, y: float(((x > 0.5) & (y > 0.5)).sum() / max(1, ((x > 0.5) | (y > 0.5)).sum()))  # noqa: E731
expect("a traced person passes the trace check (IoU >= 0.6)", iou(pm, pm) >= 0.6)
expect(f"an oval FAILS the trace check (IoU {iou(oval, pm):.2f})", iou(oval, pm) < 0.6)

# 5. dissolve vs subject paste (synthetic)
rng = np.random.default_rng(0)
A = (rng.random((90, 160, 3)) * 255).astype(np.uint8)
B = (rng.random((90, 160, 3)) * 255).astype(np.uint8)
A = (cv2.GaussianBlur(A, (0, 0), 3).astype(np.float32) * 0.5).astype(np.uint8)            # two different shots
B = (128 + cv2.GaussianBlur(B, (0, 0), 3).astype(np.float32) * 0.5).astype(np.uint8)
blend = (0.5 * A + 0.5 * B).astype(np.uint8)
paste = A.copy()
paste[20:80, 50:100] = B[20:80, 50:100]
ad, rd, rm = cuts.dissolve_alpha(blend, A, B)
expect(f"a 50 % blend is a dissolve (alpha {ad:.2f}, residual {rd:.1f} < matte {rm:.1f})", rd < 0.75 * rm)
ad, rd, rm = cuts.dissolve_alpha(paste, A, B)
expect(f"a subject paste is NOT a dissolve (residual {rd:.1f} vs matte {rm:.1f})", not rd < 0.75 * rm)

bad_n = sum(1 for _, ok in results if not ok)
print(f"{len(results) - bad_n}/{len(results)} sabotage expectations hold")
sys.exit(1 if bad_n else 0)
