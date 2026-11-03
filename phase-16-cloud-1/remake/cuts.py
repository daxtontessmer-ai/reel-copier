"""Shot structure of a finished reel: hard cuts, matte (inset / cut-out / band) transitions, fades.

Works on small frames (about 240 px wide). Everything is in frame indices of the reference.

* Hard cut at frame k: most 16x9 blocks change *impulsively* into frame k (much more than into k-1 and k+1),
  so motion blur and whip pans (a sustained change) are not cuts.
* Matte transition: a few frames where only part of the picture switches to the next shot (an inset box, a
  band, a cut-out subject) before the rest follows. It is a chain of partial impulses that ends when the
  matte covers the frame. Per frame of the chain we keep the matte: which pixels already show shot B.
  Rect-like mattes are stored as rectangles; others as a small raster.
* Fade to/from black: the picture's luma gain against the last un-faded frame drifts to 0 (or up from 0).
"""
import numpy as np

BX, BY = 16, 9


def block_diffs(small):
    f = small.astype(np.float32)
    n, h, w, _ = f.shape
    bh, bw = h // BY, w // BX
    b = f[:, :bh * BY, :bw * BX].reshape(n, BY, bh, BX, bw, 3).mean(axis=(2, 4))
    d = np.abs(np.diff(b, axis=0)).mean(axis=3)
    z = np.zeros((1, BY, BX), np.float32)
    return np.concatenate([z, d, z])          # d[k] = change into frame k; d[0] = d[n] = 0


def impulses(small):
    d = block_diffs(small)
    n = len(small)
    imp = np.zeros(n)
    big = np.zeros(n)
    for k in range(1, n):
        nb = np.maximum(d[k - 1], d[k + 1])
        imp[k] = ((d[k] > 18) & (d[k] > 2.2 * nb + 4)).mean()
        big[k] = (d[k] > 18).mean()
    return imp, big


def _blur(a, r=2):
    """Box blur (separable) of an HxW(xC) float array."""
    k = 2 * r + 1
    out = a.copy()
    for ax in (0, 1):
        c = np.cumsum(np.pad(out, [(r + 1, r) if i == ax else (0, 0) for i in range(out.ndim)], mode="edge"),
                      axis=ax)
        sl_hi = [slice(None)] * out.ndim
        sl_lo = [slice(None)] * out.ndim
        sl_hi[ax] = slice(k, None)
        sl_lo[ax] = slice(0, -k)
        out = (c[tuple(sl_hi)] - c[tuple(sl_lo)]) / k
    return out


def matte_for(frame, a_ref, b_ref):
    """1 where `frame` looks like shot B (b_ref) rather than shot A (a_ref); small float arrays."""
    F, A, B = (_blur(x.astype(np.float32)) for x in (frame, a_ref, b_ref))
    da = np.abs(F - A).mean(axis=2)
    db = np.abs(F - B).mean(axis=2)
    m = (db + 6 < da).astype(np.float32)
    m = _blur(m, 2)
    return (m > 0.5).astype(np.float32)


def fit_rect(m):
    """If the matte is (close to) an axis-aligned rectangle, return [x0,y0,x1,y1] as fractions, else None."""
    ys, xs = np.nonzero(m > 0.5)
    if len(xs) < 20:
        return None
    h, w = m.shape
    x0, x1 = np.percentile(xs, [0.5, 99.5])
    y0, y1 = np.percentile(ys, [0.5, 99.5])
    x0, y0, x1, y1 = int(x0), int(y0), int(x1) + 1, int(y1) + 1
    inside = m[y0:y1, x0:x1].mean()
    outside = (m.sum() - m[y0:y1, x0:x1].sum()) / max(1, m.size - (y1 - y0) * (x1 - x0))
    if inside > 0.92 and outside < 0.02:
        return [x0 / w, y0 / h, x1 / w, y1 / h]
    return None


def hist_jump(a, b):
    """Bhattacharyya distance of 8x8x8 colour histograms: a real cut changes the palette, fast camera motion
    in one shot mostly does not."""
    import cv2

    def h(x):
        hs = cv2.calcHist([np.ascontiguousarray(x)], [0, 1, 2], None, [8, 8, 8], [0, 256] * 3)
        return cv2.normalize(hs, hs).flatten()
    return float(cv2.compareHist(h(a), h(b), cv2.HISTCMP_BHATTACHARYYA))


def impulse_masks(small):
    d = block_diffs(small)
    n = len(small)
    out = np.zeros((n, BY, BX), bool)
    for k in range(1, n):
        nb = np.maximum(d[k - 1], d[k + 1])
        out[k] = (d[k] > 18) & (d[k] > 2.2 * nb + 4)
    return out, (d > 18)


def detect(small, fps, text_events=()):
    """Return {"cuts": [frames], "transitions": [...], "fades": [...]} for a small-frame array."""
    n = len(small)
    im, bigm = impulse_masks(small)
    imp = im.mean(axis=(1, 2))
    big = bigm[:n].mean(axis=(1, 2))
    ignore = set(text_events)
    event = [k for k in range(1, n) if imp[k] >= 0.12 and k not in ignore]
    is_cut = {k: (imp[k] >= 0.5) or (big[k] >= 0.6 and hist_jump(small[k - 1], small[k]) >= 0.3) for k in event}
    cuts, transitions = [], []
    i = 0
    while i < len(event):
        k = event[i]
        # try a matte chain from k: later events within 8 frames of each other whose impulsive blocks,
        # together with k's, cover the frame
        union = im[k].copy()
        chain_end = None
        j = i + 1
        last = k
        while imp[k] < 0.85 and j < len(event) and event[j] - last <= 12:
            union |= im[event[j]]
            last = event[j]
            if union.mean() >= 0.8 and (im[k] & im[event[j]]).mean() < 0.5 * im[k].mean():
                chain_end = event[j]
                break
            j += 1
        if chain_end is not None:
            a_ref = small[k - 1]
            b_ref = small[min(n - 1, chain_end + 1)]
            mattes = [matte_for(small[t], a_ref, b_ref) for t in range(k, chain_end)]
            transitions.append({"start": k, "end": chain_end, "cover": [float(m.mean()) for m in mattes],
                                "mattes": mattes, "rects": [fit_rect(m) for m in mattes]})
            cuts.append(chain_end)
            i = j + 1
            continue
        if is_cut[k]:
            cuts.append(k)
        i += 1
    fades = detect_fades(small, cuts)
    return {"cuts": cuts, "transitions": transitions, "fades": fades}


def detect_fades(small, cuts):
    """Fade-out to black at the end of a shot / fade-in from black at its start."""
    n = len(small)
    luma = small.astype(np.float32).mean(axis=(1, 2, 3))
    bounds = [0] + list(cuts) + [n]
    fades = []
    for s, e in zip(bounds[:-1], bounds[1:]):
        seg = luma[s:e]
        if len(seg) < 8:
            continue
        ref = np.median(seg[: max(3, len(seg) // 3)])
        if ref < 20:
            continue
        g = seg / ref
        if g[-1] < 0.25:
            # walk back from the end while the gain keeps rising (going back in time)
            i = len(g) - 1
            while i > 0 and g[i - 1] >= g[i] - 0.005 and g[i - 1] < 0.97:
                i -= 1
            if len(g) - i >= 4:
                base = luma[s + i - 1]
                gains = [round(float(min(1.0, luma[t] / base)), 4) for t in range(s + i, e)]
                fades.append({"kind": "out", "start": s + i, "end": e, "gains": gains})
    return fades


def clean_matte(m):
    """Close holes, drop specks and tiny components."""
    import cv2
    h, w = m.shape
    u = (m > 0.5).astype(np.uint8)
    k = max(3, (w // 80) | 1)
    u = cv2.morphologyEx(u, cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    u = cv2.morphologyEx(u, cv2.MORPH_CLOSE, np.ones((2 * k + 1, 2 * k + 1), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(u)
    out = np.zeros_like(u)
    for i in range(1, n):
        if st[i, cv2.CC_STAT_AREA] >= 0.01 * h * w:
            out[lab == i] = 1
    # fill enclosed holes
    inv = (1 - out).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(inv)
    for i in range(1, n):
        x, y, bw, bh, a = st[i]
        if x > 0 and y > 0 and x + bw < w and y + bh < h:
            out[lab == i] = 1
    return out.astype(np.float32)


def _iou(a, b):
    return float((a & b).sum() / max(1, (a | b).sum()))


def _split_panes(m, min_area=0.02, min_iou=0.8):
    """Several separate panels (e.g. three tilted panes of the next clip, DboT 12.4 s) with thin gaps: clean_matte's
    closing would merge them into one box, so each component is cleaned and fitted on its own. Returns
    ({"polys": [...]}, matte) when there are 2+ panels that each fit a rotated rectangle, else None."""
    import cv2
    h, w = m.shape
    u = (m > 0.5).astype(np.uint8)
    k = max(3, (w // 160) | 1)
    u = cv2.morphologyEx(u, cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(u)
    comps = [i for i in range(1, n) if st[i, cv2.CC_STAT_AREA] >= min_area * h * w]
    if len(comps) < 2:
        return None
    polys, canvas = [], np.zeros((h, w), np.uint8)
    for i in comps:
        pts = np.column_stack(np.nonzero(lab == i)[::-1]).astype(np.float32)
        box = cv2.boxPoints(cv2.minAreaRect(pts))
        one = np.zeros((h, w), np.uint8)
        cv2.fillPoly(one, [box.astype(np.int32)], 1)
        if _iou(one > 0, lab == i) < min_iou:
            return None
        polys.append(box)
        canvas |= one
    polys.sort(key=lambda p: float(p[:, 0].mean()))               # left to right
    return {"polys": [[[round(float(x) / w, 4), round(float(y) / h, 4)] for x, y in p] for p in polys]}, \
        canvas.astype(np.float32)


def fit_shape(m):
    """Describe a matte as {"rect": [x0,y0,x1,y1]} (fractions), {"polys": [[[x,y]x4], ...]} (fractions;
    rotated panels) or None (keep the raster). The matte is cleaned first; returns (shape, cleaned)."""
    import cv2
    panes = _split_panes(m)
    if panes is not None:
        return panes
    c = clean_matte(m)
    h, w = c.shape
    b = c > 0.5
    if b.sum() < 0.005 * h * w:
        return None, c
    cols = b.mean(axis=0)
    rows = b.mean(axis=1)
    xs = np.nonzero(cols > 0.5 * cols.max())[0]
    ys = np.nonzero(rows > 0.5 * rows.max())[0]
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    r = np.zeros_like(b)
    r[y0:y1, x0:x1] = True
    if _iou(r, b) >= 0.85:
        return {"rect": [round(x0 / w, 4), round(y0 / h, 4), round(x1 / w, 4), round(y1 / h, 4)]}, r.astype(np.float32)
    n, lab, st, _ = cv2.connectedComponentsWithStats(b.astype(np.uint8))
    polys = []
    canvas = np.zeros((h, w), np.uint8)
    for i in range(1, n):
        pts = np.column_stack(np.nonzero(lab == i)[::-1]).astype(np.float32)
        box = cv2.boxPoints(cv2.minAreaRect(pts))
        polys.append(box)
        cv2.fillPoly(canvas, [box.astype(np.int32)], 1)
    if polys and _iou(canvas > 0, b) >= 0.85:
        return {"polys": [[[round(float(x) / w, 4), round(float(y) / h, 4)] for x, y in p] for p in polys]}, \
            canvas.astype(np.float32)
    return None, c
