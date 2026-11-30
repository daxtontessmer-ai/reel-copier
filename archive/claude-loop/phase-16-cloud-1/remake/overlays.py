"""Overlay / PiP layers over the base video: boxes (videos, screenshots, graphics) placed on top of a shot.

Detection (on 270-px-wide frames):
1. Rectangles: in frames sampled every few frames, long straight horizontal and vertical edge runs are paired
   into boxes (top/bottom runs over the same span, joined by left/right runs).
2. Each box is followed frame by frame with a *perimeter score*: the colour step across its four sides
   against the frame's typical gradient. Its presence is the run of frames where the score stays high.
3. A box is an overlay (not a rectangle that belongs to the footage, like a TV or a phone UI) when its
   inside and outside change independently: somewhere in its life the inside changes abruptly while the
   outside does not, or the outside cuts while the inside carries on.
4. Kind: "video" if the inside moves, "photo" (screenshot / graphic) if it is still.
"""
import os

import cv2
import numpy as np
from PIL import Image

from .frames import Writer, read_frames

MW = 270


def _gray(f):
    return cv2.cvtColor(np.ascontiguousarray(f), cv2.COLOR_RGB2GRAY).astype(np.float32)


def _runs(b, min_len, max_gap=2):
    """[start, end) runs of True in a 1-D bool array, at least min_len long (gaps <= max_gap bridged)."""
    out = []
    n = len(b)
    i = 0
    while i < n:
        if b[i]:
            j = i
            gap = 0
            k = i
            while k < n and gap <= max_gap:
                if b[k]:
                    j = k
                    gap = 0
                else:
                    gap += 1
                k += 1
            if j + 1 - i >= min_len:
                out.append((i, j + 1))
            i = j + 1
        else:
            i += 1
    return out


def rects_in(frame):
    """Axis-aligned boxes outlined by straight colour edges in one (small) RGB frame."""
    f = frame.astype(np.float32)
    h, w = f.shape[:2]
    # 3-px colour steps (soft, down-scaled borders): ey[y-1] = step between rows y-2 and y+1
    ey = np.zeros((h - 1, w), np.float32)
    ey[1:-1] = np.abs(f[3:] - f[:-3]).max(axis=2)
    ex = np.zeros((h, w - 1), np.float32)
    ex[:, 1:-1] = np.abs(f[:, 3:] - f[:, :-3]).max(axis=2)
    thr = 20.0
    EY, EX = ey > thr, ex > thr
    hs = []
    for y in range(2, h - 2):
        for a, b in _runs(EY[y - 1], int(0.12 * w), max_gap=6):
            if EY[y - 1, a:b].mean() >= 0.7:
                hs.append((y, a, b))
    hs = _nms_lines(hs)
    boxes = []
    for i, (yt, a1, b1) in enumerate(hs):
        for yb, a2, b2 in hs[i + 1:]:
            if yb - yt < 0.05 * h:
                continue
            x0, x1 = max(a1, a2), min(b1, b2)
            if x1 - x0 < 0.12 * w:
                continue
            # the box's ends: where both lines' edges stop together (within 6 px)
            if abs(a1 - a2) > 6 and abs(b1 - b2) > 6:
                continue
            # left and right sides: a column near each end with >= 70% of the span on an edge
            def side(xc):
                best = None
                for x in range(max(2, xc - 3), min(w - 2, xc + 4)):
                    c = EX[yt:yb, x - 1].mean()
                    if c >= 0.7 and (best is None or c > best[1]):
                        best = (x, c)
                return best
            L, R = side(x0), side(x1)
            if L and R:
                boxes.append((L[0], yt, R[0], yb))
    # boxes from pairs of vertical sides (one horizontal side may be weak: an edge on a matching colour)
    vs = []
    for x in range(2, w - 2):
        for a, b in _runs(EX[:, x - 1], int(0.08 * h), max_gap=6):
            if EX[a:b, x - 1].mean() >= 0.7:
                vs.append((x, a, b))
    vs = _nms_lines(vs)

    def hcov(y, x0, x1):
        return max(EY[yy - 1, x0:x1].mean() for yy in range(max(2, y - 3), min(h - 2, y + 4)))
    for i, (xl, a1, b1) in enumerate(vs):
        for xr, a2, b2 in vs[i + 1:]:
            if xr - xl < 0.12 * w or abs(a1 - a2) > 6 or abs(b1 - b2) > 6:
                continue
            yt, yb = min(a1, a2), max(b1, b2)
            t, bt = hcov(yt, xl, xr), hcov(yb, xl, xr)
            if max(t, bt) >= 0.7 and min(t, bt) >= 0.25:
                boxes.append((xl, yt, xr, yb))

    # a strong vertical edge inside a box (>= 70% of its height, away from its sides) splits it in two
    split = []
    for x0, yt, x1, yb in boxes:
        cov = EX[yt:yb, :].mean(axis=0)
        cut = [x for x in range(x0 + int(0.12 * w), x1 - int(0.05 * w)) if cov[x - 1] >= 0.7 and
               cov[x - 1] >= cov[x - 2] and cov[x - 1] >= cov[x]]
        for c in cut:
            split += [(x0, yt, c, yb), (c, yt, x1, yb)]
        split.append((x0, yt, x1, yb))
    boxes = [b for b in split if b[2] - b[0] >= 0.1 * w]
    # a box cut by a full-width (or full-height) edge line into two boxes that are both found is their
    # union (stacked cards): drop it
    barr = np.array(boxes, np.int32).reshape(-1, 4)
    H_ = np.array(hs, np.int32).reshape(-1, 3)
    V_ = np.array(vs, np.int32).reshape(-1, 3)
    keep = []
    for b in boxes:
        x0, yt, x1, yb = b
        d = np.abs(barr - np.array(b, np.int32))
        union = False
        # top part (x0, yt, x1, y) found for a full-width line y inside the box
        top = barr[(d[:, 0] <= 6) & (d[:, 1] <= 6) & (d[:, 2] <= 6), 3]
        if len(top) and len(H_):
            ln = H_[(H_[:, 0] > yt + 4) & (H_[:, 0] < yb - 4) & (H_[:, 1] <= x0 + 4) & (H_[:, 2] >= x1 - 4), 0]
            union = bool(len(ln)) and bool((np.abs(ln[:, None] - top[None, :]) <= 6).any())
        if not union:
            left = barr[(d[:, 0] <= 6) & (d[:, 1] <= 6) & (d[:, 3] <= 6), 2]
            if len(left) and len(V_):
                ln = V_[(V_[:, 0] > x0 + 4) & (V_[:, 0] < x1 - 4) & (V_[:, 1] <= yt + 4) & (V_[:, 2] >= yb - 4), 0]
                union = bool(len(ln)) and bool((np.abs(ln[:, None] - left[None, :]) <= 6).any())
        if not union:
            keep.append(b)
    return _nms(keep)


def _nms_lines(lines, tol=2):
    """Thick edges give several adjacent rows: keep the middle one of each group."""
    out = []
    for y, a, b in sorted(lines):
        if out and y - out[-1][-1][0] <= tol and abs(a - out[-1][-1][1]) <= 6 and abs(b - out[-1][-1][2]) <= 6:
            out[-1].append((y, a, b))
        else:
            out.append([(y, a, b)])
    return [g[len(g) // 2] for g in out]


def _nms(boxes, tol=4):
    out = []
    for b in sorted(boxes, key=lambda b: -(b[2] - b[0]) * (b[3] - b[1])):
        if all(max(abs(b[i] - o[i]) for i in range(4)) > tol for o in out):
            out.append(b)
    return out


def border_score(frame, box):
    """Fraction of the box outline (2-px steps, all four sides pooled) with a colour step > 24."""
    x0, y0, x1, y1 = box
    f = frame.astype(np.float32)
    h, w = f.shape[:2]
    vals = []
    if y0 >= 2:
        vals.append(np.abs(f[y0 + 1, x0:x1] - f[y0 - 2, x0:x1]).max(axis=1))
    if y1 + 1 < h:
        vals.append(np.abs(f[y1 + 1, x0:x1] - f[y1 - 2, x0:x1]).max(axis=1))
    if x0 >= 2:
        vals.append(np.abs(f[y0:y1, x0 + 1] - f[y0:y1, x0 - 2]).max(axis=1))
    if x1 + 1 < w:
        vals.append(np.abs(f[y0:y1, x1 + 1] - f[y0:y1, x1 - 2]).max(axis=1))
    if not vals:
        return 0.0
    v = np.concatenate(vals)
    return float((v > 24).mean())


def perimeter_score(frame, box):
    x0, y0, x1, y1 = box
    f = frame.astype(np.float32)
    h, w = f.shape[:2]
    if x0 < 1 or y0 < 1 or x1 >= w - 1 or y1 >= h - 1:
        return 0.0
    top = np.abs(f[y0, x0:x1] - f[y0 - 1, x0:x1]).max(axis=1)
    bot = np.abs(f[y1, x0:x1] - f[y1 - 1, x0:x1]).max(axis=1)
    lef = np.abs(f[y0:y1, x0] - f[y0:y1, x0 - 1]).max(axis=1)
    rig = np.abs(f[y0:y1, x1] - f[y0:y1, x1 - 1]).max(axis=1)
    sides = [np.median(top > 20), np.median(bot > 20), np.median(lef > 20), np.median(rig > 20)]
    fr = [(top > 20).mean(), (bot > 20).mean(), (lef > 20).mean(), (rig > 20).mean()]
    return float(np.sort(fr)[1])        # the second-weakest side: robust to one side on a matching colour


def _inside_change(a, b, box):
    x0, y0, x1, y1 = box
    return float(np.abs(a[y0 + 2:y1 - 2, x0 + 2:x1 - 2].astype(np.int16) -
                        b[y0 + 2:y1 - 2, x0 + 2:x1 - 2].astype(np.int16)).mean())


def _outside_change(a, b, box):
    x0, y0, x1, y1 = box
    m = np.ones(a.shape[:2], bool)
    m[max(0, y0 - 3):y1 + 3, max(0, x0 - 3):x1 + 3] = False
    return float(np.abs(a[m].astype(np.int16) - b[m].astype(np.int16)).mean())


def _split_cols(mask, box):
    """Split a box at runs of empty columns (>= 6% of the width) into separate boxes."""
    x0, y0, x1, y1 = box
    col = mask[y0:y1, x0:x1].mean(axis=0) > 0.15
    out = []
    for a, b in _runs(col, max(3, int(0.05 * mask.shape[1]))):
        sub = mask[y0:y1, x0 + a:x0 + b]
        rows = np.nonzero(sub.mean(axis=1) > 0.15)[0]
        if len(rows):
            out.append((x0 + a, y0 + int(rows.min()), x0 + b, y0 + int(rows.max()) + 1))
    return out


def _profile_boxes(mask, min_frac=0.04):
    """Rectangles in a change mask from its column/row coverage profiles (runs > 50% of the peak)."""
    h, w = mask.shape
    out = []
    cols = mask.mean(axis=0)
    for a, b in _runs(cols > 0.5 * max(cols.max(), 1e-6), max(4, int(0.08 * w)), max_gap=2):
        rows = mask[:, a:b].mean(axis=1)
        for c, d in _runs(rows > 0.5 * max(rows.max(), 1e-6), max(4, int(0.05 * h)), max_gap=2):
            sub = mask[c:d, a:b]
            if sub.mean() >= 0.55 and (b - a) * (d - c) >= min_frac * h * w * 0.25:
                out.append((a, c, b, d))
    return out


def event_seeds(mid, cuts):
    """Boxes where part of the picture switches (an overlay appears or leaves) while the rest carries on.
    The change between the frames 2 before and 1 after each impulse is split into rectangles by its
    column and row profiles."""
    g = mid.astype(np.int16)
    n = len(g)
    seeds = []
    for k in range(2, n - 1):
        if k in cuts:
            continue
        dk = np.abs(g[k] - g[k - 1]).max(axis=2)
        nb = np.maximum(np.abs(g[k - 1] - g[k - 2]).max(axis=2), np.abs(g[k + 1] - g[k]).max(axis=2))
        imp = (dk > 30) & (dk > 2 * nb + 8)
        if imp.mean() < 0.01:
            continue
        ch = (np.abs(g[k + 1] - g[k - 2]).max(axis=2) > 30).astype(np.uint8)
        ch = cv2.morphologyEx(ch, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        for bx in _profile_boxes(ch):
            if (bx[2] - bx[0]) * (bx[3] - bx[1]) <= 0.6 * ch.size and imp[bx[1]:bx[3], bx[0]:bx[2]].mean() > 0.2:
                seeds.append((k, bx))
    return seeds


def _interior(f, b, pad=2):
    x0, y0, x1, y1 = b
    return f[y0 + pad:y1 - pad, x0 + pad:x1 - pad].astype(np.int16)


def presence(mid, b, seed, cuts):
    """Frames the box is on screen: from the seed, extend both ways while its inside changes smoothly;
    elsewhere, frames whose inside looks like the seed's (the same overlay shown again)."""
    n = len(mid)
    ref = _interior(mid[seed], b)
    step = lambda k: float(np.abs(_interior(mid[k], b) - _interior(mid[k - 1], b)).mean())
    on = np.zeros(n, bool)
    on[seed] = True
    k = seed + 1
    while k < n and step(k) < 14:
        on[k] = True
        k += 1
    k = seed - 1
    while k >= 0 and step(k + 1) < 14:
        on[k] = True
        k -= 1
    for k in range(n):
        if not on[k] and float(np.abs(_interior(mid[k], b) - ref).mean()) < 10:
            on[k] = True
    return on


def segments(mid, cuts, thr=0.05):
    """Spans between cuts and partial-change events (where some part of the picture switches)."""
    from .cuts import impulse_masks
    small = mid[:, ::2, ::2]
    im, _ = impulse_masks(small)
    imp = im.mean(axis=(1, 2))
    ev = sorted(set([0, len(mid)] + list(cuts) + [k for k in range(1, len(mid)) if imp[k] >= thr]))
    return [(a, b) for a, b in zip(ev[:-1], ev[1:]) if b - a >= 5]


def detect(video, tpl, small=None, step=5):
    W, H, n = tpl["w"], tpl["h"], tpl["n_frames"]
    mh = int(round(MW * H / W / 2)) * 2
    from .frames import load_all
    mid = load_all(video, MW, mh)
    sx, sy = W / MW, H / mh
    cuts = set(s["start"] for s in tpl["slots"][1:])
    segs = segments(mid, cuts)
    meds = [np.median(mid[a:b], axis=0).astype(np.uint8) for a, b in segs]
    area = MW * mh
    cands = []
    for si, (a, b) in enumerate(segs):
        for bx in rects_in(meds[si]):
            ar = (bx[2] - bx[0]) * (bx[3] - bx[1])
            if 0.03 * area <= ar <= 0.6 * area:
                cands.append((si, bx))
    layers = []
    for si, bx in cands:
        ref = _interior(meds[si], bx)
        on_segs = [j for j in range(len(segs))
                   if float(np.abs(_interior(meds[j], bx) - ref).mean()) < 12 and border_score(meds[j], bx) >= 0.45]
        if si not in on_segs:
            on_segs.append(si)
        runs = []
        any_indep = False
        for j in on_segs:
            a, e = segs[j]
            # independence at the span's ends: the inside switches while the outside carries on, or the
            # outside cuts under an inside that carries on
            indep = False
            for kk in (a, e):
                if 1 <= kk < n:
                    i_, o_ = _inside_change(mid[kk - 1], mid[kk], bx), _outside_change(mid[kk - 1], mid[kk], bx)
                    if (i_ > 15 and o_ < 0.6 * i_) or (o_ > 15 and i_ < 0.4 * o_):
                        indep = True
            # the outside must be live footage (a moving base), not a still screen around a screen-in-screen
            outside_live = np.median([_outside_change(mid[k - 1], mid[k], bx) for k in range(a + 1, e)]) > 0.6
            if not outside_live:
                continue
            any_indep |= indep
            ins = [_inside_change(mid[k - 1], mid[k], bx) for k in range(a + 1, e)]
            runs.append({"box_small": list(map(int, bx)), "frame0": int(a), "frame1": int(e), "seg": j,
                         "bscore": border_score(meds[j], bx),
                         "kind": "video" if np.percentile(ins, 75) > 1.0 else "photo"})
        if any_indep:          # one independent appearance makes every appearance of the same box a layer
            layers += runs
    merged = []
    for L in sorted(layers, key=lambda L: (L["frame0"], L["box_small"][0])):
        dup = next((M for M in merged if _biou(L["box_small"], M["box_small"]) > 0.8
                    and L["frame0"] <= M["frame1"] + 1 and M["frame0"] <= L["frame1"] + 1), None)
        if dup:
            dup["frame0"], dup["frame1"] = min(dup["frame0"], L["frame0"]), max(dup["frame1"], L["frame1"])
            if L["kind"] == "video":
                dup["kind"] = "video"
            if L.get("bscore", 0) > dup.get("bscore", 0):
                dup["box_small"], dup["bscore"], dup["seg"] = L["box_small"], L["bscore"], L["seg"]
            continue
        merged.append(L)
    # a box containing two separate layers shown at the same time is their union: drop it; a box nested in
    # one other layer is that layer's content: drop the inner one
    def inside(L):
        return [M for M in merged if M is not L and _contains(L["box_small"], M["box_small"]) and
                M["frame0"] < L["frame1"] and L["frame0"] < M["frame1"]]
    unions = set()
    for L in merged:
        kids = inside(L)
        bx = L["box_small"]
        area = (bx[2] - bx[0]) * (bx[3] - bx[1])
        for a_ in kids:
            for b_ in kids:
                if a_ is not b_ and _biou(a_["box_small"], b_["box_small"]) == 0:
                    ka = sum((k["box_small"][2] - k["box_small"][0]) * (k["box_small"][3] - k["box_small"][1])
                             for k in (a_, b_))
                    if ka >= 0.7 * area:
                        unions.add(id(L))
    keep = [L for L in merged if id(L) not in unions and
            not any(id(M) not in unions and M is not L and _contains(M["box_small"], L["box_small"]) and
                    M["frame0"] < L["frame1"] and L["frame0"] < M["frame1"] for M in merged)]
    # trim each box to its content: sides whose strip looks like the base background (median of the same
    # base group's segments where this box is not shown) move in
    groups = base_groups(mid, tpl["slots"], canvas=tpl.get("canvas"))
    slot_idx = {}
    for i, s_ in enumerate(tpl["slots"]):
        for f in range(s_["start"], s_.get("end", s_["start"] + 1)):
            slot_idx[f] = i
    for L in keep:
        g = next((G for G in groups if slot_idx.get(L["frame0"]) in G), None)
        if not g:
            continue
        mine = meds[L["seg"]]
        # segments of the same base where no detected box overlaps this one
        others = [meds[j] for j, (a, b) in enumerate(segs) if slot_idx.get(a) in g and
                  not any(_biou(L["box_small"], M["box_small"]) > 0 and M["frame0"] <= a < M["frame1"]
                          for M in layers + keep)]
        if len(others) < 2:
            continue
        # a pixel is background if any other segment of the base shows the same thing there (an overlay's
        # content is its own)
        diff = np.min(np.stack([np.abs(mine.astype(np.int16) - o_.astype(np.int16)).max(axis=2) for o_ in others]),
                      axis=0) > 25
        x0, y0, x1, y1 = L["box_small"]
        cols = diff[y0:y1, x0:x1].mean(axis=0) >= 0.25
        rc = _runs(cols, 4, max_gap=1)
        if rc:
            x0, x1 = x0 + rc[0][0], x0 + rc[-1][1]
        rows = diff[y0:y1, x0:x1].mean(axis=1) >= 0.25
        rr = _runs(rows, 4, max_gap=1)
        if rr:
            y0, y1 = y0 + rr[0][0], y0 + rr[-1][1]
        L["box_small"] = [x0, y0, x1, y1]
    # recurring base: overlays over a base clip that is shown once (full-screen B-roll) must also cross a cut
    rec = recurring_slots(mid, tpl)
    keep = [L for L in keep if any(s["start"] <= L["frame0"] < s["end"] for s in tpl["slots"] if s["start"] in rec)
            or any(L["frame0"] < c < L["frame1"] for c in cuts)]
    # boxes during a matte transition are that transition (next clip inset / revealed), not a layer
    mt = [(t["start"], t["end"]) for t in tpl.get("transitions", [])]
    keep = [L for L in keep if not any(a < L["frame1"] and L["frame0"] < e for a, e in mt)]
    # the same content moving to another place right after (a position jump / slide): one layer, keyframed
    def look(L):
        x0, y0, x1, y1 = L["box_small"]
        return cv2.resize(meds[L["seg"]][y0:y1, x0:x1], (24, 40), interpolation=cv2.INTER_AREA).astype(np.int16)
    keep.sort(key=lambda L: L["frame0"])
    chained = []
    for L in keep:
        prev = next((P for P in chained if abs(P["frame1"] - L["frame0"]) <= 1 and P["box_small"] != L["box_small"]
                     and float(np.abs(look(P) - look(L)).mean()) < 14), None)
        if prev:
            prev.setdefault("moves", []).append((L["frame0"], L["box_small"]))
            prev["frame1"] = L["frame1"]
            prev["_last"] = L
            continue
        chained.append(L)
    keep = chained
    # the same box shown again later (same place): one layer slot with several appearances
    groups = []
    for L in sorted(keep, key=lambda L: L["frame0"]):
        g = next((G for G in groups if _biou(G[0]["box_small"], L["box_small"]) > 0.85), None)
        if g:
            g.append(L)
        else:
            groups.append([L])
    keep = []
    for G in groups:
        L = dict(G[0])
        L["appear"] = [[M["frame0"], M["frame1"]] for M in G]
        L["moves"] = [mv for M in G for mv in M.get("moves", [])]
        L["frame0"], L["frame1"] = G[0]["frame0"], G[-1]["frame1"]
        if any(M["kind"] == "video" for M in G):
            L["kind"] = "video"
        keep.append(L)
    out = []
    fps = tpl["fps_num"] / tpl["fps_den"]
    for i, L in enumerate(sorted(keep, key=lambda L: (L["frame0"], L["box_small"][0]))):
        x0, y0, x1, y1 = L["box_small"]
        X0, Y0, X1, Y1 = round(x0 * sx), round(y0 * sy), round(x1 * sx), round(y1 * sy)
        cx, cy = (X0 + X1) / 2 / W, (Y0 + Y1) / 2 / H
        pos = ("top" if cy < 0.4 else "bottom" if cy > 0.6 else "middle") + "-" + \
              ("left" if cx < 0.4 else "right" if cx > 0.6 else "center")
        o = {"id": i + 1, "role": "pip" if L["kind"] == "video" else "overlay", "kind": L["kind"],
             "frame0": L["frame0"], "frame1": L["frame1"],
             "t0": round(L["frame0"] / fps, 3), "t1": round(L["frame1"] / fps, 3),
             "keys": [{"frame": L["frame0"], "x": X0, "y": Y0, "w": X1 - X0, "h": Y1 - Y0, "opacity": 1.0, "hold": True}],
             "radius": 0.0, "border": 0, "border_rgb": [255, 255, 255], "fill": None, "position": pos,
             "appear": L["appear"]}
        for f, (a_, b_, c_, d_) in L.get("moves", []):
            o["keys"].append({"frame": f, "x": round(a_ * sx), "y": round(b_ * sy), "w": round((c_ - a_) * sx),
                              "h": round((d_ - b_) * sy), "opacity": 1.0, "hold": True})
        o["motion"] = "static" if len(o["keys"]) == 1 else f"jumps to {len(o['keys']) - 1} new place(s)"
        spans = ", ".join(f"{a / fps:.2f}-{b / fps:.2f}" for a, b in L["appear"]) + \
            (f" (moves at {', '.join(f'{f / fps:.2f}' for f, _ in L['moves'])} s)" if L.get("moves") else "")
        o["label"] = (f"Layer {o['id']}: {o['kind']}, {'PiP' if o['role'] == 'pip' else 'overlay'} "
                      f"{pos}, {X1 - X0}x{Y1 - Y0}, {spans} s")
        out.append(o)
    return out


def _slot_sig(mid, a, b):
    m = np.median(mid[a:max(a + 1, b)], axis=0).astype(np.uint8)
    m = m[int(m.shape[0] * 0.45):]
    x = cv2.resize(cv2.cvtColor(m, cv2.COLOR_RGB2GRAY), (16, 16)).astype(np.float64).ravel()
    x -= x.mean()
    return x / (np.linalg.norm(x) + 1e-9)


def _edge_sig(mid, a, b):
    import cv2
    fr = np.median(mid[a:b:max(1, (b - a) // 7)], axis=0).astype(np.uint8)
    g = cv2.cvtColor(fr, cv2.COLOR_RGB2GRAY).astype(np.float32)
    g = cv2.resize(g, (64, max(8, int(64 * g.shape[0] / g.shape[1]))))
    e = np.hypot(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))
    e = cv2.GaussianBlur(e, (0, 0), 1.5)
    e = (e - e.mean()) / (e.std() + 1e-6)
    return e.ravel() / np.sqrt(e.size)


def footage_view(mid, canvas):
    """The frames cropped to the canvas box (footage on plain bars / a card), so static bars and captions on them
    do not make every shot look alike."""
    b = (canvas or {}).get("box")
    if not b:
        return mid
    h, w = mid.shape[1:3]
    return mid[:, int(b[1] * h):max(int(b[1] * h) + 2, int(round(b[3] * h))),
               int(b[0] * w):max(int(b[0] * w) + 2, int(round(b[2] * w)))]


def base_groups(mid, slots, thr=0.65, ethr=0.45, canvas=None):
    """Group base slots that show the same footage (an A-roll that keeps coming back, e.g. a talking head).
    Same footage = the same colour layout (correlation of the lower part of the median frames >= thr) AND the
    same structure (edge-map correlation >= ethr), with one hub slot: every member matches the hub (not a
    chain of look-alikes: similar landscapes are not one clip). Needs >= 3 slots. Only the canvas box counts."""
    mid = footage_view(mid, canvas)
    sig = [_slot_sig(mid, s["start"], s["end"]) for s in slots]
    esig = [_edge_sig(mid, s["start"], s["end"]) for s in slots]
    n = len(slots)
    link = [[j for j in range(n) if abs(i - j) >= 2 and float(sig[i] @ sig[j]) >= thr and
             float(esig[i] @ esig[j]) >= ethr] for i in range(n)]
    used, out = set(), []
    for hub in sorted(range(n), key=lambda i: -len(link[i])):
        if hub in used:
            continue
        g = sorted({hub} | {j for j in link[hub] if j not in used})
        if len(g) >= 3:
            out.append(g)
            used |= set(g)
    return out


def recurring_slots(mid, tpl):
    """Start frames of base slots in a recurring group (A-roll)."""
    out = set()
    for g in base_groups(mid, tpl["slots"], canvas=tpl.get("canvas")):
        for i in g:
            out.add(tpl["slots"][i]["start"])
    return out


def _biou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - ix
    return ix / ua if ua else 0


def _contains(big, small, tol=3):
    return big[0] - tol <= small[0] and big[1] - tol <= small[1] and small[2] <= big[2] + tol and \
        small[3] <= big[3] + tol and _biou(big, small) < 0.9


def refine(layers, mid, sx, sy):
    """Per-frame box tracking (+-3 px shift, +-3% size) to catch slides and scale-ins: keyframes where it moves."""
    for o in layers:
        k0 = o["keys"][0]
        b = [round(k0["x"] / sx), round(k0["y"] / sy), round((k0["x"] + k0["w"]) / sx), round((k0["y"] + k0["h"]) / sy)]
        keys = []
        prev = None
        for f in range(o["frame0"], o["frame1"]):
            best, bs = b, perimeter_score(mid[f], b)
            for dx in (-2, 0, 2):
                for dy in (-2, 0, 2):
                    for dw in (-2, 0, 2):
                        c = [b[0] + dx, b[1] + dy, b[2] + dx + dw, b[3] + dy + dw]
                        s = perimeter_score(mid[f], c)
                        if s > bs + 0.05:
                            best, bs = c, s
            b = best
            if prev is None or max(abs(b[i] - prev[i]) for i in range(4)) >= 2:
                keys.append({"frame": f, "x": round(b[0] * sx), "y": round(b[1] * sy), "w": round((b[2] - b[0]) * sx),
                             "h": round((b[3] - b[1]) * sy), "opacity": 1.0})
                prev = list(b)
        if keys:
            keys[0]["x"], keys[0]["y"], keys[0]["w"], keys[0]["h"] = k0["x"], k0["y"], k0["w"], k0["h"]
            o["keys"] = keys
        o["motion"] = "static" if len(o["keys"]) == 1 else f"moves ({len(o['keys'])} keyframes)"


def _into_plate(crop, size):
    """A smaller box's crop placed so that the render's cover-fit of the plate into that box gives the crop back:
    scaled to the plate's height (or width), centred, the rest black (cut away by the cover crop)."""
    pw, ph = size
    h, w = crop.shape[:2]
    sc = ph / h if w / h <= pw / ph else pw / w
    nw, nh = max(2, int(round(w * sc))), max(2, int(round(h * sc)))
    r = cv2.resize(crop, (nw, nh), interpolation=cv2.INTER_LINEAR)
    out = np.zeros((ph, pw, 3), np.uint8)
    x0, y0 = (pw - nw) // 2, (ph - nh) // 2
    out[max(0, y0):max(0, y0) + min(nh, ph), max(0, x0):max(0, x0) + min(nw, pw)] = \
        r[max(0, -y0):max(0, -y0) + min(nh, ph), max(0, -x0):max(0, -x0) + min(nw, pw)]
    return out


def make_originals(tpl, workdir):
    """Each overlay's own pixels cut out of the reference, over all its appearances in order: a box-sized
    clip (pretimed), plus a thumbnail."""
    if not tpl.get("overlays"):
        return tpl
    d = os.path.join(workdir, "overlay_plates")
    os.makedirs(d, exist_ok=True)
    from .render import _box_at
    writers = {}
    for k, f in enumerate(read_frames(tpl["reference"])):
        for o in tpl["overlays"]:
            spans = o.get("appear") or [[o["frame0"], o["frame1"]]]
            if o.get("kind") == "graphic" or not any(a <= k < b for a, b in spans):
                continue           # a graphic's original is its PNG
            x, y, w, h, _ = _box_at(o, k, tpl["w"], tpl["h"])
            w2, h2 = w - w % 2, h - h % 2
            crop = np.ascontiguousarray(f[y:y + h2, x:x + w2])
            if crop.shape[:2] != (h2, w2):
                continue
            if o["id"] in writers and writers[o["id"]].size != (w2, h2):
                crop = _into_plate(crop, writers[o["id"]].size)
            if o["id"] not in writers:
                p = os.path.join(d, f"layer{o['id']:02d}.mp4")
                # a layer that changes size (a split screen going full frame): the plate has its largest box
                # and each frame's crop is scaled into it (the render scales it back into that frame's box)
                big = max(o.get("keys") or [{"w": w2, "h": h2}], key=lambda q: q["w"] * q["h"])
                pw, ph = int(big["w"]) - int(big["w"]) % 2, int(big["h"]) - int(big["h"]) % 2
                writers[o["id"]] = Writer(p, pw, ph, tpl["fps_num"], tpl["fps_den"], crf=8)
                writers[o["id"]].size = (pw, ph)
                if (pw, ph) != (w2, h2):
                    crop = _into_plate(crop, (pw, ph))
                o["original_fill"] = {"path": os.path.relpath(p, workdir), "in": 0, "original": True,
                                      "pretimed": True}
                tp = os.path.join(d, f"layer{o['id']:02d}.jpg")
                Image.fromarray(crop).save(tp)
                o["thumb"] = os.path.relpath(tp, workdir)
            wr = writers[o["id"]]
            if crop.shape != wr.shape:          # the box changed size (a keyframe): fit the first size
                crop = cv2.resize(crop, (wr.shape[1], wr.shape[0]), interpolation=cv2.INTER_AREA)
            wr.write(crop)
    for wr in writers.values():
        wr.close()
    return tpl


def background_patches(tpl, video):
    """For each overlay box: the base picture under it, from frames of the same base group where no overlay
    covers the box (median of up to 40 such frames). None if the box is never uncovered."""
    from .render import _box_at
    ovs = tpl.get("overlays") or []
    if not ovs:
        return {}
    groups = tpl.get("groups") or []
    slot_of = {}
    for s in tpl["slots"]:
        for f in range(s["start"], s["end"]):
            slot_of[f] = s["index"]
    covered = {}
    for o in ovs:
        for a, b in (o.get("appear") or [[o["frame0"], o["frame1"]]]):
            for f in range(a, b):
                covered.setdefault(f, []).append(o)
    want = {}
    for o in ovs:
        if o.get("kind") == "graphic":
            continue           # painted out under its own alpha (plates.py), not replaced by a patch
        x, y, w, h, _ = _box_at(o, o["frame0"], tpl["w"], tpl["h"])
        g = next((G for G in groups if slot_of.get(o["frame0"]) in G["slots"]), None)
        if not g:
            continue
        frames = []
        for s in tpl["slots"]:
            if s["index"] not in g["slots"]:
                continue
            for f in range(s["start"], s["end"]):
                if all(_biou([x, y, x + w, y + h], list(_xyxy(_box_at(c, f, tpl["w"], tpl["h"])))) == 0
                       for c in covered.get(f, [])):
                    frames.append(f)
        if frames:
            sel = frames[:: max(1, len(frames) // 40)][:40]
            for f in sel:
                want.setdefault(f, []).append(o["id"])
    got = {}
    for k, f in enumerate(read_frames(video)):
        for oid in want.get(k, []):
            o = next(o for o in ovs if o["id"] == oid)
            x, y, w, h, _ = _box_at(o, o["frame0"], tpl["w"], tpl["h"])
            got.setdefault(oid, []).append(f[y:y + h, x:x + w])
    return {oid: np.median(np.stack(v), axis=0).astype(np.uint8) for oid, v in got.items()}


def _xyxy(b):
    x, y, w, h = b[:4]
    return x, y, x + w, y + h


def compare(tpl, test, base="."):
    """Per overlay, frame by frame: re-find its box in the render (local search around the template box on
    the colour step at its outline) and compare the render's box content with the original's.
    Reports box IoU (template vs re-found) and the share of frames where the content matches
    (mean abs difference < 12 on 0-255)."""
    from .frames import load_all
    from .render import _box_at
    if not tpl.get("overlays"):
        return []
    W, H = tpl["w"], tpl["h"]
    mh = int(round(MW * H / W / 2)) * 2
    mid = load_all(test, MW, mh)
    ref = load_all(tpl["reference"], MW, mh)
    sx, sy = W / MW, H / mh
    rows = []
    for o in tpl["overlays"]:
        if o.get("kind") == "graphic":
            rows.append(_compare_graphic(dict(o, _base=base), mid, ref, sx, sy, W, H))
            continue
        ious, match, nf = [], 0, 0
        for a, e in (o.get("appear") or [[o["frame0"], o["frame1"]]]):
            for f in range(a, min(e, len(mid))):
                nf += 1
                x, y, w, h, _ = _box_at(o, f, W, H)
                b = [round(x / sx), round(y / sy), round((x + w) / sx), round((y + h) / sy)]
                best, bs = b, border_score(mid[f], b)
                for dx in (-2, -1, 0, 1, 2):
                    for dy in (-2, -1, 0, 1, 2):
                        c = [b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy]
                        s_ = border_score(mid[f], c)
                        if s_ > bs + 0.02:
                            best, bs = c, s_
                ious.append(_biou(b, best))
                if float(np.abs(_interior(mid[f], b) - _interior(ref[f], b)).mean()) < 12:
                    match += 1
        rows.append({"id": o["id"], "frames": ", ".join(f"{a}-{e}" for a, e in (o.get("appear") or [[o["frame0"], o["frame1"]]])),
                     "content_match": round(match / max(1, nf), 3),
                     "mean_iou": round(float(np.mean(ious)), 3) if ious else 0,
                     "min_iou": round(float(np.min(ious)), 3) if ious else 0,
                     "pass": bool(ious) and np.mean(ious) >= 0.9 and match / max(1, nf) >= 0.9})
    return rows


def graphics(video, tpl, workdir, min_len=15, min_px=30):
    """Static graphics drawn over an A-roll (arrows, labels with emoji, stickers): in a span between
    partial-change events, pixels that hold still (the talking head behind them moves) and differ from
    the A-roll's clean background, outside the overlay boxes shown then. One layer per span, stored as a
    transparent PNG (its own alpha), so it can be kept, hidden, moved or replaced like any overlay."""
    from .frames import load_all
    from .render import _box_at
    import scipy.ndimage as ndi
    groups = tpl.get("groups") or []
    if not groups:
        return []
    W, H, n = tpl["w"], tpl["h"], tpl["n_frames"]
    mh = int(round(MW * H / W / 2)) * 2
    mid = load_all(video, MW, mh)
    sx, sy = W / MW, H / mh
    cuts = set(s["start"] for s in tpl["slots"][1:])
    segs = segments(mid, cuts)
    slot_of = {}
    for s in tpl["slots"]:
        for f in range(s["start"], s["end"]):
            slot_of[f] = s["index"]
    aroll = set(i for G in groups for i in G["slots"])
    ovs = tpl.get("overlays") or []

    def boxes_at(f):
        return [_xyxy(_box_at(o, f, W, H)) for o in ovs
                if any(a <= f < b for a, b in (o.get("appear") or [[o["frame0"], o["frame1"]]]))]
    clean = [f for f in range(n) if slot_of.get(f) in aroll and not boxes_at(f)]
    if len(clean) < 10:
        return []
    bg = np.median(mid[clean[:: max(1, len(clean) // 60)]], axis=0).astype(np.int16)
    found = []
    for a, b in segs:
        if b - a < min_len or slot_of.get(a) not in aroll or slot_of.get(b - 1) not in aroll:
            continue
        seg = mid[a:b]
        med = np.median(seg, axis=0).astype(np.int16)
        g = seg.astype(np.float32).mean(axis=3)
        still = g.std(axis=0) < 7
        diff = np.abs(med - bg).max(axis=2) > 45
        m = still & diff
        for x0, y0, x1, y1 in boxes_at(a):
            m[max(0, int(y0 / sy) - 2):int(y1 / sy) + 2, max(0, int(x0 / sx) - 2):int(x1 / sx) + 2] = False
        m = ndi.binary_opening(m, iterations=1)
        lab, k = ndi.label(ndi.binary_dilation(m, iterations=3))
        keep = np.zeros_like(m)
        for i, sl in enumerate(ndi.find_objects(lab), 1):
            comp = (lab[sl] == i) & m[sl]
            if comp.sum() >= min_px:
                keep[sl] |= comp
        if keep.sum() < min_px:
            continue
        found.append((a, b, keep))
    # the same graphic over consecutive spans (a caption change splits the span): one layer
    merged = []
    for a, b, m in found:
        P = merged[-1] if merged else None
        if P and a - P[1] <= 1 and (P[2] & m).sum() >= 0.6 * min(P[2].sum(), m.sum()):
            merged[-1] = (P[0], b, P[2] | m)
        else:
            merged.append((a, b, m))
    if not merged:
        return []
    # full-res pixels: median of the span's frames against the clean background
    want = {}
    # a graphic is drawn on top of a shot: it comes or goes inside the shot (a span that is exactly a whole
    # slot is the footage itself standing still), and it is not a big part of the frame
    bounds = set([0, n] + [s["start"] for s in tpl["slots"]] + [s["end"] for s in tpl["slots"]])
    def boxfrac(m):
        ys, xs = np.nonzero(m)
        return (ys.max() - ys.min() + 1) * (xs.max() - xs.min() + 1) / m.size
    merged = [(a, b, m) for a, b, m in merged
              if not (a in bounds and b in bounds) and boxfrac(m) <= 0.15 and m.sum() >= 4 * min_px]
    if not merged:
        return []
    for gi, (a, b, m) in enumerate(merged):
        for f in range(a, b, max(1, (b - a) // 12)):
            want.setdefault(f, []).append(("g", gi))
    for f in clean[:: max(1, len(clean) // 24)]:
        want.setdefault(f, []).append(("bg", 0))
    acc = {}
    for k, fr in enumerate(read_frames(video)):
        for kind, gi in want.get(k, []):
            acc.setdefault((kind, gi), []).append(fr)
        if k >= max(want):
            break
    bgf = np.median(np.stack(acc[("bg", 0)]), axis=0).astype(np.int16)
    d = os.path.join(workdir, "overlay_plates")
    os.makedirs(d, exist_ok=True)
    fps = tpl["fps_num"] / tpl["fps_den"]
    out = []
    next_id = max([o["id"] for o in ovs], default=0) + 1
    for gi, (a, b, m) in enumerate(merged):
        st = np.stack(acc[("g", gi)])
        medf = np.median(st, axis=0).astype(np.int16)
        guide = cv2.resize(cv2.dilate(m.astype(np.uint8), np.ones((3, 3), np.uint8)), (W, H),
                           interpolation=cv2.INTER_NEAREST) > 0
        stillf = st.astype(np.float32).mean(axis=3).std(axis=0) < 25   # the flat-colour test below drops footage
        alpha = guide & stillf & (np.abs(medf - bgf).max(axis=2) > 35)
        alpha = cv2.morphologyEx(alpha.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) > 0
        alpha = _flat_parts(alpha, medf.clip(0, 255).astype(np.uint8))
        ys, xs = np.nonzero(alpha)
        if len(ys) < min_px:
            continue
        x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max() + 1), int(ys.max() + 1)
        al = cv2.GaussianBlur(alpha[y0:y1, x0:x1].astype(np.float32), (3, 3), 0)
        rgba = np.dstack([medf[y0:y1, x0:x1].clip(0, 255).astype(np.uint8), (al * 255).astype(np.uint8)])
        oid = next_id + len(out)
        p = os.path.join(d, f"graphic{oid:02d}.png")
        Image.fromarray(rgba, "RGBA").save(p)
        rel = os.path.relpath(p, workdir)
        cx, cy = (x0 + x1) / 2 / W, (y0 + y1) / 2 / H
        pos = ("top" if cy < 0.4 else "bottom" if cy > 0.6 else "middle") + "-" + \
              ("left" if cx < 0.4 else "right" if cx > 0.6 else "center")
        o = {"id": oid, "role": "overlay", "kind": "graphic", "frame0": a, "frame1": b,
             "t0": round(a / fps, 3), "t1": round(b / fps, 3),
             "keys": [{"frame": a, "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0, "opacity": 1.0, "hold": True}],
             "radius": 0.0, "border": 0, "border_rgb": [255, 255, 255], "position": pos, "appear": [[a, b]],
             "motion": "static", "fill": {"path": rel, "in": 0.0, "original": True},
             "original_fill": {"path": rel, "in": 0.0, "original": True}, "thumb": rel,
             "alpha_px": int(alpha.sum()),
             "label": f"Layer {oid}: graphic (transparent PNG), {pos}, {x1 - x0}x{y1 - y0}, "
                      f"{a / fps:.2f}-{b / fps:.2f} s"}
        out.append(o)
    return out


def _flat_parts(alpha, rgb, min_flat=0.6):
    """Keep the parts of a graphic's alpha that look drawn, not filmed: groups (letters of a label, an arrow,
    an emoji next to its word) whose pixels are mostly white, black or strongly saturated. A still bit of
    the footage behind (hair, a hand from an inset that moved less than its box) is mid-tone and dropped,
    so a template graphic carries no pixels of the original footage."""
    import scipy.ndimage as ndi
    c = rgb.astype(np.int16)
    mx, mn = c.max(axis=2), c.min(axis=2)
    flat = (mn > 200) | (mx < 60) | (((mx - mn) / np.maximum(mx, 1) > 0.6) & (mx > 120))
    lab, _ = ndi.label(ndi.binary_dilation(alpha, np.ones((9, 15), bool)))
    keep = np.zeros_like(alpha)
    for i, sl in enumerate(ndi.find_objects(lab), 1):
        comp = (lab[sl] == i) & alpha[sl]
        if comp.any() and flat[sl][comp].mean() >= min_flat:
            keep[sl] |= comp
    return keep


def _compare_graphic(o, mid, ref, sx, sy, W, H):
    """A graphic: the render's pixels under the graphic's alpha must match the original's."""
    base = o.get("_base", ".")
    from .render import _box_at
    match = nf = 0
    try:
        im = Image.open(os.path.join(base, o["original_fill"]["path"]))
        al = np.asarray(im.convert("RGBA"))[..., 3] > 128
    except Exception:
        al = None
    for a, e in (o.get("appear") or [[o["frame0"], o["frame1"]]]):
        for f in range(a, min(e, len(mid))):
            x, y, w, h, _ = _box_at(o, f, W, H)
            b = [int(x / sx), int(y / sy), max(int(x / sx) + 1, int((x + w) / sx)), max(int(y / sy) + 1, int((y + h) / sy))]
            m = cv2.resize(al.astype(np.uint8), (b[2] - b[0], b[3] - b[1]), interpolation=cv2.INTER_NEAREST) > 0 \
                if al is not None else np.ones((b[3] - b[1], b[2] - b[0]), bool)
            A = mid[f][b[1]:b[3], b[0]:b[2]].astype(np.int16)
            B = ref[f][b[1]:b[3], b[0]:b[2]].astype(np.int16)
            if A.shape != B.shape or A.shape[:2] != m.shape or not m.any():
                continue
            nf += 1
            if float(np.abs(A - B).max(axis=2)[m].mean()) < 20:
                match += 1
    return {"id": o["id"], "kind": "graphic", "frames": ", ".join(f"{a}-{e}" for a, e in (o.get("appear") or [[o["frame0"], o["frame1"]]])),
            "content_match": round(match / max(1, nf), 3), "mean_iou": 1.0, "min_iou": 1.0,
            "pass": nf > 0 and match / nf >= 0.9}


def _label_from_frame(video, frame_no, box, H, W):
    """The full label line in the reel's own frame: outlined-white glyph pieces on the line's rows that
    connect (gaps < 1.5 line heights) to the part seen in the graphic. A label partly over another layer
    (an inset box) is cut off in the graphic PNG but whole in the frame. Returns (mask, x0, y0, x1, y1)."""
    import cv2
    from .frames import read_frames
    from .text import _outlined_white
    f = None
    for k, fr in enumerate(read_frames(video)):
        if k == frame_no:
            f = fr
            break
    if f is None:
        return None
    x0, y0, x1, y1 = box
    h = y1 - y0
    ya, yb = max(0, y0 - h // 3), min(H, y1 + h // 3)
    wm = _outlined_white(np.ascontiguousarray(f[ya:yb])).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(wm)
    comps = sorted([(st[i, 0], st[i, 0] + st[i, 2], i) for i in range(1, n) if st[i, 4] >= 15])
    keep = {i for a, b, i in comps if b >= x0 and a <= x1}
    lo, hi = x0, x1
    changed = True
    while changed:
        changed = False
        for a, b, i in comps:
            if i not in keep and (lo - 1.5 * h <= b <= lo or hi <= a <= hi + 1.5 * h):
                keep.add(i)
                lo, hi = min(lo, a), max(hi, b)
                changed = True
    m = np.isin(lab, list(keep))
    ys, xs = np.nonzero(m)
    if not len(xs):
        return None
    return m[ys.min():ys.max() + 1, xs.min():xs.max() + 1], int(xs.min()), int(ys.min() + ya), int(xs.max() + 1), int(ys.max() + 1 + ya)


LABEL_FONTS = ["InterDisplay-SemiBold", "InterDisplay-Bold", "InterDisplay-Medium", "InterDisplay-Black"]


def split_graphic_text(tpl, wd, log=None, video=None):
    """Words inside a graphic layer (e.g. the labels under an arrow) become text items: white glyphs with a
    dark rim, read by OCR as dictionary words, are cut out of the graphic's alpha (with their rim) and added to
    the text list in the same place/time with the measured rim, so the user's words replace them. What is
    left (arrow, emoji, sticker) stays the graphic."""
    import cv2
    import re
    from PIL import Image
    from .captions import in_lexicon
    from .text import ocr_crop, _outlined_white
    from . import textrender as tr
    added = []
    for o in tpl.get("overlays", []):
        if o.get("kind") != "graphic" or not o.get("original_fill"):
            continue
        p = os.path.join(wd, o["original_fill"]["path"])
        if not os.path.isfile(p):
            continue
        im = np.array(Image.open(p).convert("RGBA"))
        rgb, al = im[..., :3], im[..., 3]
        wm = _outlined_white(np.where((al > 128)[..., None], rgb, 0).astype(np.uint8)) & (al > 128)
        wm = cv2.morphologyEx(wm.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
        n, lab, st, _ = cv2.connectedComponentsWithStats(wm)
        comps = sorted([(st[i, 0], st[i, 1], st[i, 2], st[i, 3]) for i in range(1, n) if st[i, 4] >= 15],
                       key=lambda c: c[0])
        lines = []
        for c in comps:
            cy = c[1] + c[3] / 2
            for L in lines:
                if abs(L["cy"] - cy) < 0.7 * max(c[3], L["h"]) and c[0] - L["x1"] < 1.5 * max(c[3], L["h"]):
                    L.update(x1=max(L["x1"], c[0] + c[2]), y0=min(L["y0"], c[1]), y1=max(L["y1"], c[1] + c[3]),
                             h=max(L["h"], c[3]))
                    break
            else:
                lines.append({"x0": c[0], "x1": c[0] + c[2], "y0": c[1], "y1": c[1] + c[3], "cy": cy, "h": c[3]})
        k = o["keys"][0]
        sx, sy = k["w"] / im.shape[1], k["h"] / im.shape[0]
        for L in lines:
            crop = wm[L["y0"]:L["y1"], L["x0"]:L["x1"]] > 0
            gbox = [int(round(k["x"] + L["x0"] * sx)), int(round(k["y"] + L["y0"] * sy)),
                    int(round(k["x"] + L["x1"] * sx)), int(round(k["y"] + L["y1"] * sy))]
            full = None
            if video:
                spans = o.get("appear") or [[o["frame0"], o["frame1"]]]
                full = _label_from_frame(video, (spans[0][0] + spans[0][1]) // 2, gbox, tpl["h"], tpl["w"])
            ocr_mask = full[0] if full else crop
            txt, conf = ocr_crop(ocr_mask, psm=7)
            words = [w for w in re.findall(r"[A-Za-z']+", txt)]
            # word by word, the dictionary word whose rendering matches the glyphs best (For, not "ror")
            fixed = []
            colsum = ocr_mask.any(axis=0)
            runs, st0 = [], None
            gap = max(4, int(0.35 * ocr_mask.shape[0]))
            for x in range(len(colsum) + 1):
                on = x < len(colsum) and colsum[x]
                if on and st0 is None:
                    st0 = x
                if not on and st0 is not None:
                    if runs and st0 - runs[-1][1] < gap:
                        runs[-1][1] = x
                    else:
                        runs.append([st0, x])
                    st0 = None
            if len(runs) == len(words):
                from .captions import _read_many
                for (a, b), w in zip(runs, words):
                    t2, c2, g2 = _read_many([ocr_mask[:, a:b]])
                    t2 = re.sub(r"[^A-Za-z']", "", t2) or w
                    if len(t2) > 2 and not t2.isupper() and not t2[1:].islower():
                        t2 = t2[0] + t2[1:].lower()            # "FOr" -> "For" (case slips, not words)
                    fixed.append(t2)
                words = fixed
            if conf < 70 or not words or not all(in_lexicon(w) or len(w) <= 2 for w in words):
                continue
            txt = " ".join(words)
            # rim width: how far dark pixels reach around the glyphs
            ring_w = 0
            P = 14
            ya, yb = max(0, L["y0"] - P), min(al.shape[0], L["y1"] + P)
            xa, xb = max(0, L["x0"] - P), min(al.shape[1], L["x1"] + P)
            big = np.zeros((yb - ya, xb - xa), bool)
            big[L["y0"] - ya:L["y1"] - ya, L["x0"] - xa:L["x1"] - xa] = crop
            big = cv2.dilate(big.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0     # antialiased edge
            sub, suba = rgb[ya:yb, xa:xb], al[ya:yb, xa:xb]
            prev = big
            for r in range(1, 12):
                d = cv2.dilate(big.astype(np.uint8), np.ones((2 * r + 1, 2 * r + 1), np.uint8)) > 0
                ring = d & ~prev
                prev = d
                dark = (sub.max(axis=2) < 90) & (suba > 100)
                if ring.any() and dark[ring].mean() > 0.5:
                    ring_w = r
                else:
                    break
            cut = np.zeros(al.shape, np.uint8)
            cut[L["y0"]:L["y1"], L["x0"]:L["x1"]] = crop
            cut = cv2.dilate(cut, np.ones((2 * ring_w + 11, 2 * ring_w + 11), np.uint8))
            al[cut > 0] = 0
            box = list(full[1:]) if full else gbox
            from .text import glyph_iou
            font = max(LABEL_FONTS, key=lambda f: glyph_iou(txt, ocr_mask, font=f))
            spans = o.get("appear") or [[o["frame0"], o["frame1"]]]
            for a, b in spans:
                it = {"text": txt, "original_text": txt, "start": a, "end": b, "shot_end": b, "box": box,
                      "original_box": list(box), "colour": "outlined", "rgb": [255, 255, 255], "font": font,
                      "outline": {"width": max(2, int(round(ring_w * sx))), "rgb": [0, 0, 0]}, "track": "label",
                      "conf": round(conf, 1), "glyph_iou": 1.0, "from_graphic": o["id"],
                      "original_style": {"font": font, "size": None, "tracking": None, "lock_box": None}}
                tpl.setdefault("text", []).append(it)
                added.append(it)
            if log:
                log(f"graphic layer {o['id']}: label '{txt}' -> text item (rim {ring_w} px)")
        im[..., 3] = al
        Image.fromarray(im).save(p)
        o["alpha_px"] = int((al > 0).sum())
    if video:
        share_label_fonts(tpl, video, log)
    tpl["text"] = sorted(tpl.get("text", []), key=lambda x: (x["start"], x["box"][1], x["box"][0]))
    cut_label_tails(tpl, wd, log)
    return added


def share_label_fonts(tpl, video, log=None):
    """The labels cut out of one graphic are one style (De_Aq "For eyes" / "For sales"), so one font: the one
    whose drawing matches all of them best, each read whole in the reel's own frame. Picked per label, the two
    came out Black and Medium and the user's labels looked unrelated."""
    from .text import glyph_iou
    byg = {}
    for it in tpl.get("text", []):
        if it.get("from_graphic") is not None and it.get("original_text"):
            byg.setdefault(it["from_graphic"], {}).setdefault((it["original_text"], tuple(it["box"])), []).append(it)
    for oid, labels in byg.items():
        if len(labels) < 2:
            continue
        fit = {f: 0.0 for f in LABEL_FONTS}
        for (txt, box), its in labels.items():
            got = _label_from_frame(video, (its[0]["start"] + its[0]["end"]) // 2, list(box), tpl["h"], tpl["w"])
            if not got:
                return
            for f in LABEL_FONTS:
                fit[f] += glyph_iou(txt, got[0], font=f)
        font = max(LABEL_FONTS, key=fit.get)
        for its in labels.values():
            for it in its:
                it["font"] = font
                it.setdefault("original_style", {})["font"] = font
        if log:
            log(f"graphic layer {oid}: {len(labels)} labels share {font}")


def cut_label_tails(tpl, wd, log=None):
    """Ink right after a label that came out of a graphic (De_Aq "For eyes👀", "For sales💰": the emoji) is part
    of the label, not of the graphic: the user's words replace the label, so the graphic must not keep it (it
    kept a clipped eye and the money bag, filmed-looking shading the own-clips graphics check FAILs). Graphic
    pieces that start at the label's end, on its row, emoji-sized, are cut from the graphic's alpha."""
    byo = {o["id"]: o for o in tpl.get("overlays", []) if o.get("kind") == "graphic" and o.get("original_fill")}
    for oid, o in byo.items():
        labels = [it for it in tpl.get("text", []) if it.get("from_graphic") == oid]
        p = os.path.join(wd, o["original_fill"]["path"])
        if not labels or not os.path.isfile(p):
            continue
        im = np.array(Image.open(p).convert("RGBA"))
        al = im[..., 3]
        k = o["keys"][0]
        sx, sy = k["w"] / im.shape[1], k["h"] / im.shape[0]
        n, lab, st, _ = cv2.connectedComponentsWithStats((al > 20).astype(np.uint8))
        cut = 0
        for it in {tuple(x["box"]): x for x in labels}.values():
            x0, y0, x1, y1 = it["box"]
            h = (y1 - y0) / sy
            gx1, gy0, gy1 = (x1 - k["x"]) / sx, (y0 - k["y"]) / sy, (y1 - k["y"]) / sy
            for i in range(1, n):
                cx, cy, cw, ch = st[i, :4]
                if gx1 - 0.3 * h <= cx <= gx1 + 1.2 * h and cy < gy1 + 0.7 * h and cy + ch > gy0 - 0.9 * h \
                        and ch <= 2.2 * h and cw <= 2.6 * h:
                    al[lab == i] = 0
                    cut += 1
        if cut:
            im[..., 3] = al
            Image.fromarray(im).save(p)
            o["alpha_px"] = int((al > 0).sum())
            if log:
                log(f"graphic layer {oid}: {cut} piece(s) after its labels (emoji) left with the labels")
