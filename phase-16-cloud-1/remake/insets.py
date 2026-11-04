"""Embedded posts over a talking head: a big inset (a screen-recorded reel with its app UI) shown over an A-roll
that keeps playing around it (De_Aq 2.7-15.4 s and 16.1-25.8 s; ChatGPT round 2: the template had made these
full-frame B-roll slots, so on the user's clips the presenter vanished and the post's UI was lost).

detect(tpl, video): a base slot outside the A-roll group whose frames show one steady rectangle (straight colour
edges, the same box in >= 3 of 8 sampled frames, 20-92 % of the frame) with the picture around it looking like
the A-roll (colour histogram of the margin vs the A-roll's own frames) becomes part of the A-roll group, and its
box becomes a footage layer (kind "video", role "inset") over it. Neighbouring slots with the same box share one
layer (the embedded post cuts inside itself). If the box has app chrome (several small static marks in its
right-hand column for the whole span), the layer gets `chrome`: a social-post frame the render draws itself
(icons, avatar, handle, counts from @ui words), never the original account's pixels.
"""
import cv2
import numpy as np

from .frames import read_frames
from . import overlays as ov

SW, SH = 180, 320


def _hist(f, mask):
    hsv = cv2.cvtColor(f, cv2.COLOR_RGB2HSV)
    h = cv2.calcHist([hsv], [0, 1], mask.astype(np.uint8), [18, 8], [0, 180, 0, 256])
    return cv2.normalize(h, h).flatten()


def _ring(box, pad=3):
    m = np.ones((SH, SW), bool)
    x0, y0, x1, y1 = box
    m[max(0, y0 - pad):y1 + pad, max(0, x0 - pad):x1 + pad] = False
    return m


def detect(tpl, video):
    groups = tpl.get("groups") or []
    if not groups:
        return []
    member = {i for g in groups for i in g["slots"]}
    cand = [s for s in tpl["slots"] if s["index"] not in member and s.get("kind") != "photo"
            and s["end"] - s["start"] >= 12]
    if not cand:
        return []
    want = {}
    for s in cand:
        for k in np.linspace(s["start"] + 2, s["end"] - 3, 8).astype(int):
            want[int(k)] = s["index"]
    aroll = [s for s in tpl["slots"] if s["index"] in member]
    for s in aroll:
        for k in np.linspace(s["start"] + 1, s["end"] - 2, 3).astype(int):
            want.setdefault(int(k), -1)
    frames = {}
    for k, f in enumerate(read_frames(video, w=SW, h=SH)):
        if k in want:
            frames[k] = f
    a_frames = [frames[k] for k, v in want.items() if v == -1 and k in frames]
    found = []
    seen = {}
    for s in cand:
        ks = [k for k, v in want.items() if v == s["index"] and k in frames]
        boxes = []
        for k in ks:
            for b in ov.rects_in(frames[k]):
                x0, y0, x1, y1 = [int(v) for v in b[:4]]
                ar = (x1 - x0) * (y1 - y0) / (SW * SH)
                if 0.2 <= ar <= 0.92:
                    boxes.append((x0, y0, x1, y1))
        seen[s["index"]] = (boxes, ks)
        if not boxes:
            continue
        best, cnt = None, 0
        for b in boxes:
            n = sum(1 for c in boxes if ov._biou(b, c) > 0.8)
            if n > cnt:
                best, cnt = b, n
        if cnt < 3:
            continue
        box = tuple(int(v) for v in np.median([c for c in boxes if ov._biou(best, c) > 0.8], axis=0))
        f = _accept(s, box, ks, frames, a_frames)
        if f:
            found.append(f)
    # the embedded post cuts inside itself: a neighbouring slot showing the same box (even in only one sampled
    # frame, when the post's own picture hides an edge) is the same inset
    grew = True
    while grew:
        grew = False
        have = {f["slot"]: f for f in found}
        for s in cand:
            if s["index"] in have or s["index"] not in seen:
                continue
            for nb in (s["index"] - 1, s["index"] + 1):
                if nb in have and any(ov._biou(have[nb]["box"], c) > 0.8 for c in seen[s["index"]][0]):
                    f = _accept(s, have[nb]["box"], seen[s["index"]][1], frames, a_frames)
                    if f:
                        found.append(f)
                        grew = True
                    break
    return sorted(found, key=lambda q: q["slot"])


def _accept(s, box, ks, frames, a_frames):
    if True:
        ring = _ring(box)
        if ring.mean() < 0.05:
            return None
        # the margin must be the A-roll: colour layout of the ring vs the A-roll's frames at the same ring
        sims = []
        for k in ks:
            h = _hist(frames[k], ring)
            sims.append(max(cv2.compareHist(h, _hist(a, ring), cv2.HISTCMP_CORREL) for a in a_frames))
        if float(np.median(sims)) < 0.5:
            return None
        return {"slot": s["index"], "box": box, "margin_similarity": round(float(np.median(sims)), 3), "frames": ks}


def _chrome(video, box_px, span, W, H):
    """App chrome inside the inset: small marks that do not change for the whole span (icons, handle) while the
    post's own picture does, in the right-hand column (icons) and along the bottom (handle)."""
    a, b = span
    ks = set(np.linspace(a + 1, b - 2, 10).astype(int).tolist())
    fs = []
    for k, f in enumerate(read_frames(video, w=W // 4, h=H // 4)):
        if k in ks:
            fs.append(cv2.cvtColor(f, cv2.COLOR_RGB2GRAY).astype(np.float32))
        if k > b:
            break
    if len(fs) < 5:
        return None
    st = np.stack(fs)
    x0, y0, x1, y1 = [int(round(v / 4)) for v in box_px]
    sd = st[:, y0:y1, x0:x1].std(axis=0)
    mean = st[:, y0:y1, x0:x1].mean(axis=0)
    loc = np.abs(mean - cv2.blur(mean, (7, 7)))
    static = (sd < 10) & (loc > 18)
    h, w = static.shape
    col = static[:, int(0.82 * w):]
    rows = np.nonzero(col.sum(axis=1) >= 2)[0]
    runs = np.split(rows, np.nonzero(np.diff(rows) > 2)[0] + 1) if len(rows) else []
    marks = [r for r in runs if len(r) >= 3]
    if len(marks) < 3:
        return None
    ys = [round(float(r.mean()) / h, 3) for r in marks]
    bottom = static[int(0.9 * h):, : int(0.7 * w)]
    return {"kind": "reel", "icon_x": 0.915, "marks_y": ys,
            "handle_row": bool(bottom.sum() > 6), "back_and_plus": bool(static[: int(0.08 * h)].sum() > 4)}


def apply(tpl, video, log=None):
    """Turn detected insets into A-roll + footage layer (see module doc). Returns the new layers."""
    found = detect(tpl, video)
    if not found:
        return []
    W, H = tpl["w"], tpl["h"]
    fps = tpl.get("fps") or tpl["fps_num"] / tpl["fps_den"]
    sx, sy = W / SW, H / SH
    by_index = {s["index"]: s for s in tpl["slots"]}
    runs = []
    for f in sorted(found, key=lambda q: q["slot"]):
        if runs and runs[-1][-1]["slot"] == f["slot"] - 1 and ov._biou(runs[-1][-1]["box"], f["box"]) > 0.8:
            runs[-1].append(f)
        else:
            runs.append([f])
    g = tpl["groups"][0]
    layers = []
    next_id = max([o.get("id", 0) for o in tpl.get("overlays", [])] + [0]) + 1
    for run in runs:
        box = np.median([r["box"] for r in run], axis=0)
        x, y = int(round(box[0] * sx)), int(round(box[1] * sy))
        w, h = int(round((box[2] - box[0]) * sx)), int(round((box[3] - box[1]) * sy))
        a = by_index[run[0]["slot"]]["start"]
        b = by_index[run[-1]["slot"]]["end"]
        for r in run:
            g["slots"] = sorted(set(g["slots"]) | {r["slot"]})
            by_index[r["slot"]]["inset_over_aroll"] = next_id
        o = {"id": next_id, "role": "overlay", "kind": "video", "inset": True, "frame0": a, "frame1": b,
             "t0": round(a / fps, 3), "t1": round(b / fps, 3),
             "keys": [{"frame": a, "x": x, "y": y, "w": w, "h": h, "opacity": 1.0, "hold": True}],
             "radius": 0.0, "border": 0, "border_rgb": [255, 255, 255], "fill": None, "appear": [[a, b]],
             "motion": "static", "cuts_inside": [by_index[r["slot"]]["start"] for r in run[1:]],
             "label": f"Layer {next_id}: embedded post (video) over the A-roll, {w}x{h}, "
                      f"{a / fps:.2f}-{b / fps:.2f} s"}
        ch = _chrome(video, (x, y, x + w, y + h), (a, b), W, H)
        if ch:
            o["chrome"] = ch
            o["label"] += ", with app chrome"
        tpl.setdefault("overlays", []).append(o)
        layers.append(o)
        if log is not None:
            log.append(o["label"])
        next_id += 1
    return layers
