"""Layer 9: zoom and motion (punch-ins, slow zooms, pans and shake) per slot.

How it works (stdlib + ffmpeg only; no OpenCV):

1. **Measure.** ffmpeg decodes the reel to 90x160 gray. For every pair of frames inside a slot a
   robust, two-level Lucas-Kanade fit finds the global move between them: a scale (zoom about the
   centre), a shift (pan/tilt) and a brightness offset. Sample points are the strongest edges of
   each part of the frame, residuals are Huber-weighted (a walking person doesn't drag the fit),
   and a move too big for the fit (an instant punch-in inside a shot) is found by a scale search.
2. **Path.** The moves are chained into the camera path of each slot: its zoom S(t) (1.0 at the
   slot start) and the centre of the view C(t), in frame widths/heights of the slot's first frame.
3. **Moves.** The path is split into moves:
   - punch in/out: a zoom of >= x1.06 done in <= 0.5 s (or at once, inside a shot or at a cut)
   - zoom in/out:  a steady zoom of >= x1.04 over >= 0.5 s
   - pan:          the view travels >= 6 % of the frame (pan left/right, tilt up/down)
   - shake:        frame-to-frame jitter of >= 0.6 % of the frame width (RMS) for >= 0.2 s
   Each gets its timing, amount and easing (linear, ease in, ease out, ease in-out).
   Punch-ins/outs *at a cut* come from Layer 2's cut classifier (layers/hook.py), run on every cut.
4. **Render.** For each filled slot, the moves to copy are turned back into a path and applied to
   your clip with ffmpeg's zoompan (from a 2x copy, so the whole-pixel crop is smooth) before the
   Layer 1b render joins the slots. See `render_path` / `prerender`.

Template JSON: a `zoom` section with `slots[]` (the measured path, sampled at 10/s, and a one-line
description) and `moves[]` (id, slot, type, start, end, scale | dx/dy | amplitude/frequency,
easing, at_cut, confidence, apply).
"""

import math
import os
import subprocess

from . import hook
from . import media

VERSION = 1
A_W, A_H = hook.A_W, hook.A_H      # 90 x 160 analysis frames (Layer 2's size)
MARGIN = 6                         # analysis px left out at each border
CELLS = (5, 8)                     # sample points are picked per cell, so they cover the frame
PER_CELL = 18                      # strongest edges per cell (fine level)
MIN_GRAD = 3.0                     # weaker than this is "flat" (sky, fog, a colour)
TYPICAL_ERR = 0.6                  # usual median fit error (gray levels) before a shot has its own
MIN_SAMPLES = 60                   # fewer textured points than this: motion can't be measured

# move rules
PUNCH_MIN = math.log(1.06)         # a punch changes the zoom by >= 6 % ...
PUNCH_MAX_S = 0.5                  # ... in at most this long
ZOOM_MIN = math.log(1.04)          # a slow zoom changes it by >= 4 % ...
ZOOM_MIN_S = 0.5                   # ... over at least this long
ZOOM_RATE = 0.012                  # |ln zoom| per second below which the zoom is "still"
PAN_MIN = 0.06                     # a pan moves the view >= 6 % of the frame
PAN_RATE = 0.02                    # frames / second below which the view is "still"
SHAKE_MIN = 0.006                  # jitter RMS (frame widths) for shake
SHAKE_MIN_S = 0.2
SMOOTH_S = 0.2                     # the path is smoothed over +-0.1 s to tell moves from jitter
CURVE_RATE = 10                    # samples / s of the stored path
MAX_RENDER_ZOOM = 4.0

TYPES = ("punch_in", "punch_out", "zoom_in", "zoom_out", "pan", "shake")
EASINGS = ("linear", "ease_in", "ease_out", "ease_in_out")
LABEL = {"punch_in": "punch-in", "punch_out": "punch-out", "zoom_in": "slow zoom in",
         "zoom_out": "slow zoom out", "pan": "pan", "shake": "shake"}
ICON = {"punch_in": "⊕", "punch_out": "⊖", "zoom_in": "↗", "zoom_out": "↙", "pan": "⇄", "shake": "≈"}


class ZoomError(RuntimeError):
    pass


# ------------------------------------------------------------------ decoding

def decode_gray(path, w=A_W, h=A_H):
    """Every frame as a w*h bytes object (gray, presentation order)."""
    cmd = [media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", path, "-an", "-sn",
           "-vf", f"scale={w}:{h}:flags=area,format=gray", "-fps_mode", "passthrough",
           "-f", "rawvideo", "-"]
    res = subprocess.run(cmd, capture_output=True)
    if res.returncode != 0:
        raise ZoomError(f"ffmpeg could not decode {path}: {res.stderr.decode(errors='replace').strip()[-500:]}")
    size = w * h
    data = res.stdout
    return [data[i:i + size] for i in range(0, len(data) - size + 1, size)]


def decode_frames(path, frames, w, h, pix):
    """Only the listed frame numbers (dict frame -> bytes), via ffmpeg's select."""
    frames = sorted(set(frames))
    if not frames:
        return {}
    sel = "+".join(f"eq(n\\,{f})" for f in frames)
    size = w * h * (3 if pix == "rgb24" else 1)
    cmd = [media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", path, "-an", "-sn",
           "-vf", f"select='{sel}',scale={w}:{h}:flags=area,format={pix}", "-fps_mode", "passthrough",
           "-f", "rawvideo", "-"]
    res = subprocess.run(cmd, capture_output=True)
    if res.returncode != 0:
        raise ZoomError(f"ffmpeg could not decode {path}: {res.stderr.decode(errors='replace').strip()[-500:]}")
    data = res.stdout
    got = [data[i:i + size] for i in range(0, len(data) - size + 1, size)]
    return dict(zip(frames, got))


# ------------------------------------------------------------------ the global-motion fit

def _half(f, w, h):
    """2x2 average: the coarse level of the pyramid (floats)."""
    w2, h2 = w // 2, h // 2
    out = [0.0] * (w2 * h2)
    for y in range(h2):
        r0, r1 = 2 * y * w, (2 * y + 1) * w
        o = y * w2
        for x in range(w2):
            i, j = r0 + 2 * x, r1 + 2 * x
            out[o + x] = (f[i] + f[i + 1] + f[j] + f[j + 1]) * 0.25
    return out, w2, h2


class _Level:
    """One pyramid level of a frame: pixels plus its sample points (strong edges, spread out)."""

    __slots__ = ("f", "w", "h", "pts", "cx", "cy")

    def __init__(self, f, w, h, per_cell, margin):
        self.f, self.w, self.h = f, w, h
        self.cx, self.cy = (w - 1) / 2, (h - 1) / 2
        nx, ny = CELLS
        x0, x1, y0, y1 = margin, w - margin, margin, h - margin
        cells = [[] for _ in range(nx * ny)]
        cw, ch = (x1 - x0) / nx, (y1 - y0) / ny
        for y in range(y0, y1):
            row = y * w
            cyi = min(ny - 1, int((y - y0) / ch)) * nx
            for x in range(x0, x1):
                i = row + x
                gx = (f[i + 1] - f[i - 1]) * 0.5
                gy = (f[i + w] - f[i - w]) * 0.5
                m = abs(gx) + abs(gy)
                if m >= MIN_GRAD:
                    cells[cyi + min(nx - 1, int((x - x0) / cw))].append((m, x, y, gx, gy))
        pts = []
        for c in cells:
            c.sort(reverse=True)
            for m, x, y, gx, gy in c[:per_cell]:
                pts.append((x - self.cx, y - self.cy, float(f[y * w + x]), gx, gy))
        self.pts = pts


class Frame:
    """A frame prepared for matching: fine (90x160) and coarse (45x80) levels."""

    def __init__(self, data, w=A_W, h=A_H):
        fine = [float(v) for v in data] if isinstance(data, (bytes, bytearray)) else data
        self.fine = _Level(fine, w, h, PER_CELL, MARGIN)
        c, w2, h2 = _half(fine, w, h)
        self.coarse = _Level(c, w2, h2, PER_CELL // 2, MARGIN // 2)
        self.textured = len(self.fine.pts) >= MIN_SAMPLES


def _sample(lv, X, Y):
    """Bilinear sample of level `lv` at (X, Y) in pixel coords, or None outside."""
    if X < 0 or Y < 0 or X > lv.w - 1.001 or Y > lv.h - 1.001:
        return None
    x0, y0 = int(X), int(Y)
    fx, fy = X - x0, Y - y0
    i = y0 * lv.w + x0
    f = lv.f
    a = f[i] + (f[i + 1] - f[i]) * fx
    b = f[i + lv.w] + (f[i + lv.w + 1] - f[i + lv.w]) * fx
    return a + (b - a) * fy


def _solve(m, v):
    """Gaussian elimination for a small dense system; None if singular."""
    n = len(v)
    a = [row[:] + [v[i]] for i, row in enumerate(m)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(a[r][c]))
        if abs(a[p][c]) < 1e-9:
            return None
        a[c], a[p] = a[p], a[c]
        for r in range(n):
            if r != c:
                k = a[r][c] / a[c][c]
                if k:
                    for j in range(c, n + 1):
                        a[r][j] -= k * a[c][j]
    return [a[i][n] / a[i][i] for i in range(n)]


def _fit(la, lb, s, tx, ty, bias, iters, with_scale=True):
    """Gauss-Newton + Huber weights on one level: b(s*x + t) + bias ≈ a(x). Returns (s, tx, ty, bias, err)
    where err is the median |residual| of the points that land inside b (None if too few do)."""
    pts = la.pts
    cbx, cby = lb.cx, lb.cy
    err = None
    k_huber = 4.0
    for it in range(iters):
        res = []
        H = [[0.0] * 4 for _ in range(4)]
        g = [0.0] * 4
        for x, y, va, gx, gy in pts:
            vb = _sample(lb, s * x + tx + cbx, s * y + ty + cby)
            if vb is None:
                continue
            r = va - vb - bias
            res.append(abs(r))
            ar = abs(r)
            wgt = 1.0 if ar <= k_huber else k_huber / ar
            j0 = (gx * x + gy * y) / s if with_scale else 0.0
            j1, j2 = gx / s, gy / s
            J = (j0, j1, j2, 1.0)
            for p in range(4):
                wp = wgt * J[p]
                g[p] += wp * r
                Hp = H[p]
                for q in range(p, 4):
                    Hp[q] += wp * J[q]
        if len(res) < max(20, len(pts) // 3):
            return s, tx, ty, bias, None
        res.sort()
        err = res[len(res) // 2]
        k_huber = max(2.0, 2.5 * 1.4826 * err)
        for p in range(4):
            for q in range(p):
                H[p][q] = H[q][p]
        if not with_scale:
            H[0] = [1.0, 0.0, 0.0, 0.0]
            for p in range(1, 4):
                H[p][0] = 0.0
            g[0] = 0.0
        d = _solve(H, g)
        if d is None:
            return s, tx, ty, bias, None
        s += d[0]
        tx += d[1]
        ty += d[2]
        bias += d[3]
        if not 0.4 < s < 2.5:
            return s, tx, ty, bias, None
        if abs(d[0]) < 2e-5 and abs(d[1]) < 0.005 and abs(d[2]) < 0.005:
            break
    return s, tx, ty, bias, err


def _identity_err(la, lb):
    res = sorted(abs(va - lb.f[int(round(y + lb.cy)) * lb.w + int(round(x + lb.cx))])
                 for x, y, va, gx, gy in la.pts)
    return res[len(res) // 2] if res else 0.0


def estimate(fa, fb, init=None, typical=TYPICAL_ERR):
    """Global move from frame a to frame b: b(s*x + t) ≈ a(x), x centred, in fine-level pixels.

    `init` is the previous pair's move (moves are smooth), `typical` the usual fit error in this shot.
    Returns {"s", "tx", "ty", "err", "base", "ok", "search"}: err = median |residual| after the fit,
    base = the same with no move at all; ok = the fit is trusted.
    """
    out = {"s": 1.0, "tx": 0.0, "ty": 0.0, "err": None, "base": None, "ok": False, "search": False}
    if not (fa.textured and fb.textured):
        return out
    base = _identity_err(fa.fine, fb.fine)
    out["base"] = round(base, 2)
    fine_enough = max(1.2, 2.5 * typical)
    tries = [(1.0, 0.0, 0.0)]
    if init and (abs(init[0] - 1) > 1e-4 or abs(init[1]) > 0.05 or abs(init[2]) > 0.05):
        tries.insert(0, init)
    dx, dy = _profile_shift(fa, fb)
    if dx or dy:                       # a big jump (shake, whip): start from the projections' shift
        tries.append((1.0, 2.0 * dx, 2.0 * dy))
    best = None
    for s0, tx0, ty0 in tries:
        r = _two_level(fa, fb, s0, tx0, ty0)
        if r[4] is not None and (best is None or r[4] < best[4]):
            best = r
        if best is not None and best[4] <= 0.8:
            break
    if best is None or best[4] > fine_enough:
        # a move too big for the gradient fit (a punch-in inside the shot, a shake, a whip pan), or a
        # wrong local fit: try a grid of scales and shifts on the coarse level, refine the best three
        out["search"] = True
        cands = []
        inits = [(math.exp(k * 0.04), 0.0, 0.0) for k in range(-12, 13) if k]
        inits += [(1.0, 2.0 * gx, 2.0 * gy) for gx in range(-9, 10, 3) for gy in range(-9, 10, 3) if gx or gy]
        for s0, tx0, ty0 in inits:
            c = _fit(fa.coarse, fb.coarse, s0, tx0 / 2, ty0 / 2, 0.0, 6)
            if c[4] is not None:
                cands.append(c)
        cands.sort(key=lambda c: c[4])
        for s0, tx0, ty0, b0, _ in cands[:3]:
            r = _fit(fa.fine, fb.fine, s0, tx0 * 2, ty0 * 2, b0, 8)
            if r[4] is not None and (best is None or r[4] < best[4]):
                best = r
    if best is None:
        return out
    s, tx, ty, bias, err = best
    out.update(s=s, tx=tx, ty=ty, err=round(err, 2), ok=err <= _good(base) and err <= max(2.5, 4 * typical))
    return out


def _good(base):
    """A fit is trusted if it explains most of the change, or the change was tiny anyway."""
    return max(2.5, 0.3 * base)


MAX_PROFILE_SHIFT = 12                 # coarse px (~27 % of the width)


def _profiles(lv):
    w, h, f = lv.w, lv.h, lv.f
    rows = [sum(f[y * w:(y + 1) * w]) / w for y in range(h)]
    cols = [sum(f[x::w]) / h for x in range(w)]
    return rows, cols


def _shift_1d(a, b, p):
    """d (|d| <= p) so that b[k + d] best matches a[k] (mean-removed, so a fade doesn't matter)."""
    n = len(a)
    best_d, best_e = 0, float("inf")
    for d in range(-p, p + 1):
        lo, hi = max(0, -d), min(n, n - d)
        if hi - lo < n // 2:
            continue
        ma = sum(a[lo:hi]) / (hi - lo)
        mb = sum(b[lo + d:hi + d]) / (hi - lo)
        e = sum(abs(a[k] - ma - b[k + d] + mb) for k in range(lo, hi)) / (hi - lo)
        if e < best_e - 1e-9:
            best_d, best_e = d, e
    return best_d


def _profile_shift(fa, fb):
    if not hasattr(fa, "_prof"):
        fa._prof = _profiles(fa.coarse)
    if not hasattr(fb, "_prof"):
        fb._prof = _profiles(fb.coarse)
    (ra, ca), (rb, cb) = fa._prof, fb._prof
    return _shift_1d(ca, cb, MAX_PROFILE_SHIFT), _shift_1d(ra, rb, MAX_PROFILE_SHIFT)


def _two_level(fa, fb, s, tx, ty):
    s, tx, ty, bias, err = _fit(fa.coarse, fb.coarse, s, tx / 2, ty / 2, 0.0, 12)
    if err is None:
        return s, tx, ty, bias, None
    return _fit(fa.fine, fb.fine, s, tx * 2, ty * 2, bias, 8)


# ------------------------------------------------------------------ path per slot

def _frames_of(template):
    t = template["template"]
    return [(s["index"], s["start_frame"], s["frames"]) for s in t["slots"]]


def measure(gray, fps, slots):
    """Per slot: the per-frame moves and the chained path.

    `slots` is [(index, start_frame, frames)]. Returns {index: {"S": [...], "X": [...], "Y": [...],
    "ok": [...], "steps": [...]}} where S/X/Y have one value per frame of the slot (frame 0 = 1, 0, 0)
    and steps[k] is the fitted move from frame k to k+1.
    """
    out = {}
    for idx, f0, n in slots:
        n = min(n, max(0, len(gray) - f0))
        S, X, Y, ok, steps = [1.0], [0.0], [0.0], [], []
        Sc, Tx, Ty = 1.0, 0.0, 0.0
        prev = None
        errs = []
        fb = Frame(gray[f0]) if n else None
        for k in range(n - 1):
            fa, fb = fb, Frame(gray[f0 + k + 1])
            recent = sorted(errs[-15:])
            est = estimate(fa, fb, prev, recent[len(recent) // 2] if recent else TYPICAL_ERR)
            if est["ok"]:
                errs.append(est["err"])
            steps.append(est)
            ok.append(est["ok"])
            if est["ok"]:
                s, tx, ty = est["s"], est["tx"], est["ty"]
                prev = (s, tx, ty)
            else:
                s, tx, ty = 1.0, 0.0, 0.0
                prev = None
            # chain: x_{k+1} = s x_k + t  ->  S_{k+1} = s S_k, T_{k+1} = s T_k + t
            Sc, Tx, Ty = s * Sc, s * Tx + tx, s * Ty + ty
            S.append(Sc)
            # the centre of view k+1 in frame-0 coords: S x0 + T = 0 -> x0 = -T/S (fractions of the frame)
            X.append(-Tx / Sc / A_W)
            Y.append(-Ty / Sc / A_H)
        out[idx] = {"S": S, "X": X, "Y": Y, "ok": ok, "steps": steps}
    return out
