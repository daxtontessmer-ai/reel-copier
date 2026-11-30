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
def pixel_text(text, px, rgb=(255, 255, 255), bold=False):
    """Text in the bitmap font, `px` tall per 16-px glyph cell, hard pixel edges (no smoothing). `bold`
    thickens strokes to 2 of 16 cell pixels (the blocky game-title look: stroke ~1/7 of the cap height, as
    measured on DdTe6's titles, where the plain 1-px font read as thin, ChatGPT round 1)."""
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
    if bold:
        g = np.asarray(im, np.uint8)
        g = np.maximum(g, np.pad(g, ((0, 0), (1, 0)))[:, :-1])
        im = Image.fromarray(np.maximum(g, np.pad(g, ((1, 0), (0, 0)))[:-1]))
        s = max(1.0, px / 16)
    else:
        s = max(1, int(round(px / 16)))
    a = np.asarray(im.resize((int(round(im.width * s)), int(round(im.height * s))), Image.NEAREST), np.float32) / 255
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
    """Pixel-art pearls in an RGB frame -> [(cx, cy, size)] in pixels of f. A pearl is a teal sprite with a
    dark rim/core and bright highlights (a flat teal area - sky, a jacket - has no such mix). The sprite's
    pieces are joined, holes filled by its convex hull, and touching sprites split at distance-transform peaks
    (or, for a long overlapping cluster, by area: k sprites of the first sprite's radius)."""
    a = f.astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    raw = (r < 60) & (g > 60) & (np.abs(g - b) < 60) & (g > r + 45)
    core = (r < 40) & (g >= 12) & (g > r + 10) & (b > r + 6) & (g < 110)
    core &= cv2.dilate(raw.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    m = cv2.morphologyEx((raw | core).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    H, W = m.shape
    out = []
    for i in range(1, n):
        x, y, w, h, A = st[i]
        if A < 25 or min(w, h) > 0.25 * W:
            continue
        sl = lab[y:y + h, x:x + w] == i
        rw = raw[y:y + h, x:x + w] & sl
        gg = g[y:y + h, x:x + w][rw]
        if rw.sum() < 0.25 * A or (gg < 115).mean() < 0.08 or (gg > 140).mean() < 0.08:
            continue
        solid = np.pad(sl.astype(np.uint8), 1)
        cs, _ = cv2.findContours(solid.copy(), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.fillPoly(solid, [cv2.convexHull(np.vstack(cs))], 1)
        solid = solid[1:-1, 1:-1]
        e = [int(y <= 0), int(y + h >= H), int(x <= 0), int(x + w >= W)]   # cut by the frame edge
        P = 64
        big = np.pad(cv2.copyMakeBorder(solid, P * e[0], P * e[1], P * e[2], P * e[3], cv2.BORDER_REPLICATE), 1)
        dt = cv2.distanceTransform(big, cv2.DIST_L2, 5)[1:-1, 1:-1]
        dt = dt[P * e[0]:P * e[0] + h, P * e[2]:P * e[2] + w].copy()
        first, found = None, []
        for _ in range(6):
            yy, xx = np.unravel_index(int(np.argmax(dt)), dt.shape)
            rad = float(dt[yy, xx])
            if first is None:
                first = rad
            if rad < max(4, 0.55 * first):
                break
            found.append((x + xx + 0.5, y + yy + 0.5, 2.0 * rad))
            cv2.circle(dt, (int(xx), int(yy)), int(1.7 * rad), 0, -1)
        k = int(round(solid.sum() / (np.pi * first * first * 1.05))) if first else 0
        if len(found) < k <= 6 and not any(e) and first >= 0.4 * min(w, h):
            pts = np.column_stack(np.nonzero(solid)[::-1]).astype(np.float32)
            _, _, cen = cv2.kmeans(pts, k, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.5), 3,
                                   cv2.KMEANS_PP_CENTERS)
            found = [(x + cx + 0.5, y + cy + 0.5, 2.0 * first) for cx, cy in cen]
        out += found
    return out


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
    boxes = {}
    hist = {}
    for k, f in enumerate(read_frames(video, w=AW, h=AH)):
        bars[k] = _hearts(f)
        pearls[k] = _pearls(f)
        if pearls[k] and bars[k]:
            # who holds / throws: the people in the original frame (every 2nd frame; they move slowly)
            boxes[k] = person_boxes(f) if k % 2 == 0 or (k - 1) not in boxes else boxes[k - 1]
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
    eff = {"people": _people_spans(bars, shot, fps), "pearls": _tracks(pearls, boxes, shot, fps),
           "titles": _titles(title_px, title_masks, shot, fps), "chat": _chat(chat, fps)}
    eff["teleports"] = _teleports(eff["pearls"], tpl, fps)
    eff["hurt"] = _arrivals(video, tpl, fps)
    eff["drops"] = drops(video, tpl, eff["chat"])
    return eff


def _duotone_px(f):
    """Pixels recoloured by the teleport-arrival effect: a two-colour map (dark -> deep blue, light ->
    magenta), so green is far below red or blue."""
    a = f.astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return (g < np.maximum(r, b) - 45) & (g < 95) & (np.abs(r - b) < 170)


def _arrivals(video, tpl, fps):
    """The teleport arrival: right after a cut the people are drawn as a flat two-colour map (dark parts deep
    blue, light parts magenta) for a few frames. Found as frames within 45 frames of a cut where >= 1.5 % of
    the picture is duotone-coloured, more than 40 frames later; the two colours are fitted from those pixels
    (darkest / lightest quarter)."""
    cuts = [s["start"] for s in tpl["slots"][1:]]
    want = set()
    for c in cuts:
        want |= set(range(c, c + 60))
    share, px = {}, {}
    for k, f in enumerate(read_frames(video, w=AW // 2, h=AH // 2)):
        if k in want:
            m = _duotone_px(f)
            share[k] = float(m.mean())
            if share[k] > 0.01:
                px[k] = f[m].astype(np.float32)
    out = []
    for c in cuts:
        ks = [k for k in range(c, c + 45) if k in share]
        if len(ks) < 15:
            continue
        base = np.median([share[k] for k in range(c + 45, c + 60) if k in share] or [0])
        cov = [share[k] - base for k in ks]
        on = [k for k, v in zip(ks, cov) if v >= 0.015]
        if len(on) < 2:
            continue
        a, b = min(on), max(on) + 1
        if any(o["start"] < b and a < o["end"] for o in out):
            continue
        p = np.concatenate([px[k] for k in on if k in px])
        L = p.mean(axis=1)
        dark = np.median(p[L <= np.percentile(L, 25)], axis=0)
        light = np.median(p[L >= np.percentile(L, 75)], axis=0)
        mx = max(cov)
        out.append({"type": "arrival", "start": a, "end": b, "rgb": [int(v) for v in light],
                    "duotone": {"dark": [int(v) for v in dark], "light": [int(v) for v in light]},
                    "strength": [round(float(min(1.0, max(0.3, (share.get(k, 0) - base) / mx))), 3)
                                 for k in range(a, b)],
                    "t0": round(a / fps, 3), "t1": round(b / fps, 3)})
    return out


def person_boxes(f, min_area=0.01, min_conf=0.62):
    """People in an RGB frame -> [(x0, y0, x1, y1)] fractions, left to right: components of the person model
    (`persons.py`) that are big and confident enough."""
    from . import persons
    H, W = f.shape[:2]
    sw = 360
    sh = int(sw * H / W)
    p = persons.person_prob(cv2.resize(f, (sw, sh), interpolation=cv2.INTER_AREA))
    m = (p > 0.5).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    out = []
    for i in range(1, n):
        x, y, w, h, A = st[i]
        if A < min_area * m.size or float(p[lab == i].mean()) < min_conf:
            continue
        out.append((x / sw, y / sh, (x + w) / sw, (y + h) / sh))
    return sorted(out, key=lambda b_: b_[0] + b_[2])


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


def _link(pearls, shot):
    """Pearl detections -> tracks inside each shot: nearest match to the predicted place (last place + last
    velocity) within ~1.2 sprite sizes, a track survives 3 missed frames."""
    tracks, live = [], []
    for k in sorted(pearls):
        pts = list(pearls[k])
        cand = []
        for ti, t in enumerate(live):
            (k1, x1, y1, s1) = t["pts"][-1]
            vx, vy = 0.0, 0.0
            if len(t["pts"]) >= 2:
                k0, x0, y0, _ = t["pts"][-2]
                vx, vy = (x1 - x0) / max(1, k1 - k0), (y1 - y0) / max(1, k1 - k0)
            px, py = x1 + vx * (k - k1), y1 + vy * (k - k1)
            for j, p in enumerate(pts):
                d = np.hypot(p[0] - px, p[1] - py)
                if d < max(14.0, 1.2 * max(s1, p[2])) and shot.get(k) == t["slot"]:
                    cand.append((d, ti, j))
        used_t, used_p = set(), set()
        for d, ti, j in sorted(cand):
            if ti in used_t or j in used_p:
                continue
            live[ti]["pts"].append((k, *pts[j]))
            used_t.add(ti)
            used_p.add(j)
        nxt = []
        for ti, t in enumerate(live):
            if ti in used_t or (k - t["pts"][-1][0] <= 3 and shot.get(k) == t["slot"]):
                nxt.append(t)
            else:
                tracks.append(t)
        for j, p in enumerate(pts):
            if j not in used_p:
                nxt.append({"slot": shot.get(k), "pts": [(k, *p)]})
        live = nxt
    return tracks + live


def _holder(x, y, bxs):
    """Index (in x order) of the person whose box (widened for an outstretched arm) holds point x, y."""
    best = None
    for i, (x0, y0, x1, y1) in enumerate(bxs):
        w, h = x1 - x0, y1 - y0
        if x0 - 0.3 * w <= x <= x1 + 0.3 * w and y0 - 0.12 * h <= y <= y1:
            d = abs(x - (x0 + x1) / 2) / max(1e-3, w)
            if best is None or d < best[0]:
                best = (d, i)
    return None if best is None else best[1]


def _tracks(pearls, boxes, shot, fps):
    """Pearl tracks as throw events. In a shot with people a pearl is first *held*: stored relative to its
    holder's box (u, v), the person found in the original frame; from the release frame on it flies free:
    stored as an offset from the release point (frame fractions), so on the user's clip it leaves the user's
    person's hand and then follows the original path and size. Without people (the landing after a teleport)
    tracks are frame fractions. Sizes are the original's own (fractions of the width), never scaled by a
    tag width (a close-up once made a pearl fill the screen)."""
    out = []
    for t in _link(pearls, shot):
        pts = t["pts"]
        if len(pts) < 4 or np.median([p[3] for p in pts]) < 0.025 * AW:
            continue                                      # specks of the trail behind a thrown pearl, glints
        frames = [{"frame": k, "x": round(x / AW, 4), "y": round(y / AH, 4), "size": round(sz / AW, 4)}
                  for k, x, y, sz in pts]
        tr = {"type": "pearl", "slot": t["slot"], "start": pts[0][0], "end": pts[-1][0] + 1, "frames": frames,
              "role": "fly"}
        hold = []
        for fr in frames:
            bx = boxes.get(fr["frame"])
            if bx:
                hold.append((fr["frame"], _holder(fr["x"], fr["y"], bx), len(bx)))
        held = [h for h in hold if h[1] is not None]
        if held and len(held) >= 3:
            ids = [h[1] for h in held]
            who = max(set(ids), key=ids.count)
            n_ppl = int(np.median([h[2] for h in held]))
            last_in = max(h[0] for h in held if h[1] == who)
            tr.update(holder=who, n_people=n_ppl, release=last_in + 1)
            for fr in frames:
                bx = boxes.get(fr["frame"])
                if fr["frame"] <= last_in and bx and who < len(bx):
                    x0, y0, x1, y1 = bx[who]
                    fr["u"] = round((fr["x"] - x0) / max(1e-3, x1 - x0), 4)
                    fr["v"] = round((fr["y"] - y0) / max(1e-3, y1 - y0), 4)
                    fr["box_h"] = round(y1 - y0, 4)
            rel = [f for f in frames if f["frame"] <= last_in]
            r0 = rel[-1]
            for fr in frames:
                if fr["frame"] > last_in:
                    fr["ox"], fr["oy"] = round(fr["x"] - r0["x"], 4), round(fr["y"] - r0["y"], 4)
            fl = [f for f in frames if f["frame"] > last_in]
            tr["role"] = "throw" if fl and (fl[-1]["y"] < 0.15 or fl[-1]["y"] < r0["y"] - 0.12) else "held"
        out.append(tr)
    # a pearl seen only in flight in a people shot (the hand-off broke the track: a thrown pearl moves fast and
    # shrinks) continues the held pearl that was released just before, near where it starts
    held = [q for q in out if "holder" in q]
    for tr in out:
        if "holder" in tr or not any(f["frame"] in boxes for f in tr["frames"]):
            continue
        f0 = tr["frames"][0]
        best = None
        for q in held:
            last = [f for f in q["frames"] if "u" in f][-1]
            gap = f0["frame"] - last["frame"]
            d = np.hypot(f0["x"] - last["x"], (f0["y"] - last["y"]) * AH / AW)
            if q["slot"] == tr["slot"] and -10 <= gap <= 12 and d < 0.2 and (best is None or d < best[0]):
                best = (d, q, last)
        if best:
            _, q, last = best
            tr.update(after=[q["start"], q["frames"][0]["x"]], holder=q["holder"], n_people=q["n_people"],
                      role="throw" if tr["frames"][-1]["y"] < last["y"] - 0.05 else "held")
            for fr in tr["frames"]:
                fr["ox"], fr["oy"] = round(fr["x"] - last["x"], 4), round(fr["y"] - last["y"], 4)
            q["role"] = "throw" if tr["role"] == "throw" else q["role"]
    # a pearl that comes in from the top / sides of a shot without people and comes down: a landing
    for tr in out:
        if tr["role"] == "fly" and tr["frames"][-1]["y"] > tr["frames"][0]["y"] + 0.05:
            tr["role"] = "land"
    return sorted(out, key=lambda q: q["start"])


def _teleports(pearls, tpl, fps):
    """Throw -> cut -> landing -> cut -> arrival: the pearls thrown before a cut and those that land in the
    shot after it."""
    out = []
    cuts = [s["start"] for s in tpl["slots"][1:]]
    for c in cuts:
        before = [p for p in pearls if c - 120 <= p["end"] <= c + 1 and p["role"] in ("throw", "held", "fly")]
        after = [p for p in pearls if c <= p["start"] <= c + 30 and p["role"] in ("land", "fly")]
        if after and before:
            out.append({"type": "teleport", "cut": c, "throw": sorted({p["start"] for p in before}),
                        "land": sorted({p["start"] for p in after}), "t": round(c / fps, 3)})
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
        # text lines = runs of inked rows; a run much shorter than the tallest (a cursor stub, descender
        # specks, accents) is not a line of its own
        runs = np.split(rows, np.nonzero(np.diff(rows) > 4)[0] + 1) if len(rows) else []
        hmax = max((len(r_) for r_ in runs), default=1)
        lines = max(1, sum(1 for r_ in runs if len(r_) >= 0.5 * hmax))
        big = [r_ for r_ in runs if len(r_) >= 0.5 * hmax]
        cap = float(np.median([len(r_) for r_ in big])) if big else float(hmax)   # glyph height of a line
        res.append({"type": "typewriter", "start": c["start"], "end": c["end"], "typed_end": typed_end,
                    "slot": c["slot"], "steps": steps, "lines": lines,
                    "box": [round(xs.min() / AW, 4), round(ys.min() / AH, 4), round(xs.max() / AW, 4), round(ys.max() / AH, 4)],
                    "line_h": round((ys.max() - ys.min()) / max(1, lines) / AH, 4), "cap": round(cap / AH, 4),
                    "cursor": True,
                    "text": "", "t0": round(c["start"] / fps, 3), "t1": round(c["end"] / fps, 3)})
    # one title style per reel: a line height far from the others is a misread (a cursor run, a tag)
    if res:
        med = float(np.median([r["cap"] for r in res]))
        for r in res:
            if not 0.75 * med <= r["cap"] <= 1.33 * med:
                r["cap"] = round(med, 4)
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
    a person not found keeps their place for up to 10 frames, then is dropped (no tag floats over nobody)."""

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
            if ys.min() <= 1 and xs.max() - xs.min() > 0.6 * sw:
                continue                                    # a body filling the frame, head cut off: no one to tag
            top = ys.min()
            hh = max(4, int(0.12 * (ys.max() - top + 1)))
            band = xs[ys < top + hh]                        # the head: the top of the silhouette
            cx = float(np.median(band)) / sw
            hw = max(0.04, (np.percentile(band, 90) - np.percentile(band, 10) + 1) / sw)
            x, y, w, h = st[i, :4]
            dets.append((cx, top / sh, hw, x / sw, y / sh, (x + w) / sw, (y + h) / sh, st[i, cv2.CC_STAT_AREA]))
        dets = sorted(dets, key=lambda d: -d[-1])[:want]
        return [d[:-1] for d in sorted(dets)]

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
                if self.age[i] > 10:
                    self.tracks[i], self.hits[i] = None, 0
        return [t if t is not None and h >= 2 else None for t, h in zip(self.tracks, self.hits)]


def _anchor(person_tpl, track, W, H):
    """Heart-bar centre (x, y px) and bar width (px) for a person: from the user's face if tracked (the bar
    floats ~0.9 face widths above the face's top), else the template's own place."""
    if track is not None:
        cx, top, fw = track[:3]
        bw = max(0.14, min(0.4, 2.4 * fw)) * W
        return cx * W, top * H - 0.35 * fw * W, bw
    return person_tpl["x"] * W, person_tpl["y"] * H, person_tpl["w"] * W


def _user_people(frame, t, n, state, slot=None):
    """The user's people at frame t (one tracker per pearl shot), as boxes (x0, y0, x1, y1) fractions, x order."""
    key = ("pearl_people", t)
    if key not in state:
        ppl = state.setdefault(("pearl_people_tracker", slot), People())
        trk = ppl.update(frame, max(1, n))
        state[key] = sorted([tuple(q[3:7]) for q in trk if q is not None], key=lambda b: b[0] + b[2])
        state.pop(("pearl_people", t - 2), None)
    return state[key]


def _draw_pearls(frame, t, eff, state):
    H, W = frame.shape[:2]
    for pr in eff.get("pearls", []):
        if not (pr["start"] <= t < pr["end"]) or pr.get("hidden"):
            continue
        fr = {f["frame"]: f for f in pr["frames"]}
        f = fr.get(t) or fr[min(fr, key=lambda k: abs(k - t))]
        x, y, size = f["x"] * W, f["y"] * H, f["size"] * W
        st = state.setdefault(("pearl", pr["start"], pr["frames"][0]["x"]), {"trail": []})
        if "after" in pr and "release" not in st:
            par = state.get(("pearl", pr["after"][0], pr["after"][1]))
            if par and "release" in par:
                st["release"] = par["release"]
        if "holder" in pr:
            ppl = _user_people(frame, t, pr.get("n_people", 1), state, pr["slot"])
            if "u" in f and ppl:
                n = max(1, pr.get("n_people", 1))
                j = int(round(pr["holder"] * (len(ppl) - 1) / max(1, n - 1))) if len(ppl) > 1 else 0
                x0, y0, x1, y1 = ppl[min(j, len(ppl) - 1)]
                ux = x0 + f["u"] * (x1 - x0)
                uy = y0 + f["v"] * (y1 - y0)
                sc = float(np.clip((y1 - y0) / max(1e-3, f.get("box_h", y1 - y0)), 0.75, 1.35))
                x, y = np.clip(ux, 0.03, 0.97) * W, np.clip(uy, 0.03, 0.97) * H
                size *= sc
                st["release"] = (x - f["x"] * W, y - f["y"] * H, sc, t)
            elif "ox" in f and "release" in st:
                # free flight: the original's path from the user's release point; the size eases back
                dx, dy, sc, tr_ = st["release"]
                k = min(1.0, (t - tr_) / 15)
                x, y = x + dx, y + dy
                size *= sc * (1 - k) + k
        size = float(np.clip(size, 0.012 * W, 0.2 * W))
        for i, (qx, qy) in enumerate(st["trail"][-6::2][::-1][:3]):
            if np.hypot(qx - x, qy - y) > size * 0.8:
                s_ = max(3, int(size * 0.18))
                _box(frame, qx - s_ / 2, qy - s_ / 2, qx + s_ / 2, qy + s_ / 2, PEARL_COL["d"], 0.9 - 0.25 * i)
        st["trail"] = (st["trail"] + [(x, y)])[-8:]
        spr = pearl(int(size))
        _blit(frame, spr, x - spr.shape[1] / 2, y - spr.shape[0] / 2)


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
            cx = float(np.clip(cx, 0.01 * W + bw / 2, 0.99 * W - bw / 2))     # the whole bar stays in frame
            anchors[i] = (cx, cy, bw)
            nh = nt.get("hearts_total", 10)
            hs = bw / nh
            filled = p.get("hearts", p.get("filled", nh))
            name = (nt.get("names") or [""] * len(nt["people"]))[i] or f"player{i + 1}"
            px = max(16, int(round(hs * 1.6 / 16)) * 16)
            txt = pixel_text(name, px)
            tw, th = txt.shape[1], txt.shape[0]
            # keep tag AND bar inside the frame (a close-up's head can touch the top): move the whole group
            cy = max(cy, hs * 0.8 + th + px * 0.6)
            anchors[i] = (cx, cy, bw)
            hx = cx - bw / 2
            for j in range(nh):
                _blit(frame, heart(max(5, int(hs * 0.95)), j < filled), hx + j * hs, cy - hs / 2)
            ty = cy - hs * 0.8 - th - px * 0.25
            _box(frame, cx - tw / 2 - px * 0.25, ty - px * 0.12, cx + tw / 2 + px * 0.25, ty + th + px * 0.05,
                 (40, 40, 40), 0.62)
            _blit(frame, txt, cx - tw / 2, ty)
    _draw_pearls(frame, t, eff, state)
    _draw_drops(frame, t, eff)
    for tw in eff.get("titles", []):
        if not (tw["start"] <= t < tw["end"]) or tw.get("hidden"):
            continue
        lines = (tw.get("text") or "").split("\n")
        if not any(lines):
            continue
        total = sum(len(x) for x in lines)
        dur = max(1, tw["typed_end"] - tw["start"])
        shown = int(np.ceil(total * min(1.0, (t - tw["start"] + 1) / dur)))
        # line pitch = the measured box over its lines; the font's cap is ~10 of its 16-px cell and the
        # original's caps are ~0.68 of the pitch
        if tw.get("cap"):
            # measured ink height of one line (ascenders to descenders ~ 13 of the font's 16-px cell)
            px = tw["cap"] * H * 16 / 13
        else:
            px = (tw["box"][3] - tw["box"][1]) * H / (max(1, tw.get("lines", 1)) - 0.25) / 0.95
        px = float(np.clip(px, 16, 0.12 * H))
        pitch = px * 0.95
        y = tw["box"][1] * H - px * 0.15
        cx = (tw["box"][0] + tw["box"][2]) / 2 * W
        left = shown
        for li, line in enumerate(lines):
            part = line[:max(0, left)]
            left -= len(line)
            full = pixel_text(line or " ", px, bold=True)
            spr = pixel_text(part or " ", px, bold=True)
            x0 = float(np.clip(cx - full.shape[1] / 2, 0.02 * W, max(0.02 * W, 0.98 * W - full.shape[1])))
            if part:
                sh = spr.copy()
                sh[..., :3] = 0
                sh[..., 3] *= 0.35                     # a faint drop shadow keeps it readable on bright sky
                _blit(frame, sh, x0 + px / 16 * 1.5, y + px / 16 * 1.5)
                _blit(frame, spr, x0, y)
            typing = 0 < left + len(line) <= len(line) or (li == len(lines) - 1 and left >= 0)
            if tw.get("cursor") and typing and (t // max(1, int(fps / 4))) % 2 == 0 or (typing and shown < total):
                cxp = x0 + (spr.shape[1] if part else 0)
                _box(frame, cxp + 2, y + px * 0.1, cxp + px * 0.45, y + px * 1.0, (255, 255, 255), 0.95)
                break
            y += pitch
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
        if m is None:
            continue
        big = cv2.resize(m.astype(np.float32), (W, H), interpolation=cv2.INTER_CUBIC)
        big = np.clip(cv2.GaussianBlur(big, (0, 0), max(1.5, W / 600)), 0, 1)
        duo = hu.get("duotone")
        if duo:
            # the arrival look: the person as a flat two-colour map, dark -> deep blue, light -> magenta
            y = frame.astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
            inside = y[big > 0.5]
            if inside.size < 50:
                continue
            lo, hi = np.percentile(inside, 5), np.percentile(inside, 95)
            u = np.clip((y - lo) / max(1.0, hi - lo), 0, 1)[..., None]
            col = np.array(duo["dark"], np.float32) * (1 - u) + np.array(duo["light"], np.float32) * u
            a = (big * 0.95 * st)[..., None]
            frame[:] = np.clip(frame * (1 - a) + col * a, 0, 255).astype(np.uint8)
        else:
            a = (big * 0.5 * st)[..., None]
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
    want_drops = {}
    for d in eff.get("drops", []):
        for k in range(d["start"], d["end"], 12):
            want_drops.setdefault(k, []).append(d)
    drops_ok = []
    need = set(want_bars) | set(want_pearls) | set(want_title) | set(want_drops)
    bars_ok, pearls_ok, title_ok, heads_ok = [], [], [], []
    last_ppl = {}
    for k, f in enumerate(read_frames(video, w=AW, h=AH)):
        if k not in need:
            continue
        if k in want_bars:
            # bars over people, people with bars (counted over the span: detections flicker frame to frame)
            ppl = People()._detect(f, want_bars[k])
            bars = _hearts(f)
            for b in bars:
                bars_ok.append(any(abs((b["x0"] + b["x1"]) / 2 - q[0]) < 0.15
                                   for q in ppl + last_ppl.get(k - 4, [])))
            prev = last_ppl.get(k - 4, [])
            for px, ty, hw, *_ in ppl:
                # clearly visible people only, and seen in the previous sample too (a one-frame detection of a
                # hand or a blur is not a person the HUD should have followed)
                if hw >= 0.06 and any(abs(px - q[0]) < 0.1 for q in prev):
                    heads_ok.append(any(abs((b["x0"] + b["x1"]) / 2 - px) < 0.15 for b in bars))
            last_ppl[k] = ppl
        if k in want_pearls:
            pearls_ok.append(len(_pearls(f)) >= 1)
        if k in want_title:
            title_ok.append(int(_title_mask(f).sum()) > 40)
        for d in want_drops.get(k, []):
            drops_ok.append(_drop_seen(f, d, k))
    r = {"drops": round(float(np.mean(drops_ok)), 3) if drops_ok else None,
         "bars_over_people": round(float(np.mean(bars_ok)), 3) if bars_ok else None,
         "people_with_bars": round(float(np.mean(heads_ok)), 3) if heads_ok else None,
         "pearls": round(float(np.mean(pearls_ok)), 3) if pearls_ok else None,
         "titles": round(float(np.mean(title_ok)), 3) if title_ok else None}
    r["pass"] = all(v is None or v >= 0.8 for v in r.values())
    return r


# ---- dropped items (DdTe6 28.1 s-end: after "_grm_n fell from a high place" the player's items burst out, fall
# and lie bobbing on the rocks, each over a small dark shadow) ----

ITEM_ART = {
    # generated pixel-art stand-ins, one per colour family of the measured item (never the original's pixels)
    "red": (["..kk..", ".kRRk.", "kRWRRk", "kRRRRk", "kRRRrk", ".krrk.", "..kk.."],
            {"k": (60, 10, 20), "R": (225, 70, 90), "r": (170, 40, 60), "W": (255, 200, 210)}),          # apple
    "blue": (["kkkkkk", "kBBBBk", "kBWBBk", "kB..Bk", "kB..Bk", "kk..kk"],
             {"k": (20, 30, 70), "B": (90, 140, 230), "W": (200, 225, 255)}),                            # helmet
    "purple": (["....kk", "...kPk", "..kPk.", "kkPk..", ".kk...", "k.k..."],
               {"k": (40, 20, 60), "P": (170, 100, 230)}),                                              # sword
    "green": (["..kk..", ".kGGk.", "kGLGGk", "kGGGGk", ".kGGk.", "..kk.."],
              {"k": (10, 50, 20), "G": (60, 200, 80), "L": (180, 255, 170)}),                            # gem
    "brown": (["kkkkk.", "kTTTk.", "kTTTkk", "kTTTTk", ".kkkkk"],
              {"k": (40, 25, 15), "T": (140, 95, 60)}),                                                 # boot
}


def _family(rgb):
    h, s, _ = cv2.cvtColor(np.uint8([[rgb]]), cv2.COLOR_RGB2HSV)[0, 0]
    h = int(h) * 2
    if s < 90:
        return "brown"
    if h < 20 or h >= 330:
        return "red"
    if h < 70:
        return "brown"
    if h < 170:
        return "green"
    if h < 260:
        return "blue"
    return "purple"


@functools.lru_cache(64)
def item_sprite(fam, size):
    art, cols = ITEM_ART.get(fam, ITEM_ART["brown"])
    return _pix(art, cols, size / len(art))


def _satm(f):
    hsv = cv2.cvtColor(f, cv2.COLOR_RGB2HSV)
    return (hsv[..., 1] > 100) & (hsv[..., 2] > 60)


def drops(video, tpl, chat, people=None, step=2, min_s=1.0):
    """Items that burst out at a death (the chat line's start) and come to rest. Saturated pixels that were not
    saturated just before the death (lichen and clothes already were) form blobs below the HUD band; blobs are
    linked frame to frame (nearest, <= 6 % of the width); a track that lasts >= `min_s` and ends at rest (its last
    40 % within 1.5 % of the frame) is an item. Returns [{"type": "drop", "start", "end", "family", "size",
    "frames": [{"frame", "x", "y"}]}] (x, y: the item's centre as a share of the frame)."""
    if not chat:
        return []
    fps = tpl["fps_num"] / tpl["fps_den"]
    n = tpl["n_frames"]
    ev = chat[0]["start"]
    a = max(0, ev - int(0.4 * fps))
    ref = None
    seen = {}
    for k, f in enumerate(read_frames(video, w=AW, h=AH, start=a / fps), start=a):
        if k >= n:
            break
        if k == a + 2:
            ref = cv2.dilate(_satm(f).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
        if ref is None or k < ev - 3 or (k - ev) % step:
            continue
        m = (_satm(f) & ~ref).astype(np.uint8)
        m[:int(0.42 * AH)] = 0                       # the HUD and title band
        m[int(0.80 * AH):] = 0                       # the chat bar
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
        nc, lab, st, cen = cv2.connectedComponentsWithStats(m)
        seen[k] = [(float(cen[i][0]), float(cen[i][1]), int(st[i, 4]),
                    [int(v) for v in np.median(f[lab == i], axis=0)]) for i in range(1, nc) if 12 <= st[i, 4] <= 900]
    tracks = []
    for k in sorted(seen):
        free = list(seen[k])
        for tr_ in tracks:
            if k - tr_[-1][0] > 4 * step or not free:
                continue
            _, x, y, _, _ = tr_[-1]
            j = min(range(len(free)), key=lambda i: (free[i][0] - x) ** 2 + (free[i][1] - y) ** 2)
            if np.hypot(free[j][0] - x, free[j][1] - y) <= 0.06 * AW:
                tr_.append((k,) + free.pop(j))
        tracks += [[(k,) + c] for c in free]
    out = []
    for tr_ in tracks:
        if (tr_[-1][0] - tr_[0][0]) < min_s * fps or len(tr_) < 6:
            continue
        tail = tr_[int(0.6 * len(tr_)):]
        if np.std([p[1] for p in tail]) > 0.015 * AW or np.std([p[2] for p in tail]) > 0.015 * AH:
            continue
        rgb = np.median([p[4] for p in tr_], axis=0).astype(int).tolist()
        # game art is bright and colourful; rock lichen, skin and leather that drift with the handheld camera
        # are brown or dark (DdTe6: 20 such tracks, 4 items)
        if _family(rgb) == "brown" or max(rgb) < 110:
            continue
        size = float(np.sqrt(np.median([p[3] for p in tr_]))) * 4.0 / AW       # the blob is the saturated core only
        out.append({"type": "drop", "start": int(tr_[0][0]), "end": int(min(n, tr_[-1][0] + 4 * step)),
                    "family": _family(rgb), "rgb": rgb, "size": round(size, 4),
                    "frames": [{"frame": int(p[0]), "x": round(p[1] / AW, 4), "y": round(p[2] / AH, 4)} for p in tr_]})
    # one item lost for a while (its blob flickers under the threshold): a later track of the same family that
    # starts where it lay joins it; a resting item stays until the end of its shot
    out.sort(key=lambda d: d["start"])
    joined = []
    for d in out:
        prev = next((o for o in joined if o["family"] == d["family"] and o["end"] <= d["start"] + 4 and
                     abs(o["frames"][-1]["x"] - d["frames"][0]["x"]) < 0.03 and
                     abs(o["frames"][-1]["y"] - d["frames"][0]["y"]) < 0.03), None)
        if prev:
            prev["frames"] += d["frames"]
            prev["end"] = d["end"]
        else:
            joined.append(d)
    shot_end = {k: s_["end"] for s_ in tpl["slots"] for k in range(s_["start"], s_["end"])}
    for d in joined:
        d["end"] = max(d["end"], shot_end.get(d["frames"][-1]["frame"], d["end"]))
    out = joined
    if out:                                  # game item icons are all drawn at one size: the items' median
        med = round(float(np.median([d["size"] for d in out])), 4)
        for d in out:
            d["size"] = med
    # one item seen as two blobs (a sword's blade and hilt): keep the longer of two tracks that stay together
    keep = []
    for d in sorted(out, key=lambda d: -(d["end"] - d["start"])):
        if any(abs(d["frames"][-1]["x"] - o["frames"][-1]["x"]) < 0.03 and
               abs(d["frames"][-1]["y"] - o["frames"][-1]["y"]) < 0.02 for o in keep):
            continue
        keep.append(d)
    return sorted(keep, key=lambda d: d["start"])


def _draw_drops(frame, t, eff):
    H, W = frame.shape[:2]
    for d in eff.get("drops", []):
        if not (d["start"] <= t < d["end"]):
            continue
        fr = d["frames"]
        i = max(0, np.searchsorted([p["frame"] for p in fr], t, side="right") - 1)
        p, q = fr[i], fr[min(i + 1, len(fr) - 1)]
        u = 0.0 if q["frame"] == p["frame"] else (t - p["frame"]) / (q["frame"] - p["frame"])
        x = (p["x"] + u * (q["x"] - p["x"])) * W
        y = (p["y"] + u * (q["y"] - p["y"])) * H
        size = max(8, int(d["size"] * W))
        spr = item_sprite(d["family"], size)
        bob = 0.08 * size * np.sin(2 * np.pi * (t - d["start"]) / 60.0)           # items bob on the ground
        sw = int(size * 0.9)
        sh_ = max(2, size // 4)
        ys = int(y + size * 0.55)
        yy, xx = np.ogrid[-sh_:sh_ + 1, -sw // 2:sw // 2 + 1]
        ell = ((xx / max(1, sw / 2)) ** 2 + (yy / sh_) ** 2) <= 1
        x0, y0 = int(x) - sw // 2, ys - sh_
        x1, y1 = x0 + ell.shape[1], y0 + ell.shape[0]
        if 0 <= x0 and 0 <= y0 and x1 <= W and y1 <= H:
            reg = frame[y0:y1, x0:x1].astype(np.float32)
            reg[ell] *= 0.55                            # the item's soft dark shadow on the ground
            frame[y0:y1, x0:x1] = reg.astype(np.uint8)
        _blit(frame, spr, x - spr.shape[1] / 2, y - spr.shape[0] / 2 + bob)


def _drop_seen(f, d, k):
    """The item's colours are at its place (an analysis-size frame): pixels of the sprite's own palette near the
    tracked position."""
    fr = d["frames"]
    i = max(0, np.searchsorted([p["frame"] for p in fr], k, side="right") - 1)
    x, y = fr[i]["x"] * AW, fr[i]["y"] * AH
    r = max(6, int(d["size"] * AW))
    reg = f[max(0, int(y - r)):int(y + r), max(0, int(x - r)):int(x + r)].astype(np.int16)
    if reg.size == 0:
        return False
    _, cols = ITEM_ART.get(d["family"], ITEM_ART["brown"])
    hit = np.zeros(reg.shape[:2], bool)
    for key, c in cols.items():
        if key != "k":                  # the dark outline colour is everywhere in a dark shot
            hit |= np.abs(reg - np.array(c, np.int16)).max(axis=2) < 30
    return int(hit.sum()) >= 6
