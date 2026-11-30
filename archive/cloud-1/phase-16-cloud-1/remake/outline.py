"""Caption outlines: white words drawn with a dark rim (TikTok/Reels caption style), measured per word.

For each white text item, on its middle frame: the word's white pixels (`text._white`), then rings around
them 1..16 px out; the outline is as wide as the rings stay dark (max channel < 80) for >= 75 % of their
pixels. Items with a rim >= 2 px get `outline: {width, rgb}` (the median rim colour) and, when the word is
drawn from captured glyphs, the glyph is captured again as the white pixels the rim encloses, so a white
background touching the word (a shirt) neither eats letters nor joins them.
"""
import os

import cv2
import numpy as np
from PIL import Image

from .frames import read_frames
from .text import _white


def measure(tpl, video, workdir=None, log=None):
    items = [it for it in tpl.get("text", []) if it.get("colour") in ("white", "outlined")
             and not it.get("outline")]
    if not items:
        return 0
    W, H = tpl["w"], tpl["h"]
    want = {}
    for it in items:
        k = it["start"] + min(3, max(0, (it["end"] - it["start"]) // 2))
        want.setdefault(k, []).append(it)
    last = max(want)
    n = 0
    rc = []
    for k, f in enumerate(read_frames(video)):
        for it in want.get(k, []):
            x0, y0, x1, y1 = it["box"]
            h = y1 - y0
            pad = max(18, h // 2)
            cx0, cy0, cx1, cy1 = max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)
            crop = f[cy0:cy1, cx0:cx1]
            wm = _white(crop)
            inner = np.zeros_like(wm)
            inner[y0 - cy0:y1 - cy0, x0 - cx0:x1 - cx0] = True
            word = wm & inner
            if word.sum() < 30:
                continue
            dark = crop.max(axis=2) < 80
            prev = word.astype(np.uint8)
            width, cols, ended = 0, [], False
            for r in range(1, 17):
                d = cv2.dilate(word.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
                ring = (d > 0) & ~(prev > 0)
                prev = d
                if ring.sum() == 0:
                    break
                if dark[ring].mean() >= 0.75:
                    width = r
                    cols.append(np.median(crop[ring & dark], axis=0))
                elif r > 2:
                    ended = True
                    break
            # a rim that never ends is a dark background, not an outline
            if width >= 2 and ended:
                rgb = [int(v) for v in np.median(np.array(cols), axis=0)]
                it["outline"] = {"width": width, "rgb": rgb, "measured": True}
                it["colour"] = "outlined"
                n += 1
            if workdir and it.get("glyph"):
                rc.append((it, crop, (cx0, cy0), dark))
        if k >= last:
            break
    # captions share one style: if most white words have a rim, every caption word gets the reel's rim;
    # if only a few do, those were dark backgrounds
    caps = [it for it in items if it.get("track") == "caption"] or items
    got = [it for it in caps if (it.get("outline") or {}).get("measured")]
    if caps and len(got) >= 0.5 * len(caps):
        w = int(round(np.median([it["outline"]["width"] for it in got])))
        rgb = [int(v) for v in np.median([it["outline"]["rgb"] for it in got], axis=0)]
        for it in caps:
            it["outline"] = {"width": w, "rgb": rgb, "measured": True}
            it["colour"] = "outlined"
        tpl["caption_style"] = {"outline": {"width": w, "rgb": rgb}}
        for it, crop, off, dark in rc:
            if it in caps:
                _recapture(it, crop, off, dark, workdir)
    else:
        for it in items:
            if (it.get("outline") or {}).get("measured"):
                it.pop("outline")
                it["colour"] = "white"
        got = []
    if log:
        log(f"{len(got)} of {len(caps)} caption words have a dark outline"
            + (f" -> all captions: {tpl['caption_style']}" if got else ""))
    return len(got)


def _recapture(it, crop, off, dark, workdir):
    """The word's glyphs = bright pixels inside the region the dark rim encloses."""
    import scipy.ndimage as ndi
    cx0, cy0 = off
    x0, y0, x1, y1 = it["box"]
    rim = cv2.dilate(dark.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    bright = crop.min(axis=2) > 170
    # regions not reachable from the crop border without crossing the rim
    lab, _ = ndi.label(~rim)
    border = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    enclosed = ~np.isin(lab, border) & ~rim
    g = bright & ndi.binary_dilation(enclosed, iterations=2)
    g[:max(0, y0 - cy0 - 4)] = False
    g[y1 - cy0 + 4:] = False
    if g.sum() < 30:
        return
    ys, xs = np.nonzero(g)
    gx0, gy0, gx1, gy1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
    a = cv2.GaussianBlur(g[gy0:gy1, gx0:gx1].astype(np.float32), (3, 3), 0.7)
    p = os.path.join(workdir, it["glyph"])
    Image.fromarray((a * 255).astype(np.uint8), "L").save(p)
    it["glyph_box"] = [int(gx0 + cx0), int(gy0 + cy0), int(gx1 + cx0), int(gy1 + cy0)]
    it["glyph_at"] = list(it["box"])
