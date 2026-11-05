"""Tilted panel transitions ("panes"): the next shot shown through several tilted windows over the
previous one, added one after another, then the next shot takes the whole frame.

measure(video, start, end) classifies each pixel of frames start..end-1 as A (the last clean frame before)
or B (the first clean frame after) at half size, then fits each sizable window a rotated rectangle. The
generic matte fitter merged neighbouring panes (thin gaps) into one straight box; this keeps them apart.
count(video, start, end) is the same measurement as a number of panes per frame (regression check).
"""
import cv2
import numpy as np

from .frames import probe, read_frames


def _masks(video, start, end, scale=0.5):
    info = probe(video)
    w, h = int(info["w"] * scale) // 2 * 2, int(info["h"] * scale) // 2 * 2
    fr = {}
    for k, f in enumerate(read_frames(video, w=w, h=h)):
        if start - 1 <= k <= end:
            fr[k] = cv2.GaussianBlur(f.astype(np.float32), (0, 0), 2)
        if k > end:
            break
    A, B = fr[start - 1], fr[end]
    out = {}
    for k in range(start, end):
        f = fr[k]
        m = ((np.abs(f - B).sum(2) + 12) < np.abs(f - A).sum(2)).astype(np.uint8)
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        out[k] = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    return out, (w, h)


def _panes(m, min_area=0.01):
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    h, w = m.shape
    res = []
    for i in range(1, n):
        if st[i, cv2.CC_STAT_AREA] < min_area * m.size:
            continue
        pts = np.column_stack(np.nonzero(lab == i)[::-1]).astype(np.float32)
        rect = cv2.minAreaRect(pts)
        res.append((rect, cv2.boxPoints(rect)))
    res.sort(key=lambda r: r[0][0][0])
    return res, (w, h)


def measure(video, start, end):
    """[{frame, polys}] (fractions), one rotated rectangle per pane."""
    masks, (w, h) = _masks(video, start, end)
    out = []
    for k in range(start, end):
        res, _ = _panes(masks[k])
        out.append({"frame": k, "polys": [[[round(float(x) / w, 4), round(float(y) / h, 4)] for x, y in box]
                                          for _, box in res],
                    "angles": [round(float(r[2]), 1) for r, _ in res]})
    return out


def count(video, start, end):
    masks, _ = _masks(video, start, end)
    return {k: len(_panes(m)[0]) for k, m in masks.items()}
