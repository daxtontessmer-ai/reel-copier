"""Overlay layouts: the windows of other clips that the template reels put over the main clip, as a reusable
catalog (Daxton, PRIORITIES_NOV5 #2).

Every shipped template is read for the layouts it shows (`catalog`):

- **panes**: a pane transition's full set of tilted windows (DboT 12.4 s: 3 parallelograms, one clip seen through
  all three, `share`);
- **box / band**: an inset transition's window: a centred box (DboT 11.6 s, 16.9 s) or a full-width band (DZ-In
  3.47 s: the bottom 39 %, "a rectangle covering a third of the screen");
- **split / pip / post**: footage overlays shown at the same time (DZ-In 9.7 s split screen; De_Aq's two photos
  side by side at the top; De_Aq's embedded post).

`apply(tpl, layout, start, end, each=False)` puts a layout over any template's frames [start, end) as footage
overlays: one overlay seen through all windows (`share`, like the original's panes) or one per window (`each`:
a different clip in every window). Windows are stored as fractions of the frame; a tilted window is an overlay
with a `shape` (its quad, as fractions of the overlay's box), drawn by `render` as a hard-edged mask. The planner
(`auto.plan`, step 3) fills the overlays from the user's clips like any footage layer.

`check(tpl, video)`: every layout window is really drawn in the render: along each window edge the picture
changes across the edge (mean |inside - outside| at +-3 px) clearly more than along lines just inside it.
"""
import json
import os

import cv2
import numpy as np


def _quad_box(q):
    xs, ys = [p[0] for p in q], [p[1] for p in q]
    return [min(xs), min(ys), max(xs), max(ys)]


def _rect_quad(r):
    x0, y0, x1, y1 = r
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _name_rect(r):
    x0, y0, x1, y1 = r
    w, h = x1 - x0, y1 - y0
    if w >= 0.97:
        where = "bottom" if y1 >= 0.97 else "top" if y0 <= 0.03 else "middle"
        return f"band ({where} {round(100 * h)} %)"
    if h >= 0.97:
        where = "right" if x1 >= 0.97 else "left" if x0 <= 0.03 else "middle"
        return f"split ({where} {round(100 * w)} %)"
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    where = ("top" if cy < 0.4 else "bottom" if cy > 0.6 else "") + ("-left" if cx < 0.4 else "-right" if cx > 0.6 else
                                                                     ("" if cy < 0.4 or cy > 0.6 else "centre"))
    return f"box ({where.strip('-')} {round(100 * w)}x{round(100 * h)} %)"


def from_template(tpl, tid=None):
    """The layouts one template shows. Each: {id, name, kind, windows: [quad fractions], share, source}."""
    W, H, fps = tpl["w"], tpl["h"], tpl.get("fps") or tpl["fps_num"] / tpl["fps_den"]
    tid = tid or tpl.get("id") or "?"
    out = []
    for T in tpl.get("transitions", []):
        if T.get("type") == "panels":
            fr = max(T["frames"], key=lambda f: len(f.get("polys", [])))
            qs = [[[round(x, 4), round(y, 4)] for x, y in p] for p in fr["polys"]]
            out.append({"kind": "panes", "name": f"{len(qs)} tilted panes", "windows": qs, "share": True,
                        "reveal": _reveal_of(T, qs),
                        "source": {"template": tid, "t0": round(T["start"] / fps, 2), "frame": fr["frame"]}})
        elif T.get("type") == "inset":
            fr = T["frames"][-1]
            r = fr.get("rect") or _quad_box(fr["polys"][0]) if (fr.get("rect") or fr.get("polys")) else None
            if r:
                out.append({"kind": "band" if (r[2] - r[0]) >= 0.97 else "box", "name": _name_rect(r),
                            "windows": [_rect_quad([round(v, 4) for v in r])], "share": True,
                            "source": {"template": tid, "t0": round(T["start"] / fps, 2), "frame": fr["frame"]}})
    # footage overlays shown together form one layout
    ovs = [o for o in tpl.get("overlays", []) if o.get("kind") in ("video", "photo") and o.get("keys")]
    groups = []
    for o in ovs:
        spans = o.get("appear") or [[o.get("frame0", 0), o.get("frame1", 0)]]
        g = next((g for g in groups if any(a < d and c < b for a, b in spans for c, d in g["spans"])), None)
        if g is None:
            groups.append({"ovs": [o], "spans": list(spans)})
        else:
            g["ovs"].append(o)
    for g in groups:
        rects = []
        for o in g["ovs"]:
            k = o["keys"][0]
            rects.append([round(k["x"] / W, 4), round(k["y"] / H, 4), round((k["x"] + k["w"]) / W, 4),
                          round((k["y"] + k["h"]) / H, 4)])
        lab = " ".join((o.get("label") or "").lower() for o in g["ovs"])
        if len(rects) == 1:
            kind = "split" if "split" in lab or (rects[0][3] - rects[0][1]) >= 0.97 else \
                "post" if "embedded" in lab else "pip"
            name = _name_rect(rects[0]) if kind != "post" else f"embedded post ({_name_rect(rects[0])})"
        else:
            kind, name = "pips", f"{len(rects)} boxes (" + ", ".join(_name_rect(r) for r in rects) + ")"
        out.append({"kind": kind, "name": name, "windows": [_rect_quad(r) for r in rects], "share": False,
                    "source": {"template": tid, "t0": round(g["spans"][0][0] / fps, 2), "frame": g["spans"][0][0]}})
    return out


def _reveal_of(T, qs, tol=0.04):
    """Frame offset (from the transition's start) at which each window first shows: the template's panes come in
    one at a time (DboT 12.35 s: 296, 298, 300). A window shows on the first frame holding a quad whose centre is
    within `tol` of its own."""
    cen = [np.mean(q, axis=0) for q in qs]
    rev = []
    for c in cen:
        k = next((f["frame"] - T["start"] for f in T["frames"]
                  if any(np.abs(np.mean(p, axis=0) - c).max() <= tol for p in f.get("polys", []))), 0)
        rev.append(int(k))
    return rev


def _same(a, b, tol=0.03):
    if len(a["windows"]) != len(b["windows"]):
        return False
    return all(np.abs(np.array(p) - np.array(q)).max() <= tol for p, q in zip(a["windows"], b["windows"]))


def catalog(templates_dir):
    """Every layout in every shipped template, duplicates (same windows) merged; ids are stable slugs."""
    out = []
    for tid in sorted(os.listdir(templates_dir)):
        p = os.path.join(templates_dir, tid, "template.json")
        if not os.path.isfile(p) or tid.startswith("carousel"):
            continue
        with open(p) as f:
            tpl = json.load(f)
        for L in from_template(tpl, tid):
            same = next((x for x in out if _same(x, L)), None)
            if same:
                same.setdefault("also", []).append(L["source"])
                continue
            L["id"] = f"{L['kind']}-{tid[:5]}-{L['source']['frame']}"
            out.append(L)
    return out


def get(templates_dir, layout_id):
    for L in catalog(templates_dir):
        if L["id"] == layout_id:
            return L
    raise KeyError(f"no layout {layout_id!r}; see `reelcopier16.py layouts`")


def apply(tpl, L, start, end, each=False):
    """Add layout L over frames [start, end) of tpl as footage overlays (unfilled: the planner or the user fills
    them). share (default for panes / one-window layouts): one overlay seen through every window; each=True: one
    overlay per window. Returns the new overlays."""
    W, H = tpl["w"], tpl["h"]
    ovs = tpl.setdefault("overlays", [])
    nid = max([o.get("id", 0) for o in ovs] + [0]) + 1
    share = (L.get("share") and not each) or len(L["windows"]) == 1
    groups = [L["windows"]] if share else [[q] for q in L["windows"]]
    rev = L.get("reveal") or [0] * len(L["windows"])
    new = []
    for gi, qs in enumerate(groups):
        a0 = int(start) + (0 if share else min(rev[gi], max(0, int(end) - int(start) - 1)))
        bx = _quad_box([p for q in qs for p in q])
        x0, y0, x1, y1 = (max(0.0, bx[0]), max(0.0, bx[1]), min(1.0, bx[2]), min(1.0, bx[3]))
        w, h = max(0.01, x1 - x0), max(0.01, y1 - y0)
        shape = [[[round((x - x0) / w, 4), round((y - y0) / h, 4)] for x, y in q] for q in qs]
        rect = len(qs) == 1 and all(abs(a - b) < 1e-3 for a, b in zip(_quad_box(qs[0]), [x0, y0, x1, y1])) and \
            _is_axis_rect(qs[0])
        o = {"id": nid, "kind": "video", "layout": L["id"], "layout_name": L["name"],
             "label": f"Layer {nid}: {L['name']} (layout from {L['source']['template']} {L['source']['t0']} s)",
             "keys": [{"frame": a0, "x": int(round(x0 * W)), "y": int(round(y0 * H)),
                       "w": int(round(w * W)), "h": int(round(h * H)), "opacity": 1.0}],
             "frame0": a0, "frame1": int(end), "appear": [[a0, int(end)]], "fill": None}
        if not rect:
            o["shape"] = {"polys": shape}
            if share and any(rev):
                o["shape"]["reveal"] = [int(r) for r in rev]     # window k shows from frame `reveal[k]` of the span
        ovs.append(o)
        new.append(o)
        nid += 1
    return new


def _is_axis_rect(q):
    xs = sorted({round(p[0], 3) for p in q})
    ys = sorted({round(p[1], 3) for p in q})
    return len(xs) == 2 and len(ys) == 2


def visible(o, off):
    """Indices of the overlay's windows showing `off` frames into its span (all, unless the layout staggers them)."""
    polys = o["shape"]["polys"] if o.get("shape") else [None]
    rev = (o.get("shape") or {}).get("reveal") or [0] * len(polys)
    return tuple(i for i, r in enumerate(rev) if off >= r)


def shape_mask(o, w, h, show=None):
    """The overlay's window mask in its own box (w x h px): its quads (only the indices in `show`, default all),
    hard-edged with a 1 px anti-alias."""
    m = np.zeros((h, w), np.float32)
    for i, p in enumerate(o["shape"]["polys"]):
        if show is not None and i not in show:
            continue
        pts = np.round(np.array(p) * [w - 1, h - 1] * 4).astype(np.int32)        # 2 bits of sub-pixel precision
        cv2.fillPoly(m, [pts], 1.0, lineType=cv2.LINE_AA, shift=2)
    return np.clip(m, 0, 1)


def windows_px(o, W, H, show=None):
    """The overlay's windows as pixel quads in the frame (only the indices in `show`, default all)."""
    k = o["keys"][0]
    if o.get("shape"):
        return [np.array([[k["x"] + x * k["w"], k["y"] + y * k["h"]] for x, y in p], np.float32)
                for i, p in enumerate(o["shape"]["polys"]) if show is None or i in show]
    return [np.array(_rect_quad([k["x"], k["y"], k["x"] + k["w"], k["y"] + k["h"]]), np.float32)]


def edge_contrast(frame, quad, d=3, inner=10):
    """Across every edge of a window: mean |pixel d px inside - d px outside| over the edge, divided by the same
    measured between two lines `inner` px inside the window (the picture's own texture). >= 1.5: an edge is drawn
    there. Edges on the frame border are skipped. Returns the smallest edge's ratio (None if no edge is inside)."""
    g = cv2.GaussianBlur(frame.astype(np.float32), (0, 0), 1.0)
    H, W = g.shape[:2]
    c = quad.mean(axis=0)
    ratios = []
    for i in range(4):
        a, b = quad[i], quad[(i + 1) % 4]
        mid = (a + b) / 2
        if min(mid[0], mid[1], W - 1 - mid[0], H - 1 - mid[1]) < d + 2:
            continue
        t = b - a
        L = float(np.hypot(*t))
        if L < 20:
            continue
        nrm = np.array([-t[1], t[0]]) / L
        if np.dot(c - mid, nrm) < 0:
            nrm = -nrm                                      # pointing inside
        us = np.linspace(0.1, 0.9, 40)
        pts = a[None] + us[:, None] * t[None]

        def at(p):
            x = np.clip(np.round(p[:, 0]).astype(int), 0, W - 1)
            y = np.clip(np.round(p[:, 1]).astype(int), 0, H - 1)
            return g[y, x]
        across = np.abs(at(pts + d * nrm) - at(pts - d * nrm)).mean()
        inside = np.abs(at(pts + (inner + d) * nrm) - at(pts + (inner - d) * nrm)).mean()
        ratios.append(across / max(2.0, inside))
    return min(ratios) if ratios else None


def check(tpl, video, need=1.5, per=3):
    """Every layout overlay's windows are drawn in the render where the layout puts them (edge contrast, on `per`
    frames spread over its span, windows shown by then), and staggered windows (the template's panes coming in one
    at a time) are NOT drawn on the frame before they show. Returns {"rows": [...], "pass"}."""
    from .frames import read_frames
    W, H = tpl["w"], tpl["h"]
    lays = [o for o in tpl.get("overlays", []) if o.get("layout") and o.get("fill")]
    want, early = {}, {}
    for o in lays:
        a, b = (o.get("appear") or [[o["frame0"], o["frame1"]]])[0]
        rev = (o.get("shape") or {}).get("reveal") or []
        a2 = a + max(rev + [0])                          # sample once every window shows ...
        for k in sorted({int(a + r + 1) for r in rev if r} | set(np.linspace(min(a2 + 2, b - 3), b - 3, per).astype(int))):
            want.setdefault(int(k), []).append(o)
        for i, r in enumerate(rev):                      # ... and the frame before each staggered window shows
            if r:
                early.setdefault(int(a + r - 1), []).append((o, i))
                want.setdefault(int(a + r - 1), [])
    if not want:
        return {"rows": [], "pass": True}
    got = {}
    for k, f in enumerate(read_frames(video)):
        if k in want:
            got[k] = f
        if k >= max(want):
            break
    rows = []
    for o in lays:
        a = (o.get("appear") or [[o["frame0"], o["frame1"]]])[0][0]
        rs = []
        for k, os_ in want.items():
            if o in os_ and k in got:
                rs += [edge_contrast(got[k], q) for q in windows_px(o, W, H, visible(o, k - a))]
        rs = [r for r in rs if r is not None]
        row = {"id": o["id"], "layout": o["layout"], "edge_contrast_min": round(float(min(rs)), 2) if rs else None,
               "pass": bool(rs) and bool(min(rs) >= need)}
        pre = [edge_contrast(got[k], windows_px(o, W, H, (i,))[0]) for k, v in early.items() for oo, i in v
               if oo is o and k in got]
        pre = [r for r in pre if r is not None]
        if pre:                                          # a staggered window drawn too early = all panes at once
            row["before_reveal_max"] = round(float(max(pre)), 2)
            row["staggered"] = bool(max(pre) < need)
            row["pass"] = row["pass"] and row["staggered"]
        rows.append(row)
    return {"rows": rows, "pass": all(r["pass"] for r in rows)}
