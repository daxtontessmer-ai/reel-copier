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
    m = ((db + 10 < da) & (db < 40)).astype(np.float32)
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
    # a cut under a static layer (a phone UI, a frame, captions): judged on the blocks that are not static
    d_all = block_diffs(small)
    for k in event:
        if is_cut[k]:
            continue
        win = d_all[max(0, k - 6):min(n, k + 7)]
        static = (np.delete(win, min(6, k - max(0, k - 6)), axis=0) < 4).all(axis=0)
        live = ~static
        if static.mean() >= 0.15 and live.sum() >= 10 and im[k][live].mean() >= 0.6:
            is_cut[k] = True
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
        if chain_end is None and imp[k] < 0.85:
            # a partial change followed by a full cut within 12 frames: a reveal (subject / inset / band) if
            # what changed really is the next shot (those pixels match B, the rest still match A)
            nxt = next((e for e in event[i + 1:] if e - k <= 12 and (imp[e] >= 0.5 or is_cut[e])), None)
            if nxt is not None and _is_reveal(small, k, nxt):
                chain_end = nxt
                j = event.index(nxt)
        if chain_end is not None and not _outside_is_a(small, k, chain_end):
            chain_end = None                 # not a matte: a cut (a tinted cut, or a short shot of its own)
            if is_cut.get(k) or imp[k] >= 0.3:
                cuts.append(k)
            i += 1
            continue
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
    # reveals that start with a small change (a subject stepping in over the old shot): look back from every
    # plain cut for the partial change that began it
    ends = {t["end"] for t in transitions}
    for c in list(cuts):
        if c in ends:
            continue
        lo = max(1, c - 12)
        ks = [k for k in range(lo, c - 1) if imp[k] >= 0.06]
        busy = any(t["start"] <= c <= t["end"] for t in transitions)
        if ks and not busy:
            k = max(ks, key=lambda k: imp[k])
            if _is_reveal(small, k, c):
                a_ref, b_ref = small[k - 1], small[min(n - 1, c + 1)]
                mattes = [matte_for(small[t], a_ref, b_ref) for t in range(k, c)]
                transitions.append({"start": k, "end": c, "cover": [float(m.mean()) for m in mattes],
                                    "mattes": mattes, "rects": [fit_rect(m) for m in mattes], "reveal": True})
    transitions.sort(key=lambda t: t["start"])
    hidden = motion_cuts(small, cuts, [t for tr_ in transitions for t in range(tr_["start"], tr_["end"] + 1)])
    cuts = sorted(set(cuts) | set(hidden))
    fades = detect_fades(small, cuts)
    return {"cuts": cuts, "transitions": transitions, "fades": fades, "hidden_cuts": hidden}


def _outside_is_a(small, k, c):
    """In a matte transition, the part of the frame that is not yet the next shot is still the old one."""
    A = _blur(small[k - 1].astype(np.float32))
    B = _blur(small[min(len(small) - 1, c)].astype(np.float32))
    bad = third = 0
    for t in range(k, c):
        F = _blur(small[t].astype(np.float32))
        da, db = np.abs(F - A).mean(axis=2), np.abs(F - B).mean(axis=2)
        m = db + 6 < da
        if (~m).sum() >= 20 and da[~m].mean() > 30:
            bad += 1
        # every pixel of a matte frame is the old shot or the new one; a third shot in between leaves a big
        # residual (real mattes 2-19, a short shot of its own 25+)
        if float(np.minimum(da, db).mean()) > 22:
            third += 1
    return bad <= 0.3 * (c - k) and third <= 0.5 * (c - k)


def _is_reveal(small, k, c):
    if c - k < 3:
        return False                      # 1-2 frames: motion blur coincidences, not a reveal (real ones run 4+)
    return _is_reveal_(small, k, c)


def _is_reveal_(small, k, c):
    A = _blur(small[k - 1].astype(np.float32))
    B = _blur(small[min(len(small) - 1, c)].astype(np.float32))
    areas = []
    for t in range(k, c):
        F = _blur(small[t].astype(np.float32))
        da, db = np.abs(F - A).mean(axis=2), np.abs(F - B).mean(axis=2)
        m = db + 6 < da
        if m.mean() < 0.03 or m.mean() > 0.95:
            return False
        if float(np.minimum(da, db).mean()) > 22:      # a third picture, not A and B
            return False
        # inside the matte the frame is clearly B (B keeps playing, so not exactly its first frame), outside
        # it is still A
        if db[m].mean() > 0.6 * da[m].mean() or da[~m].mean() > 20:
            return False
        areas.append(m.mean())
        last = m
        # the revealed part must BE the next shot, not just closer to it than to the old one: real reveals
        # sit within 3-24 (8-bit, blurred 160 px) of B even while B plays; coincidences are 33+
        if db[m].mean() > 28:
            return False
    if len(areas) < 2:
        return False
    # outside the matte the frame is A; if B looks the same there too (a static UI / frame / caption layer
    # over a plain cut), nothing was revealed: it is a cut under a static layer, not a matte
    outside = ~last
    return outside.any() and float(np.abs(A - B).mean(axis=2)[outside].mean()) > 15


def _edges(x):
    import cv2
    g = x.mean(axis=2).astype(np.float32)
    return np.hypot(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))


DEBUG_MOTION = False
MOTION_STEADY_MAX = 0.22     # occlusions measured 0.28-0.31 (Ddtts runner), real hidden cuts 0.0-0.14


def motion_cuts(small, cuts, busy=()):
    """Cuts hidden in fast camera motion (a whip/tilt into the next shot): a run of >= 3 frames where most
    of the moving picture changes, with no cut in it, whose content before and after is unrelated (colour
    histogram and coarse picture both jump). A static layer (a phone UI, a frame) is left out of both tests.
    The cut goes on the frame with the biggest change."""
    import cv2
    d = block_diffs(small)
    n = len(small)
    out = []
    cs = set(cuts) | set(busy)

    def layer_at(k):
        """Blocks static for +-40 frames (across other shots): a layer (phone UI, frame), not the scene."""
        w = d[max(0, k - 40):min(n, k + 41)]
        return (w < 4).sum(axis=0) >= 0.9 * len(w)
    def same_scene(c):
        """Frames before vs after the would-be cut c (up to the neighbouring cuts): the best match of the scene
        outside any layer. Someone passing the lens: 0.32-0.36; real cuts: <= 0.22."""
        lo = max([x for x in cs if x < c - 1] or [0])
        hi = min([x for x in cs if x > c + 1] or [n])
        A = list(range(max(lo, c - 25), c - 1, 2))
        B = list(range(c + 2, min(hi, c + 27), 2))
        live = ~layer_at(c)
        return bool(A and B) and max(_continues(small[x], small[y], live) for x in A for y in B) >= 0.27
    k = 1
    while k < n - 1:
        win = d[max(0, k - 8):min(n, k + 9)]
        static = (win < 4).sum(axis=0) >= 0.85 * len(win)            # blocks that never move here
        live = ~static
        if live.sum() < 0.4 * live.size:
            k += 1
            continue
        frac = lambda j: float((d[j][live] > 18).mean())  # noqa: E731
        if frac(k) >= 0.25:
            j = k
            while j + 1 < n and frac(j + 1) >= 0.2:
                j += 1
            if j - k + 1 >= 3 and not any(k - 8 <= c <= j + 1 for c in cs):   # a cut's own blur is no second cut
                a, b = small[max(0, k - 2)], small[min(n - 1, j + 2)]
                h, w = a.shape[:2]
                lm = cv2.resize(live.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST)
                ha = cv2.calcHist([np.ascontiguousarray(a)], [0, 1, 2], lm, [8, 8, 8], [0, 256] * 3)
                hb = cv2.calcHist([np.ascontiguousarray(b)], [0, 1, 2], lm, [8, 8, 8], [0, 256] * 3)
                hj = cv2.compareHist(cv2.normalize(ha, ha), cv2.normalize(hb, hb), cv2.HISTCMP_BHATTACHARYYA)
                coarse = np.abs(_coarse(a) - _coarse(b)).mean() / max(0.3, live.mean())
                # part of the picture that never jumps through the run: something crossed in front of the
                # camera (a runner's legs), the shot carries on behind it
                steady = float((d[k:j + 1][:, live] <= 18).all(axis=0).mean())
                if DEBUG_MOTION:
                    print("motion run", k, j, "hist", round(float(hj), 2), "coarse", round(float(coarse), 1),
                          "steady", round(steady, 3))
                if hj >= 0.4 and coarse > 22 and steady < MOTION_STEADY_MAX:
                    dm = [d[f][live].mean() for f in range(k, j + 1)]
                    c = int(k + np.argmax(dm))
                    if not same_scene(c):
                        out.append(c)
            k = j + 1
        else:
            k += 1
    return out


def _continues(a, b, live=None):
    """Share of the picture that is the same scene before and after (cells that match within a small shift).
    Someone passing close to the lens fills the frame and swings the colours (DdttsZCqYA5 327/354/367), but
    the sky / horizon / ground around them carries on (0.3-0.4); after a real cut almost nothing matches
    (<= 0.15). `live`: block mask of the moving picture (a static layer, e.g. a phone UI, always "matches")."""
    import cv2
    A = cv2.cvtColor(np.ascontiguousarray(a), cv2.COLOR_RGB2GRAY).astype(np.float32)
    B = cv2.cvtColor(np.ascontiguousarray(b), cv2.COLOR_RGB2GRAY).astype(np.float32)
    lv = np.ones((20, 12), bool) if live is None else \
        cv2.resize(live.astype(np.uint8), (12, 20), interpolation=cv2.INTER_NEAREST) > 0
    if not lv.any():
        return 0.0
    best = 0.0
    for dx in range(-6, 7, 3):
        for dy in range(-6, 7, 3):
            c = cv2.resize(np.abs(A - np.roll(np.roll(B, dy, 0), dx, 1)), (12, 20), interpolation=cv2.INTER_AREA)
            best = max(best, float((c[lv] < 10).mean()))
    return best


def _coarse(x):
    import cv2
    g = cv2.cvtColor(np.ascontiguousarray(x), cv2.COLOR_RGB2GRAY)
    return cv2.resize(g, (8, 8), interpolation=cv2.INTER_AREA).astype(np.float32)


def dissolve_alpha(F, A, B):
    """Global blend F ~ A + a (B - A): (a, residual), and the residual of the best binary matte."""
    F, A, B = (_blur(x.astype(np.float32)) for x in (F, A, B))
    D = B - A
    w = np.abs(D).mean(axis=2) > 20
    if w.mean() < 0.05:
        return None, 0, 0
    a = float((((F - A) * D).sum(axis=2))[w].sum() / max(1e-6, (D * D).sum(axis=2)[w].sum()))
    r_dis = np.abs(F - (A + a * D)).mean(axis=2)[w].mean()
    m = (np.abs(F - B).mean(axis=2) < np.abs(F - A).mean(axis=2))[..., None]
    r_mat = np.abs(F - np.where(m, B, A)).mean(axis=2)[w].mean()
    return a, float(r_dis), float(r_mat)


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
    k = max(3, (w // 160) | 1)          # small kernels: a silhouette keeps its shape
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


def fit_quad(pts):
    """The 4-corner outline of a window (a parallelogram or any convex quad, not forced to a rectangle):
    the convex hull simplified until 4 vertices remain; the min-area rectangle if that fails. Corners in
    order (clockwise from the top-left)."""
    import cv2
    hull = cv2.convexHull(pts.reshape(-1, 1, 2).astype(np.float32))
    peri = cv2.arcLength(hull, True)
    quad = None
    for eps in np.linspace(0.005, 0.08, 30):
        ap = cv2.approxPolyDP(hull, eps * peri, True)
        if len(ap) == 4:
            quad = ap.reshape(4, 2)
            break
        if len(ap) < 4:
            break
    if quad is None:
        quad = cv2.boxPoints(cv2.minAreaRect(pts.astype(np.float32)))
    c = quad.mean(axis=0)
    ang = np.arctan2(quad[:, 1] - c[1], quad[:, 0] - c[0])
    quad = quad[np.argsort(ang)]                       # around the centre
    start = int(np.argmin(quad[:, 0] + quad[:, 1]))    # top-left first
    return np.roll(quad, -start, axis=0)


def fit_shape(m, prefer_polys=False):
    """Describe a matte as {"rect": [x0,y0,x1,y1]} (fractions), {"polys": [[[x,y]x4], ...]} (fractions;
    rotated panels) or None (keep the raster). The matte is cleaned first; returns (shape, cleaned)."""
    import cv2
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
    # several separate tilted windows (panes with thin gaps) are panes, even when their union is close to a
    # box: checked before the box so they are not merged into one straight rectangle. Looked for on the
    # matte before hole-closing (closing bridges the thin gaps between panes)
    light = cv2.morphologyEx((m > 0.5).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n0, lab0, st0, _ = cv2.connectedComponentsWithStats(light)
    big = [i for i in range(1, n0) if st0[i, cv2.CC_STAT_AREA] >= 0.01 * h * w]
    tilted, quad = [], []
    for i in big:
        pts = np.column_stack(np.nonzero(lab0 == i)[::-1]).astype(np.float32)
        rr = cv2.minAreaRect(pts)
        a = abs(rr[2]) % 90
        tilted.append(min(a, 90 - a) > 3)
        quad.append(len(pts) / max(1.0, rr[1][0] * rr[1][1]) >= 0.85)     # a window, not a silhouette
    if big and (all(quad) or prefer_polys) and (len(big) >= 2 and any(tilted) or (len(big) == 1 and tilted[0])
                                              or prefer_polys):
        polys, canvas = [], np.zeros((h, w), np.uint8)
        for i in big:
            box = fit_quad(np.column_stack(np.nonzero(lab0 == i)[::-1]))
            polys.append(box)
            cv2.fillPoly(canvas, [box.astype(np.int32)], 1)
        if _iou(canvas > 0, b) >= (0.7 if prefer_polys else 0.8):
            return {"polys": [[[round(float(x) / w, 4), round(float(y) / h, 4)] for x, y in p] for p in polys]}, \
                canvas.astype(np.float32)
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
