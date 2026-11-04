"""Game-HUD effects (a blocky survival-game look): thrown pearls + teleport, nametags with heart bars,
typewriter location titles, a chat line. Measured from a reel, stored in the template as `effects`, and drawn
again on the user's clips, following the people found in them.

Everything drawn is generated here (pixel-art pearl, hearts, a grey tag box, text in GNU Unifont, a bitmap
font): no game textures are copied.

Analysis (half size, every frame):
* hearts: pure-red pixel clusters in rows of >= 3 -> one heart bar per person (x-extent, y, filled count);
  the person is the heart bar (their head is under it). A shot with heart bars has `people`.
* pearls: teal pixels (low red, green ~ blue) -> components -> tracks (nearest neighbour). A pearl in a
  shot with people is stored relative to the nearest person's bar (offset in bar widths), so on the user's
  clip it follows that person; in a shot without people (the landing after a teleport) in frame fractions.
* titles: white pixels in the top band whose count grows in steps over a shot -> typewriter: start, end of
  typing, box, characters per second, cursor.
* chat: a dark band near the bottom with white text.

Render: people in the user's frame = faces (OpenCV Haar), tracked and smoothed; bars/tags sit above the faces;
with no face, the template's own positions are used.
"""
import functools
import os

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .frames import read_frames

AW, AH = 540, 960
PIXEL_FONT = "unifont"


# ----------------------------------------------------------------------------------------------------- sprites
PEARL = [
    "....kkkk....",
    "..kkGGggkk..",
    ".kGGggggggk.",
    ".kGgLggddgk.",
    "kGgLLgddddgk",
    "kGggggdkddgk",
    "kggddddkddgk",
    "kggdkkkddggk",
    ".kgddddddgk.",
    ".kggddddggk.",
    "..kkggggkk..",
    "....kkkk....",
]
PEARL_COL = {"k": (8, 40, 34), "G": (40, 200, 160), "g": (18, 140, 110), "d": (8, 82, 68), "L": (150, 240, 220)}
HEART = [
    ".kk.kk.",
    "kRRkRrk",
    "kRWRRrk",
    "kRRRRrk",
    ".kRRrk.",
    "..krk..",
    "...k...",
]
HEART_COL = {"k": (20, 0, 0), "R": (230, 20, 20), "r": (160, 0, 0), "W": (255, 200, 200)}
HEART_EMPTY = {"k": (10, 10, 10), "R": (40, 40, 40), "r": (25, 25, 25), "W": (60, 60, 60)}


def _pix(art, cols, scale):
    h, w = len(art), len(art[0])
    a = np.zeros((h, w, 4), np.float32)
    for y, row in enumerate(art):
        for x, c in enumerate(row):
            if c in cols:
                a[y, x, :3] = cols[c]
                a[y, x, 3] = 1
    s = max(1, int(round(scale)))
    return np.repeat(np.repeat(a, s, 0), s, 1)


@functools.lru_cache(64)
def pearl(size):
    return _pix(PEARL, PEARL_COL, size / len(PEARL))


@functools.lru_cache(64)
def heart(size, full=True):
    return _pix(HEART, HEART_COL if full else HEART_EMPTY, size / len(HEART))


@functools.lru_cache(256)
def pixel_text(text, px, rgb=(255, 255, 255)):
    """Text in the bitmap font, `px` tall per 16-px glyph cell, hard pixel edges (no smoothing)."""
    from . import textrender as tr
    try:
        f = ImageFont.truetype(tr.font_path(PIXEL_FONT), 16)
    except (OSError, FileNotFoundError):
        f = ImageFont.load_default()
    w = int(f.getlength(text)) + 2
    im = Image.new("L", (max(1, w), 18), 0)
    d = ImageDraw.Draw(im)
    d.fontmode = "1"
    d.text((1, 0), text, font=f, fill=255)
    s = max(1, int(round(px / 16)))
    a = np.asarray(im.resize((im.width * s, im.height * s), Image.NEAREST), np.float32) / 255
    out = np.zeros(a.shape + (4,), np.float32)
    out[..., :3] = rgb
    out[..., 3] = a
    return out


def _blit(frame, spr, x, y, alpha=1.0):
    from .textrender import composite
    if alpha < 1:
        spr = spr.copy()
        spr[..., 3] *= alpha
    composite(frame, spr, (int(round(x)), int(round(y))))


def _box(frame, x0, y0, x1, y1, rgb, alpha):
    H, W = frame.shape[:2]
    x0, y0, x1, y1 = max(0, int(x0)), max(0, int(y0)), min(W, int(x1)), min(H, int(y1))
    if x1 <= x0 or y1 <= y0:
        return
    reg = frame[y0:y1, x0:x1].astype(np.float32)
    frame[y0:y1, x0:x1] = np.clip(reg * (1 - alpha) + np.array(rgb, np.float32) * alpha + 0.5, 0, 255).astype(np.uint8)


# ----------------------------------------------------------------------------------------------------- analysis
def _hearts(f):
    a = f.astype(np.int16)
    m = (a[..., 0] > 170) & (a[..., 1] < 70) & (a[..., 2] < 70)
    m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    n, lab, st, cen = cv2.connectedComponentsWithStats(m)
    hs = [(cen[i][0], cen[i][1], st[i, 2], st[i, 3]) for i in range(1, n) if 4 <= st[i, 4] <= 400 and st[i, 3] <= 16]
    hs.sort()
    rows = []
    for x, y, w, h in hs:
        for r in rows:
            if abs(r["y"] - y) < 4 and x - r["x1"] < 3.2 * max(w, 4):
                r["x1"] = x + w / 2
                r["n"] += 1
                r["hs"].append(w)
                break
        else:
            rows.append({"x0": x - w / 2, "x1": x + w / 2, "y": y, "n": 1, "hs": [w]})
    out = []
    for r in rows:
        if r["n"] >= 3:
            hw = float(np.median(r["hs"]))
            out.append({"x0": round(r["x0"] / AW, 4), "x1": round(r["x1"] / AW, 4), "y": round(r["y"] / AH, 4),
                        "filled": r["n"], "heart": round(hw / AW, 4)})
    return out


def _pearls(f):
    a = f.astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    m = (r < 45) & (g > 75) & (np.abs(g - b) < 55) & (g > r + 60)
    m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    n, lab, st, cen = cv2.connectedComponentsWithStats(m)
    return [(float(cen[i][0]), float(cen[i][1]), float(np.sqrt(st[i, 4]) * 1.25)) for i in range(1, n) if st[i, 4] >= 6]


def _title_mask(f):
    """White pixel-font text in the top third: bright, unsaturated, brighter than its surroundings."""
    g = cv2.cvtColor(f, cv2.COLOR_RGB2GRAY)
    th = cv2.morphologyEx(g, cv2.MORPH_TOPHAT, np.ones((9, 9), np.uint8))
    m = (f.min(axis=2) > 215) & (th > 25)
    m[: int(0.12 * AH)] = False
    m[int(0.30 * AH):] = False
    return m


def analyze(video, tpl):
    fps = tpl["fps_num"] / tpl["fps_den"]
    n = tpl["n_frames"]
    shot = {}
    for s in tpl["slots"]:
        for k in range(s["start"], s["end"]):
            shot[k] = s["index"]
    bars, pearls, title_px, title_masks, chat = {}, {}, {}, {}, {}
    hist = {}
    for k, f in enumerate(read_frames(video, w=AW, h=AH)):
        bars[k] = _hearts(f)
        pearls[k] = _pearls(f)
        tm = _title_mask(f)
        title_px[k] = int(tm.sum())
        if title_px[k] > 40:
            title_masks[k] = np.packbits(tm)
        # chat line: white text that stays put for 8 frames while the handheld picture under it moves, on a
        # darkened band near the bottom
        band = f[int(0.78 * AH):int(0.94 * AH)]
        wm = band.min(axis=2) > 200
        hist[k] = (wm, band.astype(np.int16))
        old = hist.pop(k - 8, None)
        chat[k] = None
        if old is not None:
            st = wm & old[0]
            rows = np.nonzero(st.sum(axis=1) > 8)[0]
            ok = len(rows) >= 4 and rows.max() - rows.min() < 0.05 * AH and st.sum() < 0.03 * wm.size
            if ok:
                # a translucent dark bar: the rows of the text (minus the text) darker than the rows above it
                lum = band.astype(np.float32).mean(axis=2)
                r0, r1 = rows.min(), rows.max() + 1
                inbar = lum[r0:r1][~wm[r0:r1]].mean() if (~wm[r0:r1]).any() else 255
                above = lum[max(0, r0 - 14):max(1, r0 - 6)].mean()
                ok = inbar < 0.8 * above and st[r0:r1, : int(0.12 * AW)].sum() > 0
            if ok:
                chat[k] = (int(rows.min()) + int(0.78 * AH) - 3, int(rows.max()) + int(0.78 * AH) + 3)
    eff = {"people": _people_spans(bars, shot, fps), "pearls": _tracks(pearls, bars, shot, fps),
           "titles": _titles(title_px, title_masks, shot, fps), "chat": _chat(chat, fps)}
    eff["teleports"] = _teleports(eff["pearls"], tpl, fps)
    eff["hurt"] = _hurt(video, tpl, fps)
    return eff


def _hurt(video, tpl, fps):
    """The red "hurt" flash on the people right after a cut (the teleport arrival): frames within 40 frames
    of a cut where >= 3 % of the picture is much redder than a few frames after the flash."""
    cuts = [s["start"] for s in tpl["slots"][1:]]
    want = set()
    for c in cuts:
        want |= set(range(c, c + 50))
    red = {}
    for k, f in enumerate(read_frames(video, w=AW // 2, h=AH // 2)):
        if k in want:
            f = f.astype(np.float32)
            red[k] = np.clip(f[..., 0] - (f[..., 1] + f[..., 2]) / 2, 0, None)
    out = []
    for c in cuts:
        ks = [k for k in range(c, c + 40) if k in red]
        if len(ks) < 15:
            continue
        refk = [k for k in range(c + 40, c + 50) if k in red]
        ref = red[refk[-1]] if refk else red[ks[-1]]
        cov = [float(((red[k] - ref) > 40).mean()) for k in ks]
        on = [k for k, v in zip(ks, cov) if v >= 0.03]
        if len(on) >= 3:
            a, b = min(on), max(on) + 1
            if any(o["start"] < b and a < o["end"] for o in out):     # the same flash seen from two cuts
                continue
            mx = max(cov)
            out.append({"type": "hurt", "start": a, "end": b, "rgb": [255, 30, 30],
                        "strength": [round(min(1.0, v / mx), 3) for k, v in zip(ks, cov) if a <= k < b],
                        "t0": round(a / fps, 3), "t1": round(b / fps, 3)})
    return out


def _people_spans(bars, shot, fps):
    """Spans where heart bars are on screen: {start, end, slot, people: [{x, y, w, filled}] (median)}."""
    out, cur = [], None
    for k in sorted(bars):
        b = bars[k]
        if b and cur and cur["slot"] == shot.get(k) and k - cur["end"] <= 3:
            cur["end"] = k + 1
            cur["_s"].append(b)
        else:
            if cur:
                out.append(cur)
            cur = {"start": k, "end": k + 1, "slot": shot.get(k), "_s": [b]} if b else None
    if cur:
        out.append(cur)
    res = []
    for c in out:
        if c["end"] - c["start"] < 6:
            continue
        cnt = int(np.median([len(b) for b in c["_s"]]))
        ok = [sorted(b, key=lambda r: r["x0"]) for b in c["_s"] if len(b) == cnt]
        ppl = []
        for i in range(cnt):
            rs = [b[i] for b in ok]
            ppl.append({"x": round(float(np.median([(r["x0"] + r["x1"]) / 2 for r in rs])), 4),
                        "y": round(float(np.median([r["y"] for r in rs])), 4),
                        "w": round(float(np.median([r["x1"] - r["x0"] for r in rs])), 4),
                        "heart": round(float(np.median([r["heart"] for r in rs])), 4),
                        "filled": int(np.median([r["filled"] for r in rs]))})
        res.append({"type": "nametags", "start": c["start"], "end": c["end"], "slot": c["slot"], "people": ppl,
                    "names": ["" for _ in ppl], "hearts_total": 10,
                    "t0": round(c["start"] / fps, 3), "t1": round(c["end"] / fps, 3)})
    return res


def _tracks(pearls, bars, shot, fps, max_jump=45):
    tracks, live = [], []
    for k in sorted(pearls):
        pts = list(pearls[k])
        nxt = []
        for t in live:
            if not pts:
                break
            x, y, _ = t["pts"][-1][1:]
            d = [np.hypot(p[0] - x, p[1] - y) for p in pts]
            j = int(np.argmin(d))
            if d[j] < max_jump and shot.get(k) == t["slot"]:
                t["pts"].append((k, *pts.pop(j)))
                nxt.append(t)
        for t in live:
            if t not in nxt and k - t["pts"][-1][0] <= 2 and shot.get(k) == t["slot"]:
                nxt.append(t)
            elif t not in nxt:
                tracks.append(t)
        for p in pts:
            nxt.append({"slot": shot.get(k), "pts": [(k, *p)]})
        live = nxt
    tracks += live
    out = []
    for t in tracks:
        if len(t["pts"]) < 4 or np.median([p[3] for p in t["pts"]]) < 7:     # specks of a trail, glints
            continue
        frames = []
        for k, x, y, r in t["pts"]:
            b = bars.get(k) or []
            fr = {"frame": k, "size": round(2 * r / AW, 4)}
            if b:
                near = min(b, key=lambda q: abs((q["x0"] + q["x1"]) / 2 - x / AW))
                bw = max(1e-3, near["x1"] - near["x0"])
                fr["person"] = sorted(b, key=lambda q: q["x0"]).index(near)
                fr["dx"] = round((x / AW - (near["x0"] + near["x1"]) / 2) / bw, 4)
                fr["dy"] = round((y / AH - near["y"]) * AH / AW / bw, 4)
                fr["rel"] = round(2 * r / AW / bw, 4)
            fr["x"], fr["y"] = round(x / AW, 4), round(y / AH, 4)
            frames.append(fr)
        out.append({"type": "pearl", "slot": t["slot"], "start": frames[0]["frame"], "end": frames[-1]["frame"] + 1,
                    "frames": frames})
    return out


def _teleports(pearls, tpl, fps):
    """A pearl that leaves the frame (top/side) within 30 frames of a cut, and pearls that land in the next
    shot: the throw + teleport effect."""
    out = []
    cuts = [s["start"] for s in tpl["slots"][1:]]
    for c in cuts:
        before = [p for p in pearls if c - 90 <= p["end"] <= c + 1]
        after = [p for p in pearls if c <= p["start"] <= c + 30]
        leaving = [p for p in before if p["frames"][-1]["y"] < 0.25 or p["frames"][-1]["x"] < 0.05
                   or p["frames"][-1]["x"] > 0.95 or p["frames"][-1]["size"] > 0.12]
        if after and (leaving or before):
            out.append({"type": "teleport", "cut": c, "throw": [p["start"] for p in (leaving or before)],
                        "land": [p["start"] for p in after], "t": round(c / fps, 3)})
    return out


def _titles(px, masks, shot, fps):
    out, cur = [], None
    for k in sorted(px):
        on = px[k] > 40
        if on and cur and shot.get(k) == cur["slot"] and k - cur["end"] <= 2:
            cur["end"] = k + 1
            cur["px"].append((k, px[k]))
        elif on:
            if cur:
                out.append(cur)
            cur = {"start": k, "end": k + 1, "slot": shot.get(k), "px": [(k, px[k])]}
        elif cur and k - cur["end"] > 2:
            out.append(cur)
            cur = None
    if cur:
        out.append(cur)
    res = []
    for c in out:
        if c["end"] - c["start"] < 10:
            continue
        ks = [k for k, _ in c["px"]]
        v = np.array([p for _, p in c["px"]], np.float32)
        full = np.percentile(v, 90)
        typed_end = ks[int(np.argmax(v >= 0.9 * full))]
        # steps: frames where the count jumps up (a new character)
        steps = sum(1 for a, b in zip(v[:-1], v[1:]) if b > a + 0.02 * full)
        km = ks[-1] if ks[-1] in masks else max(k for k in ks if k in masks)
        m = np.unpackbits(masks[km])[:AW * AH].reshape(AH, AW).astype(bool)
        ys, xs = np.nonzero(m)
        rows = np.nonzero(m.sum(axis=1) > 0)[0]
        lines = 1 + int(np.sum(np.diff(rows) > 4)) if len(rows) else 1
        res.append({"type": "typewriter", "start": c["start"], "end": c["end"], "typed_end": typed_end,
                    "slot": c["slot"], "steps": steps, "lines": lines,
                    "box": [round(xs.min() / AW, 4), round(ys.min() / AH, 4), round(xs.max() / AW, 4), round(ys.max() / AH, 4)],
                    "line_h": round((ys.max() - ys.min()) / max(1, lines) / AH, 4), "cursor": True,
                    "text": "", "t0": round(c["start"] / fps, 3), "t1": round(c["end"] / fps, 3)})
    return res


def _chat(chat, fps):
    out, cur = [], None
    for k in sorted(chat):
        v = chat[k]
        if v and cur and k - cur["end"] <= 2:
            cur["end"] = k + 1
            cur["ys"].append(v)
        elif v:
            if cur:
                out.append(cur)
            cur = {"start": k, "end": k + 1, "ys": [v]}
    if cur:
        out.append(cur)
    return [{"type": "chat", "start": c["start"], "end": c["end"], "text": "",
             "y0": round(float(np.median([a for a, _ in c["ys"]])) / AH, 4),
             "y1": round(float(np.median([b for _, b in c["ys"]])) / AH, 4),
             "t0": round(c["start"] / fps, 3), "t1": round(c["end"] / fps, 3)} for c in out if c["end"] - c["start"] >= 15]


# ----------------------------------------------------------------------------------------------------- render
class People:
    """People in the user's frames -> smoothed head positions (fractions): each person is a component of the
    person-segmentation mask (`persons.py`); the head is its top. Matched to the previous frame's people by x;
    a person not found keeps their place for up to a second, then is dropped (no tag floats over nobody)."""

    def __init__(self):
        self.tracks = None
        self.age = None
        self.hits = None
        self.k = 0

    def _detect(self, frame, want):
        from . import persons
        H, W = frame.shape[:2]
        sw = 360
        sh = int(sw * H / W)
        p = persons.person_prob(cv2.resize(frame, (sw, sh), interpolation=cv2.INTER_AREA))
        m = (p > 0.5).astype(np.uint8)
        n, lab, st, _ = cv2.connectedComponentsWithStats(m)
        dets = []
        for i in range(1, n):
            if st[i, cv2.CC_STAT_AREA] < 0.01 * m.size or float(p[lab == i].mean()) < 0.62:
                continue
            ys, xs = np.nonzero(lab == i)
            if xs.min() <= 1 and xs.mean() < 0.12 * sw or xs.max() >= sw - 2 and xs.mean() > 0.88 * sw:
                continue                                    # cut off by the frame edge: not a whole person
            top = ys.min()
            hh = max(4, int(0.12 * (ys.max() - top + 1)))
            band = xs[ys < top + hh]                        # the head: the top of the silhouette
            cx = float(np.median(band)) / sw
            hw = max(0.04, (np.percentile(band, 90) - np.percentile(band, 10) + 1) / sw)
            dets.append((cx, top / sh, hw, st[i, cv2.CC_STAT_AREA]))
        dets = sorted(dets, key=lambda d: -d[3])[:want]
        return [d[:3] for d in sorted(dets)]

    def update(self, frame, want):
        if self.tracks is None or len(self.tracks) != want:
            self.tracks, self.age, self.hits = [None] * want, [99] * want, [0] * want
        dets = self._detect(frame, want)
        # match all detections to all tags at once, nearest first (no identity swaps between tags)
        pairs = sorted(((abs(t[0] - d[0]) + abs(t[1] - d[1]), i, j) for i, t in enumerate(self.tracks) if t is not None
                        for j, d in enumerate(dets)), key=lambda x: x[0])
        used_t, used_d = set(), set()
        for dist, i, j in pairs:
            if dist < 0.25 and i not in used_t and j not in used_d:
                t, d = self.tracks[i], dets[j]
                self.tracks[i] = tuple(0.6 * a_ + 0.4 * b_ for a_, b_ in zip(t, d))
                self.age[i], self.hits[i] = 0, min(4, self.hits[i] + 1)
                used_t.add(i)
                used_d.add(j)
        for j, d in enumerate(dets):
            if j in used_d:
                continue
            free = [i for i in range(want) if self.tracks[i] is None and i not in used_t]
            if free:
                i = free[0]
                self.tracks[i], self.age[i], self.hits[i] = d, 0, 1
                used_t.add(i)
        for i in range(want):
            if i not in used_t and self.tracks[i] is not None:
                self.age[i] += 1
                self.hits[i] = max(0, self.hits[i] - 1)
                if self.age[i] > 20:
                    self.tracks[i], self.hits[i] = None, 0
        return [t if t is not None and h >= 2 else None for t, h in zip(self.tracks, self.hits)]


def _anchor(person_tpl, track, W, H):
    """Heart-bar centre (x, y px) and bar width (px) for a person: from the user's face if tracked (the bar
    floats ~0.9 face widths above the face's top), else the template's own place."""
    if track is not None:
        cx, top, fw = track
        bw = max(0.14, min(0.4, 2.4 * fw)) * W
        return cx * W, top * H - 0.35 * fw * W, bw
    return person_tpl["x"] * W, person_tpl["y"] * H, person_tpl["w"] * W


def draw(frame, t, eff, state, fps, base_is_original=False):
    """Draw every game effect active at output frame t onto `frame` (in place)."""
    if not eff or base_is_original:
        return frame
    H, W = frame.shape[:2]
    anchors = {}
    for nt in eff.get("people", []):
        if not (nt["start"] <= t < nt["end"]) or nt.get("hidden"):
            continue
        ppl = state.setdefault(("people", nt["start"]), People())
        trk = ppl.update(frame, len(nt["people"]))
        for i, p in enumerate(nt["people"]):
            if i >= len(trk) or trk[i] is None:
                continue                            # nobody there in the user's shot: no floating tag
            cx, cy, bw = _anchor(p, trk[i], W, H)
            anchors[i] = (cx, cy, bw)
            nh = nt.get("hearts_total", 10)
            hs = bw / nh
            filled = p.get("hearts", p.get("filled", nh))
            hx = cx - bw / 2
            for j in range(nh):
                _blit(frame, heart(max(5, int(hs * 0.95)), j < filled), hx + j * hs, cy - hs / 2)
            name = (nt.get("names") or [""] * len(nt["people"]))[i] or f"player{i + 1}"
            px = max(16, int(round(hs * 1.6 / 16)) * 16)
            txt = pixel_text(name, px)
            tw, th = txt.shape[1], txt.shape[0]
            # keep tag and bar inside the frame (a close-up's head can touch the top)
            cy = max(cy, hs * 0.8 + th + px * 0.6)
            ty = cy - hs * 0.8 - th - px * 0.25
            _box(frame, cx - tw / 2 - px * 0.25, ty - px * 0.12, cx + tw / 2 + px * 0.25, ty + th + px * 0.05,
                 (40, 40, 40), 0.62)
            _blit(frame, txt, cx - tw / 2, ty)
    for pr in eff.get("pearls", []):
        if not (pr["start"] <= t < pr["end"]) or pr.get("hidden"):
            continue
        fr = {f["frame"]: f for f in pr["frames"]}
        f = fr.get(t) or fr[min(fr, key=lambda k: abs(k - t))]
        if "person" in f and f["person"] in anchors:
            cx, cy, bw = anchors[f["person"]]
            x, y, size = cx + f["dx"] * bw, cy + f["dy"] * bw, max(8, f["rel"] * bw)
        else:
            x, y, size = f["x"] * W, f["y"] * H, max(8, f["size"] * W)
        # a short trail of specks behind a fast pearl
        prev = [fr[k] for k in (t - 2, t - 4, t - 6) if k in fr]
        for i, q in enumerate(prev):
            if "person" in q and q["person"] in anchors:
                qx, qy = anchors[q["person"]][0] + q["dx"] * anchors[q["person"]][2], \
                    anchors[q["person"]][1] + q["dy"] * anchors[q["person"]][2]
            else:
                qx, qy = q["x"] * W, q["y"] * H
            if np.hypot(qx - x, qy - y) > size * 0.8:
                s = max(3, int(size * 0.18))
                _box(frame, qx - s / 2, qy - s / 2, qx + s / 2, qy + s / 2, PEARL_COL["d"], 0.9 - 0.25 * i)
        spr = pearl(int(size))
        _blit(frame, spr, x - spr.shape[1] / 2, y - spr.shape[0] / 2)
    for tw in eff.get("titles", []):
        if not (tw["start"] <= t < tw["end"]) or tw.get("hidden"):
            continue
        lines = (tw.get("text") or "").split("\n")
        if not any(lines):
            continue
        total = sum(len(x) for x in lines)
        dur = max(1, tw["typed_end"] - tw["start"])
        shown = int(np.ceil(total * min(1.0, (t - tw["start"] + 1) / dur)))
        px = max(16, int(round(tw["line_h"] * H * 0.95 / 16)) * 16)
        y = tw["box"][1] * H
        cx = (tw["box"][0] + tw["box"][2]) / 2 * W
        left = shown
        for li, line in enumerate(lines):
            part = line[:max(0, left)]
            left -= len(line)
            full = pixel_text(line or " ", px)
            spr = pixel_text(part or " ", px)
            x0 = cx - full.shape[1] / 2
            if part:
                _blit(frame, spr, x0, y)
            typing = 0 < left + len(line) <= len(line) or (li == len(lines) - 1 and left >= 0)
            if tw.get("cursor") and typing and (t // max(1, int(fps / 4))) % 2 == 0 or (typing and shown < total):
                cxp = x0 + (spr.shape[1] if part else 0)
                _box(frame, cxp + 2, y + px * 0.1, cxp + px * 0.45, y + px * 1.05, (255, 255, 255), 0.95)
                break
            y += px * 1.05
    for hu in eff.get("hurt", []):
        if not (hu["start"] <= t < hu["end"]) or hu.get("hidden"):
            continue
        st = hu["strength"][min(len(hu["strength"]) - 1, t - hu["start"])]
        key = ("hurt", hu["start"])
        from . import persons
        if key not in state or (t - hu["start"]) % 2 == 0:
            sw = 480
            m = persons.person_mask(cv2.resize(frame, (sw, int(sw * H / W)), interpolation=cv2.INTER_AREA))
            state[key] = m
        m = state.get(key)
        if m is not None:
            big = cv2.resize(m.astype(np.float32), (W, H), interpolation=cv2.INTER_CUBIC)
            a = (np.clip(cv2.GaussianBlur(big, (0, 0), max(3, W / 200)), 0, 1) * 0.5 * st)[..., None]
            frame[:] = np.clip(frame * (1 - a) + np.array(hu["rgb"], np.float32) * a, 0, 255).astype(np.uint8)
    for ch in eff.get("chat", []):
        if not (ch["start"] <= t < ch["end"]) or not ch.get("text") or ch.get("hidden"):
            continue
        y0, y1 = ch["y0"] * H, ch["y1"] * H
        px = max(16, int(round((y1 - y0) * 0.8 / 16)) * 16)
        spr = pixel_text(ch["text"], px)
        _box(frame, 0, y0, min(W, spr.shape[1] + 0.08 * W), y1, (0, 0, 0), 0.45)
        _blit(frame, spr, 0.035 * W, y0 + (y1 - y0 - spr.shape[0]) / 2)
    return frame


def is_game(eff):
    """Keep the HUD effects only when the reel really has the HUD: heart bars (rows of >= 3 pure-red hearts)
    on screen for >= 1 s. Teal things alone (water, sky, a jacket) are not pearls; a DboT render once drew
    pixel pearls over a waterfall because "several teal tracks" was enough."""
    ppl = sum(p["end"] - p["start"] for p in eff.get("people", []))
    return ppl >= 60


def drop_hud_text(tpl):
    """Text items that are part of the HUD (names on tags, typewriter titles, the chat line) are drawn by the
    effects: they leave the word list (kept under text_rejected with the reason)."""
    eff = tpl.get("effects") or {}
    W, H = tpl["w"], tpl["h"]
    keep = []
    for it in tpl.get("text", []):
        x0, y0, x1, y1 = it["box"]
        cx, cy = (x0 + x1) / 2 / W, (y0 + y1) / 2 / H
        hud = False
        for tw in eff.get("titles", []):
            b = tw["box"]
            if tw["start"] - 2 <= it["start"] < tw["end"] and b[0] - 0.05 <= cx <= b[2] + 0.05 and b[1] - 0.03 <= cy <= b[3] + 0.03:
                hud = "a typewriter title"
        for nt in eff.get("people", []):
            if nt["start"] - 2 <= it["start"] < nt["end"]:
                for p in nt["people"]:
                    if abs(cx - p["x"]) < 0.6 * p["w"] + 0.03 and p["y"] - 0.08 <= cy <= p["y"] + 0.02:
                        hud = "a nametag"
        for ch in eff.get("chat", []):
            if ch["start"] - 2 <= it["start"] < ch["end"] and ch["y0"] - 0.02 <= cy <= ch["y1"] + 0.02:
                hud = "the chat line"
        if hud:
            tpl.setdefault("text_rejected", []).append(dict(it, rejected_because=f"part of {hud} (drawn by the effect)"))
        else:
            keep.append(it)
    tpl["text"] = keep


def check_render(tpl, video):
    """On a render with the user's clips: the HUD is drawn where the template has it. Every 4th frame of each
    nametag span: every person the segmentation model finds carries a heart bar over their head, and no bar
    floats over nobody; every pearl track must show a pearl
    on at least half of its sampled frames; typewriter titles with text must show white title pixels."""
    eff = tpl.get("effects") or {}
    if not eff:
        return {"pass": True, "skipped": "no HUD"}
    want_bars, want_pearls, want_title = {}, {}, {}
    for nt in eff.get("people", []):
        for k in range(nt["start"], nt["end"], 4):
            want_bars[k] = len(nt["people"])
    for pr in eff.get("pearls", []):
        for f in pr["frames"][::3]:
            want_pearls.setdefault(f["frame"], 0)
            want_pearls[f["frame"]] += 1
    for tw in eff.get("titles", []):
        if tw.get("text"):
            for k in range(tw["typed_end"], tw["end"], 6):
                want_title[k] = True
    need = set(want_bars) | set(want_pearls) | set(want_title)
    bars_ok, pearls_ok, title_ok, heads_ok = [], [], [], []
    for k, f in enumerate(read_frames(video, w=AW, h=AH)):
        if k not in need:
            continue
        if k in want_bars:
            # bars over people, people with bars (counted over the span: detections flicker frame to frame)
            ppl = People()._detect(f, want_bars[k])
            bars = _hearts(f)
            for b in bars:
                bars_ok.append(any(abs((b["x0"] + b["x1"]) / 2 - px) < 0.15 for px, _, _ in ppl))
            for px, ty, hw in ppl:
                if hw >= 0.06:                       # clearly visible people only
                    heads_ok.append(any(abs((b["x0"] + b["x1"]) / 2 - px) < 0.15 for b in bars))
        if k in want_pearls:
            pearls_ok.append(len(_pearls(f)) >= 1)
        if k in want_title:
            title_ok.append(int(_title_mask(f).sum()) > 40)
    r = {"bars_over_people": round(float(np.mean(bars_ok)), 3) if bars_ok else None,
         "people_with_bars": round(float(np.mean(heads_ok)), 3) if heads_ok else None,
         "pearls": round(float(np.mean(pearls_ok)), 3) if pearls_ok else None,
         "titles": round(float(np.mean(title_ok)), 3) if title_ok else None}
    r["pass"] = all(v is None or v >= 0.8 for v in r.values())
    return r
