"""Text that stays on screen for (most of) the reel: a caption on the bars above a boxed video (DeDAuufgn2C
"Loremaxxing with bro / before marriage nerfes us:"), a title or watermark. The pop-on word detector looks for
text that switches on, so a caption that is there from frame 0 to the end was never found.

Per pixel, the brightness spread over frames sampled across every shot: footage changes from shot to shot, a
static caption does not. Static pixels that stand out from their surroundings (light on dark or dark on light)
form the ink; ink components are grouped into lines, each line read by OCR on its median frame, split into
words at the widest gaps, and given the frames where the line is actually on (its ink matches the median).
Returns text items like the word detector's (track "static")."""
import cv2
import numpy as np

from .frames import probe, read_frames

S = 2            # detect at half size


def _lines(ink, min_h=5, max_h=70):
    """Line boxes (half-size px) from an ink mask: components joined along a row."""
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), 8)
    comps = [st[i] for i in range(1, n)
             if 2 <= st[i, cv2.CC_STAT_HEIGHT] <= max_h and st[i, cv2.CC_STAT_AREA] >= 3]
    if not comps:
        return []
    hs = np.median([c[cv2.CC_STAT_HEIGHT] for c in comps])
    k = np.zeros(ink.shape, np.uint8)
    for c in comps:
        x, y, w, h = c[:4]
        k[y:y + h, x:x + w] = 1
    k = cv2.dilate(k, np.ones((max(1, int(hs * 0.25)), max(3, int(hs * 1.2))), np.uint8))
    n2, _, st2, _ = cv2.connectedComponentsWithStats(k, 8)
    out = []
    for i in range(1, n2):
        x, y, w, h = st2[i, :4]
        if min_h <= h <= max_h and w >= 2.5 * h:
            out.append([int(x), int(y), int(x + w), int(y + h)])
    return out


def _word_spans(mask):
    """Word column spans in a line's ink mask: the column gaps fall into letter gaps and word spaces; split
    at the biggest ratio jump between sorted gap widths (no split when all gaps are alike)."""
    cols = mask.any(axis=0)
    xs = np.nonzero(cols)[0]
    if not len(xs):
        return []
    runs = []                          # (gap width, end of ink before it, start of ink after it)
    for p, q in zip(xs[:-1], xs[1:]):
        if q - p > 1:
            runs.append((int(q - p - 1), int(p) + 1, int(q)))
    rows = np.nonzero(mask.any(axis=1))[0]
    h = rows.max() - rows.min() + 1
    thr = None
    if runs:
        w = sorted(set(r[0] for r in runs))
        jumps = [(b / max(1, a), b) for a, b in zip(w[:-1], w[1:]) if b >= 0.08 * h]
        if jumps:
            ratio, b = max(jumps)
            if ratio >= 1.6:
                thr = b
        elif w[-1] >= 0.15 * h:
            thr = w[-1]
    spans, a = [], int(xs[0])
    for gw, e, st in runs:
        if thr is not None and gw >= thr:
            spans.append((a, e))
            a = st
    spans.append((a, int(xs[-1]) + 1))
    return spans


def _read_word(gray, white):
    """OCR one word crop (both polarities; RapidOCR may run its own detector and drop parts): best read."""
    from .text import _rapid_rec
    best = ("", 0.0)
    for inv in (False, True):
        im = 255 - gray if inv else gray
        sc = 48 / max(1, im.shape[0])
        im = cv2.resize(im, (max(1, int(im.shape[1] * sc)), 48), interpolation=cv2.INTER_AREA)
        pad = int(np.median(np.concatenate([im[0], im[-1]])))
        im = cv2.copyMakeBorder(im, 20, 20, 24, 24, cv2.BORDER_CONSTANT, value=pad)
        t, c = _rapid_rec(im)
        t = "".join(t.split())
        if c > best[1] and t:
            best = (t, c)
    return best


def detect(video, tpl=None, samples=60, min_on=0.6):
    info = probe(video)
    W, H = info["w"], info["h"]
    n = (tpl or {}).get("n_frames") or info.get("nb_frames") or int(info["duration"] * info["fps"])
    step = max(1, n // samples)
    idx, small, full = [], [], []
    for i, f in enumerate(read_frames(video)):
        if i % step == 0:
            idx.append(i)
            small.append(cv2.cvtColor(cv2.resize(f, (W // S, H // S), interpolation=cv2.INTER_AREA),
                                      cv2.COLOR_RGB2GRAY))
            if len(full) < 9 and i % (step * max(1, samples // 9)) == 0:
                full.append(f)
    g = np.stack(small).astype(np.int16)
    spread = np.percentile(g, 95, axis=0) - np.percentile(g, 5, axis=0)
    med = np.median(g, axis=0).astype(np.uint8)
    bg = cv2.medianBlur(med, 31).astype(np.int16)
    ink = (spread < 25) & (np.abs(med.astype(np.int16) - bg) > 70)
    # light-on-dark or dark-on-light only where the surroundings are plain (bars, a card), or the ink is
    # bright white / near black (a caption over footage)
    ink &= (med > 190) | (med < 50)
    medf = np.median(np.stack(full), axis=0).astype(np.uint8)
    items = []
    for x0, y0, x1, y1 in _lines(ink):
        X0, Y0, X1, Y1 = x0 * S, y0 * S, min(W, x1 * S), min(H, y1 * S)
        m = 6
        oy, ox = max(0, Y0 - m), max(0, X0 - m)
        crop = medf[oy:Y1 + m, ox:X1 + m]
        gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
        bgv = float(np.median(gray))
        hi, lo = float(np.percentile(gray, 99)), float(np.percentile(gray, 1))
        white = hi - bgv > bgv - lo
        inkv = hi if white else lo
        lm = (gray > (inkv + bgv) / 2) if white else (gray < (inkv + bgv) / 2)
        # only static pixels (the crop can reach into the footage next to the caption)
        stat = cv2.resize((spread < 25).astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST)
        lm &= cv2.erode(stat, np.ones((5, 5), np.uint8))[oy:oy + lm.shape[0], ox:ox + lm.shape[1]] > 0
        if not lm.any():
            continue
        # frames where the line is on: its ink pixels keep their median value
        on = []
        for k, fr in zip(idx, g):
            mm = ink[y0:y1, x0:x1]
            on.append(bool(mm.any()) and
                      np.abs(fr[y0:y1, x0:x1].astype(np.int16)[mm] - med[y0:y1, x0:x1][mm]).mean() < 25)
        if np.mean(on) < min_on:
            continue
        ks = [k for k, o in zip(idx, on) if o]
        start = 0 if ks[0] <= step else ks[0]
        end = n if ks[-1] >= idx[-1] else min(n, ks[-1] + step)
        rgb = [int(v) for v in np.median(crop[lm], axis=0)]
        rows = np.nonzero(lm.any(axis=1))[0]
        cols = np.nonzero(lm.any(axis=0))[0]
        lbox = [ox + int(cols.min()), oy + int(rows.min()), ox + int(cols.max()) + 1, oy + int(rows.max()) + 1]
        words = []
        for a, b in _word_spans(lm):
            r = np.nonzero(lm[:, a:b].any(axis=1))[0]
            wy0, wy1 = max(0, int(r.min()) - 4), int(r.max()) + 5
            t, c = _read_word(gray[wy0:wy1, max(0, a - 4):b + 4], white)
            if t:
                words.append((t, c, [ox + a, oy + int(r.min()), ox + b, oy + int(r.max()) + 1]))
        if not words or np.mean([c for _, c, _ in words]) < 60 or \
                sum(ch.isalnum() for t, _, _ in words for ch in t) < 2:
            continue
        for li, (t, c, box) in enumerate(words):
            items.append({"colour": "white" if white else "black", "start": int(start), "end": int(end),
                          "shot_end": int(end), "box": box, "line_box": lbox, "word_in_line": li,
                          "track": "static", "text": t, "conf": round(c, 1), "rgb": rgb,
                          "label": "static text (on screen the whole time)"})
    return items


def best_font(items, video_frame, candidates=None):
    """The installed font whose drawing of each word matches the captured ink best (serif vs sans): IoU of
    the word drawn at its box size against the binarised ink, averaged over the words."""
    from . import textrender as tr
    cands = candidates or ["LiberationSerif-Regular", "DejaVuSerif", "Caladea-Regular", "InterDisplay-Regular",
                           "InterDisplay-SemiBold", "InterDisplay-Black", "LiberationSans-Regular", "DejaVuSans"]
    gray = cv2.cvtColor(video_frame, cv2.COLOR_RGB2GRAY)
    best, bs = None, -1
    for fnt in cands:
        try:
            tr.font_path(fnt)
        except FileNotFoundError:
            continue
        sc = []
        for it in items:
            x0, y0, x1, y1 = it["box"]
            if x1 - x0 < 4 or y1 - y0 < 4:
                continue
            crop = gray[y0:y1, x0:x1]
            ink = crop > 128 if it["colour"] == "white" else crop < 128
            try:
                size, track = tr.fit(it["text"], x1 - x0, y1 - y0, fnt)
                d = np.asarray(tr.draw_ink(it["text"], size, track, fnt).resize((x1 - x0, y1 - y0))) > 127
            except Exception:
                continue
            sc.append((d & ink).sum() / max(1, (d | ink).sum()))
        if sc and np.mean(sc) > bs:
            best, bs = fnt, float(np.mean(sc))
    return best, bs
