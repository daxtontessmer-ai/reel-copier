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

    # a box with a full-width edge line inside is two boxes (or a box and a gap): drop it
    keep = []
    for b in boxes:
        x0, yt, x1, yb = b
        inner = any(yt + 4 < y < yb - 4 and a <= x0 + 4 and bb >= x1 - 4 for y, a, bb in hs) or \
            any(x0 + 4 < x < x1 - 4 and a <= yt + 4 and bb >= yb - 4 for x, a, bb in vs)
        if not inner:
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
        if any(_biou(a["box_small"], b["box_small"]) == 0 for a in kids for b in kids if a is not b):
            unions.add(id(L))
    keep = [L for L in merged if id(L) not in unions and
            not any(id(M) not in unions and M is not L and _contains(M["box_small"], L["box_small"]) and
                    M["frame0"] < L["frame1"] and L["frame0"] < M["frame1"] for M in merged)]
    # recurring base: overlays over a base clip that is shown once (full-screen B-roll) must also cross a cut
    rec = recurring_slots(mid, tpl)
    keep = [L for L in keep if any(s["start"] <= L["frame0"] < s["end"] for s in tpl["slots"] if s["start"] in rec)
            or any(L["frame0"] < c < L["frame1"] for c in cuts)]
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
             "keys": [{"frame": L["frame0"], "x": X0, "y": Y0, "w": X1 - X0, "h": Y1 - Y0, "opacity": 1.0}],
             "radius": 0.0, "border": 0, "border_rgb": [255, 255, 255], "fill": None, "position": pos,
             "appear": L["appear"]}
        spans = ", ".join(f"{a / fps:.2f}-{b / fps:.2f}" for a, b in L["appear"])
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


def base_groups(mid, slots, thr=0.65):
    """Group base slots that show the same footage (an A-roll that keeps coming back, e.g. a talking head):
    correlation of the lower part of their median frames >= thr with a non-adjacent slot, transitively."""
    sig = [_slot_sig(mid, s["start"], s["end"]) for s in slots]
    n = len(slots)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            i = parent[i]
        return i
    for i in range(n):
        for j in range(i + 2, n):
            if float(sig[i] @ sig[j]) >= thr:
                parent[find(j)] = find(i)
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    return [g for g in groups.values() if len(g) > 1]


def recurring_slots(mid, tpl):
    """Start frames of base slots in a recurring group (A-roll)."""
    out = set()
    for g in base_groups(mid, tpl["slots"]):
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
            if not any(a <= k < b for a, b in spans):
                continue
            x, y, w, h, _ = _box_at(o, k, tpl["w"], tpl["h"])
            w2, h2 = w - w % 2, h - h % 2
            crop = np.ascontiguousarray(f[y:y + h2, x:x + w2])
            if crop.shape[:2] != (h2, w2):
                continue
            if o["id"] not in writers:
                p = os.path.join(d, f"layer{o['id']:02d}.mp4")
                writers[o["id"]] = Writer(p, w2, h2, tpl["fps_num"], tpl["fps_den"], crf=8)
                o["original_fill"] = {"path": os.path.relpath(p, workdir), "in": 0, "original": True,
                                      "pretimed": True}
                tp = os.path.join(d, f"layer{o['id']:02d}.jpg")
                Image.fromarray(crop).save(tp)
                o["thumb"] = os.path.relpath(tp, workdir)
            writers[o["id"]].write(crop)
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


def compare(tpl, test):
    """Re-measure every overlay box in the render (perimeter tracking from the template box) and report the
    per-frame IoU against the template."""
    from .frames import load_all
    from .render import _box_at
    if not tpl.get("overlays"):
        return []
    W, H = tpl["w"], tpl["h"]
    mh = int(round(MW * H / W / 2)) * 2
    mid = load_all(test, MW, mh)
    sx, sy = W / MW, H / mh
    rows = []
    for o in tpl["overlays"]:
        ious, present = [], 0
        for f in range(o["frame0"], min(o["frame1"], len(mid))):
            x, y, w, h, _ = _box_at(o, f, W, H)
            b = [round(x / sx), round(y / sy), round((x + w) / sx), round((y + h) / sy)]
            best, bs = b, perimeter_score(mid[f], b)
            for dx in (-2, -1, 0, 1, 2):
                for dy in (-2, -1, 0, 1, 2):
                    c = [b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy]
                    s = perimeter_score(mid[f], c)
                    if s > bs:
                        best, bs = c, s
            if bs >= 0.6:
                present += 1
            ix = max(0, min(b[2], best[2]) - max(b[0], best[0])) * max(0, min(b[3], best[3]) - max(b[1], best[1]))
            ua = (b[2] - b[0]) * (b[3] - b[1]) * 2 - ix
            ious.append(ix / ua if ua else 0)
        nf = max(1, o["frame1"] - o["frame0"])
        rows.append({"id": o["id"], "frames": f"{o['frame0']}-{o['frame1']}", "present_frac": round(present / nf, 3),
                     "mean_iou": round(float(np.mean(ious)), 3) if ious else 0, "min_iou": round(float(np.min(ious)), 3) if ious else 0,
                     "pass": bool(ious) and np.mean(ious) >= 0.9 and present / nf >= 0.9})
    return rows
