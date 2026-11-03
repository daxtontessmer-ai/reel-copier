"""Word-by-word caption track: one word at a time in a fixed band, each replacing the last.

The generic onset detector in `text.py` loses words when a new word lands on the pixels of the word it
replaces, or when a bright background shares the caption band. Captions of this kind have a stronger
signature: inside one horizontal band, the white-text mask changes all at once when the word changes and
holds still in between. So:

1. white-text mask per frame (brighter than its surroundings: a top-hat, so skies and shirts drop out;
   outlined captions pass too, the outline only makes the top-hat stronger), at half size;
2. the caption band = the rows where such pixels switch on and stay on most often (onsets), over the reel;
3. segments: the band's mask is cut where it changes (IoU with the previous frame < 0.7, the change
   lasting at least one more frame);
4. per segment, the word = the mask components that appear or disappear at the segment's edges (a
   background that stays across the edge is not the word), grouped horizontally around the biggest;
5. tesseract reads the full-size crop on a few frames of the segment (thinned strokes and plain), the
   reading that best matches the glyph shapes wins.
"""
import os

os.environ.setdefault("OMP_THREAD_LIMIT", "1")

import cv2
import numpy as np

from .frames import probe, read_frames


def white_mask(f, k=None):
    """White pixels brighter than their surroundings; k = top-hat size (default: 1/18 of the height)."""
    g = cv2.cvtColor(np.ascontiguousarray(f), cv2.COLOR_RGB2GRAY)
    k = k or max(15, (f.shape[0] // 18) | 1)
    th = cv2.morphologyEx(g, cv2.MORPH_TOPHAT, np.ones((k, k), np.uint8))
    m = (f.min(axis=2) > 180) & (th > 18)
    return cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)) > 0


def band_from_items(items, H, min_items=8):
    """The caption band from words another detector already read: the biggest group of readable white
    words on one line, centred on one column (a talking-head reel's moving white shirt swamps the onset
    profile, the words do not)."""
    import re
    ws = [it for it in items if it.get("colour") in ("white", "outlined") and it.get("conf", 0) >= 70 and
          len(re.sub(r"[^A-Za-z]", "", it.get("text", ""))) >= 2]
    best = []
    for it in ws:
        cy = (it["box"][1] + it["box"][3]) / 2
        hh = it["box"][3] - it["box"][1]
        grp = [o for o in ws if abs((o["box"][1] + o["box"][3]) / 2 - cy) < 0.6 * hh]
        if len(grp) > len(best):
            best = grp
    if len(best) < min_items:
        return None
    cx = np.array([(o["box"][0] + o["box"][2]) / 2 for o in best])
    best = [o for o, c in zip(best, cx) if abs(c - np.median(cx)) < 0.08 * H]
    if len(best) < min_items:
        return None
    y0 = int(np.percentile([o["box"][1] for o in best], 10))
    y1 = int(np.percentile([o["box"][3] for o in best], 90))
    pad = int(0.6 * (y1 - y0))
    return (max(0, y0 - pad) // 2 * 2, min(H, y1 + pad) // 2 * 2)


def find_band(video, scale=2, skip=()):
    """Rows (full-res y0, y1) where white text pops on most, or None."""
    prof = None
    prev = prev2 = None
    for k, f in enumerate(read_frames(video)):
        m = white_mask(f[::scale, ::scale])
        if prof is None:
            prof = np.zeros(m.shape[0])
        if prev2 is not None and not any(a <= k - 1 < b for a, b in skip):
            on = prev & ~prev2 & m          # switched on at k-1 and still on at k
            prof += on.sum(axis=1)
        prev2, prev = prev, m
    if prof is None or prof.max() <= 0:
        return None
    sm = np.convolve(prof, np.ones(9) / 9, "same")
    p = int(np.argmax(sm))
    y0 = p
    while y0 > 0 and sm[y0 - 1] > 0.15 * sm[p]:
        y0 -= 1
    y1 = p
    while y1 < len(sm) - 1 and sm[y1 + 1] > 0.15 * sm[p]:
        y1 += 1
    hgt = y1 - y0 + 1
    # the band must be a text line: not more than a quarter of the frame, and the onsets concentrated in it
    if hgt > 0.25 * len(sm) or sm[y0:y1 + 1].sum() < 0.35 * sm.sum():
        return None
    pad = max(3, int(hgt * 0.6))     # room for ascenders/descenders: a letter must not touch the edge
    return (max(0, y0 - pad) * scale, min(len(sm), y1 + 1 + pad) * scale)


def segments(masks, min_px, start_at=0):
    """Frame spans [s, e) over which the band mask holds still."""
    n = len(masks)
    segs, start = [], None
    for k in range(n):
        on = masks[k].sum() >= min_px
        if start is not None:
            a, b = masks[k - 1], masks[k]
            iou = (a & b).sum() / max(1, (a | b).sum())
            changed = iou < 0.7
            if changed and k + 1 < n:          # a one-frame flicker is not a change
                c = masks[k + 1]
                if (a & c).sum() / max(1, (a | c).sum()) >= 0.85:
                    changed = False
            if not on or changed:
                segs.append((start, k))
                start = None
        if on and start is None:
            start = k
    if start is not None:
        segs.append((start, n))
    return [(a + start_at, b + start_at) for a, b in segs]


def word_mask(masks, s, e, off):
    """The word's pixels in segment [s, e) of `masks` (indices relative to `off`)."""
    import scipy.ndimage as ndi
    seg = masks[s - off:e - off]
    core = seg.mean(axis=0) >= 0.8
    prev = masks[s - off - 1] if s - off > 0 else np.zeros_like(core)
    nxt = masks[e - off] if e - off < len(masks) else np.zeros_like(core)
    edge = core & (~prev | ~nxt)
    lab, n = ndi.label(core, structure=np.ones((3, 3)))
    if n == 0:
        return None
    tot = np.bincount(lab.ravel(), minlength=n + 1)
    hit = np.bincount(lab[edge], minlength=n + 1)
    # a word's letter changes at least partly at one of the edges (a new word rarely covers the old one
    # letter for letter); a background blob that reaches the band's top or bottom is not a letter
    border = np.unique(np.concatenate([lab[0], lab[-1]]))
    ok = (hit >= np.maximum(3, 0.1 * tot))
    ok[border] = False
    ok[0] = False
    keep = ok[lab]
    if keep.sum() == 0:
        return None
    ys, xs = np.nonzero(keep)
    h = ys.max() - ys.min() + 1
    # group horizontally (letters of one word); the group that changed most at the edges is the word
    glab, gn = ndi.label(ndi.binary_dilation(keep, structure=np.ones((3, max(3, int(h * 0.6))), bool)))
    sizes = np.bincount(glab[keep & edge], minlength=gn + 1)
    sizes[0] = 0
    word = keep & (glab == int(np.argmax(sizes)))
    return word


def detect(video, n_frames, skip=(), scale=2, min_frames=2, hints=None):
    """Caption words as text items (same keys as text.detect), or [] if the reel has no caption band.
    `hints`: words another detector read (used to place the band when they agree on one)."""
    band = band_from_items(hints, probe(video)["h"]) if hints else None
    band = band or find_band(video, scale, skip)
    if band is None:
        return []
    Y0, Y1 = band
    info = probe(video)
    W = info["w"]
    k = max(15, (info["h"] // scale // 18) | 1)        # the same top-hat size as on the whole frame
    masks = np.stack([white_mask(f[Y0:Y1:scale, ::scale], k) for f in read_frames(video)])
    min_px = max(40, int(0.02 * masks.shape[1] ** 2))   # band height squared
    segs = [sg for sg in segments(masks, min_px) if sg[1] - sg[0] >= min_frames
            and not any(a <= sg[0] < b for a, b in skip)]
    items = []
    for s, e in segs:
        wm = word_mask(masks, s, e, 0)
        if wm is None or wm.sum() < min_px:
            continue
        ys, xs = np.nonzero(wm)
        box = [int(xs.min() * scale), int(Y0 + ys.min() * scale), int((xs.max() + 1) * scale),
               int(Y0 + (ys.max() + 1) * scale)]
        items.append({"colour": "white", "start": s, "end": e, "shot_end": e, "box": box,
                      "_small": wm, "track": "caption", "band": [int(Y0), int(Y1)]})
    # full-size crops on up to 3 frames per segment, plus the frames just before and after it
    want = {}
    n = len(masks)
    for i, it in enumerate(items):
        s, e = it["start"], it["end"]
        it["_mids"] = sorted({s + (e - s) // 2, min(e - 1, s + 1), max(s, e - 2)})
        # context: frames of the words around it (one word rarely covers the same pixels as 4 others)
        ctx = [s - 1, e]
        for j in (i - 2, i + 2):
            if 0 <= j < len(items) and abs(items[j]["start"] - s) < 60:
                ctx.append((items[j]["start"] + items[j]["end"]) // 2)
        it["_ctx"] = [k for k in ctx if 0 <= k < n]
        it["_raw"] = {}
        for k in it["_mids"] + it["_ctx"]:
            if 0 <= k < n:
                want.setdefault(k, []).append(i)
    last = max(want, default=-1)
    for k, f in enumerate(read_frames(video)):
        for i in want.get(k, []):
            x0, y0, x1, y1 = items[i]["box"]
            m = max(4, (y1 - y0) // 4)
            r = (max(0, x0 - m), max(0, y0 - m), min(f.shape[1], x1 + m), min(f.shape[0], y1 + m))
            items[i]["_raw"][k] = (r, f[r[1]:r[3], r[0]:r[2]].copy())
        if k >= last:
            break
    crops = {i: _crops(it, Y0, scale) for i, it in enumerate(items)}
    from concurrent.futures import ProcessPoolExecutor
    order = [i for i in range(len(items)) if crops[i]]
    with ProcessPoolExecutor(os.cpu_count() or 2) as ex:
        res = list(ex.map(_read_many, [[c[0] for c in crops[i]] for i in order], chunksize=4))
    out = []
    for i, (txt, conf, giou) in zip(order, res):
        it = items[i]
        for k in ("_small", "_raw", "_mids", "_ctx"):
            it.pop(k, None)
        c = crops[i][0]
        it["box"], it["rgb"] = c[1], c[2]
        it["text"], it["conf"], it["glyph_iou"] = txt, conf, giou
        it["_bin"] = c[0]
        out.append(it)
    # the caption font: of the installed candidates, the one whose glyphs match the confident words best;
    # glyph matches are then re-measured with it
    font = pick_font([it for it in out if it["conf"] >= 90 and len(_norm(it["text"])) >= 3])
    from .text import glyph_iou
    for it in out:
        b = it.pop("_bin")
        if font:
            it["font"] = font
            it["glyph_iou"] = max(it["glyph_iou"], glyph_iou(it["text"], b, font)) if it["text"] else 0.0
    return out


FONT_CANDIDATES = ["InterDisplay-Black", "InterDisplay-ExtraBold", "InterDisplay-Bold", "InterDisplay-SemiBold",
                   "InterDisplay-Medium", "Inter-Bold", "Inter-SemiBold", "Inter-Medium"]


def pick_font(items, sample=25):
    from .text import glyph_iou
    from . import textrender as tr
    items = items[:: max(1, len(items) // sample)][:sample]
    if len(items) < 5:
        return None
    best, bs = None, -1
    for f in FONT_CANDIDATES:
        try:
            tr.font_path(f)
        except FileNotFoundError:
            continue
        sc = float(np.median([glyph_iou(it["text"], it["_bin"], f) for it in items]))
        if sc > bs:
            best, bs = f, sc
    return best


def _wh(c):
    return c.min(axis=2) > 175


def _crops(it, Y0, scale):
    """Full-res glyph masks of the item on its middle frames, two ways: white pixels brighter than their
    surroundings (top-hat), and white pixels that change at the word's in or out (a static bright
    background, e.g. snow behind the word, stays across both and drops out)."""
    import scipy.ndimage as ndi
    s, e = it["start"], it["end"]
    raw = it["_raw"]
    out = []
    for k in it["_mids"]:
        if k not in raw:
            continue
        (cx0, cy0, cx1, cy1), crop = raw[k]
        g = cv2.cvtColor(np.ascontiguousarray(crop), cv2.COLOR_RGB2GRAY)
        x0, y0, x1, y1 = it["box"]
        kk = max(15, ((y1 - y0) // 2) | 1)
        th = cv2.morphologyEx(g, cv2.MORPH_TOPHAT, np.ones((kk, kk), np.uint8))
        variants = [_wh(crop) & (th > 15)]
        ctx = [raw[c][1] for c in it.get("_ctx", []) if c in raw]
        if len(ctx) >= 2:
            static = np.ones(g.shape, bool)
            for c in ctx:
                static &= _wh(c)
            em = _wh(crop) & ~static
            em = cv2.morphologyEx(em.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)) > 0
            variants.append(em)
        sm = np.repeat(np.repeat(it["_small"], scale, 0), scale, 1)
        guide = np.zeros(g.shape, bool)
        gy, gx = (Y0 - cy0), (0 - cx0)
        hh, ww = sm.shape
        ys0, xs0 = max(0, -gy), max(0, -gx)
        ys1, xs1 = min(hh, g.shape[0] - gy), min(ww, g.shape[1] - gx)
        if ys1 <= ys0 or xs1 <= xs0:
            continue
        guide[gy + ys0:gy + ys1, gx + xs0:gx + xs1] = sm[ys0:ys1, xs0:xs1]
        near = ndi.binary_dilation(guide, iterations=scale)
        for wm in variants:
            lab, _ = ndi.label(wm)
            touch = np.unique(lab[near & wm])
            keep = np.isin(lab, touch[touch > 0])
            if keep.sum() < 20:
                continue
            ys, xs = np.nonzero(keep)
            box = [int(xs.min() + cx0), int(ys.min() + cy0), int(xs.max() + 1 + cx0), int(ys.max() + 1 + cy0)]
            rgb = [int(v) for v in np.median(crop[keep], axis=0)]
            out.append((keep[ys.min():ys.max() + 1, xs.min():xs.max() + 1], box, rgb))
    return out


def lexicon():
    """English words from tesseract's own dictionary (its word DAWG), cached; empty set if unavailable."""
    import shutil
    import subprocess
    import tempfile
    cache = os.path.join(os.path.expanduser("~"), ".cache", "reelcopier", "eng_words.txt")
    if not os.path.isfile(cache):
        td_dirs = [d for d in ("/usr/share/tesseract-ocr/5/tessdata", "/usr/share/tesseract-ocr/4.00/tessdata",
                               "/usr/share/tessdata", os.environ.get("TESSDATA_PREFIX", "")) if d]
        src = next((os.path.join(d, "eng.traineddata") for d in td_dirs
                    if os.path.isfile(os.path.join(d, "eng.traineddata"))), None)
        if not src or not shutil.which("combine_tessdata") or not shutil.which("dawg2wordlist"):
            return frozenset()
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with tempfile.TemporaryDirectory() as td:
            subprocess.run(["combine_tessdata", "-u", src, os.path.join(td, "eng.")], capture_output=True)
            subprocess.run(["dawg2wordlist", os.path.join(td, "eng.lstm-unicharset"),
                            os.path.join(td, "eng.lstm-word-dawg"), cache + ".tmp"], capture_output=True)
        if not os.path.isfile(cache + ".tmp"):
            return frozenset()
        os.replace(cache + ".tmp", cache)
    with open(cache, encoding="utf-8", errors="ignore") as f:
        return frozenset(w.strip().lower() for w in f if w.strip())


def _lev(a, b, cap=3):
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


_LEXLIST = None
_LEXMAP = {}


def _near(r, k):
    """Dictionary words within k edits of r, apostrophes ignored (rapidfuzz when installed, else a slow
    pure-Python scan)."""
    global _LEXLIST
    if _LEXLIST is None:
        for w in lexicon():
            if w[:1].isalpha() and len(w) <= 20:
                _LEXMAP.setdefault(w.replace("'", ""), set()).add(w)
        _LEXLIST = sorted(_LEXMAP)
    r = r.replace("'", "")
    try:
        from rapidfuzz import process
        from rapidfuzz.distance import Levenshtein
        hits = [m[0] for m in process.extract(r, _LEXLIST, scorer=Levenshtein.distance, score_cutoff=k,
                                              limit=None)]
    except ImportError:
        hits = [w for w in _LEXLIST if abs(len(w) - len(r)) <= k and _lev(r, w, k) <= k]
    return set().union(*[_LEXMAP[h] for h in hits]) if hits else set()


def _aspect(w):
    import functools  # noqa: F401
    if w not in _ASPECT:
        from . import textrender as tr
        im = tr.draw_ink(w, 40, 0.0)
        _ASPECT[w] = im.width / max(1, im.height)
    return _ASPECT[w]


_ASPECT = {}


def _norm(t):
    import re
    return re.sub(r"[^a-z0-9']", "", t.lower().replace("’", "'"))


def _read_many(binaries):
    """Read the word on several frames and masks; the reading with the best confidence x glyph match,
    counting agreement, wins. A reading that is not an English word (or is unsure) is checked against
    dictionary words within two letters of any reading: the one whose rendering matches the glyphs best."""
    from collections import defaultdict
    from .text import _read, glyph_iou
    score = defaultdict(float)
    best = {}
    for b in binaries:
        txt, conf, giou = _read(b, always=True)
        if not txt:
            continue
        sc = (conf / 100.0) * (0.5 + giou)
        score[txt] += sc
        if txt not in best or sc > best[txt][0]:
            best[txt] = (sc, conf, giou)
    if not score:
        return "", 0.0, 0.0
    t = max(score, key=score.get)
    conf, giou = best[t][1], best[t][2]
    lex = lexicon()
    if lex and (_norm(t) not in lex or conf < 80):
        gbest = max(best[x][2] for x in best)
        reads = {_norm(x) for x in score if len(_norm(x)) >= 1 and best[x][2] >= gbest - 0.12}
        cands = set()
        for r in reads:
            cands |= _near(r, 1 if len(r) <= 3 else 2)
        # keep the words whose ink box has the glyphs' aspect (letter spacing varies: +-30 %)
        asps = [b.shape[1] / max(1, b.shape[0]) for b in binaries]
        lr = lambda w: min(abs(np.log(max(1e-3, _aspect(w)) / a)) for a in asps)  # noqa: E731
        dist = lambda w: min(_lev(r.replace("'", ""), w.replace("'", ""), 3) for r in reads)  # noqa: E731
        cands = sorted(cands, key=lambda w: (dist(w),
                                             lr(w)))
        cands = {w for w in cands if lr(w) < 0.3}
        cands = set(sorted(cands, key=lambda w: (dist(w), lr(w)))[:120])
        cands |= {r for r in reads if r in lex}
        if cands:
            def fit(w):
                g = max(glyph_iou(w, b) for b in binaries[:2])     # the middle frame, both masks
                d = dist(w)
                return g - 0.04 * d, g
            scored = sorted(((fit(w), w) for w in cands), reverse=True)
            (sc_w, g_w), w = scored[0]
            if g_w >= giou - 0.01 and (_norm(t) not in lex or g_w > giou + 0.03):
                return w, round(min(conf, 79.0), 1) if w != _norm(t) else conf, round(g_w, 3)
    return t, conf, giou


def merge(generic, caps, min_words=8):
    """Use the caption track where it found a real track (>= min_words words): generic white items that
    sit in the band while a caption is on screen are replaced by the caption word."""
    if len([c for c in caps if c.get("text")]) < min_words:
        return generic
    y0, y1 = caps[0]["band"]
    spans = [(c["start"], c["end"]) for c in caps]
    out = []
    for it in generic:
        cy = (it["box"][1] + it["box"][3]) / 2
        if it["colour"] in ("white", "outlined") and y0 <= cy <= y1 and \
                any(a < it["end"] and it["start"] < b for a, b in spans):
            continue
        out.append(it)
    return sorted(out + caps, key=lambda x: (x["start"], x["box"][1], x["box"][0]))


def in_lexicon(t):
    return _norm(t) in lexicon()
