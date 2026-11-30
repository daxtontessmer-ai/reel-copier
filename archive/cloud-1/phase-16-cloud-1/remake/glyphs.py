"""Each on-screen word's own glyph shapes, captured from the reel as an alpha mask (font "original").

The reel's font is rarely installed (DfBga's heavy, tightly tracked face is not Inter Display), so a word
redrawn with a stand-in font reads and looks a little different. For an exact remake each word can be drawn
with its captured glyphs instead: the pixels of the word's colour inside its box on a frame where it is fully
on, minus what is that colour anyway (the background around it, read off frames of the words before and
after, and before a build-up word appears). The alpha is softened by one pixel. The capture is used only
while the word's text is unchanged and its font is "original"; change either and the word is drawn with
a real font.
"""
import os

import cv2
import numpy as np
from PIL import Image

from .frames import read_frames


def _cmask(crop, colour, k):
    if colour == "black":
        return crop.max(axis=2) < 45
    g = cv2.cvtColor(np.ascontiguousarray(crop), cv2.COLOR_RGB2GRAY)
    th = cv2.morphologyEx(g, cv2.MORPH_TOPHAT, np.ones((k, k), np.uint8))
    lo = int(os.environ.get("GLYPH_MIN", 175))
    edge = np.concatenate([g[0], g[-1], g[:, 0], g[:, -1]])
    if np.percentile(edge, 90) < 40:
        lo = 100          # a plain dark card (caption on the bars): thin anti-aliased strokes are ink too
    return (crop.min(axis=2) > lo) & (th > 15)


def capture_static(tpl, video, workdir, prefix="w", samples=10):
    """Held captions (track "static": on through whole shots): the per-pixel minimum (white text; maximum for
    black) over frames across the word's time. A moving background drops out, the caption stays: no
    background bits baked into the glyph (DdttsZCqYA5 "same bro" over a white shirt). The pixels are the
    caption whatever OCR read, so no font-coverage check. Returns the indices captured."""
    items = tpl.get("text") or []
    idx = [i for i, it in enumerate(items) if it.get("track") == "static" and it["end"] > it["start"]]
    if not idx:
        return set()
    W, H = tpl["w"], tpl["h"]
    want = {}
    for i in idx:
        it = items[i]
        for k in np.unique(np.linspace(it["start"], it["end"] - 1, samples).astype(int)):
            want.setdefault(int(k), []).append(i)
    acc = {}
    last = max(want)
    for k, f in enumerate(read_frames(video)):
        for i in want.get(k, []):
            x0, y0, x1, y1 = items[i]["box"]
            m = max(4, (y1 - y0) // 6)
            r = (max(0, x0 - m), max(0, y0 - m), min(W, x1 + m), min(H, y1 + m))
            g = cv2.cvtColor(np.ascontiguousarray(f[r[1]:r[3], r[0]:r[2]]), cv2.COLOR_RGB2GRAY)
            light = items[i].get("colour") != "black"
            prev = acc.get(i, (r, None))[1]
            v = g if prev is None else (np.minimum(prev, g) if light else np.maximum(prev, g))
            acc[i] = (r, v)
        if k >= last:
            break
    gdir = os.path.join(workdir, "glyphs")
    os.makedirs(gdir, exist_ok=True)
    from . import textrender as tr
    done = set()
    for i, ((cx0, cy0, cx1, cy1), g) in acc.items():
        it = items[i]
        light = it.get("colour") != "black"
        x = g if light else 255 - g
        th = cv2.morphologyEx(x, cv2.MORPH_TOPHAT, np.ones((15, 15), np.uint8))
        bgp = x[th < 15]
        bg = float(np.median(bgp)) if bgp.size else 0.0
        m = (x > (255 + bg) / 2) & (th > 20)
        x0, y0, x1, y1 = it["box"]
        inbox = np.zeros(m.shape, bool)
        inbox[max(0, y0 - cy0 - 2):y1 - cy0 + 2, max(0, x0 - cx0 - 2):x1 - cx0 + 2] = True
        m &= inbox
        if m.sum() < 20:
            continue
        ys, xs = np.nonzero(m)
        gx0, gy0, gx1, gy1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
        # soft alpha from the brightness ramp (anti-aliased edges), not a hard mask
        a = np.clip((x[gy0:gy1, gx0:gx1].astype(np.float32) - bg) / max(1.0, 255 - bg), 0, 1)
        a *= cv2.dilate(m[gy0:gy1, gx0:gx1].astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        p = os.path.join(gdir, f"{prefix}{i:04d}.png")
        Image.fromarray((a * 255).astype(np.uint8), "L").save(p)
        it["glyph"] = os.path.relpath(p, workdir)
        it["glyph_text"] = it["text"]
        it["glyph_box"] = [int(gx0 + cx0), int(gy0 + cy0), int(gx1 + cx0), int(gy1 + cy0)]
        it["glyph_at"] = list(it["box"])
        it["font_fallback"] = it.get("font_fallback") or (
            it.get("font") if it.get("font") not in (None, "original") else tr.DEFAULT_FONT)
        it["font"] = "original"
        done.add(i)
    return done


def capture(tpl, video, workdir, min_cover=0.6, prefix="w"):
    """Add `glyph` (PNG path), `glyph_text` and `glyph_box` to text items; set font "original"."""
    items = tpl.get("text") or []
    if not items:
        return tpl
    n = tpl["n_frames"]
    W, H = tpl["w"], tpl["h"]
    done = capture_static(tpl, video, workdir, prefix)
    order = sorted((i for i in range(len(items)) if i not in done), key=lambda i: items[i]["start"])
    plan = {}
    for pos, i in enumerate(order):
        it = items[i]
        s, e = it["start"], it["end"]
        if it.get("track") == "stacked":
            mid = e - 1                       # build-up words are complete on the shot's last frame
            ctx = [s - 1] if s > 0 else []
        else:
            mid = s + min(3, max(0, (e - s) // 2))
            ctx = [s - 1, e]
            for p2 in (pos - 2, pos + 2):     # the background, not a neighbouring word, is that colour in all
                if 0 <= p2 < len(order):
                    o = items[order[p2]]
                    if abs(o["start"] - s) < 60 and o.get("track") == it.get("track"):
                        ctx.append((o["start"] + o["end"]) // 2)
        ctx = [k for k in ctx if 0 <= k < n and not (s <= k < e)]
        if it.get("track") == "static":
            # a caption that stays while the footage under it moves: its ink is what stays bright (dark) in
            # every frame of its span; no font drawing needed (its OCR may be wrong)
            ctx = sorted(set(np.linspace(s, max(s, e - 1), 12).astype(int).tolist()) - {mid})
        plan[i] = (mid, ctx)
    if not plan:
        return tpl
    want = {}
    for i, (mid, ctx) in plan.items():
        for k in [mid] + ctx:
            want.setdefault(k, []).append(i)
    crops = {i: {} for i in plan}
    last = max(want)
    for k, f in enumerate(read_frames(video)):
        for i in want.get(k, []):
            x0, y0, x1, y1 = items[i]["box"]
            m = max(4, (y1 - y0) // 6)
            r = (max(0, x0 - m), max(0, y0 - m), min(W, x1 + m), min(H, y1 + m))
            crops[i][k] = (r, f[r[1]:r[3], r[0]:r[2]].copy())
        if k >= last:
            break
    gdir = os.path.join(workdir, "glyphs")
    os.makedirs(gdir, exist_ok=True)
    from . import textrender as tr
    for i, (mid, ctx) in plan.items():
        it = items[i]
        if mid not in crops[i]:
            continue
        (cx0, cy0, cx1, cy1), crop = crops[i][mid]
        x0, y0, x1, y1 = it["box"]
        if it.get("track") == "static":
            st_ = [cv2.cvtColor(np.ascontiguousarray(crops[i][c][1]), cv2.COLOR_RGB2GRAY) for c in [mid] + ctx
                   if c in crops[i] and crops[i][c][1].shape == crop.shape]
            if len(st_) >= 6:
                g_ = np.stack(st_).astype(np.int16)
                if it.get("colour") == "black":
                    m = g_.max(axis=0) < 60
                else:
                    m = g_.min(axis=0) > 165
                    thm = cv2.morphologyEx(np.median(g_, axis=0).astype(np.uint8), cv2.MORPH_TOPHAT,
                                           np.ones((max(15, ((y1 - y0) // 2) | 1),) * 2, np.uint8)) > 15
                    m &= thm
                inbox = np.zeros(m.shape, bool)
                inbox[max(0, y0 - cy0 - 2):y1 - cy0 + 2, max(0, x0 - cx0 - 2):x1 - cx0 + 2] = True
                m &= inbox
                frac = m.sum() / max(1, (x1 - x0) * (y1 - y0))
                if 0.04 <= frac <= 0.6:
                    ys, xs = np.nonzero(m)
                    gx0, gy0, gx1, gy1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
                    a = cv2.GaussianBlur(m[gy0:gy1, gx0:gx1].astype(np.float32), (3, 3), 0.7)
                    p = os.path.join(gdir, f"{prefix}{i:04d}.png")
                    Image.fromarray((a * 255).astype(np.uint8), "L").save(p)
                    it["glyph"] = os.path.relpath(p, workdir)
                    it["glyph_text"] = it["text"]
                    it["glyph_box"] = [int(gx0 + cx0), int(gy0 + cy0), int(gx1 + cx0), int(gy1 + cy0)]
                    it["glyph_at"] = list(it["box"])
                    it["font_fallback"] = it.get("font_fallback") or (
                        it.get("font") if it.get("font") not in (None, "original") else tr.DEFAULT_FONT)
                    it["font"] = "original"
                    continue
        k = max(15, ((y1 - y0) // 2) | 1)
        col = "black" if it.get("colour") == "black" else "white"
        m = _cmask(crop, col, k)
        cm = [_cmask(crops[i][c][1], col, k) for c in ctx if c in crops[i]]
        static = np.logical_and.reduce(cm) if cm else np.zeros_like(m)
        # where the font would draw the word (grown by ~10 % of the height), every pixel of the word's
        # colour is the word (neighbouring captions often cover the same centre pixels, so "static" there
        # is not background); further out only pixels that are not that colour anyway
        try:
            fnt = it.get("font_fallback") or (it.get("font") if it.get("font") not in (None, "original")
                                              else tr.DEFAULT_FONT)
            size, track = tr.fit(it["text"], x1 - x0, y1 - y0, fnt)
            ink = np.asarray(tr.draw_ink(it["text"], size, track, fnt).resize((x1 - x0, y1 - y0))) > 127
        except Exception:
            continue
        near = np.zeros(m.shape, bool)
        r = max(2, int(0.1 * (y1 - y0)))
        ys0, xs0 = y0 - cy0, x0 - cx0
        near[max(0, ys0):ys0 + ink.shape[0], max(0, xs0):xs0 + ink.shape[1]] = \
            ink[max(0, -ys0):, max(0, -xs0):][:m.shape[0] - max(0, ys0), :m.shape[1] - max(0, xs0)]
        near = cv2.dilate(near.astype(np.uint8), np.ones((2 * r + 1, 2 * r + 1), np.uint8)) > 0
        inbox = np.zeros(m.shape, bool)
        inbox[max(0, y0 - cy0 - 2):y1 - cy0 + 2, max(0, x0 - cx0 - 2):x1 - cx0 + 2] = True
        m &= inbox & (near | ~static)
        m &= near | ~static
        g = cv2.cvtColor(np.ascontiguousarray(crop), cv2.COLOR_RGB2GRAY)
        plain = np.percentile(np.concatenate([g[0], g[-1], g[:, 0], g[:, -1]]), 90) < 40
        if not plain:     # on a plain dark card everything bright is the word (thin strokes survive)
            m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)) > 0
        if m.sum() < 20:
            continue
        # sanity: the capture covers most of what the font draws for this word in this box (the stand-in
        # font is only roughly the reel's; on a plain card there is nothing else it could be)
        cap = m[y0 - cy0:y1 - cy0, x0 - cx0:x1 - cx0]
        cover = 0.4 if plain else min_cover
        if cap.shape != ink.shape or (cap & ink).sum() < cover * ink.sum() or cap.sum() > 1.3 * ink.sum():
            continue
        # outside the grown font area: keep only pixels connected to the word
        import scipy.ndimage as ndi
        lab, _ = ndi.label(m)
        core = np.unique(lab[m & near])
        m = np.isin(lab, core[core > 0])
        ys, xs = np.nonzero(m)
        gx0, gy0, gx1, gy1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
        a = cv2.GaussianBlur(m[gy0:gy1, gx0:gx1].astype(np.float32), (3, 3), 0.7)
        p = os.path.join(gdir, f"{prefix}{i:04d}.png")
        Image.fromarray((a * 255).astype(np.uint8), "L").save(p)
        it["glyph"] = os.path.relpath(p, workdir)
        it["glyph_text"] = it["text"]
        it["glyph_box"] = [int(gx0 + cx0), int(gy0 + cy0), int(gx1 + cx0), int(gy1 + cy0)]
        it["glyph_at"] = list(it["box"])          # the word box when captured (a moved box moves the glyphs)
        it["font_fallback"] = it.get("font_fallback") or (
            it.get("font") if it.get("font") not in (None, "original") else tr.DEFAULT_FONT)
        it["font"] = "original"
    return tpl
