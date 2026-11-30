"""Layer 12: colour grade and overlays (brightness, contrast, colour tone, grain, light leaks, vignette).

1. **Measure** (ffmpeg + stdlib only). The reference is decoded once at 72x128 in YUV (the same numbers
   the H.264 file stores). For up to 8 inner frames of every slot:
   - brightness: the luma histogram -> mean and 5 quantiles (2 %, 25 %, 50 %, 75 %, 98 %)
   - contrast: the 2 %..98 % luma range (and the std); black point = the 2 % quantile ("matte" if lifted)
   - colour tone: mean Cb and Cr. warmth = Cr - Cb (orange vs blue), tint = -(Cb + Cr) / 2 (green vs magenta)
   - saturation: the spread of the chroma around its mean, sqrt(var Cb + var Cr)
   - vignette: 1 - (mean luma of the outer ring) / (mean luma of the centre)
   - light leak: the share of pixels that are bright, warm (Cr high, Cb low) and well above the frame mean
   Grain is measured on 256x256 full-resolution centre crops (2 per slot): Immerkaer's noise estimate
   (separable [1 -2 1] x [1 -2 1] Laplacian) per 16x16 block, the 20th percentile of the blocks (flat areas).
2. **Reel decisions**:
   - vignette: >= 60 % of the slots darken their corners >= VIGNETTE_MIN (content rarely does this in
     every shot; a real vignette sits on every shot)
   - grain: the median slot noise >= GRAIN_MIN (in 8-bit levels)
   - light leak: a run of >= 3 frames where the warm-bright share jumps >= LEAK_MIN above the slot's own
     baseline (a sunset is warm in every frame of its shot; a leak comes and goes)
3. **Render** (inserted into every slot's chain of Layer 1b's graph, *under* Layer 11's transitions),
   in this order:
   - vignette: ffmpeg `vignette`, the angle picked from a measured calibration so the corner darkening
     matches, minus what the clip already has
   - grade (filled slots only): the clip is measured the same way (after the vignette, so the reference's
     vignette is not counted twice), then `lutyuv` maps its luma quantiles piecewise-linearly onto the
     reference slot's (or the whole reel's), shifts Cb/Cr onto the reference tone and scales the chroma
     spread to the reference saturation. `strength` blends toward no change; every slope is clamped to
     0.4..2.5 so a very different clip is never pushed to an ugly extreme.
   - grain: ffmpeg `noise` (temporal), the amount from a measured calibration (through x264 at CRF 18),
     only the part the clip does not already have
   - light leaks: a soft warm glow (made at 108x192 with `geq`, scaled up) screen-blended in at the same
     moments, the same side and colour, fading in and out

Every slot keeps its exact frame count, so nothing moves and the song still lines up.
"""

import bisect
import copy
import functools
import math
import os
import re
import shutil
import subprocess
import tempfile

from . import media
from . import template as tpl

VERSION = 1
SW, SH = 72, 128            # stats size
GW = 256                    # grain crop
FRAMES_PER_SLOT = 8
GRAIN_FRAMES_PER_SLOT = 2
VIGNETTE_MIN = 0.12         # corner darkening that counts as a vignette
VIGNETTE_SHARE = 0.6        # ... in this share of the slots
GRAIN_MIN = 2.2             # noise sigma (8-bit levels) that counts as grain
LEAK_MIN = 0.05             # warm-bright share above the slot baseline
LEAK_RUN = 3                # frames
SLOPE_MIN, SLOPE_MAX = 0.4, 2.5
SAT_MIN, SAT_MAX = 0.0, 2.5
QS = (0.02, 0.25, 0.5, 0.75, 0.98)
MODES = ("slot", "reel")


class ColorError(ValueError):
    pass


# ---------------------------------------------------------------- frame statistics

@functools.lru_cache(maxsize=4)
def _rings(w, h):
    """Pixel index lists of the centre (r < 0.35) and the outer ring (r > 0.85), r normalised to a corner."""
    centre, outer = [], []
    cx, cy = (w - 1) / 2, (h - 1) / 2
    rmax = math.hypot(cx, cy)
    for y in range(h):
        for x in range(w):
            r = math.hypot(x - cx, y - cy) / rmax
            if r < 0.35:
                centre.append(y * w + x)
            elif r > 0.85:
                outer.append(y * w + x)
    return centre, outer


def _quantiles(hist, n):
    out, acc, i = [], 0, 0
    targets = [q * (n - 1) for q in QS]
    for v in range(256):
        acc += hist[v]
        while i < len(targets) and acc > targets[i]:
            out.append(float(v))
            i += 1
    while len(out) < len(QS):
        out.append(255.0)
    return out


def frame_stats(buf, w=SW, h=SH):
    """Stats of one yuv444p frame (bytes, 3 planes of w*h)."""
    n = w * h
    Y, U, V = buf[:n], buf[n:2 * n], buf[2 * n:3 * n]
    hist = [0] * 256
    for v in Y:
        hist[v] += 1
    ym = sum(Y) / n
    yv = sum(c * c for c in Y) / n - ym * ym
    um = sum(U) / n
    vm = sum(V) / n
    uv = sum(c * c for c in U) / n - um * um
    vv = sum(c * c for c in V) / n - vm * vm
    centre, outer = _rings(w, h)
    cmean = sum(Y[i] for i in centre) / len(centre)
    omean = sum(Y[i] for i in outer) / len(outer)
    vig = 1.0 - omean / cmean if cmean > 24 else 0.0
    # light leak: bright, warm, well above the frame's own mean
    thr = max(140.0, ym + 30.0)
    leak = 0
    sx = sy = 0
    for i in range(n):
        if Y[i] > thr and V[i] >= 138 and V[i] - U[i] > 40:
            leak += 1
            sx += i % w
            sy += i // w
    st = {"y_mean": ym, "y_std": math.sqrt(max(0.0, yv)), "y_q": _quantiles(hist, n),
          "u": um - 128.0, "v": vm - 128.0, "sat": math.sqrt(max(0.0, uv) + max(0.0, vv)),
          "vignette": vig, "leak": leak / n}
    if leak:
        st["leak_xy"] = (sx / leak / (w - 1), sy / leak / (h - 1))
    return st


def noise_sigma(buf, w=GW, h=GW, block=16, pct=0.2):
    """Immerkaer noise estimate of a gray frame: 20th percentile over 16x16 blocks (flat areas)."""
    rows = [buf[y * w:(y + 1) * w] for y in range(h)]
    hd = [[a - 2 * b + c for a, b, c in zip(r, r[1:], r[2:])] for r in rows]
    ww = w - 2
    lap = [[abs(a - 2 * b + c) for a, b, c in zip(r0, r1, r2)] for r0, r1, r2 in zip(hd, hd[1:], hd[2:])]
    hh = h - 2
    k = math.sqrt(math.pi / 2) / 6.0
    sig = []
    for by in range(0, hh - block + 1, block):
        for bx in range(0, ww - block + 1, block):
            s = 0
            for r in lap[by:by + block]:
                s += sum(r[bx:bx + block])
            sig.append(k * s / (block * block))
    if not sig:
        return 0.0
    sig.sort()
    return sig[min(len(sig) - 1, int(pct * len(sig)))]


def _median(xs):
    xs = sorted(xs)
    if not xs:
        return 0.0
    m = len(xs) // 2
    return xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2


def aggregate(stats):
    """Median of per-frame stats -> one look."""
    if not stats:
        return None
    out = {k: _median([s[k] for s in stats]) for k in ("y_mean", "y_std", "u", "v", "sat", "vignette")}
    out["y_q"] = [_median([s["y_q"][i] for s in stats]) for i in range(len(QS))]
    for i in range(1, len(QS)):           # keep the quantiles increasing
        out["y_q"][i] = max(out["y_q"][i], out["y_q"][i - 1])
    return out


def to_rgb_hex(ym, u, v):
    """BT.709 limited-range YUV -> #rrggbb (for the page swatches)."""
    y = (ym - 16) * 255 / 219
    cb, cr = u * 255 / 224, v * 255 / 224
    r = y + 1.5748 * cr
    g = y - 0.1873 * cb - 0.4681 * cr
    b = y + 1.8556 * cb
    return "#" + "".join(f"{max(0, min(255, int(round(c)))):02x}" for c in (r, g, b))


def describe(st):
    """Readable numbers + labels for one look."""
    q = st["y_q"]
    warmth = st["v"] - st["u"]
    tint = -(st["u"] + st["v"]) / 2
    d = {"brightness": round((st["y_mean"] - 16) / 219 * 100, 1),        # % of the legal range
         "contrast": round((q[4] - q[0]) / 219 * 100, 1),                 # 2..98 % range, % of legal
         "black_point": round(q[0], 1), "white_point": round(q[4], 1),
         "saturation": round(st["sat"], 2), "warmth": round(warmth, 2), "tint": round(tint, 2),
         "vignette": round(st["vignette"], 3), "average_color": to_rgb_hex(st["y_mean"], st["u"], st["v"])}
    labels = []
    if d["brightness"] < 30:
        labels.append("dark")
    elif d["brightness"] > 65:
        labels.append("bright")
    if d["contrast"] < 55:
        labels.append("low contrast")
    elif d["contrast"] > 88:
        labels.append("high contrast")
    if q[0] > 34 and d["contrast"] < 80:
        labels.append("matte (lifted blacks)")
    if st["sat"] < 6:
        labels.append("muted colour" if st["sat"] >= 2.5 else "black and white")
    elif st["sat"] > 22:
        labels.append("vivid colour")
    if warmth > 6:
        labels.append("warm")
    elif warmth < -6:
        labels.append("cool")
    if tint > 5:
        labels.append("green tint")
    elif tint < -5:
        labels.append("magenta tint")
    d["labels"] = labels
    return d


def _round_stats(st):
    out = {k: round(v, 3) for k, v in st.items() if k != "y_q"}
    out["y_q"] = [round(v, 1) for v in st["y_q"]]
    return out


# ---------------------------------------------------------------- decoding

def _ff():
    return media.find_tool("ffmpeg")


def _fit(w, h):
    return f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=area,crop={w}:{h}"


def decode_stats_frames(path, W, H, ss=None, dur=None, fps=None, photo=False, pre=""):
    """yuv444p frames at 72x128 (the clip scaled/cropped to fill W x H first, like the render; then `pre`)."""
    vf = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},{pre + ',' if pre else ''}" \
         f"scale={SW}:{SH}:flags=area"
    if fps:
        vf = f"fps={fps}," + vf
    cmd = [_ff(), "-v", "error", "-nostdin"]
    if photo:
        cmd += ["-i", path, "-frames:v", "1"]
    else:
        if ss:
            cmd += ["-ss", f"{ss:.4f}"]
        cmd += ["-i", path]
        if dur:
            cmd += ["-t", f"{dur:.4f}"]
    cmd += ["-an", "-vf", vf + ",format=yuv444p", "-fps_mode", "passthrough", "-f", "rawvideo", "-"]
    return list(media._read_frames(cmd, SW * SH * 3))


def decode_grain_frames(path, W, H, frames=None, ss=None, dur=None, count=2, photo=False):
    """256x256 gray centre crops at the render's resolution."""
    crop = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},crop={min(GW, W)}:{min(GW, H)}"
    cmd = [_ff(), "-v", "error", "-nostdin"]
    if photo:
        cmd += ["-i", path, "-frames:v", "1", "-vf", crop + ",format=gray"]
    elif frames is not None:
        sel = "+".join(f"eq(n\\,{f})" for f in frames)
        cmd += ["-i", path, "-vf", f"select='{sel}'," + crop + ",format=gray"]
    else:
        if ss:
            cmd += ["-ss", f"{ss:.4f}"]
        cmd += ["-i", path]
        if dur:
            cmd += ["-t", f"{dur:.4f}"]
        step = max(dur or 1.0, 0.1) / (count + 1)
        cmd += ["-vf", f"fps={1 / step:.5f}," + crop + ",format=gray", "-frames:v", str(count)]
    cmd += ["-an", "-fps_mode", "passthrough", "-f", "rawvideo", "-"]
    size = min(GW, W) * min(GW, H)
    return [noise_sigma(b, min(GW, W), min(GW, H)) for b in media._read_frames(cmd, size)]


def _pick(lo, hi, k):
    """k evenly spaced frames in lo..hi (inclusive), skipping 1 frame at each end when there is room."""
    if hi - lo >= 4:
        lo, hi = lo + 1, hi - 1
    n = hi - lo + 1
    if n <= k:
        return list(range(lo, hi + 1))
    return sorted({lo + int(round(i * (n - 1) / (k - 1))) for i in range(k)})


# ---------------------------------------------------------------- reference analysis

def scan(video, template):
    """Every frame's stats input -> per-slot looks, leak events. (One decode + one grain decode.)"""
    info = media.probe(video)
    t = template["template"]
    W, H = t["width"], t["height"]
    fps = float(tpl.fps_of(template))
    frames = decode_stats_frames(video, W, H)
    nfr = len(frames)
    if not nfr:
        raise ColorError("could not decode any frame of the reference")
    slots = []
    leak = {}
    grain_pick = []
    for s in t["slots"]:
        lo = s["start_frame"]
        hi = min(nfr - 1, lo + s["frames"] - 1)
        if hi < lo:
            lo = hi = max(0, min(lo, nfr - 1))
        picks = _pick(lo, hi, FRAMES_PER_SLOT)
        stats = [frame_stats(frames[i]) for i in picks]
        for i, fs in zip(picks, stats):
            leak[i] = (fs["leak"], fs.get("leak_xy"))
        for i in range(lo, hi + 1, 2):      # light leaks: every 2nd frame
            if i not in leak:
                fs = frame_stats(frames[i])
                leak[i] = (fs["leak"], fs.get("leak_xy"))
        slots.append({"index": s["index"], "start": s["start"], "end": s["end"],
                      "start_frame": s["start_frame"], "frames": s["frames"],
                      "look": aggregate(stats), "sampled": picks})
        grain_pick.append(_pick(lo, hi, GRAIN_FRAMES_PER_SLOT))
    flat = sorted({f for g in grain_pick for f in g})
    sig = decode_grain_frames(video, W, H, frames=flat) if flat else []
    by_frame = dict(zip(flat, sig))
    for s, g in zip(slots, grain_pick):
        vals = [by_frame[f] for f in g if f in by_frame]
        s["grain"] = _median(vals) if vals else 0.0
    return {"video": os.path.abspath(video), "fps": fps, "frames": nfr, "width": info.get("width"),
            "height": info.get("height"), "slots": slots,
            "leak_series": [(i, v, xy) for i, (v, xy) in sorted(leak.items())], "frames_yuv": frames}


def _leak_events(series, fps, lo, hi):
    """Runs where the warm-bright share jumps above the segment's own baseline (its 30th percentile).
    Each run notes whether it touches the segment's first / last frame (it must fade in and out somewhere)."""
    if not series:
        return []
    vals = sorted(v for _, v, _ in series)
    base = vals[int(0.3 * (len(vals) - 1))]
    ev, run = [], []
    for item in series + [(None, 0.0, None)]:
        f, v, _ = item
        if f is not None and v - base >= LEAK_MIN:
            run.append(item)
            continue
        if len(run) and run[-1][0] - run[0][0] + 2 >= LEAK_RUN:
            peak = max(run, key=lambda r: r[1])
            xs = [r[2] for r in run if r[2]]
            cx = sum(x for x, _ in xs) / len(xs)
            cy = sum(y for _, y in xs) / len(xs)
            side = ("left" if cx < 0.4 else "right" if cx > 0.6 else "") + \
                   ("top" if cy < 0.4 else "bottom" if cy > 0.6 else "")
            ev.append({"start_frame": run[0][0], "end_frame": run[-1][0] + 2,
                       "start": round(run[0][0] / fps, 3), "end": round((run[-1][0] + 2) / fps, 3),
                       "peak": round(peak[1] - base, 3), "x": round(cx, 3), "y": round(cy, 3),
                       "side": side or "centre", "color": "#ff9a3c",
                       "_open_start": run[0][0] <= lo + 2, "_open_end": run[-1][0] >= hi - 3})
        run = []
    return ev


def _segments(template):
    """Slot ranges joined across boundaries that are not hard cuts: the ones Layer 11 *added* where Layer 1
    saw no cut (a light leak can look like a crossfade to it). -> [(first_frame, last_frame)]"""
    t = template["template"]
    fps = float(tpl.fps_of(template))
    added = [a * fps for a in ((template.get("transitions") or {}).get("layer1") or {}).get("added", [])]
    segs = []
    for s in t["slots"]:
        lo, hi = s["start_frame"], s["start_frame"] + s["frames"] - 1
        if segs and any(abs(lo - a) <= 1.5 for a in added):
            segs[-1] = (segs[-1][0], hi)
        else:
            segs.append((lo, hi))
    return segs


def _merge_events(ev, fps, template):
    """A leak running over a cut is one leak. Adds the slots it covers and Layer 11 transitions it overlaps."""
    ev = sorted(ev, key=lambda e: e["start_frame"])
    out = []
    for e in ev:
        if out and out[-1]["_open_end"] and e["_open_start"] and e["start_frame"] - out[-1]["end_frame"] <= 3:
            o = out[-1]
            o["_open_end"] = e["_open_end"]
            o["end_frame"] = max(o["end_frame"], e["end_frame"])
            o["end"] = round(o["end_frame"] / fps, 3)
            o["peak"] = max(o["peak"], e["peak"])
            continue
        out.append(dict(e))
    # a leak fades in and out: a warm-bright run that starts with its shot or ends with it (and does not
    # carry on over the cut) is a warm, bright subject, not a leak
    out = [e for e in out if not e.pop("_open_start") and not e.pop("_open_end")]
    slots = template["template"]["slots"]
    bounds = ((template.get("transitions") or {}).get("boundaries")) or []
    for i, e in enumerate(out, 1):
        e["index"] = i
        e["slots"] = [s["index"] for s in slots
                      if s["start_frame"] < e["end_frame"] and s["start_frame"] + s["frames"] > e["start_frame"]]
        e["slot"] = e["slots"][0] if e["slots"] else None
        e["overlaps_transitions"] = [b["index"] for b in bounds if b.get("type") not in (None, "cut")
                                     and b["frame"] >= e["start_frame"] - 2 and b["frame"] <= e["end_frame"] + 2]
        e["duration"] = round(e["end"] - e["start"], 3)
        e["apply"] = True
    return out


def analyze(video, template, sc=None):
    """The `color` section of the template JSON."""
    sc = sc or scan(video, template)
    fps = sc["fps"]
    slots, vig, grains, events = [], [], [], []
    for s in sc["slots"]:
        look = s["look"]
        d = describe(look)
        d["grain"] = round(s["grain"], 2)
        slots.append({"index": s["index"], "start": s["start"], "end": s["end"],
                      "target": _round_stats(look), "look": d, "apply": True})
        vig.append(look["vignette"])
        grains.append(s["grain"])
    for lo, hi in _segments(template):
        events += _leak_events([x for x in sc["leak_series"] if lo <= x[0] <= hi], fps, lo, hi)
    reel_look = aggregate([s["look"] for s in sc["slots"]])
    rd = describe(reel_look)
    vshare = sum(1 for v in vig if v >= VIGNETTE_MIN) / max(1, len(vig))
    vstr = _median([v for v in vig if v >= VIGNETTE_MIN]) if vshare >= VIGNETTE_SHARE else 0.0
    g = _median(grains)
    leaks = _merge_events(events, fps, template)
    sec = {
        "version": VERSION, "enabled": True, "mode": "slot", "strength": 0.8, "grade": True,
        "reel": {"target": _round_stats(reel_look), "look": rd},
        "slots": slots,
        "vignette": {"detected": vshare >= VIGNETTE_SHARE, "strength": round(vstr, 3),
                     "share_of_slots": round(vshare, 2), "median": round(_median(vig), 3),
                     "apply": vshare >= VIGNETTE_SHARE, "amount": round(vstr, 3)},
        "grain": {"detected": g >= GRAIN_MIN, "sigma": round(g, 2), "per_slot": [round(x, 2) for x in grains],
                  "apply": g >= GRAIN_MIN, "amount": round(g, 2) if g >= GRAIN_MIN else 0.0},
        "light_leaks": {"events": leaks, "apply": bool(leaks)},
    }
    sec["summary"] = summary_line(sec)
    return sec


def summary_line(sec):
    rd = sec["reel"]["look"]
    bits = [f"brightness {rd['brightness']:.0f}%", f"contrast {rd['contrast']:.0f}%",
            f"saturation {rd['saturation']:.1f}", f"warmth {rd['warmth']:+.1f}"]
    look = ", ".join(rd["labels"]) or "neutral"
    over = []
    if sec["vignette"]["detected"]:
        over.append(f"vignette {sec['vignette']['strength'] * 100:.0f}%")
    if sec["grain"]["detected"]:
        over.append(f"grain {sec['grain']['sigma']:.1f}")
    n = len(sec["light_leaks"]["events"])
    if n:
        over.append(f"{n} light leak{'s' if n > 1 else ''}")
    return f"look: {look} ({', '.join(bits)}); overlays: {', '.join(over) or 'none'}"


def summary_text(sec):
    lines = [f"color: {sec['summary']}" + ("" if sec.get("enabled", True) else "  [layer off]"),
             f"  grade: {'on' if sec.get('grade', True) else 'off'}, match each {sec['mode']}"
             f" at strength {sec['strength']:.2f}"]
    for s in sec["slots"]:
        lk = s["look"]
        lines.append(f"  slot {s['index']:>2} {s['start']:6.2f}-{s['end']:6.2f}s  {lk['average_color']}  "
                     f"bright {lk['brightness']:5.1f}%  contrast {lk['contrast']:5.1f}%  sat {lk['saturation']:5.1f}  "
                     f"warmth {lk['warmth']:+5.1f}  vignette {lk['vignette'] * 100:4.0f}%  grain {lk['grain']:.1f}"
                     f"  {', '.join(lk['labels'])}" + ("" if s.get("apply", True) else "  [skip]"))
    v, g = sec["vignette"], sec["grain"]
    lines.append(f"  vignette: {'yes' if v['detected'] else 'no'} (corners darker in {v['share_of_slots'] * 100:.0f}% "
                 f"of slots, median {v['median'] * 100:.0f}%)" + (f" -> render {v['amount'] * 100:.0f}%" if v['apply'] else ""))
    lines.append(f"  grain: {'yes' if g['detected'] else 'no'} (noise {g['sigma']:.2f} levels)"
                 + (f" -> render {g['amount']:.2f}" if g['apply'] else ""))
    for e in sec["light_leaks"]["events"]:
        lines.append(f"  light leak {e['index']}: {e['start']:.2f}-{e['end']:.2f}s {e['side']} (slot "
                     f"{', '.join(map(str, e['slots']))}, +{e['peak'] * 100:.0f}% of frame)"
                     + ("" if e.get("apply", True) else " [skip]")
                     + (f"  (Layer 11 boundary {', '.join(map(str, e['overlaps_transitions']))} here may be this leak,"
                        " not a real transition)" if e.get("overlaps_transitions") else ""))
    if not sec["light_leaks"]["events"]:
        lines.append("  light leaks: none")
    return "\n".join(lines)


# ---------------------------------------------------------------- edits

def find_slot(sec, index):
    for s in sec["slots"]:
        if s["index"] == index:
            return s
    raise ColorError(f"no slot {index} in the color section")


def set_options(sec, opts):
    """Apply the page's / CLI's edits. Raises ColorError on bad values."""
    if "enabled" in opts:
        sec["enabled"] = bool(opts["enabled"])
    if "grade" in opts:
        sec["grade"] = bool(opts["grade"])
    if "mode" in opts:
        if opts["mode"] not in MODES:
            raise ColorError(f"mode must be one of {', '.join(MODES)}")
        sec["mode"] = opts["mode"]
    if "strength" in opts:
        s = float(opts["strength"])
        if not 0 <= s <= 1:
            raise ColorError("strength must be 0..1")
        sec["strength"] = s
    for key, top in (("vignette", 0.8), ("grain", 20.0)):
        o = opts.get(key)
        if o is None:
            continue
        if not isinstance(o, dict):
            raise ColorError(f"{key} must be an object")
        if "apply" in o:
            sec[key]["apply"] = bool(o["apply"])
        if "amount" in o:
            a = float(o["amount"])
            if not 0 <= a <= top:
                raise ColorError(f"{key} amount must be 0..{top}")
            sec[key]["amount"] = a
    ll = opts.get("light_leaks")
    if ll is not None:
        if "apply" in ll:
            sec["light_leaks"]["apply"] = bool(ll["apply"])
        for e in ll.get("events") or []:
            ev = next((x for x in sec["light_leaks"]["events"] if x["index"] == e.get("index")), None)
            if ev is None:
                raise ColorError(f"no light leak {e.get('index')}")
            if "apply" in e:
                ev["apply"] = bool(e["apply"])
    for s in opts.get("slots") or []:
        if "index" not in s:
            raise ColorError("slot edits need an index")
        find_slot(sec, int(s["index"]))["apply"] = bool(s.get("apply", True))
    sec["summary"] = summary_line(sec)
    return sec


# ---------------------------------------------------------------- calibration (ffmpeg measured once)

@functools.lru_cache(maxsize=1)
def vignette_table():
    """[(angle, corner darkening)] for ffmpeg's vignette on a flat portrait frame, measured with frame_stats."""
    angles = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5]
    out = []
    for a in angles:
        cmd = [_ff(), "-v", "error", "-nostdin", "-f", "lavfi", "-i", "color=c=0xb4b4b4:s=270x480:d=0.1",
               "-vf", f"vignette=angle={a},scale={SW}:{SH}:flags=area,format=yuv444p",
               "-frames:v", "1", "-f", "rawvideo", "-"]
        buf = subprocess.run(cmd, capture_output=True, check=True).stdout
        out.append((a, frame_stats(buf)["vignette"]))
    return out


def _vignette_filter(angle):
    return f"vignette=angle={angle}:eval=init"


def vignette_angle(darkening):
    tab = vignette_table()
    if darkening <= tab[0][1]:
        return tab[0][0] * darkening / max(tab[0][1], 1e-6)
    for (a0, d0), (a1, d1) in zip(tab, tab[1:]):
        if d0 <= darkening <= d1:
            return a0 + (a1 - a0) * (darkening - d0) / max(d1 - d0, 1e-6)
    return tab[-1][0]


@functools.lru_cache(maxsize=1)
def grain_slope():
    """Measured noise sigma per unit of ffmpeg `noise=alls`, after x264 CRF 18 (like the render)."""
    tmp = tempfile.mkdtemp(prefix="reelcopier12-cal-")
    try:
        p = os.path.join(tmp, "n.mp4")
        subprocess.run([_ff(), "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i",
                        f"color=c=0x808080:s={GW}x{GW}:r=30:d=0.4", "-vf", "format=yuv420p,noise=alls=20:allf=t",
                        "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p", p],
                       check=True, capture_output=True)
        sig = decode_grain_frames(p, GW, GW, frames=[3, 6, 9])
        return max(0.05, _median(sig) / 20.0)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- the grade

def _blend(a, b, s):
    return a + s * (b - a)


def luma_points(src_q, dst_q, strength):
    """Piecewise-linear luma map through the quantiles, slopes clamped. -> [(x, y)] including 0 and 255."""
    xs = [float(x) for x in src_q]
    for i in range(1, len(xs)):
        xs[i] = max(xs[i], xs[i - 1] + 1.0)
    ys = [_blend(x, float(d), strength) for x, d in zip(xs, dst_q)]
    m = len(xs) // 2
    out = [0.0] * len(xs)
    out[m] = ys[m]
    for i in range(m + 1, len(xs)):
        slope = (ys[i] - ys[i - 1]) / (xs[i] - xs[i - 1])
        out[i] = out[i - 1] + (xs[i] - xs[i - 1]) * min(SLOPE_MAX, max(SLOPE_MIN, slope))
    for i in range(m - 1, -1, -1):
        slope = (ys[i + 1] - ys[i]) / (xs[i + 1] - xs[i])
        out[i] = out[i + 1] - (xs[i + 1] - xs[i]) * min(SLOPE_MAX, max(SLOPE_MIN, slope))
    pts = list(zip(xs, out))
    lo_s = (pts[1][1] - pts[0][1]) / (pts[1][0] - pts[0][0])
    hi_s = (pts[-1][1] - pts[-2][1]) / (pts[-1][0] - pts[-2][0])
    if xs[0] > 0:
        pts.insert(0, (0.0, pts[0][1] - pts[0][0] * lo_s))
    if xs[-1] < 255:
        pts.append((255.0, pts[-1][1] + (255 - pts[-1][0]) * hi_s))
    return pts


def apply_points(pts, v):
    xs = [p[0] for p in pts]
    i = max(1, min(len(pts) - 1, bisect.bisect_right(xs, v)))
    (x0, y0), (x1, y1) = pts[i - 1], pts[i]
    return y0 + (v - x0) * (y1 - y0) / (x1 - x0)


def grade_params(src, dst, strength):
    """src/dst: looks (aggregate()). -> dict with the luma points, chroma gain and offsets."""
    pts = luma_points(src["y_q"], dst["y_q"], strength)
    gain = dst["sat"] / src["sat"] if src["sat"] > 1.0 else 1.0
    gain = min(SAT_MAX, max(SAT_MIN, _blend(1.0, gain, strength)))
    return {"luma": [(round(x, 2), round(y, 2)) for x, y in pts], "sat_gain": round(gain, 4),
            "u_from": round(src["u"], 3), "v_from": round(src["v"], 3),
            "u_to": round(_blend(src["u"], dst["u"], strength), 3),
            "v_to": round(_blend(src["v"], dst["v"], strength), 3)}


def predict(src, g):
    """What the grade does to a look (used by tests and the page)."""
    out = dict(src)
    out["y_q"] = [apply_points(g["luma"], q) for q in src["y_q"]]
    out["y_mean"] = apply_points(g["luma"], src["y_mean"])
    out["u"], out["v"] = g["u_to"], g["v_to"]
    out["sat"] = src["sat"] * g["sat_gain"]
    return out


def lut_filter(g):
    """`lutyuv` for a grade (expressions quoted for the filter graph)."""
    pts = g["luma"]
    expr = f"{pts[-2][1]}+(val-{pts[-2][0]})*{(pts[-1][1] - pts[-2][1]) / (pts[-1][0] - pts[-2][0]):.5f}"
    for i in range(len(pts) - 2, 0, -1):
        (x0, y0), (x1, y1) = pts[i - 1], pts[i]
        seg = f"{y0}+(val-{x0})*{(y1 - y0) / (x1 - x0):.5f}"
        expr = f"if(lt(val\\,{x1})\\,{seg}\\,{expr})"
    y = f"clip({expr}\\,16\\,235)"
    gn = g["sat_gain"]
    u = f"clip(128+(val-128-({g['u_from']}))*{gn:.5f}+({g['u_to']})\\,16\\,240)"
    v = f"clip(128+(val-128-({g['v_from']}))*{gn:.5f}+({g['v_to']})\\,16\\,240)"
    return f"lutyuv=y='{y}':u='{u}':v='{v}'"


# ---------------------------------------------------------------- measuring my clips

_clip_cache = {}


def measure_fill(fill, seconds, W, H, pre=""):
    """The look + grain of the part of a fill the slot will show (after the `pre` filter, e.g. the vignette)."""
    path = fill["path"]
    st = os.stat(path)
    key = (os.path.abspath(path), st.st_size, st.st_mtime_ns, round(float(fill.get("in") or 0), 4),
           round(seconds, 4), W, H, pre)
    if key in _clip_cache:
        return _clip_cache[key]
    photo = fill.get("kind") == "photo"
    ss = float(fill.get("in") or 0.0)
    fps = max(1.0, min(30.0, FRAMES_PER_SLOT / max(seconds, 0.05)))
    frames = decode_stats_frames(path, W, H, ss=ss, dur=seconds, fps=f"{fps:.4f}", photo=photo, pre=pre)
    if not frames:
        frames = decode_stats_frames(path, W, H, photo=True, pre=pre)
    look = aggregate([frame_stats(f) for f in frames[:FRAMES_PER_SLOT * 2]])
    gr = [] if pre else decode_grain_frames(path, W, H, ss=ss, dur=seconds, photo=photo)
    res = {"look": look, "grain": _median(gr) if gr else 0.0}
    _clip_cache[key] = res
    return res


# ---------------------------------------------------------------- the render

def _hex_rgb(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def leak_lines(k, n_frames, rate, W, H, events, slot_start_frame, fps):
    """Extra filter-graph lines that screen-blend the leaks of slot k. Returns (lines, in_label_suffix)."""
    parts = []
    for e in events:
        a = (e["start_frame"] - slot_start_frame) / fps
        b = (e["end_frame"] - slot_start_frame) / fps
        if b <= 0 or a >= n_frames / fps:
            continue
        r, g, bl = _hex_rgb(e.get("color") or "#ff9a3c")
        cx, cy = e.get("x", 0.5), e.get("y", 0.5)
        mid, half = (a + b) / 2, max(0.1, (b - a) / 2)
        env = f"if(between(T\\,{a:.4f}\\,{b:.4f})\\,pow(sin(PI*(T-{a:.4f})/{b - a:.4f})\\,2)\\,0)"
        drift = f"(T-{mid:.4f})/{half:.4f}*0.12"
        blob = (f"exp(-(pow(X/W-({cx:.3f}+{drift})\\,2)+pow((Y/H-{cy:.3f})*1.4\\,2))/0.08)*{env}")
        parts.append((r, g, bl, blob))
    if not parts:
        return [], None
    def ch(i):
        return "+".join(f"{p[i]}*{p[3]}" for p in parts)
    src = (f"color=c=black:s=108x192:r={rate}:d={n_frames / fps + 0.5:.4f},format=gbrp,"
           f"geq=r='min(255\\,{ch(0)})':g='min(255\\,{ch(1)})':b='min(255\\,{ch(2)})',"
           f"scale={W}:{H}:flags=bicubic,trim=end_frame={n_frames},setpts=PTS-STARTPTS[lk{k}]")
    return [src], f"lk{k}"


def plan(template, sec):
    """What to do per slot: {k: {"grade": params|None, "vignette": angle|0, "grain": alls|0, "leaks": [...]}}."""
    t = template["template"]
    W, H = t["width"], t["height"]
    fps = float(tpl.fps_of(template))
    by_index = {s["index"]: s for s in sec["slots"]}
    reel_target = sec["reel"]["target"]
    v, g = sec["vignette"], sec["grain"]
    leaks = [e for e in sec["light_leaks"]["events"] if e.get("apply", True)] if sec["light_leaks"].get("apply") else []
    out, warnings = {}, []
    for s in t["slots"]:
        k = s["index"]
        cs = by_index.get(k)
        f = s.get("fill")
        seconds = s["frames"] / fps
        mine = None
        if f and os.path.isfile(f["path"]):
            try:
                mine = measure_fill(f, seconds, W, H)
            except (RuntimeError, subprocess.CalledProcessError) as e:
                warnings.append(f"slot {k}: could not measure the clip for the colour match ({e})")
        p = {"slot": k, "grade": None, "vignette": 0.0, "grain": 0.0, "leaks": []}
        own_v = (mine["look"]["vignette"] if mine and mine["look"] else 0.0)
        if v.get("apply") and v.get("amount", 0) > 0:
            need = 1 - (1 - v["amount"]) / max(0.05, 1 - max(0.0, own_v))
            if need > 0.01:
                p["vignette"] = round(vignette_angle(need), 4)
        if mine and mine["look"] and sec.get("grade", True) and cs and cs.get("apply", True):
            src = mine["look"]
            if p["vignette"]:        # the render darkens the corners first: grade what that leaves
                try:
                    src = measure_fill(f, seconds, W, H, pre=_vignette_filter(p["vignette"]))["look"] or src
                except (RuntimeError, subprocess.CalledProcessError):
                    pass
            dst = reel_target if sec["mode"] == "reel" else cs["target"]
            p["grade"] = grade_params(src, dst, sec["strength"])
            p["before"] = describe(mine["look"])
            p["after"] = describe(predict(src, p["grade"]))
        if g.get("apply") and g.get("amount", 0) > 0:
            own = mine["grain"] if mine else 0.0
            need = math.sqrt(max(0.0, g["amount"] ** 2 - own ** 2))
            if need > 0.3:
                p["grain"] = round(need / grain_slope(), 2)
        p["leaks"] = [e for e in leaks
                      if e["end_frame"] > s["start_frame"] and e["start_frame"] < s["start_frame"] + s["frames"]]
        if p["grade"] or p["vignette"] or p["grain"] or p["leaks"]:
            out[k] = p
    return out, warnings


def rewrite(args, template, p):
    """Insert the per-slot colour chains before every `[sK]` of Layer 1b's graph (before its concat)."""
    i = args.index("-filter_complex")
    graph = args[i + 1].split(";\n")
    t = template["template"]
    W, H = t["width"], t["height"]
    fps = float(tpl.fps_of(template))
    rate = t["fps"]
    slots = {s["index"]: s for s in t["slots"]}
    out = []
    for line in graph:
        m = re.search(r"\[s(\d+)\]$", line)
        k = int(m.group(1)) if m else None
        if k is None or k not in p:
            out.append(line)
            continue
        pk, s = p[k], slots[k]
        chain = []
        if pk["vignette"]:
            chain.append(_vignette_filter(pk["vignette"]))
        if pk["grade"]:
            chain.append("format=yuv420p," + lut_filter(pk["grade"]))
        if pk["grain"]:
            chain.append(f"noise=alls={pk['grain']}:allf=t")
        extra, lk = leak_lines(k, s["frames"], rate, W, H, pk["leaks"], s["start_frame"], fps)
        body = line[:m.start()]
        if lk:
            pre = (body + ("," + ",".join(chain) if chain else "") + f",format=gbrp[cg{k}]")
            out += [pre] + extra + [f"[cg{k}][{lk}]blend=all_mode=screen,format=yuv420p,setsar=1[s{k}]"]
        else:
            out.append(body + "," + ",".join(chain) + f",format=yuv420p[s{k}]")
    args[i + 1] = ";\n".join(out)
    return args


def build_command(real_build, template, out_path, tmp, sec, **kw):
    """Layer 1b's render command (via `real_build`) with every slot graded and overlaid."""
    p, warnings = plan(template, sec)
    args, w = real_build(template, out_path, tmp, **kw)
    if p:
        rewrite(args, template, p)
    return args, warnings + w, p


def placed(p):
    return [{"slot": k, "grade": bool(v["grade"]), "vignette_angle": v["vignette"], "grain_alls": v["grain"],
             "leaks": [e["index"] for e in v["leaks"]],
             **({"before": v["before"], "after_predicted": v["after"]} if v.get("before") else {})}
            for k, v in sorted(p.items())]


def check(sec, template=None):
    """Warnings for the page / CLI."""
    out = []
    if not sec:
        return out
    if template:
        n = len(template["template"]["slots"])
        if len(sec["slots"]) != n:
            out.append({"message": f"the color section has {len(sec['slots'])} slots but the template has {n}: "
                                   "run `reelcopier12.py add` to refresh it"})
    if sec.get("strength", 0) == 0 and sec.get("grade", True):
        out.append({"message": "grade strength is 0: the clips keep their own colour"})
    return out


# ---------------------------------------------------------------- comparing a render with the reference

def compare(reference_sec, video, template):
    """Measure a render slot by slot and compare with the reference targets (Works-when numbers)."""
    sc = scan(video, template)
    rows = []
    for ref, got in zip(reference_sec["slots"], sc["slots"]):
        a, b = describe(got["look"]), ref["look"]
        rows.append({"slot": ref["index"],
                     "render": {k: a[k] for k in ("brightness", "contrast", "saturation", "warmth", "tint",
                                                  "vignette", "average_color")},
                     "reference": {k: b[k] for k in ("brightness", "contrast", "saturation", "warmth", "tint",
                                                     "vignette", "average_color")},
                     "grain": {"render": round(got["grain"], 2), "reference": b.get("grain")}})
    return rows


def look_distance(a, b):
    """One number for how far apart two looks are (brightness/contrast in %, the rest in levels)."""
    return (abs(a["brightness"] - b["brightness"]) + abs(a["contrast"] - b["contrast"]) * 0.5
            + abs(a["saturation"] - b["saturation"]) + abs(a["warmth"] - b["warmth"]) + abs(a["tint"] - b["tint"]))
