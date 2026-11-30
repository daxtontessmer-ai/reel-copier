"""Where the footage plays: the full frame, or a box on a plain background (letterbox bars, a square video on a
black card with the caption above it, DeDAuufgn2C / DZ-InDltsgq).

Per pixel, the spread of its brightness over the whole reel (frames sampled across every shot): footage varies
from shot to shot, bars and static captions on them do not. Rows / columns where most pixels vary are the box.
The background colour is the median of the non-box pixels. Returns None when the box is (nearly) the frame."""
import numpy as np

from .frames import probe, read_frames

SW = 216


def detect(video, min_bar=0.03):
    info = probe(video)
    W, H = info["w"], info["h"]
    sh = int(round(SW * H / W / 2)) * 2
    n = max(1, info.get("nb_frames") or int(info.get("duration", 10) * info.get("fps", 30)))
    step = max(1, n // 120)
    fr = np.stack([f for i, f in enumerate(read_frames(video, SW, sh)) if i % step == 0]).astype(np.float32)
    lum = fr.mean(axis=3)
    spread = np.percentile(lum, 90, axis=0) - np.percentile(lum, 10, axis=0)
    var = spread > 12
    rows = var.mean(axis=1) > 0.5
    cols = var.mean(axis=0) > 0.5
    if not rows.any() or not cols.any():
        return None
    ys, xs = np.nonzero(rows)[0], np.nonzero(cols)[0]
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    box = [x0 / SW, y0 / sh, x1 / SW, y1 / sh]
    if box[0] < min_bar and box[1] < min_bar and 1 - box[2] < min_bar and 1 - box[3] < min_bar:
        return None
    out = np.ones((sh, SW), bool)
    out[y0:y1, x0:x1] = False
    bg = np.median(fr[:, out], axis=(0, 1)) if out.any() else np.zeros(3)
    # a plain background: (nearly) every outside pixel is the bg colour (captions on the bars are small)
    plain = (np.abs(fr[:, out] - bg).max(axis=2) < 20).mean()
    if plain < 0.85:
        return None
    # snap the box edges to the exact bar edge at full size (frames are scaled: refine on one full frame)
    full = None
    for i, f in enumerate(read_frames(video)):
        if i == n // 2:
            full = f.astype(np.float32)
            break
    if full is not None:
        box = _snap(full, box, bg)
    return {"box": [round(float(v), 4) for v in box], "rgb": [int(round(float(c))) for c in bg],
            "label": "footage plays in a box on a plain background"}


def _snap(full, box, bg, tol=18):
    """Move each box edge to the first full-size row/column (from the bar side) that is not background."""
    H, W = full.shape[:2]
    d = np.abs(full - np.array(bg, np.float32)).max(axis=2) > tol
    x0, y0, x1, y1 = int(box[0] * W), int(box[1] * H), int(box[2] * W), int(box[3] * H)
    r = d[:, x0:x1].mean(axis=1) > 0.6
    c = d[y0:y1].mean(axis=0) > 0.6
    def edge(arr, a, b, forward):
        rng = range(a, b) if forward else range(b - 1, a - 1, -1)
        for i in rng:
            if arr[i]:
                return i if forward else i + 1
        return a if forward else b
    pad = 12
    ny0 = edge(r, max(0, y0 - pad), min(H, y0 + pad), True) if y0 > 0 else 0
    ny1 = edge(r, max(0, y1 - pad), min(H, y1 + pad), False) if y1 < H else H
    nx0 = edge(c, max(0, x0 - pad), min(W, x0 + pad), True) if x0 > 0 else 0
    nx1 = edge(c, max(0, x1 - pad), min(W, x1 + pad), False) if x1 < W else W
    return [nx0 / W, ny0 / H, nx1 / W, ny1 / H]


def is_canvas(layer, cv, W, H, min_iou=0.85):
    """An "overlay" box that is just the canvas box (the footage box on its card) is not a layer."""
    b = layer.get("box")
    if not b and layer.get("keys"):
        k = layer["keys"][0]
        b = [k["x"], k["y"], k["x"] + k["w"], k["y"] + k["h"]]
    if not b:
        return False
    c = [cv["box"][0] * W, cv["box"][1] * H, cv["box"][2] * W, cv["box"][3] * H]
    ix = max(0, min(b[2], c[2]) - max(b[0], c[0])) * max(0, min(b[3], c[3]) - max(b[1], c[1]))
    u = (b[2] - b[0]) * (b[3] - b[1]) + (c[2] - c[0]) * (c[3] - c[1]) - ix
    return ix / max(1, u) >= min_iou
