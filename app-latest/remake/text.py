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

# tesseract is multi-threaded (OpenMP) by default; we run one per core in parallel
os.environ.setdefault("OMP_THREAD_LIMIT", "1")

import cv2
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


_REC = None
_REC_OFF = False


def _rapid_rec(img):
    """RapidOCR recognition only (the crop is already one word/line): (text, confidence 0-100).
    If the OCR engine can't load (package missing or broken), degrade gracefully: return no text so the
    copy still completes instead of crashing. Static text just won't be auto-detected."""
    global _REC, _REC_OFF
    if _REC_OFF:
        return "", 0.0
    if _REC is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
            _REC = RapidOCR()
        except Exception:
            _REC_OFF = True
            return "", 0.0
    bgr = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    rec = getattr(_REC, "text_recognizer", None)
    if rec is not None:
        # recognition only: older RapidOCR versions ignore use_det/use_cls and run their own detector (drops
        # words) and the 180-degree classifier (short words come back flipped: "us:" -> ":sn")
        out, _ = rec([bgr])
        if out and str(out[0][0]).strip():
            return str(out[0][0]).strip(), 100.0 * float(out[0][1])
        return "", 0.0
    res, _ = _REC(bgr, use_det=False, use_cls=False, use_rec=True)
    if not res:
        return "", 0.0
    # rows are [text, score] (recognition only) or [box, text, score] (this version may still detect)
    rows = sorted(res, key=lambda r: r[0][0][0] if len(r) == 3 else 0)
    txt = " ".join(str(r[-2]).strip() for r in rows)
    score = float(np.mean([float(r[-1]) for r in rows]))
    return txt.strip(), 100.0 * score


def ocr_crop(binary, psm=7, height=60):
    """tesseract on a black-on-white binary image scaled to `height` px; returns (text, mean confidence)."""
    if binary.shape[1] > 14 * max(1, binary.shape[0]) or binary.shape[0] > 6 * max(1, binary.shape[1]):
        return "", 0.0          # a line, not a word: tesseract would take seconds on it
    img = np.where(binary, 0, 255).astype(np.uint8)
    sc = height / max(1, img.shape[0])
    img = cv2.resize(img, (max(1, int(img.shape[1] * sc)), height), interpolation=cv2.INTER_AREA)
    img = cv2.copyMakeBorder(img, 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=255)
    from .verify import reader
    if reader() == "rapidocr":
        return _rapid_rec(img)
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "c.png")
        cv2.imwrite(p, img)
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
    items = _merge_fragments(items)
    items = [it for it in items if it["end"] - it["start"] >= 3]
    want = {}
    for i, it in enumerate(items):
        mid = it["start"] + min(3, (it["end"] - it["start"]) // 2)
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


def _merge_fragments(items):
    """A word that pops in (scales up over a few frames) gives several onset blobs a frame or two apart at the
    same place: merge blobs of one colour that start within 3 frames and overlap; the word lasts as long as
    its biggest fragment."""
    items = sorted(items, key=lambda i: i["start"])
    out = []
    for it in items:
        b = it["box_small"]
        m = next((o for o in out if o["colour"] == it["colour"] and it["start"] - o["start"] <= 3 and
                  _iou_or_inside(o["box_small"], b)), None)
        if m is None:
            it["_area"] = (b[2] - b[0]) * (b[3] - b[1])
            out.append(it)
            continue
        ob = m["box_small"]
        area = (b[2] - b[0]) * (b[3] - b[1])
        if area > m["_area"]:
            m["end"], m["_area"] = it["end"], area
        m["box_small"] = [min(ob[0], b[0]), min(ob[1], b[1]), max(ob[2], b[2]), max(ob[3], b[3])]
        m["_mask"] = None       # re-measured from the full frame
    return out


def _iou_or_inside(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    sa, sb = (a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])
    return ix > 0.3 * min(sa, sb)


def _local_white(crop):
    """White glyphs that are brighter than their surroundings (top-hat), so a pale sky behind is excluded."""
    g = cv2.cvtColor(np.ascontiguousarray(crop), cv2.COLOR_RGB2GRAY)
    k = max(15, (crop.shape[0] // 3) | 1)
    th = cv2.morphologyEx(g, cv2.MORPH_TOPHAT, np.ones((k, k), np.uint8))
    return (crop.min(axis=2) > 180) & (th > 18)


def _measure(it, frame, scale):
    x0, y0, x1, y1 = [v * scale for v in it["box_small"]]
    m = max(scale * 4, int(0.3 * (y1 - y0)))
    H, W = frame.shape[:2]
    cx0, cy0, cx1, cy1 = max(0, x0 - m), max(0, y0 - m), min(W, x1 + m), min(H, y1 + m)
    crop = frame[cy0:cy1, cx0:cx1]
    mask = _local_white(crop) if it["colour"] in ("white", "outlined") else COLOURS[it["colour"]](crop)
    if it.get("_mask") is None:
        sm = np.zeros(mask.shape, bool)
        sm[max(0, y0 - cy0):y1 - cy0, max(0, x0 - cx0):x1 - cx0] = True
    else:
        sm = np.zeros(mask.shape, bool)
        om = np.repeat(np.repeat(it["_mask"], scale, 0), scale, 1)
        sm[y0 - cy0:y0 - cy0 + om.shape[0], x0 - cx0:x0 - cx0 + om.shape[1]] = om
    # whole glyph components that touch the blob
    import scipy.ndimage as ndi
    lab, n = ndi.label(mask)
    touch = np.unique(lab[_dilate(sm, scale, scale) & mask])
    keep = np.isin(lab, touch[touch > 0])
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


def _clean(txt):
    """Drop OCR edge junk: leading quotes/dashes/dots, trailing colons and bars (not part of caption words)."""
    txt = re.sub(r"^[^A-Za-z0-9]+", "", txt.strip())
    txt = re.sub(r"[:;|\-_=~>]+$", "", txt).strip()
    return txt


def _read(binary, always=False):
    """Read a word from its glyph mask. Heavy, tightly tracked fonts read better with thinned strokes, so a
    few variants are tried and the reading with the best confidence x glyph match wins (ties: the reading
    seen most often)."""
    thin = cv2.erode(binary.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0 if min(binary.shape) > 12 else binary
    cands = []
    for i, (img, psm) in enumerate(((thin, 8), (thin, 7), (binary, 8))):
        txt, conf = ocr_crop(img, psm=psm)
        if i == 0 and conf < 40 and not always:     # junk blob: not worth more tries
            return txt.strip(), round(conf, 1), 0
        txt = _clean(txt.strip().strip("\"'‘’“”|"))
        if txt:
            cands.append((txt, conf))
    if not cands:
        return "", 0.0, 0
    from collections import Counter
    seen = Counter(t for t, _ in cands)
    best = max(cands, key=lambda c: (c[1] / 100.0) * (0.5 + glyph_iou(c[0], binary)) + 0.1 * seen[c[0]])
    return best[0], round(best[1], 1), glyph_iou(best[0], binary)


def glyph_iou(text, mask, font=None):
    """Render `text` (fitted to the mask's box) and compare with the mask: real text matches its glyphs."""
    from . import textrender as tr
    font = font or tr.DEFAULT_FONT
    h, w = mask.shape
    try:
        size, track = tr.fit(text, w, h, font)
        ink = tr.draw_ink(text, size, track, font).resize((w, h))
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
