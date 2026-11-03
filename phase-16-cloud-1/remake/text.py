"""On-screen text of a finished reel as pop-on words: what, where, when, colour.

Kinetic captions ("one word at a time", or words that pile up into a sentence) are static once they are
on screen, in a flat colour (white or black here). For each colour class we keep a per-frame mask, find the
pixels that switch *on* in one frame and stay on (an onset), group them into word blobs, and follow each
blob until most of it is gone. The wording is read with tesseract on a clean binary crop of the blob.
"""
import os
import re
import subprocess
import tempfile

import numpy as np
from PIL import Image

from .frames import read_frames

def _white(f):
    return (f.min(axis=2) > 205) & ((f.max(axis=2).astype(np.int16) - f.min(axis=2)) < 40)


def _outlined_white(f):
    """White glyphs with a dark outline (caption style): white components whose boundary is mostly next to
    dark pixels, so a white word over a white shirt is still separated from the shirt."""
    import scipy.ndimage as ndi
    w = _white(f)
    k = ndi.binary_dilation(f.max(axis=2) < 70, iterations=2)
    edge = w & ~ndi.binary_erosion(w)
    lab, n = ndi.label(w)
    if n == 0:
        return w
    tot = np.bincount(lab[edge], minlength=n + 1)
    near = np.bincount(lab[edge & k], minlength=n + 1)
    ok = (near >= 0.6 * np.maximum(tot, 1)) & (tot >= 8)
    ok[0] = False
    return ok[lab]


COLOURS = {
    "white": _white,
    "black": lambda f: f.max(axis=2) < 52,
    "outlined": _outlined_white,
}


def _label(mask):
    """Connected components (4-neighbour) of a bool array; returns (labels, count). Pure numpy union-find."""
    import scipy.ndimage as ndi  # optional fast path
    lab, n = ndi.label(mask)
    return lab, n


def _dilate(mask, rx, ry):
    import scipy.ndimage as ndi
    return ndi.binary_dilation(mask, structure=np.ones((2 * ry + 1, 2 * rx + 1), bool))


def ocr_crop(binary, psm=7):
    """tesseract on a black-on-white binary image; returns (text, mean confidence)."""
    img = Image.fromarray(np.where(binary, 0, 255).astype(np.uint8))
    pad = max(20, binary.shape[0] // 2)
    canvas = Image.new("L", (img.width + 2 * pad, img.height + 2 * pad), 255)
    canvas.paste(img, (pad, pad))
    if canvas.height < 60:
        s = 60 / canvas.height
        canvas = canvas.resize((int(canvas.width * s), 60), Image.LANCZOS)
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "c.png")
        canvas.save(p)
        out = subprocess.run(["tesseract", p, "-", "--psm", str(psm), "tsv"], capture_output=True,
                             text=True).stdout
    words, confs = [], []
    for line in out.splitlines()[1:]:
        c = line.split("\t")
        if len(c) >= 12 and c[11].strip() and float(c[10]) >= 0:
            words.append(c[11].strip())
            confs.append(float(c[10]))
    return " ".join(words), (sum(confs) / len(confs) if confs else 0.0)


def detect(video, cuts, n_frames, scale=2, min_px=60, debug=False):
    """Find pop-on text items. Returns a list of dicts with frame spans and full-res boxes."""
    bounds = [0] + list(cuts) + [n_frames]
    items = []
    gen = read_frames(video)
    from .frames import probe
    info = probe(video)
    W, H = info["w"], info["h"]
    fi = 0
    for s, e in zip(bounds[:-1], bounds[1:]):
        frames = []
        while fi < e:
            f = next(gen)
            frames.append(f)
            fi += 1
        small = [f[::scale, ::scale] for f in frames]
        for cname, fn in COLOURS.items():
            masks = np.stack([fn(f) for f in small])            # T x h x w
            T = len(masks)
            # stable = on now and on the next 2 frames (or till the shot ends)
            st = masks.copy()
            for d in (1, 2):
                st[:T - d] &= masks[d:]
            open_items = []
            claimed = np.zeros(st[0].shape, bool)
            for t in range(T):
                # close items whose (eroded) pixels are no longer all on
                released = np.zeros(st[0].shape, bool)
                claimed = np.zeros(st[0].shape, bool)
                for it in open_items:
                    if it["end"] is not None:
                        continue
                    sl = it["_sl"]
                    if masks[t][sl][it["_core"]].mean() < 0.8:
                        it["end"] = s + t
                        released[sl] |= it["_mask"]
                    else:
                        claimed[sl] |= it["_mask"]
                onset = (st[t] & (~masks[t - 1] | released)) if t > 0 else st[0].copy()
                if onset.sum() < min_px:
                    continue
                free = st[t] & ~claimed
                import scipy.ndimage as ndi
                lab, n = _label(_dilate(free, 6, 2))
                objs = ndi.find_objects(lab)
                hit = np.unique(lab[onset & free])
                for li in hit[hit > 0]:
                    sl = objs[li - 1]
                    comp = (lab[sl] == li) & free[sl] & onset[sl]
                    npx = int(comp.sum())
                    if npx < min_px:
                        continue
                    ys, xs = np.nonzero(comp)
                    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
                    hh, ww = y1 - y0, x1 - x0
                    dens = npx / float(hh * ww)
                    if hh < 4 or ww < 3 or dens < 0.12 or dens > 0.85 or hh > small[0].shape[0] * 0.4:
                        continue
                    Y0, X0 = sl[0].start + y0, sl[1].start + x0
                    bsl = (slice(Y0, Y0 + hh), slice(X0, X0 + ww))
                    comp = comp[y0:y1, x0:x1]
                    if t + 3 < T and masks[t + 3][bsl][comp].mean() < 0.8:
                        continue
                    core = ndi.binary_erosion(comp)
                    if core.sum() < 10:
                        core = comp
                    it = {"colour": cname, "start": s + t, "end": None, "shot_end": e,
                          "box_small": [int(X0), int(Y0), int(X0 + ww), int(Y0 + hh)], "_mask": comp, "_core": core,
                          "_sl": bsl}
                    open_items.append(it)
                    claimed[bsl] |= comp
            for it in open_items:
                if it["end"] is None:
                    it["end"] = e
                items.append(it)
    # OCR + full-res boxes: a second pass over the needed frames
    items = [it for it in items if it["end"] - it["start"] >= 3]
    want = {}
    for i, it in enumerate(items):
        mid = it["start"] + min(2, (it["end"] - it["start"]) // 2)
        want.setdefault(mid, []).append(i)
    for k, f in enumerate(read_frames(video)):
        if k in want:
            for i in want[k]:
                _measure(items[i], f, scale)
        if k > max(want, default=-1):
            break
    # read the words in parallel
    from concurrent.futures import ProcessPoolExecutor
    todo = [it for it in items if it.get("_crop") is not None]
    with ProcessPoolExecutor(os.cpu_count() or 2) as ex:
        res = list(ex.map(_read, [it["_crop"] for it in todo], chunksize=8))
    for it, (txt, conf, giou) in zip(todo, res):
        it["text"], it["conf"], it["glyph_iou"] = txt, conf, giou
        it.pop("_crop", None)
    if debug:
        return items
    out = []
    for it in items:
        it.pop("_mask", None)
        it.pop("_core", None)
        it.pop("_sl", None)
        if it.get("text") and re.search(r"[A-Za-z0-9]", it["text"]) and it["conf"] >= 40 and it["glyph_iou"] >= (0.8 if len(it["text"]) <= 1 else 0.45) \
                and it["end"] - it["start"] >= 2:
            out.append(it)
    return _merge(sorted(out, key=lambda x: (x["start"], x["box"][1], x["box"][0])))


def _measure(it, frame, scale):
    x0, y0, x1, y1 = [v * scale for v in it["box_small"]]
    m = scale * 4
    H, W = frame.shape[:2]
    cx0, cy0, cx1, cy1 = max(0, x0 - m), max(0, y0 - m), min(W, x1 + m), min(H, y1 + m)
    crop = frame[cy0:cy1, cx0:cx1]
    mask = COLOURS[it["colour"]](crop)
    # keep the components that overlap the onset blob (upscaled)
    sm = np.zeros(mask.shape, bool)
    om = np.repeat(np.repeat(it["_mask"], scale, 0), scale, 1)
    sm[y0 - cy0:y0 - cy0 + om.shape[0], x0 - cx0:x0 - cx0 + om.shape[1]] = om
    keep = mask & _dilate(sm, scale, scale)
    if keep.sum() < 10:
        it["text"], it["conf"] = "", 0
        return
    ys, xs = np.nonzero(keep)
    bx0, by0, bx1, by1 = xs.min() + cx0, ys.min() + cy0, xs.max() + 1 + cx0, ys.max() + 1 + cy0
    it["box"] = [int(bx0), int(by0), int(bx1), int(by1)]
    it["_crop"] = keep[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    it["text"], it["conf"], it["glyph_iou"] = "", 0, 0
    px = crop[keep]
    it["rgb"] = [int(v) for v in np.median(px, axis=0)]
    if it["colour"] == "outlined":
        it["outline"] = {"width": max(2, round(0.07 * (by1 - by0))), "rgb": [0, 0, 0]}


def _read(binary):
    txt, conf = ocr_crop(binary, psm=7)
    if conf < 60:
        t2, c2 = ocr_crop(binary, psm=8)
        if c2 > conf:
            txt, conf = t2, c2
    txt = txt.strip()
    return txt, round(conf, 1), (glyph_iou(txt, binary) if txt else 0)


def glyph_iou(text, mask):
    """Render `text` (fitted to the mask's box) and compare with the mask: real text matches its glyphs."""
    from . import textrender as tr
    h, w = mask.shape
    try:
        size, track = tr.fit(text, w, h)
        ink = tr.draw_ink(text, size, track).resize((w, h))
    except Exception:
        return 0.0
    g = np.asarray(ink) > 127
    inter = (g & mask).sum()
    uni = (g | mask).sum()
    return round(float(inter / uni), 3) if uni else 0.0


def _merge(items):
    """Drop duplicates (same span, overlapping boxes)."""
    out = []
    for it in items:
        dup = False
        for o in out:
            if o["colour"] == it["colour"] and abs(o["start"] - it["start"]) <= 1 and _iou(o["box"], it["box"]) > 0.5:
                dup = True
                break
        if not dup:
            out.append(it)
    return out


def _iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua else 0
