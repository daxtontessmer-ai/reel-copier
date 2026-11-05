"""Layer 10: layouts (a clip over a clip, split screens and picture-in-picture) per slot.

How it works (stdlib + ffmpeg only; no OpenCV):

1. **Measure.** ffmpeg decodes the reel to 135x240 gray. For each slot, ~8 frames per second are
   sampled. For every pixel boundary we count in how many sampled frames there is a sharp step
   (>= 10 gray levels) across it. The edge of a panel or an inset clip stays on the same pixel row or
   column in every frame while the picture on either side changes; real edges in footage (a horizon,
   a door) move with the camera, bend, or don't span the panel.
2. **Lines and boxes.** Rows (columns) whose step persists across >= 60 % of the frame width (height)
   become full-width (full-height) lines. Shorter persistent runs are paired into boxes with persistent
   sides: an inset clip. A line or box only counts if the picture next to it moves (or it borders a
   plain bar), so a still shot of a straight horizon is not a split. Line positions get sub-pixel
   precision from the step profile (about +-2 px at 1080x1920).
3. **Classify.** The bands between lines are a plain **bar** (letterbox, a border between panels), a
   **blurred** copy (low detail) or **content**.
   - full:            no lines or boxes
   - split:           2+ content bands (stacked, side by side, or a grid), with the border between them
   - pip:             a small clip (< 30 % of the frame) over a full-screen clip
   - clip_over_clip:  a bigger clip over a background: another clip, a blurred copy of the same clip,
                      or a plain colour (e.g. a horizontal clip letterboxed on black)
   For each panel: where it is (x, y, w, h as fractions of the frame), its role, when an inset is
   visible, cuts inside one panel only, and which panels change at the slot's cut.
4. **Render.** Each slot with a copied layout is pre-rendered by ffmpeg: every panel's clip is scaled
   and cropped to fill its box, then overlaid on the background (a colour, a blurred copy, or a clip)
   at the same place. Panel 1 is the slot's own fill (after Layer 9's zoom); other panels are filled
   in the layout section. See `prerender`.

Template JSON: a `layout` section with `slots[]` (type, label, panels[] {id, role, rect, px, fill},
background, border, orientation, visible, panel_cuts, changes_at_start, confidence, apply, source),
`counts`, `summary`, `enabled`.
"""

import copy
import math
import operator
import os
import re
import subprocess

from . import media
from . import zoom

VERSION = 3                       # 3: confidence includes persistence; default full frame; 2: panel borders must persist over the slot; still screens are full (phase 15)
# phase 15: screen recordings and phone UI are full of persistent straight lines (toolbars, timelines,
# list rows) that look like panel borders. A split / PiP / clip-over-clip is kept only when
#   1. the same layout (type and panel boxes) is found in the first and in the second half of the
#      slot (a true border persists; UI changes as the recording scrolls / taps), and
#   2. the slot is not a still UI screen (Layer 4's flat-area + hard-edge test on a sharp frame),
#      unless every panel's picture moves.
SCREEN_EDGE = 0.02                # hard-edge share for the still-screen rule (L4 uses 0.01; a clip
                                  # letterboxed on plain bars has ~0.01, UI with text >= 0.02)
HALF_BOX_TOL = 0.05               # panel boxes in the two halves agree within this share of the frame
A_W = 135                         # analysis width (8x below 1080); height follows the aspect ratio
SAMPLE_FPS = 8                    # sampled frames per second for the persistence maps
STEP = 10                         # gray-level step across a pixel boundary that counts as an edge
PERSIST = 0.6                     # ... in at least this share of the sampled frames
LINE_MIN = 0.6                    # a full-width line: >= 60 % of its pixels persistent
SEG_MIN = 0.12                    # a box side is at least this share of the frame
EDGE_PX = 3                       # analysis px at the frame border where no line is looked for
MOTION_MIN = 0.6                  # mean temporal change (gray levels) next to a line: "the picture moves"
BAR_STD = 6.0                     # a plain bar: spatial std below this ...
BAR_MOTION = 0.4                  # ... and nearly no change over time
BLUR_RATIO = 0.4                  # a band with < 40 % of the detail of the main clip is a blurred copy
PIP_MAX = 0.30                    # an inset smaller than this share of the frame is picture-in-picture
MIN_BAND = 0.04                   # bands thinner than this (of the frame) are borders, never panels
COHERENT_RANGE = 8                # px searched (x and y) for the shift of each side of a line
COHERENT_DY = 6
COHERENT_LAG = 4
COHERENT_PAIRS = 16               # consecutive-frame pairs compared per line
COHERENT_SHARE = 0.6              # sides that slide together in >= 70 % of moving samples: one picture
PANEL_CUT = 18.0                  # a cut inside one panel: its mean change jumps by >= this ...
PANEL_CUT_RATIO = 4.0             # ... and >= 4x its usual change, while the other panels don't

TYPES = ("full", "split", "pip", "clip_over_clip")
ORIENTATIONS = ("stacked", "side_by_side", "grid")
BACKGROUNDS = ("clip", "blur", "color")
ROLES = ("panel", "background", "overlay")
ICON = {"full": "▢", "split": "▤", "pip": "◳", "clip_over_clip": "⧉"}
NAME = {"full": "full screen", "split": "split screen", "pip": "picture-in-picture",
        "clip_over_clip": "clip over a clip"}


class LayoutError(RuntimeError):
    pass


# ------------------------------------------------------------------ measuring

def _size(video):
    info = media.probe(video)
    W, H = int(info["width"]), int(info["height"])
    ah = max(32, int(round(A_W * H / W / 2)) * 2)
    return info, A_W, ah


def decode_yuv(path, W, H):
    """Every frame as a (Y, U, V) triple of W*H bytes (yuv444p, presentation order)."""
    cmd = [media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", path, "-an", "-sn",
           "-vf", f"scale={W}:{H}:flags=area,format=yuv444p", "-fps_mode", "passthrough", "-f", "rawvideo", "-"]
    res = subprocess.run(cmd, capture_output=True)
    if res.returncode != 0:
        raise LayoutError(f"ffmpeg could not decode {path}: {res.stderr.decode(errors='replace').strip()[-500:]}")
    n, data = W * H, res.stdout
    return [(data[i:i + n], data[i + n:i + 2 * n], data[i + 2 * n:i + 3 * n])
            for i in range(0, len(data) - 3 * n + 1, 3 * n)]


def _rows(f, W, H):
    return [f[y * W:(y + 1) * W] for y in range(H)]


class Maps:
    """Edge persistence and motion of one slot's sampled frames (analysis px, row lists)."""

    def __init__(self, planes, W, H):
        """planes: per sampled frame a (Y, U, V) triple of W*H bytes. A step is the largest of the
        luma step and twice the chroma steps, so a green/pink boundary of equal brightness counts."""
        self.W, self.H, self.n = W, H, len(planes)
        hc = [[0] * W for _ in range(H)]      # hc[y][x]: step between (x, y-1) and (x, y)
        hs = [[0] * W for _ in range(H)]      # ... summed step size
        vc = [[0] * W for _ in range(H)]      # vc[y][x]: step between (x-1, y) and (x, y)
        vs = [[0] * W for _ in range(H)]
        dm = [[0] * W for _ in range(H)]      # summed |change| (luma) between consecutive samples
        prev = None
        for yp, up, vp in planes:
            Y, U, V = _rows(yp, W, H), _rows(up, W, H), _rows(vp, W, H)
            for y in range(H):
                r, u, v = Y[y], U[y], V[y]
                if y:
                    r0, u0, v0 = Y[y - 1], U[y - 1], V[y - 1]
                    d = [max(abs(a - b), 2 * abs(c - e), 2 * abs(g - h))
                         for a, b, c, e, g, h in zip(r, r0, u, u0, v, v0)]
                    hc[y] = [c + (x >= STEP) for c, x in zip(hc[y], d)]
                    hs[y] = [c + x for c, x in zip(hs[y], d)]
                d = [0] + [max(abs(a - b), 2 * abs(c - e), 2 * abs(g - h))
                           for a, b, c, e, g, h in zip(r[1:], r, u[1:], u, v[1:], v)]
                vc[y] = [c + (x >= STEP) for c, x in zip(vc[y], d)]
                vs[y] = [c + x for c, x in zip(vs[y], d)]
                if prev is not None:
                    dm[y] = [c + abs(a - b) for c, a, b in zip(dm[y], r, prev[y])]
            prev = Y
        n, nd = max(1, self.n), max(1, self.n - 1)
        self.hp = [[c / n for c in row] for row in hc]
        self.vp = [[c / n for c in row] for row in vc]
        self.hs = [[c / n for c in row] for row in hs]
        self.vs = [[c / n for c in row] for row in vs]
        self.dm = [[c / nd for c in row] for row in dm]
        self.planes = planes
        self.frames = [p[0] for p in planes]
        self.dense = None                     # every frame of the slot (luma), for the coherence test

    # -- full-width / full-height lines
    def h_profile(self):
        """Per row y: share of the width where a step between rows y-1 and y (or y and y+1) persists."""
        W, H, hp = self.W, self.H, self.hp
        out = [0.0] * H
        for y in range(1, H - 1):
            a, b = hp[y], hp[y + 1]
            out[y] = sum(1 for p, q in zip(a, b) if max(p, q) >= PERSIST) / W
        return out

    def v_profile(self):
        W, H, vp = self.W, self.H, self.vp
        out = [0.0] * W
        for x in range(1, W - 1):
            out[x] = sum(1 for y in range(H) if max(vp[y][x], vp[y][x + 1]) >= PERSIST) / H
        return out

    def region_mean(self, grid, x0, y0, x1, y1):
        x0, y0 = max(0, int(x0)), max(0, int(y0))
        x1, y1 = min(self.W, int(x1)), min(self.H, int(y1))
        if x1 <= x0 or y1 <= y0:
            return 0.0
        return sum(sum(grid[y][x0:x1]) for y in range(y0, y1)) / ((x1 - x0) * (y1 - y0))

    def motion(self, x0, y0, x1, y1):
        return self.region_mean(self.dm, x0, y0, x1, y1)

    def detail(self, x0, y0, x1, y1):
        """Mean step size inside a box (its own borders left out)."""
        return (self.region_mean(self.hs, x0, y0 + 2, x1, y1 - 1)
                + self.region_mean(self.vs, x0 + 2, y0, x1 - 1, y1))

    def spatial_std(self, x0, y0, x1, y1):
        x0, y0, x1, y1 = max(0, int(x0)), max(0, int(y0)), min(self.W, int(x1)), min(self.H, int(y1))
        if x1 - x0 < 1 or y1 - y0 < 1:
            return 0.0
        tot = 0.0
        for f in self.frames[:: max(1, len(self.frames) // 6)]:
            vals = [f[y * self.W + x] for y in range(y0, y1, 2) for x in range(x0, x1, 2)]
            m = sum(vals) / len(vals)
            tot += math.sqrt(sum((v - m) ** 2 for v in vals) / len(vals))
        k = len(self.frames[:: max(1, len(self.frames) // 6)])
        return tot / max(1, k)


def _peaks(profile, lo, hi, thr, sep=3):
    cand = [i for i in range(lo, hi) if profile[i] >= thr
            and profile[i] >= profile[i - 1] and profile[i] >= profile[i + 1]]
    cand.sort(key=lambda i: -profile[i])
    out = []
    for i in cand:
        if all(abs(i - j) > sep for j in out):
            out.append(i)
    return sorted(out)


def _subpixel_h(m, y, x0=0, x1=None):
    """Sub-pixel row of a horizontal line near boundary y (centroid of the step-size profile)."""
    x1 = m.W if x1 is None else x1
    prof = {}
    for yy in range(max(1, y - 4), min(m.H, y + 6)):
        prof[yy] = sum(m.hs[yy][x0:x1]) / max(1, x1 - x0)
    base = sorted(prof.values())[len(prof) // 3]
    near = {yy: max(0.0, v - base) for yy, v in prof.items() if y - 1 <= yy <= y + 2}
    tot = sum(near.values())
    if tot <= 0:
        return float(y)
    return sum(yy * v for yy, v in near.items()) / tot


def _subpixel_v(m, x, y0=0, y1=None):
    y1 = m.H if y1 is None else y1
    prof = {}
    for xx in range(max(1, x - 4), min(m.W, x + 6)):
        prof[xx] = sum(m.vs[y][xx] for y in range(y0, y1)) / max(1, y1 - y0)
    base = sorted(prof.values())[len(prof) // 3]
    near = {xx: max(0.0, v - base) for xx, v in prof.items() if x - 1 <= xx <= x + 2}
    tot = sum(near.values())
    if tot <= 0:
        return float(x)
    return sum(xx * v for xx, v in near.items()) / tot


def _runs(vals, thr, gap=2):
    """Runs (a, b) (b exclusive) of vals >= thr, bridging gaps <= gap."""
    out, a, last = [], None, None
    for i, v in enumerate(vals):
        if v >= thr:
            if a is None:
                a = i
            elif i - last - 1 > gap:
                out.append((a, last + 1))
                a = i
            last = i
    if a is not None:
        out.append((a, last + 1))
    return out


def _h_segments(m):
    """Persistent horizontal edge runs: (y, x0, x1, score)."""
    segs = []
    for y in range(EDGE_PX, m.H - EDGE_PX):
        row = [max(p, q) for p, q in zip(m.hp[y], m.hp[y + 1])]
        for a, b in _runs(row, PERSIST):
            if b - a >= SEG_MIN * m.W:
                segs.append((y, a, b, sum(row[a:b]) / (b - a)))
    return _nms(segs)


def _v_segments(m):
    segs = []
    for x in range(EDGE_PX, m.W - EDGE_PX):
        col = [max(m.vp[y][x], m.vp[y][x + 1]) for y in range(m.H)]
        for a, b in _runs(col, PERSIST):
            if b - a >= SEG_MIN * m.H:
                segs.append((x, a, b, sum(col[a:b]) / (b - a)))
    return _nms(segs)


def _nms(segs):
    segs = sorted(segs, key=lambda s: -(s[3] * (s[2] - s[1])))
    keep = []
    for s in segs:
        if not any(abs(s[0] - k[0]) <= 2 and min(s[2], k[2]) - max(s[1], k[1]) > 0.5 * (s[2] - s[1]) for k in keep):
            keep.append(s)
    return keep


def _side_v(m, x, y0, y1):
    best = 0.0
    for xx in range(max(1, x - 2), min(m.W - 1, x + 3)):
        v = sum(max(m.vp[y][xx], m.vp[y][xx + 1]) for y in range(y0, y1)) / max(1, y1 - y0)
        best = max(best, v)
    return best


def _side_h(m, y, x0, x1):
    best = 0.0
    for yy in range(max(1, y - 2), min(m.H - 1, y + 3)):
        v = sum(max(p, q) for p, q in zip(m.hp[yy][x0:x1], m.hp[yy + 1][x0:x1])) / max(1, x1 - x0)
        best = max(best, v)
    return best


def _boxes(m):
    """Inset boxes (not full width or height): (x0, y0, x1, y1, score) in analysis px."""
    hs = [s for s in _h_segments(m) if s[2] - s[1] < 0.92 * m.W]
    vs = [s for s in _v_segments(m) if s[2] - s[1] < 0.92 * m.H]
    out = []
    for i, a in enumerate(hs):
        for b in hs[i + 1:]:
            top, bot = (a, b) if a[0] < b[0] else (b, a)
            if bot[0] - top[0] < 0.06 * m.H:
                continue
            if abs(top[1] - bot[1]) > 3 or abs(top[2] - bot[2]) > 3:
                continue
            x0, x1 = min(top[1], bot[1]), max(top[2], bot[2])
            y0, y1 = top[0], bot[0]
            sides = [top[3], bot[3]]
            if x0 > EDGE_PX:
                sides.append(_side_v(m, x0, y0, y1))
            if x1 < m.W - EDGE_PX:
                sides.append(_side_v(m, x1, y0, y1))
            if len(sides) < 3 or min(sides) < 0.75 * PERSIST:
                continue
            out.append([x0, y0, x1, y1, sum(sides) / len(sides)])
    # boxes flush with the top or bottom of the frame: two vertical sides + one horizontal
    for i, a in enumerate(vs):
        for b in vs[i + 1:]:
            lft, rgt = (a, b) if a[0] < b[0] else (b, a)
            if rgt[0] - lft[0] < 0.06 * m.W or abs(lft[1] - rgt[1]) > 3 or abs(lft[2] - rgt[2]) > 3:
                continue
            y0, y1 = min(lft[1], rgt[1]), max(lft[2], rgt[2])
            if y0 > EDGE_PX + 2 and y1 < m.H - EDGE_PX - 2:
                continue                      # (found above, from its horizontal sides)
            sides = [lft[3], rgt[3]]
            if y0 > EDGE_PX:
                sides.append(_side_h(m, y0, lft[0], rgt[0]))
            if y1 < m.H - EDGE_PX:
                sides.append(_side_h(m, y1, lft[0], rgt[0]))
            if len(sides) < 3 or min(sides) < 0.75 * PERSIST:
                continue
            out.append([lft[0], y0 if y0 > EDGE_PX else 0, rgt[0], y1 if y1 < m.H - EDGE_PX else m.H, sum(sides) / len(sides)])
    # sub-pixel sides
    for b in out:
        x0, y0, x1, y1 = b[:4]
        if y0 > EDGE_PX:
            b[1] = _subpixel_h(m, y0, x0, x1)
        if y1 < m.H - EDGE_PX:
            b[3] = _subpixel_h(m, y1, x0, x1)
        if x0 > EDGE_PX:
            b[0] = _subpixel_v(m, x0, int(y0), int(y1))
        if x1 < m.W - EDGE_PX:
            b[2] = _subpixel_v(m, x1, int(y0), int(y1))
    return out


def _moves_next_to(m, axis, pos, lo=0, hi=None):
    """Mean change in the 6 px on each side of a line (max of the two sides)."""
    p = int(round(pos))
    if axis == "h":
        hi = m.W if hi is None else hi
        a = m.motion(lo, p - 7, hi, p - 1)
        b = m.motion(lo, p + 1, hi, p + 7)
    else:
        hi = m.H if hi is None else hi
        a = m.motion(p - 7, lo, p - 1, hi)
        b = m.motion(p + 1, lo, p + 7, hi)
    return max(a, b)


def _shift2(fa, fb, W, H, box, r=COHERENT_RANGE):
    """Best whole-px 2-D shift (dx, dy) of the box's picture from frame fa to frame fb (block match).

    Same points (every 2nd px of the box), error (mean |difference| over the shifted points inside the
    frame) and tie-break as phase 14, but each row's error is summed by C-level iteration over byte
    slices (phase 15: ~5x faster; Layer 10 spent most of its time here)."""
    x0, y0, x1, y1 = box
    ys = list(range(y0, y1, 2))
    nx = len(range(x0, x1, 2))
    total = len(ys) * nx
    refs = {y: fa[y * W + x0:y * W + x1:2] for y in ys}
    sub = operator.sub
    best, arg = None, (0, 0)
    for dy in range(-COHERENT_DY, COHERENT_DY + 1):
        rows = [y for y in ys if 0 <= y + dy < H]
        for dx in range(-r, r + 1):
            # strided indices k (x = x0 + 2k) whose shifted x stays inside the frame
            kmin = 0
            while kmin < nx and x0 + 2 * kmin + dx < 0:
                kmin += 1
            kmax = nx
            while kmax > kmin and x0 + 2 * (kmax - 1) + dx >= W:
                kmax -= 1
            cnt = kmax - kmin
            n = cnt * len(rows)
            if n < total // 2 or cnt <= 0:
                continue
            e = 0
            for y in rows:
                st = (y + dy) * W + x0 + 2 * kmin + dx
                e += sum(map(abs, map(sub, fb[st:st + 2 * cnt:2], refs[y][kmin:kmax])))
            e /= n
            if best is None or e < best - 1e-9 or (abs(e - best) <= 1e-9 and abs(dx) + abs(dy) < abs(arg[0]) + abs(arg[1])):
                best, arg = e, (dx, dy)
    return arg


def _line_at(f, W, H, axis, pa, pb, reach=6):
    """Where the strongest straight step near a line (or a bar pa..pb) is in one frame (whole px)."""
    lo_, hi_ = int(round(pa)) - reach, int(round(pb)) + reach
    best, arg = -1.0, int(round(pa))
    if axis == "h":
        for y in range(max(1, lo_), min(H, hi_ + 1)):
            v = sum(abs(f[y * W + x] - f[(y - 1) * W + x]) for x in range(0, W, 2))
            if v > best:
                best, arg = v, y
    else:
        for x in range(max(1, lo_), min(W, hi_ + 1)):
            v = sum(abs(f[y * W + x] - f[y * W + x - 1]) for y in range(0, H, 2))
            if v > best:
                best, arg = v, x
    return arg


def coherent(m, axis, pa, pb=None, lo=0, hi=None):
    """True if the picture on both sides of a line moves together (one camera, not two clips).

    pa: where the first side ends, pb: where the second side starts (the same line, or the far edge of a
    bar between them). A strip on each side is block-matched between sampled frames; the sides are
    one picture if their shifts agree within 1 px in >= 70 % of the samples where either moves.
    Uninformative (False) when neither side moves."""
    pb = pa if pb is None else pb
    a_, b_ = int(round(pa)), int(round(pb))
    W, H = m.W, m.H
    g = COHERENT_DY + 2
    if axis == "h":
        hi = W if hi is None else hi
        ra = (lo + COHERENT_RANGE, a_ - g - 12, hi - COHERENT_RANGE, a_ - g)
        rb = (lo + COHERENT_RANGE, b_ + g, hi - COHERENT_RANGE, b_ + g + 12)
    else:
        hi = H if hi is None else hi
        ra = (a_ - g - 12, lo + COHERENT_RANGE, a_ - g, hi - COHERENT_RANGE)
        rb = (b_ + g, lo + COHERENT_RANGE, b_ + g + 12, hi - COHERENT_RANGE)
    ra = (max(0, ra[0]), max(0, ra[1]), min(W, ra[2]), min(H, ra[3]))
    rb = (max(0, rb[0]), max(0, rb[1]), min(W, rb[2]), min(H, rb[3]))
    if ra[2] - ra[0] < 4 or ra[3] - ra[1] < 4 or rb[2] - rb[0] < 4 or rb[3] - rb[1] < 4:
        return False
    moving = agree = 0
    dense = m.dense or m.frames
    step = max(1, (len(dense) - 1) // COHERENT_PAIRS)
    along = 0 if axis == "h" else 1          # the shift component along the line (x for a horizontal line)
    for i in range(0, len(dense) - 1, step):
        # 4 frames apart, so slow moves are measurable; 2 apart if that runs out of search range
        for lag in (COHERENT_LAG, 2, 1):
            lag = min(lag, len(dense) - 1 - i)
            sa, sb = _shift2(dense[i], dense[i + lag], W, H, ra), _shift2(dense[i], dense[i + lag], W, H, rb)
            if lag == 1 or (max(abs(sa[0]), abs(sb[0])) < COHERENT_RANGE and max(abs(sa[1]), abs(sb[1])) < COHERENT_DY):
                break
        if max(abs(sa[0]), abs(sa[1]), abs(sb[0]), abs(sb[1])) >= 1:
            moving += 1
            # one picture: both sides shift alike, and the line itself moves with them across it (an
            # edge in the picture moves with the picture; a panel boundary stays put)
            perp = (sa[1 - along] + sb[1 - along]) / 2
            moved = _line_at(dense[i + lag], W, H, axis, pa, pb) - _line_at(dense[i], W, H, axis, pa, pb)
            agree += (abs(sa[0] - sb[0]) <= 1 and abs(sa[1] - sb[1]) <= 1
                      and (abs(perp) <= 1 or abs(perp - moved) <= 1.5))
    return moving >= 3 and agree >= COHERENT_SHARE * moving


def _band_kind(m, box, main_detail=None):
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    # leave 1 px at each side out (the boundary itself)
    ix0, iy0, ix1, iy1 = x0 + 1, y0 + 1, x1 - 1, y1 - 1
    mot = m.motion(ix0, iy0, ix1, iy1)
    if m.spatial_std(ix0, iy0, ix1, iy1) < BAR_STD and mot < BAR_MOTION:
        return "bar"
    if main_detail is not None and m.detail(ix0, iy0, ix1, iy1) < BLUR_RATIO * main_detail:
        return "blur"
    return "content"


# ------------------------------------------------------------------ classification

def _frac(box, W, H):
    x0, y0, x1, y1 = box[:4]
    return [round(x0 / W, 4), round(y0 / H, 4), round((x1 - x0) / W, 4), round((y1 - y0) / H, 4)]


def _px(rect, RW, RH):
    """Fraction rect -> even whole reference pixels [x, y, w, h], inside the frame."""
    x, y, w, h = rect
    X = max(0, min(RW - 2, int(round(x * RW / 2)) * 2))
    Y = max(0, min(RH - 2, int(round(y * RH / 2)) * 2))
    Wd = max(2, min(RW - X, int(round(w * RW / 2)) * 2))
    Hd = max(2, min(RH - Y, int(round(h * RH / 2)) * 2))
    return [X, Y, Wd, Hd]


def _hex(rgb):
    return "#" + "".join(f"{max(0, min(255, int(round(c)))):02x}" for c in rgb)


def _color(rgb_frame, W, H, box):
    if not rgb_frame:
        return "#000000"
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    x0, y0 = max(0, x0 + 1), max(0, y0 + 1)
    x1, y1 = min(W, max(x0 + 1, x1 - 1)), min(H, max(y0 + 1, y1 - 1))
    s, n = [0, 0, 0], 0
    for y in range(y0, y1):
        for x in range(x0, x1):
            i = 3 * (y * W + x)
            s[0] += rgb_frame[i]
            s[1] += rgb_frame[i + 1]
            s[2] += rgb_frame[i + 2]
            n += 1
    return _hex([c / max(1, n) for c in s])


def _classify(m, rgb):
    """Layout of one slot from its maps: dict (type, panels with analysis-px boxes, ...)."""
    W, H = m.W, m.H
    hprof, vprof = m.h_profile(), m.v_profile()
    hl = [(_subpixel_h(m, y), hprof[y]) for y in _peaks(hprof, EDGE_PX, H - EDGE_PX, LINE_MIN)]
    vl = [(_subpixel_v(m, x), vprof[x]) for x in _peaks(vprof, EDGE_PX, W - EDGE_PX, LINE_MIN)]
    ev = {"h_lines": [round(y / H, 4) for y, _ in hl], "v_lines": [round(x / W, 4) for x, _ in vl]}

    # inset boxes (an inset clip, picture-in-picture)
    boxes = []
    for b in _boxes(m):
        x0, y0, x1, y1, sc = b
        inside = m.motion(x0 + 1, y0 + 1, x1 - 1, y1 - 1)
        outside = max(_moves_next_to(m, "h", y0, int(x0), int(x1)) if y0 > EDGE_PX else 0,
                      _moves_next_to(m, "h", y1, int(x0), int(x1)) if y1 < H - EDGE_PX else 0,
                      _moves_next_to(m, "v", x0, int(y0), int(y1)) if x0 > EDGE_PX else 0,
                      _moves_next_to(m, "v", x1, int(y0), int(y1)) if x1 < W - EDGE_PX else 0)
        if max(inside, outside) >= MOTION_MIN:
            boxes.append((sc, (x1 - x0) * (y1 - y0), b))
    # full lines, kept only if the picture next to them moves or they border a plain bar
    def keep_lines(lines, axis, size):
        out = []
        cuts = [0.0] + [p for p, _ in lines] + [float(size)]
        for i, (p, sc) in enumerate(lines):
            a, b = cuts[i], cuts[i + 2]
            sides = ((0, a, W, p), (0, p, W, b)) if axis == "h" else ((a, 0, p, H), (p, 0, b, H))
            bar = [_band_kind(m, sd) == "bar" and (sd[3] - sd[1] if axis == "h" else sd[2] - sd[0]) >= 2 for sd in sides]
            moves = _moves_next_to(m, axis, p) >= MOTION_MIN
            # compare the pictures on either side, looking past a bar next to the line
            pa, pb = (a if bar[0] else p), (b if bar[1] else p)
            one = coherent(m, axis, pa, pb) if (pa > 0.5 and pb < size - 0.5) else False
            if (bar[0] or bar[1] or moves) and not one:
                out.append((p, sc))
            else:
                rejected.append({"axis": axis, "at": round(p / size, 4),
                                 "why": "one picture: both sides move together" if one else "nothing moves next to it"})
        return out
    rejected = []
    hl, vl = keep_lines(hl, "h", H), keep_lines(vl, "v", W)
    if rejected:
        ev["rejected"] = rejected
    line_score = max([sc for _, sc in hl + vl], default=0.0)
    box_score = max([sc for sc, _, _ in boxes], default=0.0)

    if boxes and box_score >= line_score:
        sc, _, b = max(boxes, key=lambda t: (round(t[0], 1), t[1]))
        x0, y0, x1, y1 = b[:4]
        box = (x0, y0, x1, y1)
        area = (x1 - x0) * (y1 - y0) / (W * H)
        inner = m.detail(x0 + 1, y0 + 1, x1 - 1, y1 - 1)
        # the background: the frame outside the box (its largest free strip)
        strips = [(0, 0, W, y0), (0, y1, W, H), (0, 0, x0, H), (x1, 0, W, H)]
        strip = max(strips, key=lambda s: (s[2] - s[0]) * (s[3] - s[1]))
        kind = _band_kind(m, strip, inner)
        bg = {"bar": "color", "blur": "blur", "content": "clip"}[kind]
        out = {"type": "pip" if area < PIP_MAX and bg == "clip" else "clip_over_clip", "score": sc,
               "box": box, "evidence": ev, "background": {"kind": bg}}
        if bg == "color":
            out["background"]["color"] = _color(rgb, W, H, strip)
        if out["type"] == "pip":
            out["panels"] = [("background", (0, 0, W, H)), ("overlay", box)]
        else:
            out["panels"] = [("overlay", box)] + ([("background", (0, 0, W, H))] if bg == "clip" else [])
        return out

    if not hl and not vl:
        return {"type": "full", "score": 0.0, "evidence": ev, "panels": [("panel", (0, 0, W, H))]}

    # bands between the lines
    ys = [0.0] + [p for p, _ in hl] + [float(H)]
    xs = [0.0] + [p for p, _ in vl] + [float(W)]
    cells = [(xs[i], ys[j], xs[i + 1], ys[j + 1]) for j in range(len(ys) - 1) for i in range(len(xs) - 1)]
    detail = {c: m.detail(c[0] + 1, c[1] + 1, c[2] - 1, c[3] - 1) for c in cells}
    big = [c for c in cells if (c[2] - c[0]) >= MIN_BAND * W and (c[3] - c[1]) >= MIN_BAND * H]
    main = max(detail[c] for c in big) if big else 0.0
    kinds = {c: (_band_kind(m, c, main) if c in big else "bar") for c in cells}
    # very thin bands with content are a border with a pattern: treat as a bar
    content = [c for c in cells if kinds[c] == "content"]
    blur = [c for c in cells if kinds[c] == "blur"]
    bars = [c for c in cells if kinds[c] == "bar"]
    out = {"score": line_score, "evidence": ev}
    if len(content) == 1:
        box = content[0]
        if blur:
            bg = {"kind": "blur"}
        elif bars:
            bg = {"kind": "color", "color": _color(rgb, W, H, max(bars, key=lambda c: (c[2] - c[0]) * (c[3] - c[1])))}
        else:
            return {"type": "full", "score": 0.0, "evidence": ev, "panels": [("panel", (0, 0, W, H))]}
        out.update(type="clip_over_clip", box=box, background=bg, panels=[("overlay", box)])
        return out
    panels = content + blur if len(content) >= 2 else blur
    if len(panels) < 2:
        return {"type": "full", "score": 0.0, "evidence": ev, "panels": [("panel", (0, 0, W, H))]}
    panels.sort(key=lambda c: (round(c[1], 1), round(c[0], 1)))
    rows = len({round(c[1], 1) for c in panels})
    cols = len({round(c[0], 1) for c in panels})
    orient = "grid" if rows > 1 and cols > 1 else ("stacked" if rows > 1 else "side_by_side")
    out.update(type="split", orientation=orient, panels=[("panel", c) for c in panels])
    # a bar between two panels is the border; bars at the frame edge are the background
    def inner(c):
        v = c[1] > 0.5 and c[3] < H - 0.5
        h = c[0] > 0.5 and c[2] < W - 0.5
        return h if orient == "side_by_side" else v if orient == "stacked" else (v or h)
    inner_bars = [c for c in bars if inner(c)]
    if inner_bars:
        b = inner_bars[0]
        thick = (b[3] - b[1]) / H if orient != "side_by_side" else (b[2] - b[0]) / W
        out["border"] = {"size": round(thick, 4), "color": _color(rgb, W, H, b)}
    if bars:
        out["background"] = {"kind": "color", "color": _color(rgb, W, H, max(bars, key=lambda c: (c[2] - c[0]) * (c[3] - c[1])))}
    else:
        out["background"] = {"kind": "color", "color": "#000000"}
    return out


def _layout_dev(a, b, W, H):
    """Largest panel-edge difference (share of the frame) between two layouts; None if they differ in kind."""
    if a["type"] != b["type"] or len(a["panels"]) != len(b["panels"]):
        return None
    dev = 0.0
    for (_, p), (_, q) in zip(sorted(a["panels"]), sorted(b["panels"])):
        dev = max(dev, abs(p[0] - q[0]) / W, abs(p[2] - q[2]) / W, abs(p[1] - q[1]) / H, abs(p[3] - q[3]) / H)
    return dev


def _same_layout(a, b, W, H):
    d = _layout_dev(a, b, W, H)
    return d is not None and d <= HALF_BOX_TOL


def verify_layout(c, frames, idx, gray, W, H, rgb, video=None, t_mid=None):
    """None if the detected (non-full) layout `c` holds up, else the reason it is rejected.
    (The cheap still-screen test runs first; the two half-slot classifications use <= 12 frames each.)
    Sets c["persist"] (1 = identical panel boxes in both halves, 0 = at the tolerance) and
    c["panel_motion"] (the stillest panel's motion) for the confidence."""
    m_all = Maps([frames[i] for i in idx], W, H)
    c["panel_motion"] = min((m_all.motion(b[0] + 1, b[1] + 1, b[2] - 1, b[3] - 1) for _, b in c["panels"]),
                            default=0.0)
    c["persist"] = 1.0
    if video is not None and t_mid is not None:
        from layers import media_type as mt
        fr = mt._sharp_frame(video, t_mid)
        if fr:
            flat, edge = mt.screen_features(fr, mt.SCREEN_W, mt.SCREEN_H)
            if flat >= mt.SCREEN_FLAT and edge >= SCREEN_EDGE:
                m = Maps([frames[i] for i in idx], W, H)
                still = [box for _, box in c["panels"]
                         if m.motion(box[0] + 1, box[1] + 1, box[2] - 1, box[3] - 1) < MOTION_MIN]
                if still:
                    return f"a still screen / phone UI (flat {flat:.2f}, edges {edge:.3f}) with a static panel"
    if len(idx) >= 6:
        half = len(idx) // 2
        parts = []
        for sub in (idx[:half], idx[half:]):
            sub = sub[::max(1, -(-len(sub) // 12))]
            m = Maps([frames[i] for i in sub], W, H)
            m.dense = gray[sub[0]:sub[-1] + 1]
            parts.append(_classify(m, rgb))
        devs = [_layout_dev(p, c, W, H) for p in parts]
        if any(d is None or d > HALF_BOX_TOL for d in devs):
            return "borders do not persist over the slot (" + " / ".join(p["type"] for p in parts) + ")"
        c["persist"] = round(1.0 - max(devs) / HALF_BOX_TOL, 3)
    else:
        c["persist"] = 0.5                 # too short to check: not confident
    return None


def layout_confidence(c):
    """Detection score x persistence x panel motion (phase 15). 1.0 = clean border, identical in both
    halves of the slot, every panel's picture moving; a still panel or a short slot lowers it."""
    score = min(1.0, c.get("score", 0.0))
    persist = 0.6 + 0.4 * c.get("persist", 0.5)
    motion = 0.6 + 0.4 * min(1.0, c.get("panel_motion", 0.0) / MOTION_MIN)   # full credit once it moves
    return round(score * persist * motion, 2)


def _panel_series(frames, W, H, box):
    """Mean |change| of a box between consecutive frames: luma + both chroma planes, every other pixel."""
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    x0, y0 = max(0, x0 + 1), max(0, y0 + 1)
    x1, y1 = min(W, max(x0 + 2, x1 - 1)), min(H, max(y0 + 2, y1 - 1))
    idx = [y * W + x for y in range(y0, y1, 2) for x in range(x0, x1, 2)]
    out, prev = [], None
    for planes in frames:
        cur = [[p[i] for i in idx] for p in planes]
        if prev is not None:
            out.append(sum(sum(abs(a - b) for a, b in zip(c, q)) for c, q in zip(cur, prev)) / len(idx))
        prev = cur
    return out


def _visible(m, box, W, H):
    """Share of each sampled frame's box outline that has an edge -> (first, last) visible sample index."""
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    pts = []
    for x in range(max(0, x0), min(W, x1), 2):
        for y in (y0, y1):
            if EDGE_PX < y < H - EDGE_PX:
                pts.append(("h", x, y))
    for y in range(max(0, y0), min(H, y1), 2):
        for x in (x0, x1):
            if EDGE_PX < x < W - EDGE_PX:
                pts.append(("v", x, y))
    if not pts:
        return None
    vis = []
    for planes in m.planes:
        hit = 0
        for kind, x, y in pts:
            d = 0
            for c, f in enumerate(planes):
                k = 2 if c else 1
                if kind == "h":
                    d = max(d, k * abs(f[y * W + x] - f[(y - 1) * W + x]),
                            k * abs(f[min(H - 1, y + 1) * W + x] - f[y * W + x]))
                else:
                    d = max(d, k * abs(f[y * W + x] - f[y * W + x - 1]),
                            k * abs(f[y * W + min(W - 1, x + 1)] - f[y * W + x]))
            hit += d >= STEP
        vis.append(hit / len(pts) >= 0.5)
    on = [i for i, v in enumerate(vis) if v]
    return (on[0], on[-1]) if on else None


def label(s):
    t = s["type"]
    if t == "full":
        return "full screen"
    if t == "split":
        n = len(s["panels"])
        o = {"stacked": "stacked top/bottom", "side_by_side": "side by side", "grid": "grid"}[s.get("orientation") or "stacked"]
        extra = ""
        if s.get("border") and s["border"].get("size"):
            extra = f", {s['border']['size'] * 100:.1f} % {s['border']['color']} border"
        return f"split screen: {n} panels {o}{extra}"
    ov = next((p for p in s["panels"] if p["role"] == "overlay"), None)
    where = ""
    if ov:
        x, y, w, h = ov["rect"]
        where = f" {w * 100:.0f}x{h * 100:.0f} % at {_place(ov['rect'])}"
    if t == "pip":
        return f"picture-in-picture:{where}"
    bg = s.get("background") or {}
    over = {"clip": "another clip", "blur": "a blurred copy of itself",
            "color": f"{bg.get('color', '#000000')}"}.get(bg.get("kind"), "?")
    return f"clip over {over}:{where}"


def _place(rect):
    x, y, w, h = rect
    cx, cy = x + w / 2, y + h / 2
    v = "top" if cy < 0.36 else "bottom" if cy > 0.64 else "middle"
    hz = "left" if cx < 0.36 else "right" if cx > 0.64 else "centre"
    return f"{v} {hz}" if not (v == "middle" and hz == "centre") else "the centre"


def analyze(video, template):
    """The `layout` section for a template built from `video`."""
    info, W, H = _size(video)
    RW, RH = int(info["width"]), int(info["height"])
    fps = float(media.fps_fraction(template["template"]["fps"]))
    yuv = decode_yuv(video, W, H)
    gray = [f[0] for f in yuv]
    if not gray:
        raise LayoutError(f"no video frames in {video}")
    slots = template["template"]["slots"]
    mids = {s["index"]: min(len(gray) - 1, s["start_frame"] + s["frames"] // 2) for s in slots}
    try:
        rgbs = zoom.decode_frames(video, list(mids.values()), W, H, "rgb24")
    except zoom.ZoomError:
        rgbs = {}
    step = max(1, int(round(fps / SAMPLE_FPS)))
    out_slots = []
    for s in slots:
        a, n = s["start_frame"], s["frames"]
        lo, hi = a + (1 if n > 4 else 0), min(len(gray), a + n - (1 if n > 4 else 0))
        idx = list(range(lo, hi, step))
        if len(idx) < 3:
            idx = list(range(a, min(len(gray), a + n)))
        res = {"slot": s["index"], "start": s["start"], "end": s["end"]}
        if len(idx) < 3:
            res.update(type="full", panels=[_panel(1, "panel", [0, 0, 1, 1], RW, RH)], confidence=0.0,
                       note="slot too short to measure")
            out_slots.append(res)
            continue
        m = Maps([yuv[i] for i in idx], W, H)
        m.dense = gray[a:min(len(gray), a + n)]
        c = _classify(m, rgbs.get(mids[s["index"]]))
        if c["type"] != "full":
            why = verify_layout(c, yuv, idx, gray, W, H, rgbs.get(mids[s["index"]]), video,
                                s["start"] + s["length"] / 2 if "length" in s else None)
            if why:
                ev = dict(c.get("evidence") or {}, rejected_layout={"type": c["type"], "why": why})
                c = {"type": "full", "score": 0.0, "evidence": ev, "panels": [("panel", (0, 0, W, H))]}
        res["type"] = c["type"]
        res["panels"] = [_panel(k + 1, role, _frac(box, W, H), RW, RH) for k, (role, box) in enumerate(c["panels"])]
        if c["type"] == "full":
            res["panels"][0]["rect"] = [0, 0, 1, 1]
            res["panels"][0]["px"] = [0, 0, RW, RH]
        for key in ("orientation", "background", "border"):
            if c.get(key):
                res[key] = c[key]
        if res.get("border"):
            res["border"]["px"] = max(2, int(round(res["border"]["size"] * (RH if c.get("orientation") != "side_by_side" else RW) / 2)) * 2)
        res["confidence"] = layout_confidence(c) if c["type"] != "full" else 1.0
        if c["type"] != "full":
            res["detection_score"] = round(min(1.0, c["score"]), 2)
        res["evidence"] = c["evidence"]
        if c.get("box") is not None and c["type"] in ("pip", "clip_over_clip"):
            v = _visible(m, c["box"], W, H)
            if v:
                t0 = idx[v[0]] / fps if v[0] > 0 else s["start"]
                t1 = (idx[v[1]] + 1) / fps if v[1] < len(idx) - 1 else s["end"]
                res["visible"] = [round(t0, 3), round(t1, 3)]
        # cuts inside one panel only (every frame of the slot)
        if c["type"] != "full":
            frames = yuv[a:min(len(gray), a + n)]
            series = [_panel_series(frames, W, H, box) for _, box in c["panels"]]
            cuts = []
            for k, ser in enumerate(series):
                if not ser:
                    continue
                usual = sorted(ser)[len(ser) // 2]
                for i, v in enumerate(ser):
                    if v >= PANEL_CUT and v >= PANEL_CUT_RATIO * max(usual, 1.0):
                        others = [series[j][i] for j in range(len(series)) if j != k and i < len(series[j])]
                        if all(o < 0.5 * v for o in others):
                            cuts.append({"panel": k + 1, "time": round((a + i + 1) / fps, 3)})
            res["panel_cuts"] = cuts
        res["label"] = label(res)
        from layers import fullframe
        res["apply"] = fullframe.default_apply(res)    # phase 15: full frame unless confident
        res["source"] = "detected"
        res["_boxes"] = [box for _, box in c["panels"]]
        out_slots.append(res)
    # which panels change at each cut between two slots with the same layout
    for prev, cur in zip(out_slots, out_slots[1:]):
        if cur["type"] == "full" or cur["type"] != prev["type"] or len(cur["panels"]) != len(prev["panels"]):
            continue
        if any(max(abs(p - q) for p, q in zip(a_["rect"], b_["rect"])) > 0.02 for a_, b_ in zip(prev["panels"], cur["panels"])):
            continue
        f = cur["start_frame"] if "start_frame" in cur else slots[cur["slot"] - 1]["start_frame"]
        if f < 1 or f >= len(gray):
            continue
        changed = []
        for k, box in enumerate(cur["_boxes"]):
            d = _panel_series([yuv[f - 1], yuv[f]], W, H, box)[0]
            if d >= PANEL_CUT * 0.7:
                changed.append(k + 1)
        cur["changes_at_start"] = changed
        cur["continues_from_previous"] = [k + 1 for k in range(len(cur["panels"])) if k + 1 not in changed]
    for r in out_slots:
        r.pop("_boxes", None)
    sec = {"version": VERSION, "enabled": True, "analysis": {"width": W, "height": H, "sample_fps": SAMPLE_FPS,
           "frame": [RW, RH]}, "slots": out_slots}
    return refresh(sec)


def _panel(pid, role, rect, RW, RH):
    return {"id": pid, "role": role, "rect": [round(v, 4) for v in rect], "px": _px(rect, RW, RH), "fill": None}


def refresh(sec):
    counts = {t: 0 for t in TYPES}
    for s in sec["slots"]:
        counts[s["type"]] += 1
        s["label"] = label(s)
    sec["counts"] = counts
    sec["summary"] = summary_line(sec)
    return sec


def summary_line(sec):
    c = sec.get("counts") or {}
    special = [s for s in sec["slots"] if s["type"] != "full"]
    if not special:
        return f"every slot is full screen ({len(sec['slots'])} slots): no split screens, insets or clips over clips"
    parts = [f"{c[t]} {NAME[t]}" for t in TYPES if t != "full" and c.get(t)]
    copied = sum(1 for s in special if s.get("apply", True))
    return (f"{len(special)} of {len(sec['slots'])} slots have a layout: " + ", ".join(parts)
            + f"; {copied} copied, the rest render your clip full frame")


def summary_text(sec):
    lines = [("Layouts: " + sec["summary"]) + ("" if sec.get("enabled", True) else " [layer off]")]
    for s in sec["slots"]:
        if s["type"] == "full":
            continue
        line = f"  slot {s['slot']} ({s['start']:.2f}-{s['end']:.2f} s) {ICON[s['type']]} {s['label']}"
        line += f" · confidence {s.get('confidence', 0):.2f}" + ("" if s.get("apply", True) else " (not copied)")
        lines.append(line)
        for p in s["panels"]:
            x, y, w, h = p["px"]
            fill = os.path.basename(p["fill"]["path"]) if p.get("fill") else ("the slot's own fill" if p["id"] == 1 else "empty")
            lines.append(f"      P{p['id']} {p['role']}: {w}x{h} px at ({x}, {y}) · {fill}")
        if s.get("visible") and (s["visible"][0] > s["start"] + 0.05 or s["visible"][1] < s["end"] - 0.05):
            lines.append(f"      inset shown {s['visible'][0]:.2f}-{s['visible'][1]:.2f} s")
        for c in s.get("panel_cuts") or []:
            lines.append(f"      cut in P{c['panel']} only at {c['time']:.2f} s")
        if s.get("continues_from_previous"):
            ch = s.get("changes_at_start") or []
            lines.append("      continues from the slot before in " + ", ".join(f"P{k}" for k in s["continues_from_previous"])
                         + (f" (only {', '.join(f'P{k}' for k in ch)} cuts here)" if ch else " (no panel cuts here)"))
    return "\n".join(lines)


# ------------------------------------------------------------------ edits

def _hexcolor(c):
    c = (c or "").strip()
    if not re.fullmatch(r"#?[0-9a-fA-F]{6}", c):
        raise ValueError(f"bad colour {c!r} (use #rrggbb)")
    return "#" + c.lstrip("#").lower()


def preset(kind, *, panels=2, orientation="stacked", rect=None, background="clip", color="#000000", border=0.0):
    """A layout of `kind` built from a few numbers (for layout-set and the page's type menu)."""
    if kind not in TYPES:
        raise ValueError(f"layout type must be one of {', '.join(TYPES)}")
    if kind == "full":
        return {"type": "full", "panels": [{"id": 1, "role": "panel", "rect": [0, 0, 1, 1]}]}
    if kind == "split":
        if orientation not in ORIENTATIONS:
            raise ValueError(f"orientation must be one of {', '.join(ORIENTATIONS)}")
        if not 2 <= int(panels) <= 4:
            raise ValueError("a split has 2 to 4 panels")
        n, b = int(panels), float(border or 0)
        if not 0 <= b <= 0.1:
            raise ValueError("border is a share of the frame, 0 to 0.1")
        rects = []
        if orientation == "grid":
            cols, rows = 2, (n + 1) // 2
            cw, rh = (1 - b * (cols - 1)) / cols, (1 - b * (rows - 1)) / rows
            for k in range(n):
                r, c = divmod(k, cols)
                rects.append([c * (cw + b), r * (rh + b), cw, rh])
        else:
            size = (1 - b * (n - 1)) / n
            for k in range(n):
                rects.append([0, k * (size + b), 1, size] if orientation == "stacked" else [k * (size + b), 0, size, 1])
        out = {"type": "split", "orientation": orientation,
               "panels": [{"id": k + 1, "role": "panel", "rect": r} for k, r in enumerate(rects)],
               "background": {"kind": "color", "color": _hexcolor(color)}}
        if b:
            out["border"] = {"size": b, "color": _hexcolor(color)}
        return out
    if background not in BACKGROUNDS:
        raise ValueError(f"background must be one of {', '.join(BACKGROUNDS)}")
    if rect is None:
        rect = [0.6, 0.06, 0.34, 0.24] if kind == "pip" else [0, 0.3438, 1, 0.3125]
    if kind == "pip":
        return {"type": "pip", "background": {"kind": "clip"},
                "panels": [{"id": 1, "role": "background", "rect": [0, 0, 1, 1]},
                           {"id": 2, "role": "overlay", "rect": list(rect)}]}
    bg = {"kind": background}
    if background == "color":
        bg["color"] = _hexcolor(color)
    panels = [{"id": 1, "role": "overlay", "rect": list(rect)}]
    if background == "clip":
        panels.append({"id": 2, "role": "background", "rect": [0, 0, 1, 1]})
    return {"type": "clip_over_clip", "background": bg, "panels": panels}


def _slot_of(template, k):
    for s in template["template"]["slots"]:
        if s["index"] == k:
            return s
    raise ValueError(f"no slot {k}")


def clean_slot(entry, template):
    """Validate one edited slot layout (from the CLI or the page). Returns a clean copy."""
    if not isinstance(entry, dict):
        raise ValueError("a layout must be an object")
    try:
        k = int(entry.get("slot"))
    except (TypeError, ValueError):
        raise ValueError("layout needs a slot number")
    s = _slot_of(template, k)
    t = entry.get("type")
    if t not in TYPES:
        raise ValueError(f"slot {k}: layout type must be one of {', '.join(TYPES)}")
    tt = template["template"]
    RW, RH = int(tt["width"]), int(tt["height"])
    panels = entry.get("panels")
    if not isinstance(panels, list) or not panels or len(panels) > 4:
        raise ValueError(f"slot {k}: a layout has 1 to 4 panels")
    out_p = []
    for i, p in enumerate(panels):
        if not isinstance(p, dict):
            raise ValueError(f"slot {k}: bad panel")
        role = p.get("role", "panel")
        if role not in ROLES:
            raise ValueError(f"slot {k}: panel role must be one of {', '.join(ROLES)}")
        try:
            rect = [float(v) for v in p.get("rect")]
        except (TypeError, ValueError):
            raise ValueError(f"slot {k}: panel {i + 1} needs rect [x, y, w, h]")
        if len(rect) != 4 or any(math.isnan(v) or math.isinf(v) for v in rect):
            raise ValueError(f"slot {k}: panel {i + 1} needs rect [x, y, w, h]")
        x, y, w, h = rect
        if not (0 <= x <= 1 and 0 <= y <= 1 and 0.02 <= w <= 1 and 0.02 <= h <= 1 and x + w <= 1.001 and y + h <= 1.001):
            raise ValueError(f"slot {k}: panel {i + 1} must lie inside the frame (fractions 0-1, at least 2 %)")
        q = {"id": i + 1, "role": role, "rect": [round(v, 4) for v in rect], "px": _px(rect, RW, RH), "fill": None}
        f = p.get("fill")
        if f:
            if not isinstance(f, dict) or not isinstance(f.get("path"), str):
                raise ValueError(f"slot {k}: panel {i + 1} fill needs a path")
            inp = float(f.get("in") or 0.0)
            if inp < 0 or math.isnan(inp):
                raise ValueError(f"slot {k}: panel {i + 1} in-point must be >= 0")
            q["fill"] = {"path": f["path"], "kind": f.get("kind") or media.kind_of(f["path"]), "in": inp}
        out_p.append(q)
    out = {"slot": k, "start": s["start"], "end": s["end"], "type": t, "panels": out_p,
           "apply": bool(entry.get("apply", t != "full")), "source": entry.get("source") or "edited",
           "confidence": entry.get("confidence", 1.0)}
    if t == "split":
        o = entry.get("orientation") or "stacked"
        if o not in ORIENTATIONS:
            raise ValueError(f"slot {k}: orientation must be one of {', '.join(ORIENTATIONS)}")
        out["orientation"] = o
        if len(out_p) < 2:
            raise ValueError(f"slot {k}: a split needs 2+ panels")
    if t == "pip" and not any(p["role"] == "overlay" for p in out_p):
        raise ValueError(f"slot {k}: picture-in-picture needs an overlay panel")
    if t == "clip_over_clip" and not any(p["role"] == "overlay" for p in out_p):
        raise ValueError(f"slot {k}: clip over a clip needs an overlay panel")
    bg = entry.get("background")
    if bg:
        if not isinstance(bg, dict) or bg.get("kind") not in BACKGROUNDS:
            raise ValueError(f"slot {k}: background kind must be one of {', '.join(BACKGROUNDS)}")
        out["background"] = {"kind": bg["kind"]}
        if bg["kind"] == "color":
            out["background"]["color"] = _hexcolor(bg.get("color") or "#000000")
    elif t == "split":
        out["background"] = {"kind": "color", "color": "#000000"}
    if t == "clip_over_clip" and not out.get("background"):
        out["background"] = {"kind": "color", "color": "#000000"}
    if t == "clip_over_clip" and out["background"]["kind"] == "clip" and not any(p["role"] == "background" for p in out_p):
        raise ValueError(f"slot {k}: a clip background needs a background panel")
    if entry.get("border"):
        b = entry["border"]
        size = float(b.get("size") or 0)
        if not 0 <= size <= 0.1:
            raise ValueError(f"slot {k}: border is a share of the frame, 0 to 0.1")
        out["border"] = {"size": size, "color": _hexcolor(b.get("color") or "#000000"),
                         "px": max(0, int(round(size * (RH if out.get("orientation") != "side_by_side" else RW) / 2)) * 2)}
    for key in ("visible", "panel_cuts", "changes_at_start", "continues_from_previous", "evidence"):
        if entry.get(key) is not None:
            out[key] = entry[key]
    if out.get("visible"):
        v = [float(x) for x in out["visible"]]
        if len(v) != 2 or v[1] <= v[0]:
            raise ValueError(f"slot {k}: visible must be [start, end]")
        out["visible"] = [max(s["start"], v[0]), min(s["end"], v[1])]
    out["label"] = label(out)
    return out


def set_slots(sec, entries, template):
    """Replace the given slots' layouts (validated)."""
    by = {s["slot"]: i for i, s in enumerate(sec["slots"])}
    cleaned = [clean_slot(e, template) for e in entries]
    for c in cleaned:
        if c["slot"] in by:
            sec["slots"][by[c["slot"]]] = c
        else:
            sec["slots"].append(c)
    sec["slots"].sort(key=lambda s: s["slot"])
    return refresh(sec)


def find_slot(sec, k):
    for s in sec["slots"]:
        if s["slot"] == k:
            return s
    raise ValueError(f"no layout for slot {k}")


def check(sec, template=None):
    """Warnings for the page and the render result."""
    out = []
    if not sec or not sec.get("enabled", True):
        return out
    fills = {}
    if template:
        fills = {s["index"]: s.get("fill") for s in template["template"]["slots"]}
    for s in sec["slots"]:
        if s["type"] == "full" or not s.get("apply", True):
            continue
        empty = [p["id"] for p in s["panels"] if (p["id"] > 1 and not p.get("fill"))]
        if template and not fills.get(s["slot"]):
            empty = [1] + empty
        if empty and template:
            out.append({"level": "warn", "slot": s["slot"],
                        "message": f"slot {s['slot']}: {s['label']}: panel{'s' if len(empty) > 1 else ''} "
                                   f"{', '.join('P' + str(k) for k in empty)} empty (shown as a grey box)"})
        if s.get("confidence", 1) < 0.7 and s.get("source") == "detected":
            out.append({"level": "info", "slot": s["slot"],
                        "message": f"slot {s['slot']}: layout found with low confidence ({s['confidence']:.2f}); check it"})
        for c in s.get("panel_cuts") or []:
            out.append({"level": "info", "slot": s["slot"],
                        "message": f"slot {s['slot']}: the original cuts inside P{c['panel']} only at {c['time']:.2f} s "
                                   f"(use a clip that changes there, or two clips edited together)"})
    return out


# ------------------------------------------------------------------ render

PLACEHOLDER = ("0x3b3b46", "0x4a4a58", "0x575766", "0x646474")


def _input_args(f, n, rate, fps):
    if f["kind"] == "photo":
        return ["-loop", "1", "-framerate", rate, "-t", f"{n / fps + 0.5:.4f}", "-i", f["path"]]
    seek = max(0.0, float(f.get("in") or 0.0) - 0.5 / fps)
    return ["-ss", f"{seek:.4f}", "-t", f"{n / fps + 0.5:.4f}", "-i", f["path"]]


def composite_command(sec_slot, main_fill, W, H, rate, fps, n, out):
    """ffmpeg argv that renders one slot's layout (n frames) to `out`."""
    args = [media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin"]
    graph, k = [], 0

    def clip_input(f, idx):
        nonlocal k
        if f and os.path.isfile(f.get("path", "")):
            args.extend(_input_args(f, n, rate, fps))
        else:
            args.extend(["-f", "lavfi", "-i", f"color=c={PLACEHOLDER[idx % 4]}:s=16x16:r={rate}:d={n / fps + 1:.4f}"])
        k += 1
        return k - 1

    def fitted(i, w, h, label, blur=False):
        chain = (f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},setsar=1,"
                 f"setpts=PTS-STARTPTS,fps={rate},format=yuv420p")
        if blur:
            r = max(4, min(w, h) // 24)
            chain += f",boxblur=luma_radius={r}:luma_power=3:chroma_radius={max(2, r // 2)}:chroma_power=3,eq=brightness=-0.06"
        chain += f",tpad=stop_mode=clone:stop={n},trim=end_frame={n},setpts=PTS-STARTPTS[{label}]"
        graph.append(chain)

    panels = sec_slot["panels"]
    fills = [main_fill if p["id"] == 1 else p.get("fill") for p in panels]
    bg = sec_slot.get("background") or {"kind": "color", "color": "#000000"}
    t = sec_slot["type"]
    base_done = False
    # the background
    if t == "pip" or (t == "clip_over_clip" and bg["kind"] == "clip"):
        j = next(i for i, p in enumerate(panels) if p["role"] == "background")
        fitted(clip_input(fills[j], j), W, H, "base")
        base_done = True
        skip = {j}
    elif t == "clip_over_clip" and bg["kind"] == "blur":
        j = next(i for i, p in enumerate(panels) if p["role"] == "overlay")
        fitted(clip_input(fills[j], j), W, H, "base", blur=True)
        base_done = True
        skip = set()
    else:
        skip = set()
    if not base_done:
        col = (bg.get("color") if bg.get("kind") == "color" else None) or "#000000"
        if t == "split" and sec_slot.get("border"):
            col = sec_slot["border"].get("color") or col
        args.extend(["-f", "lavfi", "-i", f"color=c=0x{col.lstrip('#')}:s={W}x{H}:r={rate}:d={n / fps + 1:.4f}"])
        graph.append(f"[{k}:v]setsar=1,format=yuv420p,trim=end_frame={n},setpts=PTS-STARTPTS[base]")
        k += 1
    cur = "base"
    vis = sec_slot.get("visible")
    s0 = sec_slot.get("start", 0.0)
    for i, p in enumerate(panels):
        if i in skip:
            continue
        x, y, w, h = p["px"]
        x, y = min(x, W - 2), min(y, H - 2)
        w, h = max(2, min(w, W - x) // 2 * 2), max(2, min(h, H - y) // 2 * 2)
        fitted(clip_input(fills[i], i), w, h, f"p{i}")
        en = ""
        if p["role"] == "overlay" and vis and (vis[0] > s0 + 0.5 / fps or vis[1] < sec_slot.get("end", 1e9) - 0.5 / fps):
            en = f":enable='between(t,{vis[0] - s0:.4f},{vis[1] - s0:.4f})'"
        graph.append(f"[{cur}][p{i}]overlay={x}:{y}:eof_action=pass{en}[c{i}]")
        cur = f"c{i}"
    graph.append(f"[{cur}]setsar=1,format=yuv420p[v]")
    args += ["-filter_complex", ";\n".join(graph), "-map", "[v]", "-an", "-frames:v", str(n),
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-pix_fmt", "yuv420p", "-r", rate, out]
    return args


def prerender(template, sec, tmp):
    """Composite every slot with a copied layout. Returns (template copy, warnings, slots done)."""
    t = copy.deepcopy(template)
    tt = t["template"]
    W, H = int(tt["width"]), int(tt["height"])
    fr = media.fps_fraction(tt["fps"])
    rate, fps = f"{fr.numerator}/{fr.denominator}", float(fr)
    by = {s["slot"]: s for s in sec.get("slots") or []}
    warnings, done = [], []
    for s in tt["slots"]:
        ls = by.get(s["index"])
        if not ls or ls["type"] == "full" or not ls.get("apply", True):
            continue
        main = s.get("fill")
        if main and not os.path.isfile(main.get("path", "")):
            main = None
        extra = [p for p in ls["panels"] if p["id"] > 1 and p.get("fill") and os.path.isfile(p["fill"].get("path", ""))]
        if not main and not extra:
            continue                      # nothing of mine in this slot: Layer 1b's placeholder
        n = s["frames"] + 1
        out = os.path.join(tmp, f"layout_slot{s['index']}.mp4")
        res = subprocess.run(composite_command(ls, main, W, H, rate, fps, n, out), capture_output=True, text=True)
        if res.returncode != 0:
            warnings.append(f"slot {s['index']}: layout failed, using the clip full screen ({res.stderr.strip()[-300:]})")
            continue
        s["fill"] = {"path": out, "kind": "video", "in": 0.0, "layout_from": main["path"] if main else None}
        done.append({"slot": s["index"], "type": ls["type"], "panels": len(ls["panels"]),
                     "filled": [p["id"] for p in ls["panels"] if (p["id"] == 1 and main) or (p["id"] > 1 and p.get("fill"))]})
    return t, warnings, done
