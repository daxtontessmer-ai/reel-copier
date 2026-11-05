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
PAN_MIN_S = 0.15                   # shorter than this is a whip (a transition, Layer 11) or a jolt
PAN_RATE = 0.02                    # frames / second below which the view is "still"
SHAKE_MIN = 0.006                  # jitter RMS (frame widths) for shake
SHAKE_MIN_S = 0.2
EDIT_ERR = 1.2                     # median fit error (gray levels) of a rigid, digital move
EDIT_FIT = 0.08                    # ... whose path follows one easing this closely (RMS of progress)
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
    where err is the median |residual| of the points that land inside b (None if too few do).

    Phase 15: the bilinear sample and the 4x4 normal-equation sums are inlined/unrolled (same
    arithmetic in the same order, so the same numbers, ~2-3x faster)."""
    pts = la.pts
    cbx, cby = lb.cx, lb.cy
    f, w = lb.f, lb.w
    xmax, ymax = lb.w - 1.001, lb.h - 1.001
    err = None
    k_huber = 4.0
    for it in range(iters):
        res = []
        h00 = h01 = h02 = h03 = h11 = h12 = h13 = h22 = h23 = h33 = 0.0
        g0 = g1 = g2 = g3 = 0.0
        for x, y, va, gx, gy in pts:
            X = s * x + tx + cbx
            Y = s * y + ty + cby
            if X < 0 or Y < 0 or X > xmax or Y > ymax:
                continue
            x0, y0 = int(X), int(Y)
            fx, fy = X - x0, Y - y0
            i = y0 * w + x0
            fa_ = f[i] + (f[i + 1] - f[i]) * fx
            fb_ = f[i + w] + (f[i + w + 1] - f[i + w]) * fx
            vb = fa_ + (fb_ - fa_) * fy
            r = va - vb - bias
            ar = abs(r)
            res.append(ar)
            wgt = 1.0 if ar <= k_huber else k_huber / ar
            j0 = (gx * x + gy * y) / s if with_scale else 0.0
            j1, j2 = gx / s, gy / s
            w0, w1, w2, w3 = wgt * j0, wgt * j1, wgt * j2, wgt
            g0 += w0 * r
            g1 += w1 * r
            g2 += w2 * r
            g3 += w3 * r
            h00 += w0 * j0
            h01 += w0 * j1
            h02 += w0 * j2
            h03 += w0
            h11 += w1 * j1
            h12 += w1 * j2
            h13 += w1
            h22 += w2 * j2
            h23 += w2
            h33 += w3
        if len(res) < max(20, len(pts) // 3):
            return s, tx, ty, bias, None
        res.sort()
        err = res[len(res) // 2]
        k_huber = max(2.0, 2.5 * 1.4826 * err)
        H = [[h00, h01, h02, h03], [h01, h11, h12, h13], [h02, h12, h22, h23], [h03, h13, h23, h33]]
        g = [g0, g1, g2, g3]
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


PARALLEL_MIN_FRAMES = 600          # phase 15: reels with more frames than this track their slots in parallel


def _measure_slot(frames, n):
    """One slot's per-frame moves and chained path from its own frames (frames[0] = the slot's first)."""
    S, X, Y, ok, steps = [1.0], [0.0], [0.0], [], []
    Sc, Tx, Ty = 1.0, 0.0, 0.0
    prev = None
    errs = []
    fb = Frame(frames[0]) if n else None
    for k in range(n - 1):
        fa, fb = fb, Frame(frames[k + 1])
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
    return {"S": S, "X": X, "Y": Y, "ok": ok, "steps": steps}


def _measure_job(job):
    """Worker: [(index, frames, n)] -> {index: path}."""
    return {idx: _measure_slot(frames, n) for idx, frames, n in job}


def measure(gray, fps, slots, workers=None):
    """Per slot: the per-frame moves and the chained path.

    `slots` is [(index, start_frame, frames)]. Returns {index: {"S": [...], "X": [...], "Y": [...],
    "ok": [...], "steps": [...]}} where S/X/Y have one value per frame of the slot (frame 0 = 1, 0, 0)
    and steps[k] is the fitted move from frame k to k+1.

    Phase 15: slots are independent, so a long reel tracks them in parallel processes (largest slots
    first, each worker gets only its slots' frames). The numbers are the same as one by one."""
    work = []
    for idx, f0, n in slots:
        n = min(n, max(0, len(gray) - f0))
        work.append((idx, gray[f0:f0 + n], n))
    if workers is None:
        v = os.environ.get("REELCOPIER_WORKERS")
        workers = max(1, int(v)) if v and v.isdigit() else min(8, os.cpu_count() or 1)
    total = sum(n for _, _, n in work)
    if workers <= 1 or total < PARALLEL_MIN_FRAMES or len(work) < 2:
        return _measure_job(work)
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor
    jobs = [[] for _ in range(min(workers, len(work)))]
    load = [0] * len(jobs)
    for w in sorted(work, key=lambda w: -w[2]):          # largest slot to the least loaded worker
        k = load.index(min(load))
        jobs[k].append(w)
        load[k] += w[2]
    out = {}
    with ProcessPoolExecutor(len(jobs), mp_context=multiprocessing.get_context("spawn")) as ex:
        for res in ex.map(_measure_job, jobs):
            out.update(res)
    return {idx: out[idx] for idx, _, _ in work}


# ------------------------------------------------------------------ moves from a path

def _smooth(v, half):
    n = len(v)
    out = []
    for i in range(n):
        lo, hi = max(0, i - half), min(n, i + half + 1)
        out.append(sum(v[lo:hi]) / (hi - lo))
    return out


def _runs(flags, gap):
    """[(a, b)] index runs (b exclusive) where flags is true, bridging gaps of <= `gap`."""
    runs, a, last = [], None, None
    for i, f in enumerate(flags):
        if f:
            if a is None:
                a = i
            elif i - last - 1 > gap:
                runs.append((a, last + 1))
                a = i
            last = i
    if a is not None:
        runs.append((a, last + 1))
    return runs


def ease(u, easing):
    u = min(1.0, max(0.0, u))
    if easing == "ease_in":
        return u * u
    if easing == "ease_out":
        return 1 - (1 - u) ** 2
    if easing == "ease_in_out":
        return u * u * (3 - 2 * u)
    return u


def _progress_span(p, lo=0.03, hi=0.97):
    """First index where progress p reaches lo, and where it reaches hi."""
    a = next((i for i, v in enumerate(p) if v >= lo), 0)
    b = next((i for i, v in enumerate(p) if v >= hi), len(p) - 1)
    return a, max(a, b)


def _easing_of(p):
    """Best easing for a progress curve p (0..1 over the move), and how well it fits (RMS)."""
    n = len(p)
    if n < 4:
        return "linear", 0.0
    fits = {}
    for e in EASINGS:
        fits[e] = math.sqrt(sum((p[i] - ease(i / (n - 1), e)) ** 2 for i in range(n)) / n)
    best = min(fits, key=fits.get)
    if fits["linear"] <= fits[best] * 1.25 + 0.01:
        best = "linear"
    return best, fits[best]


def _span_moves(series, a, b, fps, f0, slot_start):
    """Clean up one moving run [a, b) of a raw series: its 3 %..97 % span, progress and easing."""
    a0, b0 = max(0, a - 1), min(len(series) - 1, b)
    total = series[b0] - series[a0]
    if abs(total) < 1e-9:
        return None
    p = [(series[i] - series[a0]) / total for i in range(a0, b0 + 1)]
    i0, i1 = _progress_span(p)
    s0, s1 = a0 + i0 - (1 if i0 else 0), a0 + i1
    seg = [(series[i] - series[s0]) / total for i in range(s0, s1 + 1)] if s1 > s0 else [0.0, 1.0]
    easing, fit = _easing_of(seg)
    return {"i0": s0, "i1": s1, "start": round(slot_start + s0 / fps, 3), "end": round(slot_start + s1 / fps, 3),
            "easing": easing, "fit": fit}


def moves_of_path(path, fps, slot_start, slot_index):
    """Punch-ins/outs, slow zooms, pans and shake in one slot's path (from `measure`)."""
    fps = float(fps)
    S, X, Y, ok = path["S"], path["X"], path["Y"], path["ok"]
    n = len(S)
    if n < 3:
        return []
    half = max(1, int(round(SMOOTH_S * fps / 2)))
    L = [math.log(max(1e-6, s)) for s in S]
    Ls, Xs, Ys = _smooth(L, half), _smooth(X, half), _smooth(Y, half)
    moves = []

    errs = [st["err"] if st["err"] is not None else 99.0 for st in path.get("steps", [])]

    def conf(i0, i1):
        seg = ok[max(0, i0):max(i0 + 1, i1)]
        return round(sum(seg) / len(seg), 2) if seg else 0.0

    def match_err(i0, i1):
        seg = sorted(errs[max(0, i0):max(i0 + 1, i1)])
        return round(seg[len(seg) // 2], 2) if seg else 99.0

    # zoom: runs where the smoothed zoom keeps changing the same way
    v = [0.0] + [(Ls[i] - Ls[i - 1]) * fps for i in range(1, n)]
    for sign in (1, -1):
        for a, b in _runs([sign * x > ZOOM_RATE * 2.5 for x in v], 3):
            sp = _span_moves(L, a - half, b + half, fps, 0, slot_start)
            if not sp:
                continue
            total = L[sp["i1"]] - L[sp["i0"]]
            dur = (sp["i1"] - sp["i0"]) / fps
            if sign * total <= 0:
                continue
            if abs(total) >= PUNCH_MIN and dur <= PUNCH_MAX_S:
                kind = "punch_in" if total > 0 else "punch_out"
            elif abs(total) >= ZOOM_MIN and dur >= ZOOM_MIN_S:
                kind = "zoom_in" if total > 0 else "zoom_out"
            else:
                continue
            moves.append({"type": kind, "slot": slot_index, "start": sp["start"], "end": sp["end"],
                          "scale": round(math.exp(total), 3), "easing": sp["easing"], "at_cut": False,
                          "confidence": conf(sp["i0"], sp["i1"]), "fit": round(sp["fit"], 3),
                          "match_err": match_err(sp["i0"], sp["i1"])})

    # shake: fast jitter around the smoothed path
    rx = [X[i] - Xs[i] for i in range(n)]
    ry = [Y[i] - Ys[i] for i in range(n)]
    win = max(2, int(round(0.15 * fps)))
    jit = []
    for i in range(n):
        lo, hi = max(0, i - win), min(n, i + win + 1)
        jit.append(math.sqrt(sum(rx[k] ** 2 + ry[k] ** 2 for k in range(lo, hi)) / (2 * (hi - lo))))
    shake_frames = [False] * n
    for a, b in _runs([j >= SHAKE_MIN for j in jit], 2):
        if (b - a) / fps < SHAKE_MIN_S:
            continue
        amp = math.sqrt(sum(rx[k] ** 2 + ry[k] ** 2 for k in range(a, b)) / (2 * (b - a)))
        zc = sum(1 for k in range(a + 1, b) if (rx[k] > 0) != (rx[k - 1] > 0))
        moves.append({"type": "shake", "slot": slot_index, "start": round(slot_start + a / fps, 3),
                      "end": round(slot_start + (b - 1) / fps, 3), "amplitude": round(amp, 4),
                      "frequency": round(zc / 2 / max(1e-6, (b - a) / fps), 1), "easing": "linear",
                      "at_cut": False, "confidence": conf(a, b), "match_err": match_err(a, b)})
        for k in range(a, b):
            shake_frames[k] = True

    # pan / tilt: runs where the smoothed view centre keeps travelling
    sp_ = [0.0] + [math.hypot(Xs[i] - Xs[i - 1], Ys[i] - Ys[i - 1]) * fps for i in range(1, n)]
    for a, b in _runs([s > PAN_RATE * 2 for s in sp_], 3):
        a0, b0 = max(0, a - half - 1), min(n - 1, b + half)
        dx, dy = X[b0] - X[a0], Y[b0] - Y[a0]
        if math.hypot(dx, dy) < PAN_MIN:
            continue
        # progress along the travel direction
        ux, uy = dx / math.hypot(dx, dy), dy / math.hypot(dx, dy)
        proj = [X[i] * ux + Y[i] * uy for i in range(n)]
        sp = _span_moves(proj, a0 + 1, b0, fps, 0, slot_start)
        if not sp:
            continue
        i0, i1 = sp["i0"], sp["i1"]
        dx, dy = X[i1] - X[i0], Y[i1] - Y[i0]
        if math.hypot(dx, dy) < PAN_MIN or (i1 - i0) / fps < PAN_MIN_S:
            continue
        moves.append({"type": "pan", "slot": slot_index, "start": sp["start"], "end": sp["end"],
                      "dx": round(dx, 4), "dy": round(dy, 4), "easing": sp["easing"], "at_cut": False,
                      "confidence": conf(i0, i1), "fit": round(sp["fit"], 3), "match_err": match_err(i0, i1)})
    return moves


def pan_label(dx, dy):
    parts = []
    big = max(abs(dx), abs(dy))
    if abs(dx) >= 0.5 * big:
        parts.append("pan right" if dx > 0 else "pan left")
    if abs(dy) >= 0.5 * big:
        parts.append("tilt down" if dy > 0 else "tilt up")
    return " + ".join(parts)


def describe(m):
    text = _describe(m)
    return ("camera: " + text) if m.get("origin") == "camera" else text


def _describe(m):
    t = m["type"]
    if t in ("punch_in", "punch_out", "zoom_in", "zoom_out"):
        s = f"{LABEL[t]} x{m['scale']:.2f}"
        if m.get("at_cut"):
            return s + " at the cut"
        return s + f", {m['end'] - m['start']:.2f} s, {m.get('easing', 'linear').replace('_', ' ')}"
    if t == "pan":
        return f"{pan_label(m['dx'], m['dy'])} {math.hypot(m['dx'], m['dy']) * 100:.0f} % of the frame, " \
               f"{m['end'] - m['start']:.2f} s, {m.get('easing', 'linear').replace('_', ' ')}"
    return f"shake {m['amplitude'] * 100:.1f} % ({m.get('frequency', 0):.0f}/s), {m['end'] - m['start']:.2f} s"


def origin_of(m):
    """'edit' for a move made in the editing app (the whole frame moves rigidly: the fit stays at the
    noise level and the path follows a clean easing), 'camera' for the original's own camera
    (handheld, walking, a subject close to the lens: parallax and wobble)."""
    if m.get("at_cut") or m.get("source") in ("added", "edited"):
        return "edit"
    if m.get("match_err", 99.0) > EDIT_ERR or m.get("confidence", 0.0) < 0.8:
        return "camera"
    if m["type"] != "shake" and m.get("fit", 0.0) > EDIT_FIT:
        return "camera"
    return "edit"


def default_apply(m):
    """Copy the editing moves into the render; show the camera moves but leave them out (turn one on
    to copy it anyway). Copying someone's handheld wobble onto your own footage doubles it."""
    return m.get("origin", origin_of(m)) == "edit"


# ------------------------------------------------------------------ the whole reel

def _cut_punches(video, gray, fps, slots, punch_frames=None):
    """Punch-ins/outs at cuts: Layer 2's cut classifier on every cut, refined by the motion fit."""
    starts = [(idx, f0) for idx, f0, n in slots if f0 > 0 and f0 < len(gray)]
    if not starts:
        return []
    want = [f for _, f0 in starts for f in (f0 - 1, f0)]
    rgb = decode_frames(video, want, hook.A_W, hook.A_H, "rgb24")
    g2 = decode_frames(video, want, hook.S_W, hook.S_H, "gray")
    out = []
    for idx, f0 in starts:
        if any(k not in rgb or k not in g2 for k in (f0 - 1, f0)):
            continue
        c = hook.classify_cut(rgb[f0 - 1], rgb[f0], g2[f0 - 1], g2[f0])
        if c.get("type") not in ("punch-in", "punch-out"):
            continue
        s = c["scale"] if c["type"] == "punch-in" else 1 / c["scale"]
        est = estimate(Frame(gray[f0 - 1]), Frame(gray[f0]), (s, 0.0, 0.0))
        if est["ok"] and abs(math.log(est["s"]) - math.log(s)) < 0.12:
            s = est["s"]
        t = round(f0 / float(fps), 3)
        out.append({"type": "punch_in" if s > 1 else "punch_out", "slot": idx, "start": t, "end": t,
                    "scale": round(s, 3), "easing": "linear", "at_cut": True,
                    "confidence": round(min(1.0, c.get("zoomed_framing", 0.8) + 0.1), 2)})
    return out


def analyze(video, template):
    """The `zoom` section for a template (Layer 1b slots) of `video`."""
    info = media.probe(video)
    if "width" not in info:
        raise ZoomError(f"{video} has no video stream")
    fps = float(media.fps_fraction(template["template"]["fps"]))
    gray = decode_gray(video)
    slots = _frames_of(template)
    paths = measure(gray, fps, slots)
    moves = _cut_punches(video, gray, fps, slots)
    out_slots = []
    for idx, f0, n in slots:
        p = paths.get(idx)
        s = template["template"]["slots"][idx - 1]
        if p:
            moves += moves_of_path(p, fps, s["start"], idx)
        step = max(1, int(round(fps / CURVE_RATE)))
        curve = {"t": [], "zoom": [], "x": [], "y": []}
        if p:
            for k in range(0, len(p["S"]), step):
                curve["t"].append(round(s["start"] + k / fps, 3))
                curve["zoom"].append(round(p["S"][k], 4))
                curve["x"].append(round(p["X"][k], 4))
                curve["y"].append(round(p["Y"][k], 4))
        measured = len(p["ok"]) if p else 0
        out_slots.append({"index": idx, "start": s["start"], "end": s["end"], "curve": curve,
                          "measured": round(sum(p["ok"]) / measured, 2) if measured else None})
    moves.sort(key=lambda m: (m["slot"], m["start"], TYPES.index(m["type"])))
    for i, m in enumerate(moves, 1):
        m["id"] = i
        m["origin"] = origin_of(m)
        m["apply"] = default_apply(m)
        m["source"] = "detected"
        m["label"] = describe(m)
    sec = {"version": VERSION, "enabled": True, "analysis": {"width": A_W, "height": A_H, "fps": fps},
           "slots": out_slots, "moves": moves}
    refresh(sec)
    return sec


def refresh(sec):
    """Recompute per-slot descriptions, counts and the summary after edits."""
    for s in sec["slots"]:
        ms = [m for m in sec["moves"] if m["slot"] == s["index"]]
        if ms:
            s["motion"] = "; ".join(m["label"] for m in ms)
        elif s.get("measured") is not None and s["measured"] < 0.5:
            s["motion"] = "not measurable (flat or fast-changing picture)"
        else:
            s["motion"] = "still"
    counts = {}
    for m in sec["moves"]:
        counts[m["type"]] = counts.get(m["type"], 0) + 1
    sec["counts"] = counts
    sec["summary"] = summary_line(sec)
    return sec


def summary_line(sec):
    ms = sec["moves"]
    if not ms:
        return "no zoom or camera motion found: every slot is still"
    parts = [f"{c} {LABEL[t]}{'s' if c > 1 and t != 'shake' else ''}" for t, c in
             sorted(sec["counts"].items(), key=lambda kv: TYPES.index(kv[0]))]
    applied = sum(1 for m in ms if m.get("apply"))
    edits = sum(1 for m in ms if m.get("origin") == "edit")
    moving = len({m["slot"] for m in ms})
    return (f"{len(ms)} moves in {moving} of {len(sec['slots'])} slots ({', '.join(parts)}): {edits} editing "
            f"zooms/moves, {len(ms) - edits} camera moves; {applied} copied into your render")


def summary_text(sec):
    out = [("" if sec.get("enabled", True) else "[zoom layer OFF] ") + sec["summary"]]
    for s in sec["slots"]:
        out.append(f"  slot {s['index']:>2} {s['start']:6.2f}-{s['end']:6.2f} s: {s['motion']}")
    for m in sec["moves"]:
        flag = "copy" if m.get("apply") else "skip"
        out.append(f"  M{m['id']:<2} [{flag}] slot {m['slot']}: {ICON[m['type']]} {m['label']} [{m.get('origin', 'edit')}] "
                   f"({m['start']:.2f}-{m['end']:.2f} s, confidence {m.get('confidence', 1):.2f})")
    return "\n".join(out)


# ------------------------------------------------------------------ edits (CLI and page)

def _slot(template, idx):
    for s in template["template"]["slots"]:
        if s["index"] == idx:
            return s
    raise ValueError(f"no slot {idx}")


def clean_move(m, template):
    """Validate one move (from the CLI, the page or a file) and return a clean copy."""
    if not isinstance(m, dict):
        raise ValueError("a move must be an object")
    t = m.get("type")
    if t not in TYPES:
        raise ValueError(f"unknown move type {t!r} (use {', '.join(TYPES)})")
    try:
        idx = int(m.get("slot"))
    except (TypeError, ValueError):
        raise ValueError("a move needs a slot number")
    s = _slot(template, idx)
    at_cut = bool(m.get("at_cut")) and t in ("punch_in", "punch_out")

    def num(key, default=None, lo=None, hi=None):
        v = m.get(key, default)
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise ValueError(f"move {key} must be a number")
        if not math.isfinite(v) or (lo is not None and v < lo) or (hi is not None and v > hi):
            raise ValueError(f"move {key} {v} is out of range ({lo}..{hi})")
        return v
    start = num("start", s["start"], s["start"] - 1e-3, s["end"] + 1e-3)
    end = num("end", s["end"], s["start"] - 1e-3, s["end"] + 1e-3)
    if at_cut:
        start = end = s["start"]
    if end < start:
        raise ValueError("a move must end after it starts")
    easing = m.get("easing", "linear")
    if easing not in EASINGS:
        raise ValueError(f"unknown easing {easing!r}")
    out = {"type": t, "slot": idx, "start": round(start, 3), "end": round(end, 3), "easing": easing,
           "at_cut": at_cut, "apply": bool(m.get("apply", True)), "source": m.get("source", "edited")
           if m.get("source") in ("detected", "added", "edited") else "edited",
           "confidence": num("confidence", 1.0, 0, 1)}
    if t in ("punch_in", "zoom_in"):
        out["scale"] = round(num("scale", 1.2, 1.0, MAX_RENDER_ZOOM), 4)
    elif t in ("punch_out", "zoom_out"):
        out["scale"] = round(num("scale", 1 / 1.2, 1 / MAX_RENDER_ZOOM, 1.0), 4)
    elif t == "pan":
        out["dx"] = round(num("dx", 0.0, -1.0, 1.0), 4)
        out["dy"] = round(num("dy", 0.0, -1.0, 1.0), 4)
    else:
        out["amplitude"] = round(num("amplitude", 0.02, 0.0, 0.15), 4)
        out["frequency"] = round(num("frequency", 12.0, 0.0, 60.0), 1)
    for k in ("fit", "match_err", "frequency_measured"):
        if isinstance(m.get(k), (int, float)):
            out[k] = m[k]
    out["origin"] = m["origin"] if m.get("origin") in ("edit", "camera") else "edit"
    out["label"] = describe(out)
    return out


def set_moves(sec, moves, template):
    """Replace the section's moves with validated ones (ids kept when given, new ones numbered)."""
    clean, used = [], set()
    for m in moves:
        c = clean_move(m, template)
        mid = m.get("id")
        if isinstance(mid, int) and mid > 0 and mid not in used:
            c["id"] = mid
        clean.append(c)
        used.add(c.get("id"))
    nxt = max([c["id"] for c in clean if "id" in c] + [0]) + 1
    for c in clean:
        if "id" not in c:
            c["id"] = nxt
            nxt += 1
    clean.sort(key=lambda m: (m["slot"], m["start"], m["id"]))
    sec["moves"] = clean
    return refresh(sec)


def find_move(sec, mid):
    for m in sec["moves"]:
        if m["id"] == mid:
            return m
    raise ValueError(f"no move M{mid}")


def check(sec, template=None):
    """Warnings for the render: moves on empty slots, zooms that need a lot of headroom."""
    out = []
    for m in sec["moves"]:
        if m.get("apply") and m.get("confidence", 1) < 0.6:
            out.append({"level": "info", "message": f"M{m['id']} ({m['label']}) is unsure: check it in the original"})
    if template:
        for s in template["template"]["slots"]:
            p = render_path(sec, s, float(media.fps_fraction(template["template"]["fps"])))
            if p and max(p["zoom"]) > 2.0:
                out.append({"level": "warn", "message": f"slot {s['index']}: the moves need up to x{max(p['zoom']):.1f} "
                            f"zoom into your clip; it may look soft (use a sharper clip or tone the move down)"})
            if p and not s.get("fill"):
                out.append({"level": "info", "message": f"slot {s['index']} has a move but no clip yet"})
    return out


# ------------------------------------------------------------------ render

def _jitter(k, axis):
    """Deterministic frame-to-frame jitter with an RMS of 1 (sum of incommensurate sines)."""
    if axis == 0:
        return (0.95 * math.sin(k * 2.71 + 0.3) + 0.95 * math.sin(k * 1.37 + 1.9) + 0.45 * math.sin(k * 4.9)) / 1.004
    return (0.95 * math.sin(k * 2.03 + 1.1) + 0.95 * math.sin(k * 3.11 + 0.5) + 0.45 * math.sin(k * 4.3 + 2)) / 1.004


def _jitter_expr(axis):
    if axis == 0:
        return "((0.95*sin(on*2.71+0.3)+0.95*sin(on*1.37+1.9)+0.45*sin(on*4.9))/1.004)"
    return "((0.95*sin(on*2.03+1.1)+0.95*sin(on*3.11+0.5)+0.45*sin(on*4.3+2))/1.004)"


def _ease_expr(u, easing):
    if easing == "ease_in":
        return f"pow({u},2)"
    if easing == "ease_out":
        return f"(1-pow(1-{u},2))"
    if easing == "ease_in_out":
        return f"(pow({u},2)*(3-2*{u}))"
    return f"({u})"


def slot_moves(sec, slot):
    return [m for m in (sec or {}).get("moves", []) if m["slot"] == slot["index"] and m.get("apply")]


def _frames_span(m, slot, fps):
    """First and last frame of a move inside its slot (a move that ends at the slot end ends on its last frame)."""
    last = slot["frames"] - 1
    f0 = int(round((m["start"] - slot["start"]) * fps))
    f1 = int(round((m["end"] - slot["start"]) * fps))
    return min(last, max(0, f0)), min(last, max(0, f1))


def render_path(sec, slot, fps):
    """The per-frame zoom (>= 1) and view centre (fractions of the clip) of one slot, or None if still.

    S(k) = product of the zoom moves, C(k) = sum of the pans + shake (in frames of the move's start);
    then the zoom is normalised to start at >= 1 and a base zoom B gives the pans/shake room inside
    your clip: B >= 2|C| + 1/S on both axes. Returns {"zoom": [...], "cx": [...], "cy": [...], "base": B}.
    """
    ms = slot_moves(sec, slot)
    if not ms:
        return None
    n = slot["frames"]
    S, CX, CY = [1.0] * n, [0.0] * n, [0.0] * n
    cut = 1.0      # a punch-in at the cut: this slot is that much tighter than the one before, throughout
    for m in ms:
        if m.get("at_cut"):
            cut *= max(1.0, m["scale"])   # (a punch-out at the cut needs a tighter previous slot instead)
            continue
        f0, f1 = _frames_span(m, slot, fps)
        for k in range(n):
            u = 1.0 if m.get("at_cut") else ((k - f0) / (f1 - f0) if f1 > f0 else (1.0 if k >= f0 else 0.0))
            e = ease(u, m.get("easing", "linear"))
            if m["type"] in ("punch_in", "punch_out", "zoom_in", "zoom_out"):
                S[k] *= math.exp(math.log(m["scale"]) * e)
            elif m["type"] == "pan":
                CX[k] += m["dx"] * e
                CY[k] += m["dy"] * e
            elif f0 <= k <= f1:
                CX[k] += m["amplitude"] * _jitter(k, 0)
                CY[k] += m["amplitude"] * _jitter(k, 1)
    smin = min(S) / cut
    S = [s / smin for s in S]
    mx, my = (max(CX) + min(CX)) / 2, (max(CY) + min(CY)) / 2
    CX, CY = [c - mx for c in CX], [c - my for c in CY]
    base = max([1.0] + [2 * abs(CX[k]) + 1 / S[k] for k in range(n)] + [2 * abs(CY[k]) + 1 / S[k] for k in range(n)])
    base = min(base, MAX_RENDER_ZOOM)
    return {"zoom": [min(MAX_RENDER_ZOOM, base * s) for s in S],
            "cx": [c / base for c in CX], "cy": [c / base for c in CY], "base": base, "smin": smin,
            "mid": (mx, my)}


def zoompan_exprs(sec, slot, fps):
    """ffmpeg zoompan z/x/y expressions (by output frame `on`) for the same path as render_path."""
    p = render_path(sec, slot, fps)
    if not p:
        return None
    ms = slot_moves(sec, slot)
    zf, cx, cy = [f"{p['base'] / p['smin']:.6f}"], [f"{-p['mid'][0]:.6f}"], [f"{-p['mid'][1]:.6f}"]
    for m in ms:
        f0, f1 = _frames_span(m, slot, fps)
        if m.get("at_cut"):
            continue                      # in base/smin already (render_path's `cut`)
        if f1 > f0:
            u = f"clip((on-{f0})/{f1 - f0},0,1)"
        else:
            u = f"gte(on,{f0})"
        e = _ease_expr(u, m.get("easing", "linear"))
        if m["type"] in ("punch_in", "punch_out", "zoom_in", "zoom_out"):
            zf.append(f"exp({math.log(m['scale']):.6f}*{e})")
        elif m["type"] == "pan":
            cx.append(f"{m['dx']:.6f}*{e}")
            cy.append(f"{m['dy']:.6f}*{e}")
        else:
            win = f"between(on,{f0},{f1})"
            cx.append(f"{m['amplitude']:.6f}*{_jitter_expr(0)}*{win}")
            cy.append(f"{m['amplitude']:.6f}*{_jitter_expr(1)}*{win}")
    b = f"{p['base']:.6f}"
    z = f"min({MAX_RENDER_ZOOM},{'*'.join(zf)})"
    x = f"iw*(0.5+({'+'.join(cx)})/{b})-iw/zoom/2"
    y = f"ih*(0.5+({'+'.join(cy)})/{b})-ih/zoom/2"
    return z, x, y


SUPERSAMPLE = 2


def prerender(template, sec, tmp, *, crf=12, preset="veryfast"):
    """Apply the zoom section to every filled slot that has moves to copy.

    Returns (template copy whose those slots point at pre-rendered clips, warnings, list of slots done).
    The new clips are exactly the slot's frames (+1 spare) at the template's size and rate.
    """
    import copy
    t = copy.deepcopy(template)
    tt = t["template"]
    W, H = tt["width"], tt["height"]
    fr = media.fps_fraction(tt["fps"])
    rate, fps = f"{fr.numerator}/{fr.denominator}", float(fr)
    warnings, done = [], []
    for s in tt["slots"]:
        f = s.get("fill")
        if not f or not os.path.isfile(f.get("path", "")):
            continue
        ex = zoompan_exprs(sec, s, fps)
        if not ex:
            continue
        z, x, y = ex
        n = s["frames"] + 1
        secs = n / fps
        args = [media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin"]
        if f["kind"] == "photo":
            args += ["-loop", "1", "-framerate", rate, "-t", f"{secs + 0.5:.4f}", "-i", f["path"]]
        else:
            in_pt = float(f.get("in") or 0.0)
            seek = max(0.0, in_pt - 0.5 / fps)
            args += ["-ss", f"{seek:.4f}", "-t", f"{secs + 0.5:.4f}", "-i", f["path"]]
        SW, SH = W * SUPERSAMPLE, H * SUPERSAMPLE
        vf = (f"scale={SW}:{SH}:force_original_aspect_ratio=increase:flags=lanczos,crop={SW}:{SH},setsar=1,"
              f"setpts=PTS-STARTPTS,fps={rate},tpad=stop_mode=clone:stop={n},trim=end_frame={n},"
              f"zoompan=z='{z}':x='{x}':y='{y}':d=1:s={W}x{H}:fps={rate},setsar=1,format=yuv420p")
        out = os.path.join(tmp, f"zoom_slot{s['index']}.mp4")
        args += ["-an", "-vf", vf, "-frames:v", str(n), "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
                 "-pix_fmt", "yuv420p", "-r", rate, out]
        res = subprocess.run(args, capture_output=True, text=True)
        if res.returncode != 0:
            warnings.append(f"slot {s['index']}: zoom failed, using the clip without it "
                            f"({res.stderr.strip()[-300:]})")
            continue
        s["fill"] = {"path": out, "kind": "video", "in": 0.0, "zoomed_from": f["path"]}
        done.append({"slot": s["index"], "moves": [m["id"] for m in slot_moves(sec, s)],
                     "max_zoom": round(max(render_path(sec, s, fps)["zoom"]), 3)})
    return t, warnings, done
