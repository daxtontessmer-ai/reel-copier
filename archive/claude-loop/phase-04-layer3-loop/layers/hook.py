"""Layer 2: hook pattern — break down the first 1 to 3 seconds of a reference Reel.

What it measures (stdlib + ffmpeg only, no ML/OCR):

  * cuts       how many cuts fall inside the hook window (from Layer 1's `timing` section),
               the pace that implies, and what kind each cut is:
                 - punch-in / punch-out  the new frame is a zoomed crop of the old one
                 - before-after          same framing, clearly different look (grade, light, season)
                 - jump cut              same framing and look, time skipped
                 - cut                   a different shot
  * text       whether on-screen text is there from the first frames (text-first) or the hook
               opens on picture alone (visual-first). Text is found with a stroke detector:
               rows with many short, sharp, high-contrast light-or-dark strokes that form a
               horizontal band and stay put between samples (burned-in text doesn't move
               while the picture behind it does). It cannot READ the text; the wording is a
               placeholder you type, and `classify_wording` labels it a question, a bold
               statement or a plain caption.
  * zoom       scale change inside each hook shot (2-D scale search with a projection-based
               shift, so pans aren't mistaken for zooms): fast zoom in/out, slow push-in /
               pull-out, or none.
  * motion     how much the picture moves in the first 0.5 s (still vs moving open).

Template JSON: adds a `hook` section (see `analyze`). Earlier sections are not touched.
"""

import math
import re
import subprocess
from operator import itemgetter, sub

from . import media

VERSION = 1
WINDOW = 3.0            # seconds analysed (spec: "the first 1 to 3 seconds")
MIN_WINDOW, MAX_WINDOW = 1.0, 3.0
TEXT_FIRST_S = 0.5      # text visible by then -> "text-first"

# motion / zoom / cut analysis frames
A_W, A_H = 90, 160      # compared frames
S_W, S_H = 2 * A_W, 2 * A_H   # zoomed frames are sampled from this 2x copy (sub-pixel accuracy)
MARGIN = 20             # border (analysis px) left out of comparisons
MAX_SHIFT = 14          # pan/tilt search range per comparison (~9 % of the height)
FAST_STEP = 0.1         # fast zooms: compare frames 0.1 s apart ...
FAST_ZOOM_RATE = 0.30   # ... |ln scale| per second (~35 %/s) counts as fast
FAST_MIN_GAIN = 0.20    # ... only if zooming explains the change much better than a shift
SLOW_STEP = 0.5         # slow zooms: chain comparisons 0.5 s apart over the shot
SLOW_ZOOM_RATE = 0.04   # ~4 %/s over the shot
SLOW_MIN_GAIN = 0.20
FAST_MIN_PAIRS = 3      # a fast zoom lasts at least 0.3 s ...
FAST_MIN_LN = 0.15      # ... and changes the scale by at least x1.16
EFFECT_GAIN = 0.50      # a digital zoom has no parallax: the zoom explains >= 50 % of the change
CAMERA_MOVE = 0.10      # pan/tilt of >= 10 % of the frame per second = moving camera

# text analysis frames
T_W, T_H = 270, 480
TEXT_FPS = 10           # text samples per second
TEXT_HOLD = 4           # burned-in text stays put for this many samples (0.4 s)
EDGE = 48               # luma jump over 2 px that counts as a stroke edge
MAX_STROKE = 10         # widest stroke (px at 270 wide)
LIGHT, DARK = 170, 85   # stroke interior must be this light (or dark)
ROW_STROKES = 3         # a text row has at least this many strokes
BAND_MIN_H, BAND_MAX_H = 5, 80
BAND_MIN_STROKES = 4.0  # mean strokes per row in a band
BAND_MIN_SPREAD = 0.10  # stroke x-extent as a share of the width
CELL = 4                # stability grid (px)
STABLE_IOU = 0.35
MIN_TEXT_CELLS = 10

# cut classification
SAME_FRAMING = 0.80     # luma-structure correlation across the cut
LOOK_SHIFT = 22.0       # mean RGB distance (0..441) that counts as a different look
SAT_SHIFT = 0.07
PUNCH_GAIN = 0.12

QUESTION_WORDS = ["who", "what", "when", "where", "why", "how", "which", "is", "are", "do", "does",
                  "did", "can", "could", "would", "should", "will", "have", "has", "ever",
                  "wanna", "want"]
BOLD_WORDS = ["best", "worst", "never", "always", "only", "nobody", "everyone", "everybody",
              "stop", "don't", "dont", "secret", "mistake", "mistakes", "must", "nobody's",
              "biggest", "most", "insane", "crazy", "hidden", "underrated", "overrated",
              "ultimate", "every", "this is why", "here's why", "you won't", "you need",
              "you have to", "pov", "unpopular", "truth", "real reason", "no one", "nothing"]


class HookError(ValueError):
    pass


# ------------------------------------------------------------------ wording

def wording_rules():
    """The classifier's word lists, shipped to the web page so it labels text the same way."""
    return {"question_words": QUESTION_WORDS, "bold_words": BOLD_WORDS}


def classify_wording(text):
    """'question' | 'bold statement' | 'statement' | None (no text), plus the cues found."""
    text = (text or "").strip()
    if not text:
        return None, []
    low = text.lower()
    words = re.findall(r"[a-z0-9']+", low)
    cues = []
    if "?" in text:
        cues.append("question mark")
    if words and words[0] in QUESTION_WORDS:
        cues.append(f"opens with '{words[0]}'")
    if cues:
        return "question", cues
    if "!" in text:
        cues.append("exclamation")
    padded = " " + " ".join(words) + " "
    for w in BOLD_WORDS:
        if f" {w} " in padded:
            cues.append(f"'{w}'")
    if re.search(r"\d", text):
        cues.append("number")
    caps = [w for w in re.findall(r"[A-Za-z]{2,}", text) if w.isupper()]
    if len(caps) >= 2:
        cues.append("ALL CAPS")
    if cues:
        return "bold statement", cues
    return "statement", []


# ------------------------------------------------------------------ decoding

def _decode(path, w, h, pix, frames):
    """First `frames` frames as raw bytes (gray or rgb24), presentation order."""
    size = w * h * (3 if pix == "rgb24" else 1)
    cmd = [media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", path, "-an", "-sn",
           "-vf", f"scale={w}:{h}:flags=area,format={pix}", "-fps_mode", "passthrough",
           "-frames:v", str(frames), "-f", "rawvideo", "-"]
    res = subprocess.run(cmd, capture_output=True)
    if res.returncode != 0:
        raise HookError(f"ffmpeg could not decode {path}: {res.stderr.decode(errors='replace').strip()}")
    data = res.stdout
    return [data[i:i + size] for i in range(0, len(data) - size + 1, size)]


def _gray_of_rgb(rgb):
    return bytes((299 * r + 587 * g + 114 * b) // 1000
                 for r, g, b in zip(rgb[0::3], rgb[1::3], rgb[2::3]))


# ------------------------------------------------------------------ scale / shift matching

_map_cache = {}


def _scale_map(s, w=A_W, h=A_H, sy=None):
    """Index map: a w x h frame zoomed by `s` (by `sy` vertically if given) about its centre,
    sampled (nearest) from the 2x copy, so the error is a quarter of an analysis pixel. Also
    used for s = 1, so every candidate scale is resampled the same way."""
    sy = s if sy is None else sy
    key = (round(s, 6), round(sy, 6), w, h)
    m = _map_cache.get(key)
    if m is None:
        cx, cy = (w - 1) / 2, (h - 1) / 2

        def src(x, c, n, k):  # analysis px x -> nearest pixel of the 2x copy
            return min(2 * n - 1, max(0, int(round(2 * (c + (x - c) / k) + 0.5))))
        xs = [src(x, cx, w, s) for x in range(w)]
        ys = [src(y, cy, h, sy) * 2 * w for y in range(h)]
        m = _map_cache[key] = itemgetter(*[yy + xx for yy in ys for xx in xs])
    return m


def _region(dx=0, dy=0, w=A_W, h=A_H, m=MARGIN):
    key = ("r", dx, dy, w, h, m)
    g = _map_cache.get(key)
    if g is None:
        g = _map_cache[key] = itemgetter(*[(y + dy) * w + x + dx
                                           for y in range(m, h - m) for x in range(m, w - m)])
    return g


def _norm(p):
    m = sum(p) / len(p)
    sd = math.sqrt(sum((v - m) ** 2 for v in p) / len(p)) or 1.0
    return [(v - m) / sd for v in p]


def _profiles(f, w=A_W, h=A_H):
    """Row and column mean profiles, normalised so a brightness/contrast change (a grade)
    doesn't throw off the shift search."""
    rows = [sum(f[y * w:(y + 1) * w]) / w for y in range(h)]
    cols = [sum(f[x::w]) / h for x in range(w)]
    return _norm(rows), _norm(cols)


def _best_shift(a, b, p=MAX_SHIFT):
    """Shift d (|d| <= p) so that b[k + d] best matches a[k] (copied from Layer 1)."""
    n = len(a)
    best_d, best_e = 0, float("inf")
    for d in range(-p, p + 1):
        e = sum(abs(a[k] - b[k + d]) for k in range(p, n - p))
        if e < best_e:
            best_d, best_e = d, e
    return best_d


class _Target:
    """A frame we align others onto: its region pixels and projections are computed once."""

    def __init__(self, f):
        self.f = f
        self.region = _region()(f)
        self.rows, self.cols = _profiles(f)
        mean = sum(self.region) / len(self.region)
        self.centered = [v - mean for v in self.region]
        self.norm = math.sqrt(sum(v * v for v in self.centered)) or 1.0


def _aligned(target, f2, s, sy=None, want_shift=False):
    """2x frame `f2` zoomed by s (sy vertically) and shifted onto target: the region pixels
    (and the shift in analysis px if `want_shift`)."""
    warped = _scale_map(s, sy=sy)(f2)
    rows, cols = _profiles(warped)
    dx = _best_shift(target.cols, cols)
    dy = _best_shift(target.rows, rows)
    vals = _region(dx, dy)(warped)
    if dx or dy:  # projections can be fooled by a moving subject: keep "no shift" if it fits better
        still = _region()(warped)
        if _mad(target, still) <= _mad(target, vals):
            vals, dx, dy = still, 0, 0
    return (vals, (dx, dy)) if want_shift else vals


def _mad(target, vals):
    return sum(map(abs, map(sub, target.region, vals))) / len(vals)


def _corr(target, vals):
    mean = sum(vals) / len(vals)
    c = [v - mean for v in vals]
    n = math.sqrt(sum(v * v for v in c)) or 1.0
    return sum(map(lambda a, b: a * b, target.centered, c)) / (target.norm * n)


def estimate_zoom(a2, b, min_gain=0.0):
    """Scale of b relative to a (b ≈ a zoomed by s, any pan/tilt allowed).

    `a2` is frame a at 2x size (S_W x S_H gray), `b` frame b at A_W x A_H. Returns a dict:
      scale     best zoom (1.0 when not trusted)
      gain      how much better that zoom explains b than a pure shift (0 = not at all)
      shift     pan/tilt between the frames at scale 1, in analysis px (dx, dy)
    The scale is reset to 1.0 when gain < min_gain or the change is tiny.
    """
    t = _Target(b)
    vals, shift = _aligned(t, a2, 1.0, want_shift=True)
    base = _mad(t, vals)
    out = {"scale": 1.0, "gain": 0.0, "shift": shift}
    if base < 0.5:  # identical frames: nothing to measure
        return out
    best = (base, 0.0)
    for k in range(-10, 11):                       # coarse: ln s in [-0.25, 0.25]
        if k:
            ls = k * 0.025
            e = _mad(t, _aligned(t, a2, math.exp(ls)))
            if e < best[0]:
                best = (e, ls)
    centre = best[1]
    for k in range(-5, 6):                         # fine: +-0.025 in 0.005 steps
        ls = centre + k * 0.005
        if k and abs(ls) > 1e-9:
            e = _mad(t, _aligned(t, a2, math.exp(ls)))
            if e < best[0]:
                best = (e, ls)
    out["gain"] = gain = round((base - best[0]) / base, 3)
    if gain < max(min_gain, 0.02) or abs(best[1]) < 0.008:
        return out
    out["scale"] = math.exp(best[1])
    return out


# ------------------------------------------------------------------ cut classification

def _block_framing(ref, vals, w=A_W - 2 * MARGIN, h=A_H - 2 * MARGIN, nx=5, ny=6):
    """Median correlation of matching blocks: 'same framing' even if a subject moved (jump
    cut) or highlights clipped (a heavy grade), but low for a different shot."""
    bw, bh = w // nx, h // ny
    corrs = []
    for by in range(ny):
        for bx in range(nx):
            idx = [(by * bh + y) * w + bx * bw + x for y in range(bh) for x in range(bw)]
            a = [ref[i] for i in idx]
            b = [vals[i] for i in idx]
            ma, mb = sum(a) / len(a), sum(b) / len(b)
            ca, cb = [v - ma for v in a], [v - mb for v in b]
            na = math.sqrt(sum(v * v for v in ca))
            nb = math.sqrt(sum(v * v for v in cb))
            if na / math.sqrt(len(a)) < 2.0 or nb / math.sqrt(len(b)) < 2.0:
                continue  # flat block: no structure to compare
            corrs.append(sum(map(lambda x, y: x * y, ca, cb)) / (na * nb))
    if len(corrs) < 6:
        return None
    corrs.sort()
    return corrs[len(corrs) // 2]


def _colour_stats(rgb):
    n = len(rgb) // 3
    r, g, b = sum(rgb[0::3]) / n, sum(rgb[1::3]) / n, sum(rgb[2::3]) / n
    sat = sum(max(p) - min(p) for p in zip(rgb[0::3], rgb[1::3], rgb[2::3])) / (255.0 * n)
    return (r, g, b), sat


def classify_cut(before_rgb, after_rgb, before2, after2):
    """What kind of cut joins two frames: punch-in, punch-out, before-after, jump cut or cut.

    *_rgb are A_W x A_H rgb24 frames, *2 the same frames as S_W x S_H gray.
    """
    a, b = before2, after2
    ta, tb = _Target(_gray_of_rgb(before_rgb)), _Target(_gray_of_rgb(after_rgb))
    vals = _aligned(tb, a, 1.0)
    same = _block_framing(tb.region, vals)
    if same is None:
        same = _corr(tb, vals)
    (ma, sa), (mb, sb) = _colour_stats(before_rgb), _colour_stats(after_rgb)
    look = math.dist(ma, mb)
    info = {"framing": round(same, 3), "look_change": round(look, 1),
            "saturation_change": round(sb - sa, 3)}
    # punch-in: after ≈ before zoomed in; punch-out: before ≈ after zoomed in
    best_in = max((_corr(tb, _aligned(tb, a, math.exp(k * 0.05))), math.exp(k * 0.05))
                  for k in range(2, 19))                         # x1.11 .. x2.46
    best_out = max((_corr(ta, _aligned(ta, b, math.exp(k * 0.05))), math.exp(k * 0.05))
                   for k in range(2, 19))
    look_changed = look >= LOOK_SHIFT or abs(sb - sa) >= SAT_SHIFT
    for (c, s), kind in ((best_in, "punch-in"), (best_out, "punch-out")):
        if c >= SAME_FRAMING and c - same >= PUNCH_GAIN and not look_changed:
            info.update(type=kind, scale=round(s, 2), zoomed_framing=round(c, 3))
            return info
    if same >= SAME_FRAMING:
        info["type"] = "before-after" if look_changed else "jump cut"
        return info
    info["type"] = "cut"
    return info


# ------------------------------------------------------------------ text

def _row_strokes(row):
    """Centres of short, sharp light-on-dark or dark-on-light strokes in one row of pixels."""
    d = list(map(sub, row[2:], row))         # d[i] = row[i+2] - row[i]
    if max(d) < EDGE and min(d) > -EDGE:
        return []
    events = []                               # (start, end, sign) runs of strong edges
    for i, v in enumerate(d):
        sgn = 1 if v >= EDGE else -1 if v <= -EDGE else 0
        if not sgn:
            continue
        if events and events[-1][2] == sgn and i - events[-1][1] <= 1:
            events[-1][1] = i
        else:
            events.append([i, i, sgn])
    out = []
    for e1, e2 in zip(events, events[1:]):
        if e1[2] == e2[2] or e2[0] - e1[1] > MAX_STROKE:
            continue
        inner = row[e1[1] + 1:e2[0] + 2]
        if not inner:
            continue
        if e1[2] > 0 and max(inner) >= LIGHT or e1[2] < 0 and min(inner) <= DARK:
            out.append((e1[1] + e2[0]) // 2 + 1)
    return out


def text_cells(gray, w=T_W, h=T_H):
    """Stability-grid cells covered by text-like bands in one gray frame."""
    rows = [_row_strokes(gray[y * w:(y + 1) * w]) for y in range(h)]
    cells = set()
    y = 0
    while y < h:
        if len(rows[y]) < ROW_STROKES:
            y += 1
            continue
        y0 = y
        gap = 0
        while y < h and (len(rows[y]) >= ROW_STROKES or gap < 1):
            gap = gap + 1 if len(rows[y]) < ROW_STROKES else 0
            y += 1
        y1 = y - gap
        band = rows[y0:y1]
        hgt = y1 - y0
        xs = [x for r in band for x in r]
        if (BAND_MIN_H <= hgt <= BAND_MAX_H and xs
                and len(xs) / hgt >= BAND_MIN_STROKES
                and (max(xs) - min(xs)) / w >= BAND_MIN_SPREAD):
            for yy, r in enumerate(band, y0):
                for x in r:
                    cells.add((yy // CELL, x // CELL))
    return cells


def detect_text(gray_frames, fps, step):
    """Per-sample text presence: text-like cells that stay in place for TEXT_HOLD samples in a
    row (0.4 s). Burned-in text holds still; text that is part of the scene (a logo on a moving
    shirt, a sign while the camera moves) drifts out of its cells.

    Returns (samples, boxes): samples = [{time, text, cells}], boxes = text blocks merged over
    time with normalised x/y/w/h and start/end seconds.
    """
    fps = float(fps)
    cells = [text_cells(g) for g in gray_frames]
    hold = min(TEXT_HOLD, len(cells))
    samples = []
    for k, c in enumerate(cells):
        stable = set()
        for j in range(max(0, k - hold + 1), min(k, len(cells) - hold) + 1):
            run = set(c)
            for m in range(j, j + hold):
                run &= cells[m]
            stable |= run
        ok = len(stable) >= MIN_TEXT_CELLS and len(stable) >= STABLE_IOU * max(1, len(c))
        samples.append({"time": round(k * step / fps, 3), "text": ok,
                        "cells": stable if ok else set()})
    boxes = []
    for s in samples:
        if not s["text"]:
            continue
        ys = [cy for cy, _ in s["cells"]]
        xs = [cx for _, cx in s["cells"]]
        box = (min(xs) * CELL, min(ys) * CELL, (max(xs) + 1) * CELL, (max(ys) + 1) * CELL)
        for b in boxes:   # same block if it overlaps vertically and touches the previous sample
            if b["_y0"] <= box[3] and box[1] <= b["_y1"] and s["time"] - b["end"] <= 2.5 * step / fps:
                b.update(_x0=min(b["_x0"], box[0]), _y0=min(b["_y0"], box[1]),
                         _x1=max(b["_x1"], box[2]), _y1=max(b["_y1"], box[3]), end=s["time"])
                break
        else:
            boxes.append({"start": s["time"], "end": s["time"], "_x0": box[0], "_y0": box[1],
                          "_x1": box[2], "_y1": box[3]})
    out = []
    for b in boxes:
        out.append({"start": b["start"], "end": round(b["end"] + step / fps, 3),
                    "x": round(b["_x0"] / T_W, 3), "y": round(b["_y0"] / T_H, 3),
                    "w": round((b["_x1"] - b["_x0"]) / T_W, 3), "h": round((b["_y1"] - b["_y0"]) / T_H, 3),
                    "position": _position(b["_y0"] / T_H, b["_y1"] / T_H)})
    return samples, out


def _position(y0, y1):
    mid = (y0 + y1) / 2
    return "top" if mid < 0.36 else "bottom" if mid > 0.64 else "middle"


def _plain_background(gray, box, w=T_W, h=T_H):
    """True if everything outside the text box is (nearly) one flat colour: a title card."""
    x0, y0 = int(box["x"] * w), int(box["y"] * h)
    x1, y1 = x0 + int(box["w"] * w), y0 + int(box["h"] * h)
    vals = [gray[y * w + x] for y in range(0, h, 4) for x in range(0, w, 4)
            if not (x0 - 4 <= x <= x1 + 4 and y0 - 4 <= y <= y1 + 4)]
    if not vals:
        return False
    m = sum(vals) / len(vals)
    return math.sqrt(sum((v - m) ** 2 for v in vals) / len(vals)) < 10


# ------------------------------------------------------------------ main analysis

def _timing(template):
    timing = template.get("timing", template)
    for key in ("fps", "frames", "clips"):
        if key not in timing:
            raise HookError(f"no '{key}' in the cuts/template JSON (expected Layer 1 output)")
    return timing


def analyze(video, template, window=WINDOW, wording=None):
    """Hook breakdown of `video`. `template` is Layer 1's output (or a Layer 1b template).

    Returns the `hook` section for the template JSON.
    """
    window = float(window)
    if not MIN_WINDOW <= window <= MAX_WINDOW:
        raise HookError(f"hook window must be {MIN_WINDOW:g} to {MAX_WINDOW:g} s")
    timing = _timing(template)
    info = media.probe(video)
    fps = info.get("fps")
    if not fps:
        raise HookError(f"{video} has no video stream")
    total = int(timing["frames"])
    n = max(2, min(total, int(round(window * fps))))
    win_end = float(n / fps)
    clips = sorted(timing["clips"], key=lambda c: c["start_frame"])
    bounds = [int(c["start_frame"]) for c in clips] + [total]
    cut_frames = [f for f in bounds[1:-1] if 0 < f < n]

    rgb = _decode(video, A_W, A_H, "rgb24", n + 1)
    gray = [_gray_of_rgb(f) for f in rgb]
    gray2 = _decode(video, S_W, S_H, "gray", n + 1)
    step = max(1, int(round(float(fps) / TEXT_FPS)))
    tgray = _decode(video, T_W, T_H, "gray", n)[::step]

    # ---- cuts
    cuts = []
    for f in cut_frames:
        c = (classify_cut(rgb[f - 1], rgb[f], gray2[f - 1], gray2[f])
             if f < min(len(rgb), len(gray2)) else {"type": "cut"})
        cuts.append({"time": round(float(f / fps), 3), "frame": f, **c})
    ncut = len(cuts)
    pace = ("single shot" if ncut == 0 else "one cut" if ncut == 1
            else "quick cuts" if ncut <= 3 else "rapid-fire montage")

    # ---- zoom inside each shot of the window
    shots = []
    seg_bounds = [0] + cut_frames + [n]
    fast_k = max(1, int(round(FAST_STEP * fps)))
    slow_k = max(1, int(round(SLOW_STEP * fps)))
    last = min(len(gray), len(gray2)) - 1
    for s0, s1 in zip(seg_bounds, seg_bounds[1:]):
        s1c = min(s1, last + 1)
        dur = float((s1 - s0) / fps)
        # fast zooms: 0.1 s comparisons, trusted only when a zoom clearly beats a pan
        pairs = []
        for i in range(s0, s1c - fast_k, fast_k):
            z = estimate_zoom(gray2[i], gray[i + fast_k], FAST_MIN_GAIN)
            pairs.append({"t": round(float(i / fps), 3), "ln": math.log(z["scale"]), "gain": z["gain"],
                          "pan": math.hypot(z["shift"][0] / A_W, z["shift"][1] / A_H)})
        events, run = [], []
        for p in pairs + [None]:
            fast = p is not None and abs(p["ln"]) * float(fps) / fast_k >= FAST_ZOOM_RATE
            if fast and (not run or (p["ln"] > 0) == (run[-1]["ln"] > 0)):
                run.append(p)
                continue
            if run:
                ln = sum(q["ln"] for q in run)
                if len(run) >= FAST_MIN_PAIRS and abs(ln) >= FAST_MIN_LN:
                    effect = sum(q["gain"] for q in run) / len(run) >= EFFECT_GAIN
                    events.append({"type": ("fast zoom in" if ln > 0 else "fast zoom out") if effect
                                   else ("fast camera push-in" if ln > 0 else "fast camera pull-back"),
                                   "effect": effect,
                                   "start": run[0]["t"],
                                   "end": round(run[-1]["t"] + fast_k / float(fps), 3),
                                   "scale": round(math.exp(ln), 3)})
            run = [p] if fast else []
        # slow zoom: chain 0.5 s comparisons over the shot (the last link may be shorter)
        links = []
        i = s0
        while i < s1c - 1:
            j = min(i + slow_k, s1c - 1)
            if j - i < max(2, slow_k // 3):
                break
            z = estimate_zoom(gray2[i], gray[j], SLOW_MIN_GAIN)
            links.append((math.log(z["scale"]), float((j - i) / fps)))
            i = j
        total_ln = sum(ln for ln, _ in links)
        span = sum(d for _, d in links)
        rate = total_ln / span if span else 0.0
        same_sign = (sum(1 for ln, _ in links if ln * rate > 0) / len(links)) if links and rate else 0
        flat = [p["pan"] for p in pairs if p["ln"] == 0.0]   # pan/tilt measured where there's no zoom
        pan_rate = sum(flat) / (len(flat) * fast_k / float(fps)) if flat else 0.0
        if events:
            kind = events[0]["type"]
        elif abs(rate) >= SLOW_ZOOM_RATE and same_sign >= 0.6:
            kind = "slow push-in" if rate > 0 else "slow pull-out"
        else:
            kind = "none"
        shots.append({"start": round(float(s0 / fps), 3), "end": round(float(s1 / fps), 3),
                      "length": round(dur, 3), "zoom": kind,
                      "zoom_rate": round(rate, 3), "scale_change": round(math.exp(total_ln), 3),
                      "fast_zooms": events, "camera_move": round(pan_rate, 3),
                      "camera": "moving camera" if pan_rate >= CAMERA_MOVE else "steady camera"})

    # ---- motion in the first 0.5 s
    m = max(2, min(len(gray), int(round(0.5 * fps)) + 1))
    diffs = [sum(map(abs, map(sub, gray[i], gray[i - 1]))) / (255.0 * len(gray[i]))
             for i in range(1, m) if (i not in cut_frames)]
    open_motion = sum(diffs) / len(diffs) if diffs else 0.0

    # ---- text
    samples, boxes = detect_text(tgray, fps, step)
    first_text = next((s["time"] for s in samples if s["text"]), None)
    text_first = first_text is not None and first_text <= TEXT_FIRST_S
    title_card = False
    if text_first and boxes:
        k = next(i for i, s in enumerate(samples) if s["text"])
        title_card = _plain_background(tgray[k], boxes[0])
    wtype, cues = classify_wording(wording)

    hook = {
        "version": VERSION,
        "window": {"start": 0.0, "end": round(win_end, 3), "frames": n},
        "cuts": {"count": ncut, "times": [c["time"] for c in cuts], "pace": pace,
                 "per_second": round(ncut / win_end, 2), "list": cuts},
        "opening": "text-first" if text_first else "visual-first",
        "text": {"detected": bool(boxes), "first_seen": first_text, "title_card": title_card,
                 "boxes": boxes, "coverage": round(sum(s["text"] for s in samples) / max(1, len(samples)), 2),
                 "wording": (wording or "").strip() or None, "wording_type": wtype,
                 "wording_cues": cues, "wording_rules": wording_rules()},
        "zoom": {"fast": any(e["effect"] for s in shots for e in s["fast_zooms"])
                 or any(c["type"] in ("punch-in", "punch-out") for c in cuts),
                 "shots": shots},
        "before_after": next(({"detected": True, "at": c["time"], "framing": c["framing"],
                               "look_change": c["look_change"]}
                              for c in cuts if c["type"] == "before-after"), {"detected": False}),
        "motion": {"open": round(open_motion, 4),
                   "label": "still open" if open_motion < 0.008 else
                            "moving open" if open_motion < 0.05 else "high-energy open"},
    }
    hook["slots"] = _hook_slots(clips, bounds, n, fps)
    label(hook)
    return hook


def _hook_slots(clips, bounds, n, fps):
    out = []
    for i, c in enumerate(clips):
        f0, f1 = bounds[i], bounds[i + 1]
        if f0 >= n:
            break
        out.append({"index": i + 1, "start": round(float(f0 / fps), 3), "end": round(float(f1 / fps), 3),
                    "length": round(float((f1 - f0) / fps), 3),
                    "in_window": round(float((min(f1, n) - f0) / fps), 3)})
    return out


# ------------------------------------------------------------------ labels and tips

def set_wording(hook, wording):
    """Store the on-screen wording you typed and redo the labels/tips."""
    t = hook["text"]
    t["wording"] = (wording or "").strip() or None
    t["wording_type"], t["wording_cues"] = classify_wording(wording)
    label(hook)
    return hook


def _fmt(x):
    return f"{x:.2f}"


def label(hook):
    """(Re)compute `labels`, `primary`, `summary`, `tips` and per-slot tips from the measurements."""
    cuts, text, zoom = hook["cuts"], hook["text"], hook["zoom"]
    win = hook["window"]["end"]
    kinds = [c["type"] for c in cuts["list"]]
    shots = zoom["shots"]
    labels = [hook["opening"]]
    if text["title_card"]:
        labels.append("title card")
    if text["wording_type"]:
        labels.append(text["wording_type"])
    elif text["detected"]:
        labels.append("on-screen text (wording not read)")
    else:
        labels.append("no on-screen text")
    labels.append(f"{cuts['count']} cut{'s' if cuts['count'] != 1 else ''} in {win:g} s")
    if cuts["count"] >= 2:
        labels.append(cuts["pace"])
    if hook["before_after"]["detected"]:
        labels.append("before-and-after")
    for k in ("punch-in", "punch-out", "jump cut"):
        if k in kinds:
            labels.append(k)
    zooms = []
    for s in shots:
        for e in s["fast_zooms"]:
            zooms.append(e["type"])
        if not s["fast_zooms"] and s["zoom"] != "none":
            zooms.append(s["zoom"])
    for z in dict.fromkeys(zooms):
        labels.append(z)
    if zoom["fast"]:
        labels.append("fast zoom")
    if shots:
        labels.append(shots[0]["camera"] + " on the opener")
    labels.append(hook["motion"]["label"])

    if hook["before_after"]["detected"]:
        primary = "before-and-after"
    elif hook["opening"] == "text-first" and text["wording_type"] in ("question", "bold statement"):
        primary = f"text-first {text['wording_type']}"
    elif zoom["fast"]:
        primary = "fast zoom" if any(e["effect"] for s in shots for e in s["fast_zooms"]) else \
            next(k for k in kinds if k in ("punch-in", "punch-out"))
    elif hook["opening"] == "text-first":
        primary = "text-first title card" if text["title_card"] else "text-first"
    elif cuts["count"] >= 2:
        primary = f"visual-first {cuts['pace']}"
    else:
        primary = "visual-first single shot" if cuts["count"] == 0 or (
            hook["slots"] and hook["slots"][0]["length"] >= win * 0.6) else "visual-first"
    hook["labels"] = labels
    hook["primary"] = primary

    first = shots[0] if shots else None
    parts = [primary]
    if cuts["count"]:
        parts.append(f"{cuts['count']} cut{'s' if cuts['count'] != 1 else ''} at "
                     + ", ".join(_fmt(t) + " s" for t in cuts["times"]))
    else:
        parts.append(f"no cut in the first {win:g} s")
    if first and first["zoom"] != "none":
        sc = first["fast_zooms"][0]["scale"] if first["fast_zooms"] else first["scale_change"]
        parts.append(f"{first['zoom']} on the first shot (x{sc:.2f})")
    if first:
        parts.append(first["camera"] + " on the opener")
    parts.append("text on screen from " + _fmt(text["first_seen"]) + " s" if text["detected"]
                 else "no on-screen text")
    hook["summary"] = "; ".join(parts)
    hook["tips"] = _tips(hook)
    for s in hook["slots"]:
        s["role"], s["tips"] = _slot_tips(hook, s)
    return hook


def _tips(hook):
    cuts, text = hook["cuts"], hook["text"]
    win = hook["window"]["end"]
    slots = hook["slots"]
    tips = []
    p = hook["primary"]
    if p.startswith("before-and-after"):
        ba = hook["before_after"]
        tips.append(f"Before-and-after at {_fmt(ba['at'])} s: film the 'before' and the 'after' from the "
                    "same spot with the same framing (tripod or a marked position). Only the look should "
                    "change (weather, light, edit, season, empty vs. full).")
    if hook["opening"] == "text-first":
        where = text["boxes"][0]["position"] if text["boxes"] else "same"
        tips.append(f"Text-first: your hook line must be on screen from frame 1, in the {where} of the "
                    "frame like the original. Keep it short enough to read in about 1.5 s (6 to 8 words).")
        if text["title_card"]:
            tips.append("The original opens on a plain title card: a solid or blurred background "
                        "photo works. Make the text the only thing to look at.")
    else:
        tips.append(f"Visual-first: the first {_fmt(slots[0]['in_window'] if slots else win)} s sell it "
                    "with picture alone. Use your most striking clip, with the subject clear in "
                    "the very first frame (no fade-in, no slow establishing frames).")
        if text["detected"]:
            tips.append(f"Text joins at {_fmt(text['first_seen'])} s, so keep the opening frames clean "
                        "and add your line when the original does.")
    wt = text["wording_type"]
    if wt == "question":
        tips.append("The wording is a question: ask something your viewer wants answered, and answer "
                    "it later in the Reel so they stay to the end.")
    elif wt == "bold statement":
        tips.append("The wording is a bold statement: make a specific, confident claim "
                    "(a number, 'best', 'never', 'stop…'), then back it up in the next slots.")
    elif text["detected"] and not wt:
        tips.append("Type the original's on-screen wording into the hook card. It gets labelled as a "
                    "question or a bold statement (this layer can't read text from the picture).")
    if cuts["count"] >= 2:
        lens = ", ".join(_fmt(s["length"]) + " s" for s in slots)
        tips.append(f"{cuts['pace'].capitalize()}: you need {len(slots)} different clips for the hook "
                    f"({lens}). Pick clips with movement in them. Each cut should show something new.")
    elif cuts["count"] == 0 and slots:
        tips.append(f"One continuous shot carries the whole hook ({_fmt(slots[0]['length'])} s): "
                    "a clip that holds attention without a cut, so motion or a reveal inside the shot.")
    for c in cuts["list"]:
        if c["type"] == "punch-in":
            tips.append(f"Punch-in at {_fmt(c['time'])} s (about x{c['scale']:.2f}): use one clip "
                        "across both slots, or frame your subject in the centre so the zoomed slot still "
                        "shows it. (Layer 9 will apply the zoom for you.)")
        elif c["type"] == "punch-out":
            tips.append(f"Punch-out at {_fmt(c['time'])} s: start tight and cut to the wide version "
                        "of the same shot.")
        elif c["type"] == "jump cut":
            tips.append(f"Jump cut at {_fmt(c['time'])} s: same framing, time skipped. Two takes "
                        "from a locked-off camera work best.")
    for s in hook["zoom"]["shots"]:
        for e in s["fast_zooms"]:
            if e["effect"]:
                tips.append(f"{e['type'].capitalize()} {_fmt(e['start'])}–{_fmt(e['end'])} s "
                            f"(x{e['scale']:.2f}): choose a clip with a centred subject so the zoom "
                            "lands on it (Layer 9 will add the zoom effect itself).")
            else:
                d = "towards" if e["scale"] > 1 else "back from"
                tips.append(f"{e['type'].capitalize()} {_fmt(e['start'])}–{_fmt(e['end'])} s "
                            f"(x{e['scale']:.2f}): the camera itself moves {d} the subject. Film a "
                            "quick gimbal or hand-held move like it; a zoom effect won't look the same.")
        if not s["fast_zooms"] and s["zoom"] in ("slow push-in", "slow pull-out"):
            d = "towards" if s["zoom"] == "slow push-in" else "away from"
            tips.append(f"{s['zoom'].capitalize()} {_fmt(s['start'])}–{_fmt(s['end'])} s "
                        f"(x{s['scale_change']:.2f}): a gimbal or drone move {d} the subject gives the "
                        "same feel.")
    shots = hook["zoom"]["shots"]
    if shots and shots[0]["camera"] == "moving camera" and hook["opening"] == "visual-first":
        tips.append("The opener is a moving-camera shot (pan, orbit or walk). A static tripod clip "
                    "will feel slower than the original; use a clip where the camera moves.")
    if hook["motion"]["label"] == "still open":
        tips.append("The original opens almost still. A calm, well-composed frame fits, "
                    "and the surprise should come from what's in it.")
    elif hook["motion"]["label"] == "high-energy open":
        tips.append("The original opens with lots of movement. Start on action, not on a calm frame.")
    return tips


def _slot_tips(hook, s):
    win = hook["window"]["end"]
    if s["index"] == 1:
        role = "hook opener"
    elif s["end"] <= win + 1e-6:
        role = "hook"
    else:
        role = "hook payoff (starts in the hook window)"
    tips = [f"{_fmt(s['length'])} s slot; {_fmt(s['in_window'])} s of it is inside the hook. "
            f"For video, use a clip of at least {_fmt(s['length'])} s."]
    for c in hook["cuts"]["list"]:
        if abs(c["time"] - s["start"]) < 1e-3:
            if c["type"] == "before-after":
                tips.append("This is the 'after': same framing as the slot before, new look.")
            elif c["type"] in ("punch-in", "punch-out"):
                tips.append(f"{c['type']} from the previous slot (x{c['scale']:.2f}).")
            elif c["type"] == "jump cut":
                tips.append("Jump cut from the previous slot: same framing, later moment.")
        if abs(c["time"] - s["end"]) < 1e-3 and c["type"] == "before-after":
            tips.append("This is the 'before'.")
    if s["index"] == 1:
        if hook["opening"] == "text-first":
            tips.append("Hook text goes on this slot from frame 1.")
        else:
            tips.append("Strongest visual first: no text needed at the start.")
    for sh in hook["zoom"]["shots"]:
        if abs(sh["start"] - s["start"]) < 1e-3:
            for e in sh["fast_zooms"]:
                tips.append(f"Original has a {e['type']} at {_fmt(e['start'])}–{_fmt(e['end'])} s "
                            f"(x{e['scale']:.2f}).")
            if not sh["fast_zooms"] and sh["zoom"] != "none":
                tips.append(f"Original has a {sh['zoom']} here (x{sh['scale_change']:.2f}).")
            tips.append(f"Original: {sh['camera']}.")
    return role, tips


def summary_text(hook):
    w = hook["window"]
    lines = [f"Hook (0.00–{w['end']:.2f} s): {hook['primary'].upper()}",
             f"  {hook['summary']}",
             "  labels: " + ", ".join(hook["labels"]),
             f"  cuts: {hook['cuts']['count']} ({hook['cuts']['pace']})"
             + "".join(f"\n    {c['time']:.2f} s  {c['type']}" for c in hook["cuts"]["list"]),
             f"  opening: {hook['opening']}  (text first seen: "
             f"{'none' if hook['text']['first_seen'] is None else _fmt(hook['text']['first_seen']) + ' s'})"]
    if hook["text"]["wording"]:
        lines.append(f"  wording: \"{hook['text']['wording']}\" -> {hook['text']['wording_type']}")
    for s in hook["zoom"]["shots"]:
        z = (", ".join(f"{e['type']} {e['start']:.2f}–{e['end']:.2f} s (x{e['scale']:.2f})"
                       for e in s["fast_zooms"]) or
             (f"{s['zoom']} (x{s['scale_change']:.3f}, {s['zoom_rate']:+.3f}/s)" if s["zoom"] != "none"
              else "no zoom"))
        lines.append(f"  shot {s['start']:.2f}–{s['end']:.2f} s: {z}; {s['camera']}")
    lines.append(f"  motion: {hook['motion']['label']} ({hook['motion']['open']})")
    lines.append("  tips:")
    lines += [f"   - {t}" for t in hook["tips"]]
    for s in hook["slots"]:
        lines.append(f"  slot {s['index']} ({s['role']}): " + " ".join(s["tips"]))
    return "\n".join(lines)
