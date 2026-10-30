"""Layer 11: transitions between slots (cut, crossfade, dip to black, flash, whip, zoom, glitch).

How it works (stdlib + ffmpeg only; no OpenCV, no ML):

1. **Measure.** ffmpeg decodes the reel once to 72x128 gray. For every frame: mean brightness,
   horizontal and vertical detail (mean |step| between neighbouring pixels), and the change from the
   frame before. Around each of Layer 1's cuts, frames are also decoded in colour at 144x256 to look for
   colour channels that slid apart (RGB split) and for added noise.
2. **Classify each cut** from the frames around it, compared with calm frames ~0.4 s before and after:
   - flash:     the picture goes much brighter (to white, or a bright colour) and back
   - dip:       it goes dark (to black) and back
   - glitch:    red and blue edges slide apart sideways, noise or torn bands appear for a few frames
   - whip:      detail across one direction collapses (motion blur) while the picture slides; the
                slide gives the direction
   - zoom:      the picture scales up (or down) fast, frame after frame, through the cut
   - crossfade: the in-between frames are a mix of the two shots: frame(c) ~ (frame(c-k) + frame(c+k)) / 2
                and nothing explains it as camera motion
   - cut:       none of the above
   Each transition gets its frames (start, end), length and the boundary inside it.
3. **Fix Layer 1's slots.** Layer 1 only finds hard cuts. A crossfade has none, so it is found by the
   same mix test run over the whole reel ("hidden" transitions). A flash, dip or whip often gives Layer 1
   two or three cuts (into and out of the white, the blur): they are merged into one boundary.
   `cuts_json()` returns Layer 1's cut list with these fixes, and the `template` command builds the slots
   from it.
4. **Render** (see `build_command`). Every slot boundary gets its transition, centred on the boundary
   so no slot moves: a crossfade blends `pre` frames of the next clip (taken from before its in-point,
   or its first frame held) with `post` extra frames of the clip before (ffmpeg `xfade`); flash and dip
   fade the two clips into and out of the colour (`fade`); whip slides with wrap-around and blurs along
   the slide (`geq` + `gblur`); zoom scales in from the centre and settles (`geq` + `gblur`); glitch
   splits the colour channels, tears bands sideways and adds noise (`rgbashift`, `geq`, `noise`).

Template JSON: a `transitions` section with `boundaries[]` (index, after_slot, frame, time, type, label,
pre, post, start, end, duration, direction, color, confidence, evidence, apply, source), `hidden[]`,
`layer1` (cuts found by Layer 1 and what was changed), `counts`, `summary`, `enabled`.
"""

import copy
import math
import os
import re
from operator import itemgetter, mul, sub
from statistics import median

from . import media
from . import template as tpl

VERSION = 1
AW, AH = 72, 128                 # gray analysis frame
CW, CH = 144, 256                # colour frames near cuts (RGB split, noise)
WIN = 15                         # frames looked at on each side of a cut
TYPES = ("cut", "crossfade", "dip", "flash", "whip", "zoom", "glitch")
ICON = {"cut": "|", "crossfade": "⨯", "dip": "◐", "flash": "✸", "whip": "⇶", "zoom": "⊕", "glitch": "▚"}
NAME = {"cut": "hard cut", "crossfade": "crossfade", "dip": "dip to colour", "flash": "flash",
        "whip": "whip", "zoom": "zoom", "glitch": "glitch"}
DIRECTIONS = {"whip": ("left", "right", "up", "down"), "zoom": ("in", "out")}
DEFAULT = {"crossfade": 0.5, "dip": 0.4, "flash": 0.2, "whip": 0.27, "zoom": 0.33, "glitch": 0.2}
MAX_SECONDS = 2.0

# thresholds (gray levels 0-255 unless noted)
FLASH_RISE = 40                  # flash: this much brighter than both sides ...
FLASH_MIN = 150                  # ... and at least this bright
DIP_DROP = 30                    # dip: this much darker than both sides ...
DIP_MAX = 60                     # ... and at most this bright
MIX_RATIO = 0.3                  # crossfade: |frame - mix| <= 30 % of |A - B|
MIX_CHANGE = 10.0                # ... and A and B differ by >= this (mean |diff|)
MIX_SPREAD = 0.5                 # ... and no single frame step carries more than half the change
MIX_MOTION = 0.5                 # ... and the best shift of A explains < 50 % of it (not a pan)
WHIP_ANISO = 0.55                # whip: detail along the slide < 55 % of detail across it (vs calm)
WHIP_BLUR = 0.75                 # ... and the frame is less detailed than the calm frames
ZOOM_STEP = 0.04                 # zoom: >= 4 % scale change per frame ...
ZOOM_GAIN = 0.85                 # ... that fits >= 15 % better than no zoom
SPLIT_GAIN = 0.08                # glitch: red/blue edges line up better shifted than in place
NOISE_GAIN = 1.5                 # glitch: fine detail jumps to 1.5x the calm frames
MATCH = 2                        # a template boundary within 2 frames of a transition gets it


class TransitionError(ValueError):
    pass


_layer1_cuts = tpl.cuts_from_video     # Layer 1 (phase-01), before any patching


# ------------------------------------------------------------------ measuring

def _decode(video, w, h, fmt, keep=None):
    size = w * h * (3 if fmt == "rgb24" else 1)
    cmd = [media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", video, "-an", "-vf",
           f"scale={w}:{h}:flags=area,format={fmt}", "-fps_mode", "passthrough", "-f", "rawvideo", "-"]
    if keep is None:
        return list(media._read_frames(cmd, size))
    return {i: f for i, f in enumerate(media._read_frames(cmd, size)) if i in keep}


def _mad(a, b):
    return sum(map(abs, map(sub, a, b))) / max(1, len(a))


_SMALL = [y * AW + x for y in range(0, AH, 2) for x in range(0, AW, 2)]
SW, SH = AW // 2, AH // 2


class Frames:
    """Per-frame measurements of a reel (gray 72x128 + 36x64)."""

    def __init__(self, gray, fps):
        self.fps = fps
        self.gray = gray
        get = itemgetter(*_SMALL)
        self.small = [bytes(get(f)) for f in gray]
        self.n = n = len(gray)
        self.L = [sum(f) / len(f) for f in gray]
        self.gx = [_mad(f[1:], f[:-1]) + 0.05 for f in gray]
        self.gy = [_mad(f[AW:], f[:-AW]) + 0.05 for f in gray]
        self.d = [0.0] + [_mad(self.small[i - 1], self.small[i]) for i in range(1, n)]
        self.color = {}

    def mix(self, c, k):
        """(change A->B, |frame c - mix| / change) for A = frame c-k, B = frame c+k."""
        a, b, m = self.small[c - k], self.small[c + k], self.small[c]
        D = _mad(a, b)
        if D < 1e-6:
            return 0.0, 1.0
        R = sum(abs(2 * z - x - y) for x, y, z in zip(a, b, m)) / (2 * len(m))
        return D, R / D


def _shift_mad(a, b, w, h, r=4):
    """Smallest mean |diff| of b against a shifted by up to r px (interior only)."""
    best = 1e9
    rows = range(r, h - r, 2)
    for dy in range(-r, r + 1, 2):
        for dx in range(-r, r + 1, 2):
            tot, cnt = 0, 0
            for y in rows:
                ra = a[(y + dy) * w + r + dx:(y + dy) * w + w - r + dx]
                rb = b[y * w + r:y * w + w - r]
                tot += sum(map(abs, map(sub, ra, rb)))
                cnt += len(rb)
            best = min(best, tot / cnt)
    return best


def _profile_shift(pa, pb, r):
    """Shift s (|s| <= r) that best maps profile pa onto pb (pb[x] ~ pa[x - s])."""
    n = len(pa)
    best, bs = 1e9, 0
    for s in range(-r, r + 1):
        lo, hi = max(0, s), min(n, n + s)
        if hi - lo < n // 2:
            continue
        e = _mad(pb[lo:hi], pa[lo - s:hi - s])
        if e < best:
            best, bs = e, s
    return bs


_SCALES = [round(0.80 + 0.025 * i, 3) for i in range(21)]     # 0.80 ... 1.30
_SCALE_IDX = {}


def _scale_maps():
    if not _SCALE_IDX:
        cx, cy = (AW - 1) / 2, (AH - 1) / 2
        inner = [(x, y) for y in range(22, AH - 22, 2) for x in range(12, AW - 12, 2)]
        for s in _SCALES:
            src = [int(round(cy + (y - cy) / s)) * AW + int(round(cx + (x - cx) / s)) for x, y in inner]
            _SCALE_IDX[s] = itemgetter(*src)
        _SCALE_IDX["dst"] = itemgetter(*[y * AW + x for x, y in inner])
    return _SCALE_IDX


def _scale_step(fa, fb):
    """(best scale s, error at s / error at 1): fb ~ fa magnified by s about the centre."""
    m = _scale_maps()
    dst = m["dst"](fb)
    errs = {s: _mad(m[s](fa), dst) for s in _SCALES}
    s = min(errs, key=errs.get)
    return s, errs[s] / max(1e-6, errs[1.0])


def _color_measures(rgb):
    """(RGB split score, best R/B shift px at 144 wide, fine detail) of a 144x256 rgb frame."""
    R, G, B = rgb[0::3], rgb[1::3], rgb[2::3]
    num = {s: 0 for s in range(-14, 15)}
    nr = nb = 0
    hf = 0
    for y in range(4, CH - 4, 8):
        r = R[y * CW:(y + 1) * CW]
        b = B[y * CW:(y + 1) * CW]
        g = G[y * CW:(y + 1) * CW]
        dr = list(map(sub, r[1:], r[:-1]))
        db = list(map(sub, b[1:], b[:-1]))
        hf += sum(map(abs, map(sub, g[1:], g[:-1])))
        nr += sum(map(mul, dr, dr))
        nb += sum(map(mul, db, db))
        m = len(dr)
        for s in num:
            if s >= 0:
                num[s] += sum(map(mul, dr[s:], db[:m - s]))
            else:
                num[s] += sum(map(mul, dr[:m + s], db[-s:]))
    norm = math.sqrt(max(1, nr) * max(1, nb))
    c = {s: v / norm for s, v in num.items()}
    best = max((s for s in c if abs(s) >= 2), key=lambda s: c[s])
    return c[best] - c[0], best, hf / (len(range(4, CH - 4, 8)) * (CW - 1))


# ------------------------------------------------------------------ classifying

def _side(vals, lo, hi):
    vals = [v for v in vals[max(0, lo):max(0, hi)]]
    return median(vals) if vals else None


def _calm(fr, c):
    """Indices of calm reference frames before and after a boundary at c."""
    a = [j for j in range(c - WIN, c - WIN + 4) if 0 <= j < fr.n]
    b = [j for j in range(c + WIN - 4, c + WIN) if 0 <= j < fr.n]
    return a or [max(0, c - 2)], b or [min(fr.n - 1, c + 1)]


def _luma(fr, c):
    """Flash or dip around c: (type, lo, hi, color-ish, strength) or None."""
    A, B = _calm(fr, c)
    la, lb = median(fr.L[j] for j in A), median(fr.L[j] for j in B)
    near = range(max(0, c - 8), min(fr.n, c + 8))
    jmax = max(near, key=lambda j: fr.L[j])
    jmin = min(near, key=lambda j: fr.L[j])
    up = fr.L[jmax] - max(la, lb)
    down = min(la, lb) - fr.L[jmin]
    if up >= FLASH_RISE and fr.L[jmax] >= FLASH_MIN:
        kind, j0, ex = "flash", jmax, up
    elif down >= DIP_DROP and fr.L[jmin] <= DIP_MAX:
        kind, j0, ex = "dip", jmin, down
    else:
        return None

    def dev(j):
        base = la if j < j0 else lb
        return (fr.L[j] - base) if kind == "flash" else (base - fr.L[j])
    lo = hi = j0
    while lo - 1 > c - WIN and dev(lo - 1) > 0.12 * ex:
        lo -= 1
    while hi + 1 < min(fr.n, c + WIN) and dev(hi + 1) > 0.12 * ex:
        hi += 1
    return kind, lo, hi, j0, min(1.0, ex / (2 * (FLASH_RISE if kind == "flash" else DIP_DROP)))


def _glitch(fr, c):
    A, B = _calm(fr, c)
    ref = {}
    for side, idx in (("a", A), ("b", B)):
        ms = [fr.color[j] for j in idx if j in fr.color]
        ref[side] = (median(m[0] for m in ms), median(m[2] for m in ms)) if ms else (0.0, 1.0)
    flagged, ev = [], []
    for j in range(max(0, c - 8), min(fr.n, c + 8)):
        if j not in fr.color:
            continue
        split, shift, hf = fr.color[j]
        rs, rh = ref["a" if j < c else "b"]
        hit = (split - rs >= SPLIT_GAIN and abs(shift) >= 2) or hf >= NOISE_GAIN * max(0.5, rh)
        if hit:
            flagged.append(j)
            ev.append({"frame": j, "rgb_split": round(split - rs, 3), "split_px": shift,
                       "noise": round(hf / max(0.5, rh), 2)})
    if len(flagged) < 2:
        return None
    return "glitch", flagged[0], flagged[-1], None, min(1.0, len(flagged) / 4), ev


def _whip(fr, c):
    A, B = _calm(fr, c)
    ref = {"a": (median(fr.gx[j] for j in A), median(fr.gy[j] for j in A)),
           "b": (median(fr.gx[j] for j in B), median(fr.gy[j] for j in B))}
    hor, ver = [], []
    for j in range(max(0, c - 8), min(fr.n, c + 8)):
        gx0, gy0 = ref["a" if j < c else "b"]
        rx, ry = fr.gx[j] / gx0, fr.gy[j] / gy0
        if rx < WHIP_ANISO * ry and rx < WHIP_BLUR:
            hor.append(j)
        elif ry < WHIP_ANISO * rx and ry < WHIP_BLUR:
            ver.append(j)
    js, axis = (hor, "x") if len(hor) >= len(ver) else (ver, "y")
    if len(js) < 2 or min(abs(j - c + 0.5) for j in js) > 3:
        return None
    lo, hi = js[0], js[-1]
    shifts = []
    for j in range(max(1, lo), min(fr.n, hi + 1)):
        if j == c:
            continue             # the cut itself is not motion
        fa, fb = fr.gray[j - 1], fr.gray[j]
        if axis == "x":
            pa = [sum(fa[y * AW + x] for y in range(0, AH, 2)) / (AH / 2) for x in range(AW)]
            pb = [sum(fb[y * AW + x] for y in range(0, AH, 2)) / (AH / 2) for x in range(AW)]
            shifts.append(_profile_shift(pa, pb, AW // 3))
        else:
            pa = [sum(fa[y * AW:(y + 1) * AW]) / AW for y in range(AH)]
            pb = [sum(fb[y * AW:(y + 1) * AW]) / AW for y in range(AH)]
            shifts.append(_profile_shift(pa, pb, AH // 3))
    s = median(shifts) if shifts else 0
    if axis == "x":
        direction = "left" if s < 0 else "right"
    else:
        direction = "up" if s < 0 else "down"
    return "whip", lo, hi, direction, min(1.0, len(js) / 4), {"blurred_frames": js, "axis": axis,
                                                              "slide_px_per_frame": s * 1080 / AW}


def _zoom(fr, c):
    steps = []
    for j in range(max(0, c - 8), min(fr.n - 1, c + 7)):
        if j + 1 == c:
            continue
        s, gain = _scale_step(fr.gray[j], fr.gray[j + 1])
        if abs(s - 1) >= ZOOM_STEP - 1e-9 and gain <= ZOOM_GAIN:
            steps.append((j, s))
    if len(steps) < 2:
        return None
    before = [s for j, s in steps if j < c]
    if before:
        direction = "in" if median(before) > 1 else "out"
    else:
        direction = "out" if median(s for _, s in steps) < 1 else "in"
    return ("zoom", steps[0][0], steps[-1][0] + 1, direction, min(1.0, len(steps) / 4),
            {"scale_per_frame": [[j, s] for j, s in steps]})


def _crossfade_at(fr, c, ks=(2, 3, 4, 6, 8, 10, 12, 15)):
    """Best mix test around c: (ratio, k, centre, change) or None."""
    best = None
    for cc in range(c - 2, c + 3):
        for k in ks:
            if cc - k < 0 or cc + k >= fr.n:
                continue
            D, r = fr.mix(cc, k)
            if D < MIX_CHANGE or r > MIX_RATIO:
                continue
            steps = fr.d[cc - k + 1:cc + k + 1]
            if max(steps) > MIX_SPREAD * D:
                continue
            if best is None or r < best[0]:
                best = (r, k, cc, D)
    if best is None:
        return None
    r, k, cc, D = best
    mc = _shift_mad(fr.small[cc - k], fr.small[cc + k], SW, SH)
    if mc < MIX_MOTION * D:
        return None              # one shot moving, not two shots mixing
    return best


def _crossfade_span(fr, cc, k):
    """Frames of a mix around centre cc: alpha of every frame between A and B."""
    K = min(k + 4, cc, fr.n - 1 - cc)
    a, b = fr.small[cc - K], fr.small[cc + K]
    ab = list(map(sub, b, a))
    den = sum(map(mul, ab, ab)) or 1
    alpha = {}
    for j in range(cc - K, cc + K + 1):
        alpha[j] = sum(map(mul, map(sub, fr.small[j], a), ab)) / den
    inside = [j for j in alpha if 0.1 < alpha[j] < 0.9]
    if not inside:
        return cc, cc - 1, cc
    dur = max(1, int(round(len(inside) / 0.8)))
    # where alpha crosses 0.5
    js = sorted(alpha)
    mid = cc
    for j0, j1 in zip(js, js[1:]):
        if alpha[j0] < 0.5 <= alpha[j1]:
            mid = j1 if (alpha[j1] - 0.5) < (0.5 - alpha[j0]) else j0
            mid = j0 + (0.5 - alpha[j0]) / max(1e-6, alpha[j1] - alpha[j0])
            break
    lo = int(round(mid - dur / 2))
    return lo, lo + dur - 1, alpha


def classify(fr, c):
    """The transition around a Layer 1 cut at frame c (first frame of the next shot)."""
    for test in (_luma, _glitch, _whip, _zoom):
        r = test(fr, c)
        if r:
            ev = r[5] if len(r) > 5 else {}
            extra = {"color": None, "direction": None}
            if r[0] in ("flash", "dip"):
                extra["color"] = _peak_color(fr, r[3])
            elif r[0] in ("whip", "zoom"):
                extra["direction"] = r[3]
            return dict(type=r[0], lo=r[1], hi=r[2], confidence=round(r[4], 2), evidence=ev, **extra)
    x = _crossfade_at(fr, c)
    if x:
        lo, hi, alpha = _crossfade_span(fr, x[2], x[1])
        return dict(type="crossfade", lo=lo, hi=hi, confidence=round(min(1.0, (MIX_RATIO - x[0]) / MIX_RATIO + 0.4), 2),
                    evidence={"mix_ratio": round(x[0], 3), "change": round(x[3], 1)}, color=None, direction=None)
    return dict(type="cut", lo=c, hi=c - 1, confidence=1.0, evidence={}, color=None, direction=None)


def _peak_color(fr, j):
    f = fr.color.get(j)
    if f is None:
        v = int(round(fr.L[j]))
        return "#{0:02x}{0:02x}{0:02x}".format(max(0, min(255, v)))
    n = len(f) // 3
    r, g, b = (sum(f[i::3]) / n for i in range(3))
    # snap near-white / near-black to pure (a fade's peak frame is rarely exactly 255 or 0)
    if min(r, g, b) > 225:
        return "#ffffff"
    if max(r, g, b) < 30:
        return "#000000"
    return "#{:02x}{:02x}{:02x}".format(int(r), int(g), int(b))


# ------------------------------------------------------------------ scanning a whole reel

def _hidden(fr, cut_frames):
    """Mixes, dips and flashes with no Layer 1 cut near them (a gradual change Layer 1 can't see)."""
    near = set()
    for c in cut_frames:
        near.update(range(c - 6, c + 7))
    cands = []
    for c in range(3, fr.n - 3):
        if c in near:
            continue
        L = fr.L
        for k in (3, 5, 8, 12):
            if c - k < 0 or c + k >= fr.n:
                continue
            if (L[c] - max(L[c - k], L[c + k]) >= FLASH_RISE and L[c] >= FLASH_MIN) or \
               (min(L[c - k], L[c + k]) - L[c] >= DIP_DROP and L[c] <= DIP_MAX):
                if _mad(fr.small[c - k], fr.small[c + k]) >= MIX_CHANGE / 2 or True:
                    cands.append((0.0, c))
                break
            D, r = fr.mix(c, k)
            if D >= MIX_CHANGE and r <= MIX_RATIO and max(fr.d[c - k + 1:c + k + 1]) <= MIX_SPREAD * D:
                cands.append((r, c))
                break
    out = []
    for r, c in sorted(cands):
        if any(abs(c - o) < 8 for o in out):
            continue
        out.append(c)
    return sorted(out)


def scan(video, cuts=None):
    """Measure a reel and find every transition. Returns a dict (not JSON-safe: frames inside)."""
    info = media.probe(video)
    fps = float(info["fps"])
    if cuts is None:
        cuts = _layer1_cuts(video)
    timing = cuts.get("timing", cuts)
    l1 = [int(c["frame"]) for c in timing.get("cuts", [])]
    gray = _decode(video, AW, AH, "gray")
    if not gray:
        raise TransitionError(f"no video frames in {video}")
    fr = Frames(gray, fps)
    hidden = _hidden(fr, l1)
    keep = set()
    for c in l1 + hidden:
        keep.update(range(c - WIN - 1, c + WIN + 1))
    for j, f in _decode(video, CW, CH, "rgb24", keep).items():
        fr.color[j] = _color_measures(f)
    groups = []
    for c in l1:
        g = classify(fr, c)
        g["cuts"] = [c]
        groups.append(g)
    for c in hidden:
        g = classify(fr, c)
        if g["type"] in ("crossfade", "dip", "flash"):
            g["cuts"] = []
            g["hidden"] = True
            groups.append(g)
    groups = _merge(groups)
    for g in groups:
        g["frame"] = _boundary_frame(g)
    return {"video": video, "fps": fps, "frames": fr.n, "width": int(info["width"]), "height": int(info["height"]),
            "layer1": timing, "layer1_cuts": l1, "groups": groups, "measure": fr}


def _merge(groups):
    """Transitions whose frames overlap are one transition (e.g. Layer 1 cut into and out of a flash)."""
    groups.sort(key=lambda g: (min(g["lo"], *(g["cuts"] or [g["lo"]])), g["type"] == "cut"))
    out = []
    for g in groups:
        span = (min([g["lo"]] + g["cuts"]), max([g["hi"]] + [c - 1 for c in g["cuts"]]))
        prev = out[-1] if out else None
        if prev is not None:
            pspan = prev["_span"]
            touch = span[0] <= pspan[1] + 1 and (g["type"] != "cut" or prev["type"] != "cut")
            inside = any(prev["lo"] <= c <= prev["hi"] + 1 for c in g["cuts"]) or \
                any(g["lo"] <= c <= g["hi"] + 1 for c in prev["cuts"])
            if touch and (inside or g.get("hidden") or prev.get("hidden") or
                          (g["type"] == prev["type"] and g["type"] != "cut")):
                keep, drop = (prev, g) if (prev["type"] != "cut" and (g["type"] == "cut" or prev["confidence"] >= g["confidence"])) else (g, prev)
                merged = dict(keep)
                merged["cuts"] = sorted(set(prev["cuts"] + g["cuts"]))
                if keep["type"] == drop["type"]:
                    merged["lo"], merged["hi"] = min(prev["lo"], g["lo"]), max(prev["hi"], g["hi"])
                merged.pop("hidden", None) if merged["cuts"] else None
                merged["_span"] = (min(span[0], pspan[0]), max(span[1], pspan[1]))
                out[-1] = merged
                continue
        g["_span"] = span
        out.append(g)
    for g in out:
        g.pop("_span", None)
    return out


def _boundary_frame(g):
    """Where the next slot starts: Layer 1's cut if there is exactly one inside, else the middle."""
    if g["type"] == "cut":
        return g["cuts"][0]
    inside = [c for c in g["cuts"] if g["lo"] <= c <= g["hi"] + 1]
    if len(inside) == 1 and g["type"] in ("glitch", "zoom", "whip"):
        return inside[0]
    return g["lo"] + int(round((g["hi"] - g["lo"] + 1) / 2))


def cuts_json(sc):
    """Layer 1's cut JSON with the transitions' fixes: merged cuts and hidden crossfades/dips."""
    timing = copy.deepcopy(sc["layer1"])
    fps, n = sc["fps"], sc["frames"]
    frames = sorted({g["frame"] for g in sc["groups"] if 0 < g["frame"] < n})
    old = {c["frame"]: c for c in timing.get("cuts", [])}
    timing["cuts"] = [old.get(f) or {"frame": f, "time": round(f / fps, 2), "score": None, "transition": True}
                      for f in frames]
    bounds = [0] + frames
    dur = timing.get("duration") or n / fps
    clips = []
    for k, f0 in enumerate(bounds):
        f1 = bounds[k + 1] if k + 1 < len(bounds) else n
        start, end = round(f0 / fps, 2), (round(f1 / fps, 2) if k + 1 < len(bounds) else dur)
        clips.append({"index": k + 1, "start": start, "end": end, "length": round(end - start, 2),
                      "start_frame": f0, "end_frame": f1 - 1})
    timing["clips"] = clips
    out = {"version": 1, "source": timing.get("video", os.path.basename(sc["video"])), "timing": timing}
    return out


# ------------------------------------------------------------------ the template section

def _entry(index, k, C, fps, g, source="detected"):
    t = g["type"]
    pre, post = (C - g["lo"], g["hi"] + 1 - C) if t != "cut" else (0, 0)
    pre, post = max(0, pre), max(0, post)
    if t != "cut" and pre + post == 0:
        pre = post = 1
    e = {"index": index, "after_slot": k, "before_slot": k + 1, "frame": C, "time": round(C / fps, 4),
         "type": t, "pre": pre, "post": post, "direction": g.get("direction"), "color": g.get("color"),
         "confidence": g.get("confidence", 1.0), "evidence": g.get("evidence") or {}, "apply": t != "cut",
         "source": source}
    if g.get("cuts") is not None:
        e["evidence"] = dict(e["evidence"], layer1_cuts=[round(c / fps, 4) for c in g["cuts"]])
    return _timing(e, fps)


def _timing(e, fps):
    e["start"] = round((e["frame"] - e["pre"]) / fps, 4)
    e["end"] = round((e["frame"] + e["post"]) / fps, 4)
    e["duration"] = round((e["pre"] + e["post"]) / fps, 4)
    e["label"] = label(e)
    return e


def label(e):
    t = e["type"]
    if t == "cut":
        return "hard cut"
    d = f"{e['duration']:.2f} s"
    if t in ("whip", "zoom"):
        return f"{t} {e.get('direction') or ''} {d}".replace("  ", " ")
    if t in ("flash", "dip"):
        word = "flash" if t == "flash" else "dip"
        c = (e.get("color") or "").lower()
        col = {"#ffffff": "white", "#000000": "black"}.get(c, c)
        return f"{word} to {col} {d}" if t == "dip" else f"{col} flash {d}"
    return f"{t} {d}"


def analyze(video, template, sc=None):
    """The `transitions` section for a template built from `video`."""
    sc = sc or scan(video)
    fps = float(media.fps_fraction(template["template"]["fps"]))
    slots = template["template"]["slots"]
    fr = sc["measure"]
    used, bounds = set(), []
    for k in range(1, len(slots)):
        C = slots[k]["start_frame"]
        g = min((g for g in sc["groups"] if abs(g["frame"] - C) <= MATCH),
                key=lambda g: abs(g["frame"] - C), default=None)
        if g is None:
            g = classify(fr, C) if 0 < C < fr.n else {"type": "cut", "lo": C, "hi": C - 1, "confidence": 0.5}
            g["cuts"] = None
            e = _entry(k, k, C, fps, g, source="detected at the template's cut")
        else:
            used.add(id(g))
            e = _entry(k, k, C, fps, g)
        bounds.append(e)
    hidden = []
    for g in sc["groups"]:
        if id(g) in used or g["type"] == "cut":
            continue
        h = _entry(0, 0, g["frame"], fps, g)
        h["note"] = ("inside a slot: the template has no boundary here. Rebuild it with "
                     "`reelcopier11.py template` to split the slot")
        hidden.append({k: h[k] for k in ("frame", "time", "type", "label", "start", "end", "duration", "note")})
    l1 = sc["layer1_cuts"]
    final = {s["start_frame"] for s in slots[1:]}
    sec = {"version": VERSION, "enabled": True, "fps": template["template"]["fps"], "boundaries": bounds,
           "hidden": hidden,
           "layer1": {"cuts": [round(c / fps, 4) for c in l1],
                      "merged": [round(c / fps, 4) for c in l1 if c not in final],
                      "added": [round(c / fps, 4) for c in sorted(final - set(l1))]}}
    return refresh(sec)


def refresh(sec):
    counts = {t: 0 for t in TYPES}
    for b in sec["boundaries"]:
        counts[b["type"]] += 1
    sec["counts"] = counts
    sec["summary"] = summary_line(sec)
    return sec


def summary_line(sec):
    c = sec["counts"]
    n = len(sec["boundaries"])
    special = n - c["cut"]
    if not n:
        return "one slot: no transitions"
    if not special:
        return f"all {n} boundaries are hard cuts"
    parts = [f"{c[t]} {NAME[t] if c[t] == 1 or t == 'cut' else NAME[t] + ('es' if NAME[t].endswith('h') else 's')}"
             for t in TYPES if c.get(t)]
    return f"{n} boundaries: " + ", ".join(parts)


def summary_text(sec):
    lines = ["Transitions: " + sec["summary"] + ("" if sec.get("enabled", True) else " [layer off]")]
    for b in sec["boundaries"]:
        line = (f"  {b['index']:>2}. slot {b['after_slot']} -> {b['before_slot']} at {b['time']:.2f} s  "
                f"{ICON[b['type']]} {b['label']}")
        if b["type"] != "cut":
            line += f" ({b['start']:.2f}-{b['end']:.2f} s) · confidence {b.get('confidence', 1):.2f}"
            line += "" if b.get("apply", True) else " (not copied)"
        lines.append(line)
    l1 = sec.get("layer1") or {}
    if l1.get("merged"):
        lines.append("  Layer 1 cuts merged into a transition: " + ", ".join(f"{t:.2f}" for t in l1["merged"]))
    if l1.get("added"):
        lines.append("  boundaries added where Layer 1 saw no cut: " + ", ".join(f"{t:.2f}" for t in l1["added"]))
    for h in sec.get("hidden") or []:
        lines.append(f"  inside a slot at {h['time']:.2f} s: {h['label']} ({h['note']})")
    return "\n".join(lines)


# ------------------------------------------------------------------ edits

def _hexcolor(c):
    c = (c or "").strip()
    if not re.fullmatch(r"#?[0-9a-fA-F]{6}", c):
        raise TransitionError(f"bad colour {c!r} (use #rrggbb)")
    return "#" + c.lstrip("#").lower()


def find(sec, index):
    for b in sec["boundaries"]:
        if b["index"] == int(index):
            return b
    raise TransitionError(f"no boundary {index} (1..{len(sec['boundaries'])})")


def clean(entry, sec):
    """A validated boundary from an edit (CLI or page)."""
    if not isinstance(entry, dict):
        raise TransitionError("a transition must be an object")
    try:
        cur = copy.deepcopy(find(sec, int(entry.get("index"))))
    except (TypeError, ValueError):
        raise TransitionError(f"bad boundary index {entry.get('index')!r}")
    fps = float(media.fps_fraction(sec.get("fps") or "30/1"))
    t = entry.get("type", cur["type"])
    if t not in TYPES:
        raise TransitionError(f"bad transition type {t!r} (one of {', '.join(TYPES)})")
    changed = t != cur["type"]
    cur["type"] = t
    if t == "cut":
        cur["pre"] = cur["post"] = 0
    else:
        dur = entry.get("duration")
        if dur is None and (changed or cur["pre"] + cur["post"] == 0):
            dur = DEFAULT[t]
        if dur is not None:
            try:
                dur = float(dur)
            except (TypeError, ValueError):
                raise TransitionError(f"bad duration {dur!r}")
            if not (0 < dur <= MAX_SECONDS):
                raise TransitionError(f"duration must be > 0 and <= {MAX_SECONDS} s")
            n = max(2, int(round(dur * fps)))
            cur["pre"], cur["post"] = n // 2, n - n // 2
    if t in DIRECTIONS:
        d = entry.get("direction", cur.get("direction") if not changed else None) or DIRECTIONS[t][0]
        if d not in DIRECTIONS[t]:
            raise TransitionError(f"bad {t} direction {d!r} (one of {', '.join(DIRECTIONS[t])})")
        cur["direction"] = d
    else:
        cur["direction"] = None
    if t in ("flash", "dip"):
        col = entry.get("color", cur.get("color") if not changed else None) or ("#ffffff" if t == "flash" else "#000000")
        cur["color"] = _hexcolor(col)
    else:
        cur["color"] = None
    if "apply" in entry:
        cur["apply"] = bool(entry["apply"])
    elif changed:
        cur["apply"] = t != "cut"
    if changed or "duration" in entry or "direction" in entry or "color" in entry:
        cur["source"] = "edited"
    return _timing(cur, fps)


def set_boundaries(sec, entries):
    cleaned = [clean(e, sec) for e in entries]
    by = {b["index"]: i for i, b in enumerate(sec["boundaries"])}
    for c in cleaned:
        sec["boundaries"][by[c["index"]]] = c
    return refresh(sec)


def check(sec, template=None):
    """Warnings for the page and the render result."""
    out = []
    if not sec or not sec.get("enabled", True):
        return out
    slots = template["template"]["slots"] if template else None
    for b in sec["boundaries"]:
        if b["type"] == "cut" or not b.get("apply", True):
            continue
        if b.get("confidence", 1) < 0.6 and b.get("source") == "detected":
            out.append({"level": "info", "boundary": b["index"],
                        "message": f"boundary {b['index']} ({b['time']:.2f} s): {b['label']} found with low "
                                   f"confidence ({b['confidence']:.2f}); check it"})
        if slots and b["type"] == "crossfade":
            for k, side in ((b["after_slot"], "before"), (b["before_slot"], "after")):
                if 1 <= k <= len(slots):
                    f = slots[k - 1].get("fill")
                    if f and f.get("kind") == "photo":
                        continue
                    if f is None:
                        continue
                    if side == "after" and float(f.get("in") or 0) * float(media.fps_fraction(sec.get("fps") or "30/1")) < b["pre"]:
                        out.append({"level": "info", "boundary": b["index"],
                                    "message": f"boundary {b['index']}: the crossfade starts {b['pre']} frames before "
                                               f"slot {k}; its clip's in-point is too early for that, so its first "
                                               f"frame is held (set an in-point of >= {b['pre'] / float(media.fps_fraction(sec.get('fps') or '30/1')):.2f} s)"})
    return out


# ------------------------------------------------------------------ render

def plan(template, sec):
    """The boundaries to render, with lengths clamped so every slot keeps >= 1 frame of its own."""
    slots = template["template"]["slots"]
    n = len(slots)
    out = {}
    if not sec or not sec.get("enabled", True):
        return out
    for b in sec["boundaries"]:
        k = b["after_slot"]
        if b["type"] == "cut" or not b.get("apply", True) or not (1 <= k < n):
            continue
        if slots[k]["start_frame"] != b["frame"]:
            continue             # the template's slots changed under it
        out[k] = {"type": b["type"], "pre": int(b["pre"]), "post": int(b["post"]),
                  "direction": b.get("direction"), "color": b.get("color") or ("#ffffff" if b["type"] == "flash" else "#000000"),
                  "index": b["index"]}
    for k in range(1, n + 1):                      # slot k: post of boundary k-1 + pre of boundary k
        frames = slots[k - 1]["frames"]
        a = out.get(k - 1, {}).get("post", 0)
        b = out.get(k, {}).get("pre", 0)
        if a + b > frames - 1 and a + b > 0:
            f = (frames - 1) / (a + b)
            if k - 1 in out:
                out[k - 1]["post"] = int(a * f)
            if k in out:
                out[k]["pre"] = int(b * f)
    return {k: v for k, v in out.items() if v["pre"] + v["post"] > 0}


def _hex0x(c):
    return "0x" + _hexcolor(c).lstrip("#")


def _effects(k, frames, head, tail, rate):
    """Filters for slot k's own stream (`frames` long): its head (transition in) and tail (out)."""
    fx = []
    if tail:
        P, a = tail["pre"], frames - tail["pre"]
        t = tail["type"]
        win = f"enable='gte(n,{a})'"
        if t in ("flash", "dip") and P:
            fx.append(f"fade=t=out:start_frame={a}:nb_frames={P}:color={_hex0x(tail['color'])}")
        elif t == "whip" and P:
            u = f"pow((N-{a}+1)/{P},2)"
            if tail["direction"] in ("left", "right"):
                sgn = 1 if tail["direction"] == "left" else -1
                fx.append(f"geq=lum='p(mod(X+{sgn}*0.6*W*{u}+8*W,W),Y)':{win}")
                fx.append(f"gblur=sigma=24:sigmaV=0.01:{win}")
            else:
                sgn = 1 if tail["direction"] == "up" else -1
                fx.append(f"geq=lum='p(X,mod(Y+{sgn}*0.6*H*{u}+8*H,H))':{win}")
                fx.append(f"gblur=sigma=0.01:sigmaV=24:{win}")
        elif t == "zoom" and P and tail["direction"] == "in":
            z = f"(1+0.6*pow((N-{a}+1)/{P},2))"
            fx.append(f"geq=lum='p(W/2+(X-W/2)/{z},H/2+(Y-H/2)/{z})':{win}")
            fx.append(f"gblur=sigma=6:{win}")
        elif t == "glitch" and P:
            fx += _glitch_fx(win)
    if head:
        P = head["post"]
        t = head["type"]
        win = f"enable='lt(n,{P})'"
        if t in ("flash", "dip") and P:
            fx.append(f"fade=t=in:start_frame=0:nb_frames={P}:color={_hex0x(head['color'])}")
        elif t == "whip" and P:
            u = f"pow(({P}-N)/{P},2)"
            if head["direction"] in ("left", "right"):
                sgn = -1 if head["direction"] == "left" else 1
                fx.append(f"geq=lum='p(mod(X+{sgn}*0.6*W*{u}+8*W,W),Y)':{win}")
                fx.append(f"gblur=sigma=24:sigmaV=0.01:{win}")
            else:
                sgn = -1 if head["direction"] == "up" else 1
                fx.append(f"geq=lum='p(X,mod(Y+{sgn}*0.6*H*{u}+8*H,H))':{win}")
                fx.append(f"gblur=sigma=0.01:sigmaV=24:{win}")
        elif t == "zoom" and P:
            z = f"(1+0.6*pow(({P}-N)/{P},2))"
            fx.append(f"geq=lum='p(W/2+(X-W/2)/{z},H/2+(Y-H/2)/{z})':{win}")
            fx.append(f"gblur=sigma=6:{win}")
        elif t == "glitch" and P:
            fx += _glitch_fx(win)
    return fx


def _glitch_fx(win):
    return [f"rgbashift=rh=-0.03*W:bh=0.03*W:{win}".replace("-0.03*W", "-32").replace("0.03*W", "32"),
            f"geq=lum='p(mod(X+0.05*W*sin(13*N+floor(Y*12/H)*2.7)+8*W,W),Y)':{win}",
            f"noise=alls=36:allf=t:{win}", "format=yuv420p"]


def rewrite(args, template, sec_plan, pads, rate):
    """Replace Layer 1b's final `concat` with the transitions. `pads[k]` = (head, tail) frames to hold."""
    i = args.index("-filter_complex")
    graph = args[i + 1].split(";\n")
    last = graph.pop()
    m = re.fullmatch(r"((?:\[\w+\])+)concat=n=(\d+):v=1:a=0\[v\]", last)
    if not m:
        raise TransitionError("unexpected Layer 1b filter graph (no final concat)")
    labels = re.findall(r"\[(\w+)\]", m.group(1))
    slots = template["template"]["slots"]
    n = len(slots)
    fps = float(media.fps_fraction(rate))
    out_lines = []
    for k in range(1, n + 1):
        head, tail = sec_plan.get(k - 1), sec_plan.get(k)
        hp, tp, own = pads[k]
        chain = [f"tpad=start_mode=clone:start={hp}" if hp else "", f"tpad=stop_mode=clone:stop={tp}" if tp else ""]
        chain = [c for c in chain if c]
        length = own
        h_eff = head if head and head["type"] != "crossfade" else None
        t_eff = tail if tail and tail["type"] != "crossfade" else None
        chain += _effects(k, length, h_eff, t_eff, rate)
        chain.append(f"fps={rate},setsar=1,format=yuv420p")
        out_lines.append(f"[s{k}]" + ",".join(chain) + f"[x{k}]")
    cur = "x1"
    for k in range(1, n):
        nxt, lab = f"x{k + 1}", f"j{k}"
        b = sec_plan.get(k)
        if b and b["type"] == "crossfade":
            C = slots[k]["start_frame"]
            out_lines.append(f"[{cur}][{nxt}]xfade=transition=fade:duration={(b['pre'] + b['post']) / fps:.6f}:"
                             f"offset={(C - b['pre']) / fps:.6f},fps={rate}[{lab}]")
        else:
            out_lines.append(f"[{cur}][{nxt}]concat=n=2:v=1:a=0,fps={rate}[{lab}]")
        cur = lab
    if "endcard" in labels:
        out_lines.append(f"[{cur}][endcard]concat=n=2:v=1:a=0[v]")
    else:
        out_lines.append(f"[{cur}]null[v]")
    args[i + 1] = ";\n".join(graph + out_lines)
    return args


def prepare(template, sec, fps):
    """(template copy with the crossfade handles added to the fills, plan, pads, warnings)."""
    p = plan(template, sec)
    t = copy.deepcopy(template)
    slots = t["template"]["slots"]
    pads, warnings = {}, []
    for k in range(1, len(slots) + 1):
        s = slots[k - 1]
        own = s["frames"]
        head = p.get(k - 1, {}).get("pre", 0) if p.get(k - 1, {}).get("type") == "crossfade" else 0
        tail = p.get(k, {}).get("post", 0) if p.get(k, {}).get("type") == "crossfade" else 0
        f = s.get("fill")
        hp = tp = 0
        if f and f.get("kind") == "video" and os.path.isfile(f["path"]):
            inp = float(f.get("in") or 0.0)
            if head and inp * fps >= head - 1e-6:
                f["in"] = round(inp - head / fps, 6)
                s["frames"] += head
            elif head:
                hp = head
                warnings.append(f"slot {k}: no footage before the in-point for the crossfade in; its first frame is held")
            s["frames"] += tail
        elif f:
            s["frames"] += tail
            hp = head
        else:
            hp, tp = head, tail
        pads[k] = (hp, tp, hp + s["frames"] + tp)
    return t, p, pads, warnings


def build_command(real_build, template, out_path, tmp, sec, **kw):
    """Layer 1b's render command (via `real_build`) with the transitions between the slots."""
    fps = float(tpl.fps_of(template))
    t, p, pads, warnings = prepare(template, sec, fps)
    args, w = real_build(t, out_path, tmp, **kw)
    if not p:
        return args, warnings + w
    rewrite(args, template, p, pads, template["template"]["fps"])
    return args, warnings + w


def placed(template, sec):
    p = plan(template, sec)
    fps = float(tpl.fps_of(template))
    slots = template["template"]["slots"]
    return [{"index": v["index"], "after_slot": k, "type": v["type"], "frame": slots[k]["start_frame"],
             "time": round(slots[k]["start_frame"] / fps, 4), "pre": v["pre"], "post": v["post"],
             "direction": v["direction"], "color": v["color"] if v["type"] in ("flash", "dip") else None}
            for k, v in sorted(p.items())]
