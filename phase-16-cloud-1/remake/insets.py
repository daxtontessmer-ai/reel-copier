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
    # an embedded post sits between A-roll moments: only slots next to an A-roll slot (or next to such a slot,
    # for a post that cuts inside itself) are looked at (DZ0du: 40 shots, the box search took 20+ min)
    near = {i + d for i in member for d in (-2, -1, 1, 2)}
    cand = [s for s in tpl["slots"] if s["index"] not in member and s["index"] in near
            and s.get("kind") != "photo" and s["end"] - s["start"] >= 12]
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
        # cheap gate first: the frame's outer ring must look like the A-roll (the box search is slow)
        ring0 = _ring((int(0.06 * SW), int(0.06 * SH), int(0.94 * SW), int(0.94 * SH)), pad=0)
        sims0 = [max(cv2.compareHist(_hist(frames[k], ring0), _hist(a, ring0), cv2.HISTCMP_CORREL) for a in a_frames)
                 for k in ks[::2]] if a_frames else [0]
        if float(np.median(sims0)) < 0.4:
            seen[s["index"]] = ([], ks)
            continue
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


def splits(tpl, video, log=None):
    """A new picture that takes over part of the frame in the middle of a shot and stays (DZ-In 9.67 s: the next
    shot fills the right 56 % while the old one carries on at the left until the cut at 11.5 s): a footage layer
    over the slot from that frame to the slot's end. Found as a partial impulse (20-85 % of the blocks change at
    once, no cut within 12 frames) whose changed blocks fill their bounding box (>= 80 %), with the outside still
    the old shot and the inside staying different from what was there."""
    from . import cuts
    from .frames import load_all
    W, H = tpl["w"], tpl["h"]
    sw = 160
    sh = int(round(sw * H / W / 2)) * 2
    small = load_all(video, sw, sh)
    d = cuts.block_diffs(small)
    imp, _ = cuts.impulses(small)
    n = len(small)
    cut_frames = {s["start"] for s in tpl["slots"]}
    out = []
    next_id = max([o.get("id", 0) for o in tpl.get("overlays", [])] + [0]) + 1
    for s in tpl["slots"]:
        for k in range(s["start"] + 3, s["end"] - 8):
            if not (0.2 <= imp[k] < 0.85) or any(abs(k - c) <= 12 for c in cut_frames):
                continue
            m = d[k] > 18
            ys, xs = np.nonzero(m)
            y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
            fill = m[y0:y1, x0:x1].mean()
            area = (y1 - y0) * (x1 - x0) / m.size
            if fill < 0.8 or not 0.15 <= area <= 0.85:
                continue
            by, bx = small.shape[1] / m.shape[0], small.shape[2] / m.shape[1]
            Y0, Y1, X0, X1 = int(y0 * by), int(y1 * by), int(x0 * bx), int(x1 * bx)
            inside = np.zeros(small.shape[1:3], bool)
            inside[Y0:Y1, X0:X1] = True
            a, b, later = small[k - 1].astype(np.int16), small[k + 1].astype(np.int16), small[min(n - 1, k + 8)].astype(np.int16)
            out_same = np.abs(later - a).mean(axis=2)[~inside].mean()
            in_new = np.abs(later - a).mean(axis=2)[inside].mean()
            if not (out_same < 18 and in_new > 35 and np.abs(b - a).mean(axis=2)[inside].mean() > 35):
                continue
            # exact edges at a larger size: where k-1 and k+1 differ
            x = int(round(X0 / sw * W))
            y = int(round(Y0 / sh * H))
            w = int(round(X1 / sw * W)) - x
            h = int(round(Y1 / sh * H)) - y
            fps = tpl.get("fps") or tpl["fps_num"] / tpl["fps_den"]
            o = {"id": next_id, "role": "overlay", "kind": "video", "split": True, "frame0": k, "frame1": s["end"],
                 "t0": round(k / fps, 3), "t1": round(s["end"] / fps, 3),
                 "keys": [{"frame": k, "x": x, "y": y, "w": w, "h": h, "opacity": 1.0, "hold": True}],
                 "radius": 0.0, "border": 0, "border_rgb": [255, 255, 255], "fill": None,
                 "appear": [[k, s["end"]]], "motion": "static",
                 "label": f"Layer {next_id}: split screen (video) over slot {s['id']}, {w}x{h}, "
                          f"{k / fps:.2f}-{s['end'] / fps:.2f} s"}
            full = _split_full(small, d, imp, inside, k, s["end"], cut_frames)
            if full is not None:
                # the layer then takes the whole frame until the cut (DZ-In 10.6 s: the right panel's picture
                # goes full width, the left panel is gone)
                o["keys"].append({"frame": full, "x": 0, "y": 0, "w": W, "h": H, "opacity": 1.0, "hold": True})
                o["full_from"] = full
                o["label"] += f", full frame from {full / fps:.2f} s"
            tpl.setdefault("overlays", []).append(o)
            out.append(o)
            if log is not None:
                log.append(o["label"])
            next_id += 1
            break
    return out


def _split_full(small, d, imp, inside, k, end, cut_frames):
    """The frame where a split screen's layer takes the whole frame before the cut: a second partial impulse
    after it whose changed blocks lie outside the layer (>= 70 % of them), after which the outside no longer
    matches the old shot it showed. None if the split stays until the cut."""
    n = len(small)
    bh, bw = d.shape[1], d.shape[2]
    ins_b = cv2.resize(inside.astype(np.uint8), (bw, bh), interpolation=cv2.INTER_NEAREST).astype(bool)
    for j in range(k + 6, end - 3):
        if imp[j] < 0.15 or any(abs(j - c) <= 3 for c in cut_frames):
            continue
        m = d[j] > 18
        if m.sum() < 0.1 * m.size or (m & ~ins_b).sum() < 0.7 * m.sum():
            continue
        a, later = small[j - 1].astype(np.int16), small[min(n - 1, j + 6)].astype(np.int16)
        if np.abs(later - a).mean(axis=2)[~inside].mean() > 30:
            return int(j)
    return None
