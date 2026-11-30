"""Layer 13: text animation: pop, typewriter, slide, word-by-word highlights, outlines and boxes.

Works on Layer 5's text items (each has a box, a colour and frame-exact start/end). For each item
(stdlib + ffmpeg only, no OCR):

1. **Settled look.** Up to 7 frames from the middle of the item give its glyph mask R: the pixels in
   its box that have the text's colour in at least 40 % of them, and B: the pixels in the box that
   clearly don't.
2. **Entrance** (and, mirrored in time, **exit**). Frames from 1.5 s before Layer 5's start to 0.8 s
   after it are decoded at 270x480. On each frame, R and B are matched against the text-coloured pixels
   (a) in place, (b) shifted sideways or up/down (best shift), (c) scaled about the box centre (best
   scale), and the luma contrast between R and B is measured. Walking back from the first settled frame
   to the last frame where nothing of the text is there gives the animation's frames:
   - none (appears whole in one frame): **cut**
   - text found shifted, the shift shrinking to 0: **slide** (from left/right/up/down, distance)
   - text found smaller (scale < 0.92), growing to 1 (maybe past it): **pop** (overshoot)
   - only some glyph pixels there, and always the first ones in reading order: **typewriter** (many
     small steps, about one per letter) or **word-by-word** (about one step per word)
   - glyphs in place but faint (partial contrast): **fade**
3. **Highlight.** Every 2nd frame of the settled part: a compact group of glyph pixels in a second
   colour (word recoloured), or a compact patch of a saturated colour behind the glyphs (word box),
   that moves forward in reading order: a **word-by-word highlight**, with the time of every step.
4. **Outline / shadow / box.** At 540x960 on 3 settled frames: rings 1..6 px around the glyphs that
   have one colour everywhere (but the background further out does not) are an **outline**; a
   consistent colour only below-right of the glyphs is a **drop shadow**. The label **box** is Layer 5's.

The render (when the layer is on) replaces Layer 5's static drawtext with animated drawtext: fontsize
(pop), x/y (slide), alpha (fade) expressions, timed prefixes (typewriter / word-by-word), accent
redraws or drawbox per word (highlights), borderw (outline) and shadowx/y (shadow).
"""

import os
import subprocess

from . import carousel as car
from . import media

VERSION = 1
A_W, A_H = 270, 480            # entrance / exit / highlight analysis size
O_W, O_H = 540, 960            # outline / shadow analysis size
OUT_W, OUT_H = 1080, 1920
LOOK = 45                      # frames searched before Layer 5's start (after its end) for the animation
SETTLE = 24                    # frames after Layer 5's start (before its end) to find the settled frame
MASK_IN = 40                   # same colour test as Layer 5
REF_SHARE = 0.4                # a glyph pixel is text-coloured in >= this share of the settled frames
NOTHING = 0.04                 # in-place score below which (with nothing elsewhere) the text isn't there
FOUND = 0.55                   # shifted/scaled score that counts as "the text is there"
MAX_PTS = 400                  # glyph / background points used in the shift and scale searches
ENTRANCES = ("cut", "pop", "slide", "fade", "typewriter", "word_by_word")
DIRECTIONS = ("left", "right", "up", "down")
HIGHLIGHT_STYLES = ("color", "box")


class TextAnimError(ValueError):
    pass


# ---------------------------------------------------------------- decoding

def _decode(video, frames, w, h, crop=None):
    """{n: rgb bytes} for the given frame numbers (scaled to w x h, then optionally cropped)."""
    frames = sorted(set(n for n in frames if n >= 0))
    if not frames:
        return {}
    ranges, a, b = [], frames[0], frames[0]
    for n in frames[1:]:
        if n == b + 1:
            b = n
        else:
            ranges.append((a, b))
            a = b = n
    ranges.append((a, b))
    expr = "+".join(f"between(n\\,{a}\\,{b})" for a, b in ranges)
    vf = f"select='{expr}',scale={w}:{h}:flags=area"
    cw, ch = w, h
    if crop:
        x0, y0, cw, ch = crop
        vf += f",crop={cw}:{ch}:{x0}:{y0}"
    cmd = [media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", video, "-vf", vf,
           "-fps_mode", "passthrough", "-an", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    data = subprocess.run(cmd, capture_output=True, check=True).stdout
    size = cw * ch * 3
    out = {}
    for k, n in enumerate(frames):
        buf = data[k * size:(k + 1) * size]
        if len(buf) < size:
            break
        out[n] = buf
    return out


def _hex2rgb(c):
    c = c.lstrip("#")
    return [int(c[i:i + 2], 16) for i in (0, 2, 4)]


def _hex(rgb):
    return "#" + "".join(f"{max(0, min(255, int(round(v)))):02x}" for v in rgb)


def _d2(a, b):
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2


def _median(vals):
    vals = sorted(vals)
    return vals[len(vals) // 2] if vals else None


def _textmask(rgb, colour, n):
    """bytearray(n): 1 where the pixel has the text's colour."""
    r0, g0, b0 = colour
    lim = MASK_IN ** 2
    out = bytearray(n)
    for i in range(n):
        j = 3 * i
        dr, dg, db = rgb[j] - r0, rgb[j + 1] - g0, rgb[j + 2] - b0
        if dr * dr + dg * dg + db * db <= lim:
            out[i] = 1
    return out


def _luma(rgb, i):
    j = 3 * i
    return 0.299 * rgb[j] + 0.587 * rgb[j + 1] + 0.114 * rgb[j + 2]


def _thin(pts, k=MAX_PTS):
    if len(pts) <= k:
        return list(pts)
    step = len(pts) / k
    return [pts[int(i * step)] for i in range(k)]


# ---------------------------------------------------------------- one item

class _Item:
    """Geometry of one Layer 5 item at the analysis size (full frame width, a band around the box)."""

    def __init__(self, it):
        self.it = it
        self.colour = _hex2rgb(it["color"])
        bx0, by0 = it["x"] * A_W, it["y"] * A_H
        bx1, by1 = (it["x"] + it["w"]) * A_W, (it["y"] + it["h"]) * A_H
        pad = 2
        self.box = (max(0, int(bx0) - pad), max(0, int(by0) - pad), min(A_W, int(bx1) + pad + 1),
                    min(A_H, int(by1) + pad + 1))
        self.cx, self.cy = (bx0 + bx1) / 2, (by0 + by1) / 2
        self.box_px = [y * A_W + x for y in range(self.box[1], self.box[3]) for x in range(self.box[0], self.box[2])]
        self.lines = it.get("lines") or [{"x": it["x"], "y": it["y"], "w": it["w"], "h": it["h"], "words": 1}]
        if len(self.lines) == 1:
            self.lines = [dict(self.lines[0], x=it["x"], w=it["w"])]

    def order(self, i):
        """Reading-order position 0..1 of pixel i (line by line, left to right)."""
        x, y = i % A_W, i // A_W
        n = len(self.lines)
        k = min(range(n), key=lambda j: abs((self.lines[j]["y"] + self.lines[j]["h"] / 2) * A_H - y))
        ln = self.lines[k]
        f = (x - ln["x"] * A_W) / max(1.0, ln["w"] * A_W)
        return (k + min(1.0, max(0.0, f))) / n

    def word_at(self, pos):
        """Word index (0-based, over the whole item) at reading-order position pos."""
        n = len(self.lines)
        k = min(n - 1, int(pos * n))
        f = pos * n - k
        before = sum(max(1, ln.get("words", 1)) for ln in self.lines[:k])
        words = max(1, self.lines[k].get("words", 1))
        return before + min(words - 1, int(f * words))

    @property
    def words(self):
        return sum(max(1, ln.get("words", 1)) for ln in self.lines)


def _reference(video, item, fps):
    it = item.it
    sf, ef = it["start_frame"], it["end_frame"]
    n = ef - sf
    picks = sorted({sf + int(n * (0.25 + 0.5 * k / 6)) for k in range(7)}) if n >= 7 else list(range(sf, ef))
    frames = _decode(video, picks, A_W, A_H)
    if not frames:
        return False
    N = A_W * A_H
    counts = {}
    masks = []
    for rgb in frames.values():
        m = _textmask(rgb, item.colour, N)
        masks.append((rgb, m))
        for i in item.box_px:
            if m[i]:
                counts[i] = counts.get(i, 0) + 1
    need = max(1, REF_SHARE * len(frames))
    R = [i for i in item.box_px if counts.get(i, 0) >= need]
    if getattr(item, "fill_px", None):
        # outlined text: only the pixels enclosed by the outline (same-coloured background is not text)
        R = [i for i in R if i in item.fill_px]
    B = [i for i in item.box_px if counts.get(i, 0) == 0]
    if len(R) < 15 or len(B) < 15:
        return False
    item.R, item.B = R, B
    item.Rs, item.Bs = _thin(R), _thin(B)
    item.Rord = {i: item.order(i) for i in R}
    item.Bord = {i: item.order(i) for i in B}
    s0 = [sum(m[i] for i in R) / len(R) - sum(m[i] for i in B) / len(B) for _, m in masks]
    item.s0_ref = max(0.2, _median(s0))
    con = [sum(_luma(rgb, i) for i in R) / len(R) - sum(_luma(rgb, i) for i in B) / len(B) for rgb, _ in masks]
    item.con_ref = _median(con)
    item.ref_frames = masks
    return True


def _score(T, pts_r, pts_b, fn):
    """Share of mapped glyph points on text-coloured pixels minus the same for background points."""
    hr = nr = 0
    for p in pts_r:
        q = fn(p)
        if q is not None:
            nr += 1
            hr += T[q]
    if nr < 0.3 * len(pts_r):
        return 0.0
    hb = nb = 0
    for p in pts_b:
        q = fn(p)
        if q is not None:
            nb += 1
            hb += T[q]
    return hr / nr - (hb / nb if nb else 0.0)


def _shift(dx, dy):
    def fn(p):
        x, y = p % A_W + dx, p // A_W + dy
        return y * A_W + x if 0 <= x < A_W and 0 <= y < A_H else None
    return fn


def _scaler(item, s):
    def fn(p):
        x = int(round(item.cx + (p % A_W + 0.5 - item.cx) * s))
        y = int(round(item.cy + (p // A_W + 0.5 - item.cy) * s))
        return y * A_W + x if 0 <= x < A_W and 0 <= y < A_H else None
    return fn


def _best_shift(item, T, axis):
    span = A_W if axis == "x" else int(0.25 * A_H)
    mk = (lambda d: _shift(d, 0)) if axis == "x" else (lambda d: _shift(0, d))
    best = (-1.0, 0)
    for d in range(-span, span + 1, 5):
        if d:
            best = max(best, (_score(T, item.Rs, item.Bs, mk(d)), d))
    for d in range(best[1] - 4, best[1] + 5):
        if d:
            best = max(best, (_score(T, item.Rs, item.Bs, mk(d)), d))
    return best


def _best_scale(item, T):
    best = (-1.0, 1.0)
    for k in range(2, 31):
        s = k * 0.05
        if abs(s - 1.0) > 0.01:
            best = max(best, (_score(T, item.Rs, item.Bs, _scaler(item, s)), s))
    return best


def _measure(item, rgb, full=True):
    N = A_W * A_H
    T = _textmask(rgb, item.colour, N)
    cov = sum(T[i] for i in item.R) / len(item.R)
    fal = sum(T[i] for i in item.B) / len(item.B)
    m = {"T": T, "s0": (cov - fal) / item.s0_ref, "cov": cov, "present": [i for i in item.R if T[i]]}
    if abs(item.con_ref) >= 20:
        con = sum(_luma(rgb, i) for i in item.R) / len(item.R) - sum(_luma(rgb, i) for i in item.B) / len(item.B)
        m["v"] = con / item.con_ref
    else:
        m["v"] = m["s0"]
    if full:
        m["sx"] = _best_shift(item, T, "x")
        m["sy"] = _best_shift(item, T, "y")
        m["sc"] = _best_scale(item, T)
    return m


def _nothing(m):
    return (m["s0"] < NOTHING and m["v"] < 0.15 and m["sx"][0] < 0.3 and m["sy"][0] < 0.3
            and m["sc"][0] < 0.3)


def _settled(m):
    # (all glyph pixels there counts too: text over a background of its own colour scores low)
    return (m["s0"] >= 0.92 and m["v"] >= 0.6) or m["cov"] >= 0.97


def _prefixness(item, present):
    """How well the present glyph pixels are 'the first ones in reading order' (1 = exactly)."""
    if not present:
        return 0.0, 0.0
    k = len(present) / len(item.R)
    cut = sorted(item.Rord.values())[max(0, min(len(item.R) - 1, int(k * len(item.R)) - 1))]
    before = sum(1 for i in present if item.Rord[i] <= cut + 0.02)
    return before / len(present), k


def _phase(video, item, fps, total, kind):
    """The entrance (kind='in') or exit ('out') of one item."""
    it = item.it
    if kind == "in":
        edge = it["start_frame"]
        frames = list(range(max(0, edge - LOOK), min(total, edge + SETTLE)))
    else:
        edge = it["end_frame"] - 1
        frames = list(range(min(total - 1, edge + LOOK), max(-1, edge - SETTLE), -1))
    rgb = _decode(video, frames, A_W, A_H)
    frames = [n for n in frames if n in rgb]
    quick = {n: _measure(item, rgb[n], full=False) for n in frames}
    # first settled frame, walking from outside in (needs 2 settled frames in a row)
    settle_k = None
    for k in range(len(frames) - 1):
        if _settled(quick[frames[k]]) and _settled(quick[frames[k + 1]]):
            settle_k = k
            break
    if settle_k is None:
        return {"type": "cut", "duration": 0.0, "frames": 0, "confidence": "low", "edge_frame": edge,
                "note": "never settled in the search window"}
    anim = []
    onset_k = None
    for k in range(settle_k - 1, -1, -1):
        m = _measure(item, rgb[frames[k]])
        if _nothing(m):
            onset_k = k
            break
        anim.append((frames[k], m))
    anim.reverse()                    # outside -> settled
    first_visible = frames[settle_k] if not anim else anim[0][0]
    res = {"frames": len(anim), "duration": round(len(anim) / fps, 3),
           "edge_frame": first_visible if kind == "in" else first_visible + 1,
           "confidence": "high" if onset_k is not None else "low"}
    if onset_k is None and anim:
        res["note"] = "the animation may start before the search window"
    if not anim:
        res.update(type="cut", duration=0.0)
        return res
    if len(anim) == 1:
        res.update(type="cut", duration=0.0, frames=0, note="one in-between frame")
        return res
    ms = [m for _, m in anim]
    n = len(ms)
    sx = [m["sx"] for m in ms]
    sy = [m["sy"] for m in ms]
    sc = [m["sc"] for m in ms]
    slid_x = [d for s, d in sx if s >= FOUND and abs(d) >= 3]
    slid_y = [d for s, d in sy if s >= FOUND and abs(d) >= 3]
    scaled = [s for sco, s in sc if sco >= FOUND and abs(s - 1.0) >= 0.04]
    small = [s for s in scaled if s <= 0.92]
    pref = [_prefixness(item, m["present"]) for m in ms]
    partial = [(p, k) for p, k in pref if 0.03 <= k <= 0.97]
    if len(slid_x) >= 0.5 * n or len(slid_y) >= 0.5 * n:
        horiz = len(slid_x) >= len(slid_y)
        ds = slid_x if horiz else slid_y
        d0 = ds[0]
        if horiz:
            direction = "left" if d0 < 0 else "right"
            dist = max(abs(d) for d in ds) / A_W
        else:
            direction = "up" if d0 < 0 else "down"
            dist = max(abs(d) for d in ds) / A_H
        # text found further out the further from the settled frame = a slide
        res.update(type="slide", direction=direction, distance=round(dist, 3))
        res["shifts"] = [d / (A_W if horiz else A_H) for d in (slid_x if horiz else slid_y)]
    elif len(scaled) >= 0.5 * n and small:
        peak = max(s for sco, s in sc if sco >= FOUND) if any(sco >= FOUND for sco, _ in sc) else 1.0
        res.update(type="pop", from_scale=round(min(small), 2),
                   overshoot=round(max(0.0, peak - 1.0), 2) if peak > 1.03 else 0.0)
    elif len(partial) >= max(2, 0.5 * n) and _median([p for p, _ in partial]) >= 0.85:
        levels = [k for _, k in pref] + [1.0]
        steps = [j for j in range(1, len(levels)) if levels[j] - levels[j - 1] >= 0.02]
        times = [0.0] + [round(j / fps, 3) for j in steps if j < len(levels) - 1]
        n_steps = len(steps) + 1
        typ = "typewriter" if n_steps > 1.6 * item.words else "word_by_word"
        res.update(type=typ, steps=times if kind == "in" else sorted(round(res["duration"] - t, 3) for t in times),
                   reveal_steps=n_steps)
    elif _median([m["v"] for m in ms]) < 0.9:
        # the faintest frames read as "nothing": extrapolate the visibility ramp to 0 and 1
        vs = [m["v"] for m in ms]
        xm, ym = (n - 1) / 2, sum(vs) / n
        sxx = sum((k - xm) ** 2 for k in range(n))
        slope = sum((k - xm) * (v - ym) for k, v in enumerate(vs)) / sxx if sxx else 0.0
        frames_est = min(1.5 * n, max(n, 1 / slope)) if slope > 0.02 else n
        res.update(type="fade", duration=round(frames_est / fps, 3))
    else:
        # fully visible (contrast) but not matching the settled glyphs exactly: a highlight or a colour
        # change near the edge, not an entrance/exit
        res.update(type="cut", duration=0.0, frames=0, note="text fully visible: no entrance/exit animation")
    return res


def _highlight(video, item, fps, f0, f1):
    """Word-by-word highlight between settled frames f0..f1 (exclusive)."""
    if f1 - f0 < 6:
        return None
    step = max(2, (f1 - f0) // 90)
    picks = list(range(f0, f1, step))
    rgb = _decode(video, picks, A_W, A_H)
    N = A_W * A_H
    segs = []
    for n in picks:
        if n not in rgb:
            continue
        px = rgb[n]
        T = _textmask(px, item.colour, N)
        found = {}
        missing = [i for i in item.R if not T[i]]
        frac = len(missing) / len(item.R)
        if 0.03 <= frac <= 0.6:
            o = sorted(item.Rord[i] for i in missing)
            lo, hi = o[int(0.1 * (len(o) - 1))], o[int(0.9 * (len(o) - 1))]
            if hi - lo <= 0.6:
                found["color"] = (lo, hi, [_median([px[3 * i + c] for i in missing]) for c in range(3)])
        # a saturated patch behind the glyphs
        bins = {}
        for i in item.B:
            j = 3 * i
            r, g, b = px[j], px[j + 1], px[j + 2]
            if max(r, g, b) - min(r, g, b) >= 80:
                bins.setdefault((r >> 5, g >> 5, b >> 5), []).append(i)
        if bins:
            pts = max(bins.values(), key=len)
            if 0.04 <= len(pts) / len(item.B) <= 0.6:
                o = sorted(item.Bord[i] for i in pts)
                lo, hi = o[int(0.1 * (len(o) - 1))], o[int(0.9 * (len(o) - 1))]
                if hi - lo <= 0.6:
                    found["box"] = (lo, hi, [_median([px[3 * i + c] for i in pts]) for c in range(3)])
        segs.append((n, found))
    best = None
    for style in HIGHLIGHT_STYLES:
        res = _steps(item, fps, step, len(segs), [(n, f[style]) for n, f in segs if style in f])
        if res and (best is None or res[1] > best[1]):
            best = (dict(res[0], style=style), res[1])
    return best[0] if best else None


def _steps(item, fps, step, n_samples, hits):
    """A highlight moving forward word by word through these per-frame segments, or None."""
    if len(hits) < max(3, 0.4 * n_samples):
        return None
    col = [_median([s[2][c] for _, s in hits]) for c in range(3)]
    hits = [(n, s) for n, s in hits if _d2(s[2], col) <= 70 ** 2]
    if len(hits) < max(3, 0.4 * n_samples):
        return None
    # one step per place the highlight sits (Layer 5's word count can be off, e.g. for outlined text)
    steps = []
    for n, s in hits:
        c = (s[0] + s[1]) / 2
        if steps and abs(c - steps[-1]["pos"]) <= 0.08 and n - steps[-1]["last"] <= 3 * step:
            steps[-1]["last"] = n
        else:
            steps.append({"pos": c, "first": n, "last": n})
    pos = [s["pos"] for s in steps]
    forward = sum(1 for a, b in zip(pos, pos[1:]) if b > a)
    if len(steps) < 2 or forward < 0.7 * (len(steps) - 1):
        return None
    for k, s in enumerate(steps):
        s["word"] = item.word_at(s["pos"]) if item.words >= len(steps) else k
    out = []
    for k, s in enumerate(steps):
        end = steps[k + 1]["first"] if k + 1 < len(steps) and steps[k + 1]["first"] - s["last"] <= 3 * step \
            else s["last"] + step
        out.append({"word": s["word"], "position": round(s["pos"], 3), "start": round(s["first"] / fps, 3),
                    "end": round(end / fps, 3)})
    per = _median([s["end"] - s["start"] for s in out])
    return {"color": _hex(col), "steps": out, "per_word": round(per, 3), "apply": True}, len(hits)


# ---------------------------------------------------------------- outline and shadow (540x960)

def _ring_stats(rgb, pts):
    if len(pts) < 20:
        return None, 0.0
    col = [_median([rgb[3 * i + c] for i in pts]) for c in range(3)]
    ok = sum(1 for i in pts if _d2(rgb[3 * i:3 * i + 3], col) <= 50 ** 2)
    return col, ok / len(pts)


def _edge_style(video, item, fps):
    it = item.it
    pad = 16
    x0, y0 = max(0, int(it["x"] * O_W) - pad), max(0, int(it["y"] * O_H) - pad)
    x1, y1 = min(O_W, int((it["x"] + it["w"]) * O_W) + pad), min(O_H, int((it["y"] + it["h"]) * O_H) + pad)
    cw, ch = x1 - x0, y1 - y0
    sf, ef = it["start_frame"], it["end_frame"]
    picks = [sf + int((ef - sf) * f) for f in (0.35, 0.5, 0.65)]
    frames = _decode(video, picks, O_W, O_H, crop=(x0, y0, cw, ch))
    if not frames:
        return None, None, None
    n = cw * ch
    masks = [_textmask(rgb, item.colour, n) for rgb in frames.values()]
    inner = [(i % cw, i // cw) for i in range(n)
             if pad - 2 <= i % cw < cw - pad + 2 and pad - 2 <= i // cw < ch - pad + 2]
    text = bytearray(n)
    for x, y in inner:
        i = y * cw + x
        if sum(m[i] for m in masks) >= 2:
            text[i] = 1
    if sum(text) < 30:
        return None, None, None
    rgbs = list(frames.values())
    fill = _enclosed_fill(text, cw, ch, rgbs, item.colour)
    if fill:
        fill, holes = fill
        hs = set(holes)
        # the analysis pixels (270x480) made only of enclosed 540x960 pixels
        cand = {}
        for i in holes:
            x, y = x0 + i % cw, y0 + i // cw
            cand[(y // 2) * A_W + x // 2] = cand.get((y // 2) * A_W + x // 2, 0) + 1
        item.fill_px = {k for k, c in cand.items() if c == 4}
        del hs
        # Layer 5 took the outline for the text: the glyphs are `fill`, outlined in Layer 5's colour
        area = sum(text)
        perim = sum(1 for i in range(n) if text[i] and any(
            not (0 <= i % cw + dx < cw and 0 <= i // cw + dy < ch) or not text[i + dy * cw + dx]
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))))
        width = max(1, int(round(2 * 2 * area / max(1, perim))))
        return {"color": it["color"], "width": width, "apply": True}, None, _hex(fill)
    # Chebyshev distance rings
    dist = [0 if text[i] else 99 for i in range(n)]
    frontier = [i for i in range(n) if text[i]]
    for k in range(1, 11):
        nxt = []
        for i in frontier:
            x, y = i % cw, i // cw
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    xx, yy = x + dx, y + dy
                    if 0 <= xx < cw and 0 <= yy < ch:
                        j = yy * cw + xx
                        if dist[j] > k:
                            dist[j] = k
                            nxt.append(j)
        frontier = nxt
    rings = {k: [i for i in range(n) if dist[i] == k] for k in range(1, 11)}

    def stats(pts):
        res = [_ring_stats(rgb, pts) for rgb in rgbs]
        cols = [c for c, _ in res if c]
        if not cols:
            return None, 0.0
        return [_median([c[j] for c in cols]) for j in range(3)], _median([s for _, s in res])

    base = item.colour
    box = _hex2rgb(it["box"]) if it.get("box") else None
    ring = {k: stats(rings[k]) for k in range(1, 11)}
    outline = None
    best_k = max((1, 2, 3), key=lambda k: ring[k][1])
    col, share = ring[best_k]
    if col and share >= 0.6 and _d2(col, base) >= 100 ** 2 and not (box and _d2(col, box) <= 60 ** 2):
        width = 0
        for k in range(1, 9):
            c, s = ring[k]
            if c and s >= 0.5 and _d2(c, col) <= 60 ** 2:
                width = k
            elif k > best_k:
                break
        far = [ring[k] for k in range(width + 2, min(11, width + 4))]
        if width and far and not all(c and s >= 0.5 and _d2(c, col) <= 60 ** 2 for c, s in far):
            outline = {"color": _hex(col), "width": 2 * width, "apply": True}
    shadow = None
    if outline is None:
        txt = [i for i in range(n) if text[i]]
        for d in (5, 4, 3, 2, 1):
            plus = [j for j in ((i // cw + d) * cw + i % cw + d for i in txt if i % cw + d < cw and i // cw + d < ch)
                    if not text[j]]
            minus = [j for j in ((i // cw - d) * cw + i % cw - d for i in txt if i % cw - d >= 0 and i // cw - d >= 0)
                     if not text[j]]
            cp, sp = stats(plus)
            cm, sm = stats(minus)
            if cp and sp >= 0.65 and sm < 0.5 and _d2(cp, base) >= 100 ** 2:
                shadow = {"color": _hex(cp), "offset": 2 * d, "apply": True}
                break
    return outline, shadow, None


def _enclosed_fill(text, cw, ch, rgbs, colour):
    """The one colour inside the glyph outlines (holes of the mask), if they hold as much as the mask."""
    seen = bytearray(cw * ch)
    holes = []
    for start in range(cw * ch):
        if text[start] or seen[start]:
            continue
        comp, stack, border = [], [start], False
        seen[start] = 1
        while stack:
            i = stack.pop()
            comp.append(i)
            x, y = i % cw, i // cw
            if x in (0, cw - 1) or y in (0, ch - 1):
                border = True
            for j in ((i - 1) if x else -1, (i + 1) if x < cw - 1 else -1, i - cw, i + cw):
                if 0 <= j < cw * ch and not text[j] and not seen[j]:
                    seen[j] = 1
                    stack.append(j)
        if not border:
            holes += comp
    if len(holes) < 0.5 * sum(text):
        return None
    per = [[_median([rgb[3 * i + c] for rgb in rgbs]) for c in range(3)] for i in holes]
    col = [_median([p[c] for p in per]) for c in range(3)]
    share = sum(1 for p in per if _d2(p, col) <= 60 ** 2) / len(per)
    if share < 0.5 or _d2(col, colour) < 100 ** 2:
        return None
    return col, holes


# ---------------------------------------------------------------- the reel

def analyze(video, template=None, text_section=None):
    """The `textanim` section: one entry per Layer 5 text item."""
    info = media.probe(video)
    fps = float(info["fps"])
    total = int(template["template"]["frames"]) if template and "template" in template else \
        (info.get("nb_frames") or int(round(info["duration"] * fps)))
    if text_section is None:
        text_section = (template or {}).get("onscreen_text")
    if text_section is None:
        from . import onscreen_text as ot
        text_section = ot.analyze(video, template)
    items = []
    for it in text_section.get("items", []):
        if it.get("start_frame") is None:
            continue
        items.append(analyze_item(video, it, fps, total))
    sec = {"version": VERSION, "enabled": True, "fps": fps, "items": items}
    sec["summary"] = summary_line(sec)
    return sec


def analyze_item(video, it, fps, total):
    item = _Item(it)
    out = {"id": it["id"], "slot": it.get("slot"), "start": it["start"], "end": it["end"], "apply": True,
           "box": {"color": it["box"]} if it.get("box") else None}
    outline, shadow, fill = _edge_style(video, item, fps)
    if fill:
        out["fill_color"] = fill
        item.outline_colour = item.colour
        item.colour = _hex2rgb(fill)
    if not _reference(video, item, fps):
        out.update(entrance={"type": "cut", "duration": 0.0}, exit={"type": "cut", "duration": 0.0},
                   highlight=None, outline=outline, shadow=shadow, confidence="low",
                   note="too few glyph pixels to measure")
        out["labels"] = labels(out)
        return out
    ent = _phase(video, item, fps, total, "in")
    ex = _phase(video, item, fps, total, "out")
    vis0, vis1 = ent.pop("edge_frame"), ex.pop("edge_frame")
    out["visible_start"], out["visible_end"] = round(vis0 / fps, 3), round(vis1 / fps, 3)
    out["lead"] = round(max(0.0, it["start"] - out["visible_start"]), 3)   # animation starts this early
    out["tail"] = round(max(0.0, out["visible_end"] - it["end"]), 3)
    out["entrance"], out["exit"] = ent, ex
    f0 = int(round(out["visible_start"] * fps)) + ent["frames"]
    f1 = int(round(out["visible_end"] * fps)) - ex["frames"]
    out["highlight"] = _highlight(video, item, fps, f0, f1)
    if out["highlight"]:
        out["highlight"]["item_start"] = it["start"]
    out["outline"], out["shadow"] = outline, shadow
    out["confidence"] = "high" if ent["confidence"] == ex["confidence"] == "high" else "low"
    out["labels"] = labels(out)
    return out


def labels(a):
    out = []
    for key, word in (("entrance", "in"), ("exit", "out")):
        p = a.get(key) or {}
        t = p.get("type", "cut")
        if t != "cut":
            extra = f" from {p['direction']}" if t == "slide" and key == "entrance" else \
                f" to {p['direction']}" if t == "slide" else ""
            out.append(f"{t.replace('_', '-')} {word}{extra} {p.get('duration', 0):.2f}s")
    h = a.get("highlight")
    if h:
        out.append(f"word highlight ({h['style']} {h['color']}, {h['per_word']:.2f}s/word)")
    if a.get("outline"):
        out.append(f"outline {a['outline']['color']} {a['outline']['width']}px")
    if a.get("shadow"):
        out.append(f"shadow {a['shadow']['color']}")
    if a.get("box"):
        out.append(f"box {a['box']['color']}")
    return out or ["static (cut in, cut out)"]


def summary_line(sec):
    items = sec["items"]
    if not items:
        return "no on-screen text, so no text animation"
    animated = sum(1 for a in items if a["entrance"]["type"] != "cut" or a["exit"]["type"] != "cut" or a.get("highlight"))
    kinds = {}
    for a in items:
        for t in (a["entrance"]["type"], a["exit"]["type"]):
            if t != "cut":
                kinds[t] = kinds.get(t, 0) + 1
        if a.get("highlight"):
            kinds["highlight"] = kinds.get("highlight", 0) + 1
    styled = sum(1 for a in items if a.get("outline") or a.get("shadow") or a.get("box"))
    return (f"{len(items)} text item{'s' * (len(items) != 1)}, {animated} animated"
            + (" (" + ", ".join(f"{v} {k.replace('_', '-')}" for k, v in sorted(kinds.items())) + ")" if kinds else "")
            + f", {styled} with outline/shadow/box")


def summary_text(sec):
    out = ["Text animation: " + sec["summary"]]
    for a in sec["items"]:
        out.append(f"  T{a['id']}  {a['start']:5.2f}–{a['end']:5.2f} s  slot {a.get('slot') or '-':<2} "
                   + "; ".join(a["labels"]) + ("" if a.get("apply", True) else "  [not copied]")
                   + ("  [low confidence]" if a.get("confidence") == "low" else ""))
    return "\n".join(out)


# ---------------------------------------------------------------- editing

def get_item(sec, item_id):
    for a in sec["items"]:
        if a["id"] == item_id:
            return a
    raise TextAnimError(f"no text item {item_id} (have {', '.join(str(a['id']) for a in sec['items']) or 'none'})")


def _colour(v):
    v = str(v).strip()
    v = v if v.startswith("#") else "#" + v
    if len(v) != 7 or any(ch not in "0123456789abcdefABCDEF" for ch in v[1:]):
        raise TextAnimError(f"not a colour: {v!r} (use #rrggbb)")
    return v.lower()


def _set_phase(p, o, key):
    if "type" in o:
        if o["type"] not in ENTRANCES:
            raise TextAnimError(f"{key} must be one of {', '.join(ENTRANCES)}")
        p["type"] = o["type"]
    if "duration" in o and o["duration"] is not None:
        d = float(o["duration"])
        if not 0.0 <= d <= 3.0:
            raise TextAnimError(f"{key} duration must be 0–3 s")
        p["duration"] = round(d, 3)
    if "direction" in o and o["direction"] is not None:
        if o["direction"] not in DIRECTIONS:
            raise TextAnimError(f"direction must be one of {', '.join(DIRECTIONS)}")
        p["direction"] = o["direction"]
    if p["type"] == "slide":
        p.setdefault("direction", "left")
        p.setdefault("distance", 0.3)
    if p["type"] == "pop":
        p.setdefault("from_scale", 0.3)
        p.setdefault("overshoot", 0.1)
    if p["type"] != "cut" and not p.get("duration"):
        p["duration"] = 0.3
    if p["type"] == "cut":
        p["duration"] = 0.0


def edit(sec, item_id, o):
    """Apply one item's edits ({apply, entrance, exit, highlight, outline, shadow}). Validated."""
    a = get_item(sec, item_id)
    new = {k: (dict(v) if isinstance(v, dict) else v) for k, v in a.items()}
    if "apply" in o:
        new["apply"] = bool(o["apply"])
    for key in ("entrance", "exit"):
        if isinstance(o.get(key), dict):
            _set_phase(new[key], o[key], key)
    if isinstance(o.get("highlight"), dict):
        h = o["highlight"]
        if new.get("highlight") is None:
            if h.get("apply"):
                raise TextAnimError(f"T{item_id} has no highlight in the original to copy")
        else:
            if "apply" in h:
                new["highlight"]["apply"] = bool(h["apply"])
            if h.get("color"):
                new["highlight"]["color"] = _colour(h["color"])
            if h.get("style"):
                if h["style"] not in HIGHLIGHT_STYLES:
                    raise TextAnimError("highlight style is color or box")
                new["highlight"]["style"] = h["style"]
    for key, size_key, lim in (("outline", "width", 40), ("shadow", "offset", 40)):
        if key in o:
            v = o[key]
            if v is None or v is False or (isinstance(v, dict) and v.get("apply") is False and not new.get(key)):
                new[key] = None if v is None or v is False else new.get(key)
                if isinstance(new.get(key), dict):
                    new[key]["apply"] = False
                continue
            if isinstance(v, dict):
                cur = dict(new.get(key) or {"color": "#000000", size_key: 4, "apply": True})
                if "apply" in v:
                    cur["apply"] = bool(v["apply"])
                if v.get("color"):
                    cur["color"] = _colour(v["color"])
                if v.get(size_key) is not None:
                    s = int(v[size_key])
                    if not 1 <= s <= lim:
                        raise TextAnimError(f"{key} {size_key} must be 1–{lim} px")
                    cur[size_key] = s
                new[key] = cur
    a.update(new)
    a["labels"] = labels(a)
    return a


def set_options(sec, o):
    if not isinstance(o, dict):
        raise TextAnimError("textanim options must be an object")
    if "enabled" in o:
        sec["enabled"] = bool(o["enabled"])
    for upd in o.get("items") or []:
        if not isinstance(upd, dict) or "id" not in upd:
            raise TextAnimError("each textanim item needs an id")
        edit(sec, int(upd["id"]), upd)
    sec["summary"] = summary_line(sec)
    return sec


def check(sec, text_section=None):
    """Warnings: your wording vs the original's animation (word counts for word-by-word and highlights)."""
    out = []
    by_id = {it["id"]: it for it in (text_section or {}).get("items", [])}
    for a in sec["items"]:
        if not a.get("apply", True):
            continue
        it = by_id.get(a["id"])
        if a.get("confidence") == "low":
            out.append({"item": a["id"], "level": "info",
                        "message": f"T{a['id']}: animation found with low confidence, check it on the page"})
        if not it or not it.get("wording"):
            continue
        n = len(it["wording"].split())
        orig = sum(max(1, ln.get("words", 1)) for ln in it.get("lines", []))
        h = a.get("highlight")
        if h and h.get("apply") and n != len(h["steps"]):
            out.append({"item": a["id"], "level": "info",
                        "message": f"T{a['id']}: the original highlights {len(h['steps'])} words, yours has {n}; "
                                   "the highlight is spread evenly over your words"})
        if a["entrance"]["type"] == "word_by_word" and orig and n != orig:
            out.append({"item": a["id"], "level": "info",
                        "message": f"T{a['id']}: word-by-word over {n} words (the original had {orig}); "
                                   "same total time, so each word comes a bit faster or slower"})
    return out


# ---------------------------------------------------------------- render

def _esc(path):
    return path.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


_ink_cache = {}


def text_widths(font, size, strings):
    """drawtext's text_w of each string (exact, from 2 renders on a blank canvas)."""
    todo = [s for s in dict.fromkeys(strings) if (font, size, s) not in _ink_cache and s.strip()]
    if todo:
        import tempfile
        import shutil
        tmp = tempfile.mkdtemp(prefix="reelcopier13-w-")
        try:
            W, row = 4000, int(size * 1.8) + 8
            H = row * len(todo) * 2
            chains = []
            for k, s in enumerate(todo):
                tf = os.path.join(tmp, f"w{k}.txt")
                with open(tf, "w", encoding="utf-8") as f:
                    f.write(s)
                for j, x in enumerate(("20", f"{W - 20}-text_w")):
                    chains.append(f"drawtext=fontfile='{_esc(font)}':textfile='{_esc(tf)}':fontsize={size}:"
                                  f"fontcolor=white:x={x}:y={(2 * k + j) * row + 4}")
            g = subprocess.run([media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-f", "lavfi", "-i",
                                f"color=c=black:s={W}x{H}:d=0.04:r=25", "-vf", ",".join(chains),
                                "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                               capture_output=True, check=True).stdout
            for k, s in enumerate(todo):
                lefts = []
                for j in range(2):
                    r0 = (2 * k + j) * row
                    m = W
                    for y in range(r0, min(H, r0 + row)):
                        line = g[y * W:y * W + m]
                        for x in range(len(line)):
                            if line[x] > 100:
                                m = x
                                break
                    lefts.append(m)
                lsb = lefts[0] - 20
                _ink_cache[(font, size, s)] = (W - 20) - (lefts[1] - lsb)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return {s: (_ink_cache.get((font, size, s), 0) if s.strip() else 0) for s in strings}


def _ease(p):        # ease-out cubic
    return f"(1-pow(1-{p}\\,3))"


def _back(p, over):  # ease-out with an overshoot of about `over`
    c1 = max(0.0, over) * 17.0 if over else 0.0
    return f"(1+{c1 + 1:.4f}*pow({p}-1\\,3)+{c1:.4f}*pow({p}-1\\,2))"


def _prog(t0, d):
    return f"clip((t-{t0:.4f})/{max(d, 1e-3):.4f}\\,0\\,1)"


def plan_item(it, a, lay, widths, fps=30.0):
    """Per line: [(text, t_from, t_to)] segments + the shared x/y/alpha/fontsize expressions."""
    start, end = it["start"], it["end"]
    lead = min(a.get("lead", 0.0), start)
    t0, t1 = start - lead, end + a.get("tail", 0.0)
    ent, ex = a["entrance"], a["exit"]
    din = ent.get("duration", 0.0) if ent["type"] != "cut" else 0.0
    dout = ex.get("duration", 0.0) if ex["type"] != "cut" else 0.0
    if din + dout > 0.9 * (t1 - t0) and din + dout > 0:
        k = 0.9 * (t1 - t0) / (din + dout)
        din, dout = din * k, dout * k
    lines = lay["lines"]
    segs = [[] for _ in lines]
    reveal_in = ent["type"] in ("typewriter", "word_by_word") and din > 0
    reveal_out = ex["type"] in ("typewriter", "word_by_word") and dout > 0

    def units(kind):
        """(line, prefix length) at each reveal step, in order."""
        out = []
        for i, l in enumerate(lines):
            if kind == "typewriter":
                out += [(i, j) for j in range(1, len(l) + 1) if l[j - 1] != " "]
            else:
                pos = [j for j in range(1, len(l) + 1) if (j == len(l) or l[j] == " ") and l[j - 1] != " "]
                out += [(i, j) for j in pos]
        return out

    def step_times(kind, d, phase):
        u = units(kind)
        steps = phase.get("steps") if kind == "word_by_word" else None
        if steps and len(steps) == len(u) and phase.get("duration"):
            sc = d / max(1e-3, phase["duration"])
            return u, [s * sc for s in steps]
        return u, [d * k / max(1, len(u) - 1) for k in range(len(u))]

    full_from, full_to = t0, t1
    if reveal_in:
        u, ts = step_times(ent["type"], din, ent)
        shown = {}
        for k, (i, j) in enumerate(u):
            a_ = t0 + ts[k]
            b_ = t0 + ts[k + 1] if k + 1 < len(u) else t0 + din
            for li in range(len(lines)):
                pre = len(lines[li]) if li < i else j if li == i else 0
                if pre:
                    shown.setdefault(li, []).append((lines[li][:pre], a_, b_))
        for li, s in shown.items():
            segs[li] += s
        full_from = t0 + din
    if reveal_out:
        u, ts = step_times(ex["type"], dout, ex)
        u = list(reversed(u))
        e0 = t1 - dout
        for k, (i, j) in enumerate(u):
            a_ = e0 + dout * k / len(u)
            b_ = e0 + dout * (k + 1) / len(u)
            for li in range(len(lines)):
                pre = len(lines[li]) if li < i else j if li == i else 0
                if pre:
                    segs[li].append((lines[li][:pre], a_, b_))
        full_to = t1 - dout
    for li, l in enumerate(lines):
        segs[li].insert(0, (l, full_from, full_to))
    # merge identical neighbouring text segments
    for li in range(len(lines)):
        merged = []
        for s in sorted(segs[li], key=lambda s: s[1]):
            if s[2] - s[1] <= 1e-4:
                continue
            if merged and merged[-1][0] == s[0] and abs(merged[-1][2] - s[1]) < 1e-4:
                merged[-1] = (s[0], merged[-1][1], s[2])
            else:
                merged.append(s)
        segs[li] = merged
    return {"t0": t0, "t1": t1, "din": din, "dout": dout, "segs": segs}


def drawtext_filters(text_section, anim, tmp, placeholders=False):
    """Layer 5's drawtext_filters, animated: (chains, warnings)."""
    from . import onscreen_text as ot
    if not anim or not anim.get("enabled", True):
        return ot.drawtext_filters(text_section, tmp, placeholders=placeholders)
    W, H = text_section.get("width", OUT_W), text_section.get("height", OUT_H)
    c = {"width": W, "height": H}
    bold, regular = car._font_files()
    if not bold:
        return [], ["no font found for drawtext; on-screen text left out"]
    by_id = {a["id"]: a for a in anim.get("items", [])}
    chains, warnings = [], []
    for it in text_section["items"]:
        text = it.get("wording") or (f"TEXT {it['id']}" if placeholders else None)
        if not text:
            continue
        a = by_id.get(it["id"])
        if a is None or not a.get("apply", True):
            a = {"entrance": {"type": "cut"}, "exit": {"type": "cut"}}
        lay = car.layout(c, it, text)
        font = bold if it["weight"] == "bold" else regular
        size = lay["size"]
        lines = lay["lines"]
        h = a.get("highlight") if a.get("highlight") and a["highlight"].get("apply", True) else None
        need = set(lines)
        hl_words = []                  # (line, prefix_before, word)
        for i, l in enumerate(lines):
            ws = l.split(" ")
            for k, wd in enumerate(ws):
                if wd:
                    before = " ".join(ws[:k])
                    hl_words.append((i, (before + " ") if before else "", wd))
        if h:
            for _, pre, wd in hl_words:
                need.update({pre + wd, wd, pre.rstrip()})
        widths = text_widths(font, size, list(need))
        left = []
        for i, l in enumerate(lines):
            tw = widths[l]
            left.append({"left": lay["anchor"], "center": lay["anchor"] - tw / 2,
                         "right": lay["anchor"] - tw}[it["align"]])
        plan = plan_item(it, a, lay, widths)
        t0, t1, din, dout = plan["t0"], plan["t1"], plan["din"], plan["dout"]
        ent, ex = a["entrance"], a["exit"]
        pin, pout = _prog(t0, din), f"(1-{_prog(t1 - dout, dout)})"
        # shared expressions: scale (pop), shift (slide), alpha (fade)
        sc, dx, dy, al = [], [], [], []
        for p, phase, d in ((pin, ent, din), (pout, ex, dout)):
            if d <= 0:
                continue
            if phase["type"] == "pop":
                s0 = phase.get("from_scale", 0.3)
                sc.append(f"({s0:.3f}+{1 - s0:.3f}*{_back(p, phase.get('overshoot', 0.0))})")
            elif phase["type"] == "slide":
                dist = phase.get("distance", 0.3)
                sgn = -1 if phase.get("direction") in ("left", "up") else 1
                expr = f"{sgn * dist * (W if phase.get('direction') in ('left', 'right') else H):.1f}*(1-{_ease(p)})"
                (dx if phase.get("direction") in ("left", "right") else dy).append(expr)
            elif phase["type"] == "fade":
                al.append(p)                    # linear, like most editors' default fade
        scale = "*".join(sc) if sc else None
        block_top = lay["top"]
        block_cy = lay["top"] + lay["height"] / 2
        block_cx = (min(left) + max(left[i] + widths[l] for i, l in enumerate(lines))) / 2
        ol = a.get("outline") if a.get("outline") and a["outline"].get("apply", True) else None
        sh = a.get("shadow") if a.get("shadow") and a["shadow"].get("apply", True) else None
        style = ""
        if ol:
            style += f":borderw={max(1, int(round(ol['width'] * size / max(8, it['font_size']))))}:bordercolor=0x{ol['color'].lstrip('#')}"
        if sh:
            off = max(1, int(round(sh["offset"] * size / max(8, it["font_size"]))))
            style += f":shadowx={off}:shadowy={off}:shadowcolor=0x{sh['color'].lstrip('#')}"
        box = (f":box=1:boxcolor=0x{it['box'].lstrip('#')}@1:boxborderw={int(size * 0.3)}" if it.get("box") else "")
        alpha = f":alpha='{'*'.join(al)}'" if al else ""
        colour = a.get("fill_color") if a.get("fill_color") and ol else it["color"]
        if h:
            chains += _highlight_boxes(it, h, lines, hl_words, left, widths, lay, size, tmp, plan) if h["style"] == "box" else []
        k = 0
        for i, l in enumerate(lines):
            ytop = block_top + i * lay["pitch"]
            for (s, a_, b_) in plan["segs"][i]:
                tf = os.path.join(tmp, f"a{it['id']}l{i}s{k}.txt")
                k += 1
                with open(tf, "w", encoding="utf-8") as f:
                    f.write(s)
                if scale:
                    cxl = left[i] + widths[l] / 2
                    x = f"{block_cx:.1f}+({cxl - block_cx:.1f})*{scale}-text_w/2"
                    y = f"{block_cy:.1f}+({ytop - block_cy:.1f})*{scale}"
                    fs = f"'max(1\\,{size}*{scale})'"
                else:
                    x, y, fs = f"{left[i]:.1f}", f"{ytop:.1f}", str(size)
                if dx:
                    x = f"{x}+{'+'.join(dx)}"
                if dy:
                    y = f"{y}+{'+'.join(dy)}"
                en = f"gte(t\\,{a_ - 0.001:.4f})*lt(t\\,{b_ - 0.001:.4f})"
                chains.append(f"drawtext=fontfile='{_esc(font)}':textfile='{_esc(tf)}':fontsize={fs}:"
                              f"fontcolor=0x{colour.lstrip('#')}:x='{x}':y='{y}'{box}{style}{alpha}"
                              f":enable='{en}'")
        if h and h["style"] == "color":
            chains += _highlight_recolour(it, a, h, lines, hl_words, left, lay, font, size, tmp, plan)
    return chains, warnings


def _hl_steps(it, h, n_words, plan):
    """(word index, start, end) for your wording: the original's steps, or spread evenly."""
    steps = h["steps"]
    lo = plan["t0"] + plan["din"]
    hi = plan["t1"] - plan["dout"]
    if len(steps) == n_words:
        out = [(k, s["start"], s["end"]) for k, s in enumerate(steps)]
    else:
        a, b = steps[0]["start"], steps[-1]["end"]
        out = [(k, a + (b - a) * k / n_words, a + (b - a) * (k + 1) / n_words) for k in range(n_words)]
    # times are the original's; shift them with any edit of the item's start
    shift = it["start"] - (h.get("item_start", it["start"]))
    return [(k, max(lo, s + shift), min(hi, e + shift)) for k, s, e in out if min(hi, e + shift) > max(lo, s + shift)]


def _highlight_recolour(it, a, h, lines, hl_words, left, lay, font, size, tmp, plan):
    out = []
    for k, s, e in _hl_steps(it, h, len(hl_words), plan):
        i, pre, wd = hl_words[k]
        y = lay["top"] + i * lay["pitch"]
        en = f"gte(t\\,{s:.4f})*lt(t\\,{e:.4f})"
        base = a.get("fill_color") if a.get("fill_color") and a.get("outline") and a["outline"].get("apply", True) \
            else it["color"]
        for j, (txt, col) in enumerate(((pre + wd, h["color"]), (pre.rstrip(), base))):
            if not txt.strip():
                continue
            tf = os.path.join(tmp, f"h{it['id']}w{k}_{j}.txt")
            with open(tf, "w", encoding="utf-8") as f:
                f.write(txt)
            out.append(f"drawtext=fontfile='{_esc(font)}':textfile='{_esc(tf)}':fontsize={size}:"
                       f"fontcolor=0x{col.lstrip('#')}:x={left[i]:.1f}:y={y:.1f}:enable='{en}'")
    return out


def _highlight_boxes(it, h, lines, hl_words, left, widths, lay, size, tmp, plan):
    out = []
    pad = int(size * 0.15)
    for k, s, e in _hl_steps(it, h, len(hl_words), plan):
        i, pre, wd = hl_words[k]
        right = left[i] + widths[pre + wd]
        x0 = right - widths[wd]
        y = lay["top"] + i * lay["pitch"]
        out.append(f"drawbox=x={x0 - pad:.0f}:y={y - pad:.0f}:w={widths[wd] + 2 * pad:.0f}:"
                   f"h={size * lay.get('line_em', 1.0) + 2 * pad:.0f}:color=0x{h['color'].lstrip('#')}@1:t=fill:"
                   f"enable='gte(t\\,{s:.4f})*lt(t\\,{e:.4f})'")
    return out


def placed(text_section, anim):
    """What the render did per item (for the result JSON)."""
    out = []
    if not anim or not anim.get("enabled", True):
        return out
    by_id = {a["id"]: a for a in anim.get("items", [])}
    for it in text_section.get("items", []):
        a = by_id.get(it["id"])
        if not a or not it.get("wording"):
            continue
        out.append({"item": it["id"], "applied": bool(a.get("apply", True)),
                    "entrance": a["entrance"]["type"], "exit": a["exit"]["type"],
                    "highlight": bool(a.get("highlight") and a["highlight"].get("apply", True)),
                    "outline": bool(a.get("outline") and a["outline"].get("apply", True)),
                    "shadow": bool(a.get("shadow") and a["shadow"].get("apply", True)),
                    "labels": a["labels"]})
    return out
