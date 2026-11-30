"""Layer 4: label every slot PHOTO or VIDEO, and warn about the wrong type or a too-short clip.

How a slot is labelled (ffmpeg + Python stdlib only, no ML):

A photo in a Reel is a still image that is either frozen or moved as a whole (a Ken Burns
zoom or pan). Every frame of it is then the previous frame zoomed and shifted, with nothing
else changing. Video always has something the whole-frame zoom/shift can't explain: parallax,
people or water moving, motion blur, handheld wobble, sensor noise.

So for up to PAIRS frame pairs (k, k+STRIDE) inside each slot, at 54 px wide (lightly blurred),
we
  1. measure the plain frame difference (mean |a - b|, 0..255), and if the frames differ,
  2. fit the best zoom + pan (sub-pixel, Gauss-Newton with bilinear sampling) and measure what
     is left over: the *residual* over the frame, and *local*, the residual in the worst 7x7 block.
Frames STRIDE (5) apart rather than neighbours, so a slow subject or a slow camera has moved
far enough to show, while a photo's zoom/pan is still explained exactly.
Rules, on the medians over the pairs:
  - frozen in >= 80 % of the pairs                                 -> PHOTO (still)
  - residual <= PHOTO_MAX -> PHOTO, >= VIDEO_MIN -> VIDEO, between -> the closer side (low conf.)
  - a PHOTO that changes without moving (no zoom/pan, difference >= GRAIN): grain or flicker
    -> VIDEO, low confidence (a locked-off shot)
  - a PHOTO with one block changing much more than the rest (local >= LOCAL_MIN and
    >= LOCAL_RATIO x residual): something moves in a still frame -> VIDEO, low confidence
The fitted zoom and pan are reported as the slot's motion ("slow zoom in", "pan left", "still").

Template JSON (adds a `media_type` section; earlier sections are untouched):

    "media_type": {
      "version": 1,
      "slots": [{"index": 1, "type": "video", "detected": "video", "override": null,
                 "confidence": "high", "residual": 2.38, "local": 11.8, "difference": 9.1,
                 "still": 0.0, "pairs": 6, "stride": 5, "motion": "moving camera", "zoom_rate": 0.0, "pan": [0.1, 0.0],
                 "length": 2.5, "min_clip": 2.5}, ...],
      "counts": {"photo": 0, "video": 11},
      "summary": "...", "thresholds": {...}
    }

Fill checks (`check_fill`, `check_template`) compare what you dropped into a slot with that label:
  wrong_type   a photo in a VIDEO slot / a video in a PHOTO slot
  too_short    the clip from its in-point is shorter than the slot (its last frame would be held)
  bad_in       the in-point is at or past the end of the clip
  looks_still  the part of your video that would be used is (nearly) a still image, in a VIDEO slot
"""

import math
import os
import subprocess

from . import media

VERSION = 2                # 2: "black" and "screen" labels (phase 15)
A_W = 54                  # analysis width; height follows the frame's aspect
MARGIN = 6                # border left out of the fit (zoom/pan pulls pixels in from outside)
PAIRS = 6                 # frame pairs measured per slot
STRIDE = 5                # pairs are (k, k + STRIDE)
FROZEN = 0.05             # plain difference below this = identical frames
PHOTO_MAX = 1.10          # median residual at or below -> PHOTO   (photo fixtures: <= 0.82)
VIDEO_MIN = 1.70          # median residual at or above -> VIDEO   (reference reel: >= 2.38)
SURE_PHOTO = 0.90         # ... confidence "high" outside these
SURE_VIDEO = 2.20
GRAIN = 0.15              # a photo that doesn't move changes by less than this
STILL_MOTION = 0.005      # ... "doesn't move": zoom (ln/s) and pan (widths/s) below this
LOCAL_MIN = 6.0           # one block's residual at least this ...
LOCAL_RATIO = 10.0        # ... and this many times the frame's residual = a moving subject
ZOOM_SLOW = 0.02          # |ln scale| per second that counts as a zoom
ZOOM_FAST = 0.12
PAN_MIN = 0.02            # frame widths per second that count as a pan
CAMERA_MOVE = 0.10        # video: camera moving >= 10 % of the frame per second
LOOKS_STILL = 0.90        # your clip: residual below this in a VIDEO slot = basically a still
BLUR = 1.0                # light blur before the fit: bilinear resampling of sharp edges looks like motion
BLOCK = 7                 # local-motion blocks (analysis px)
TYPES = ("photo", "video", "black", "screen")
# phase 15: a black/near-black slot (blackout transition) and a still screen (app UI, screenshot, graphic)
# are not PHOTO slots.
BLACK_MEAN = 25            # mean luma at or below ...
BLACK_BRIGHT = 0.005       # ... with at most this share of pixels brighter than 60 = black frame
BLACK_SHARE = 0.7          # share of a slot's sampled frames that are black -> "black"
SCREEN_W, SCREEN_H = 216, 384   # one sharp (unblurred) frame per still slot
SCREEN_FLAT = 0.65         # share of pixels with no neighbour differing by > 1 (flat UI areas) ...
SCREEN_EDGE = 0.01         # ... plus at least this share of hard edges (text, icons): a screen


class MediaTypeError(ValueError):
    pass


# ------------------------------------------------------------------ decoding

def analysis_size(width, height):
    h = max(2 * MARGIN + 8, int(round(A_W * height / max(1, width))))
    return A_W, h


def decode(path, w, h, start=None, frames=None):
    """Gray frames (lists of ints) of a video at w x h, presentation order."""
    cmd = [media.find_tool("ffmpeg"), "-v", "error", "-nostdin"]
    if start:
        cmd += ["-ss", f"{start:.4f}"]
    cmd += ["-i", path, "-an", "-sn", "-vf", f"scale={w}:{h}:flags=area,format=gray,gblur=sigma={BLUR}",
            "-fps_mode", "passthrough"]
    if frames:
        cmd += ["-frames:v", str(int(frames))]
    cmd += ["-f", "rawvideo", "-"]
    res = subprocess.run(cmd, capture_output=True)
    if res.returncode != 0:
        raise MediaTypeError(f"ffmpeg could not decode {path}: {res.stderr.decode(errors='replace').strip()}")
    size = w * h
    data = res.stdout
    return [list(data[i:i + size]) for i in range(0, len(data) - size + 1, size)]


# ------------------------------------------------------------------ zoom + pan fit

def _warp(a, w, h, s, tx, ty, xs, ys):
    """Bilinear samples of frame a at c + s * (p - c) + t for the points p = (xs[i], ys[i])."""
    cx, cy = (w - 1) / 2, (h - 1) / 2
    hi_u, hi_v = w - 1.001, h - 1.001
    out = []
    put = out.append
    for x, y in zip(xs, ys):
        u = cx + s * (x - cx) + tx
        v = cy + s * (y - cy) + ty
        u = 0.0 if u < 0 else hi_u if u > hi_u else u
        v = 0.0 if v < 0 else hi_v if v > hi_v else v
        iu, iv = int(u), int(v)
        fu, fv = u - iu, v - iv
        i = iv * w + iu
        top = a[i] + (a[i + 1] - a[i]) * fu
        bot = a[i + w] + (a[i + w + 1] - a[i + w]) * fu
        put(top + (bot - top) * fv)
    return out


def _inv3(m):
    a, b, c = m[0]
    d, e, f = m[1]
    g, h, i = m[2]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(det) < 1e-9:
        return None
    return [[(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det],
            [(f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det],
            [(d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det]]


def _shift_init(a, b, w, h, p=4):
    """Integer pan (dx, dy) so that a[p + d] best matches b[p], from row/column profiles."""
    def prof(f):
        rows = [sum(f[y * w:(y + 1) * w]) / w for y in range(h)]
        cols = [sum(f[x::w]) / h for x in range(w)]
        return rows, cols

    def best(pa, pb):
        n = len(pa)
        return min(range(-p, p + 1), key=lambda d: sum(abs(pb[k] - pa[k + d]) for k in range(p, n - p)))
    ra, ca = prof(a)
    rb, cb = prof(b)
    return best(ca, cb), best(ra, rb)


def fit(a, b, w, h, margin=MARGIN, iters=8):
    """Best zoom + pan mapping frame a onto frame b: b(p) ~ a(c + s (p - c) + t) + bias.

    Returns (residual, s, tx, ty, local): residual is the mean absolute difference left after the
    fit (0..255 grey levels); s < 1 means b is zoomed in relative to a; t is in analysis pixels;
    local is the same residual in the worst BLOCK x BLOCK block.
    """
    cx, cy = (w - 1) / 2, (h - 1) / 2
    xs, ys, bv, js, jx, jy = [], [], [], [], [], []
    for y in range(margin, h - margin):
        row = y * w
        for x in range(margin, w - margin):
            i = row + x
            gx = (b[i + 1] - b[i - 1]) * 0.5
            gy = (b[i + w] - b[i - w]) * 0.5
            xs.append(x)
            ys.append(y)
            bv.append(b[i])
            jx.append(gx)
            jy.append(gy)
            js.append(gx * (x - cx) + gy * (y - cy))
    n = len(bv)
    cols = []
    for j in (js, jx, jy):  # centred, so a brightness offset (a fade) doesn't count as motion
        m = sum(j) / n
        cols.append([v - m for v in j])
    hinv = _inv3([[sum(map(lambda p, q: p * q, ci, cj)) for cj in cols] for ci in cols])

    def residual(s, tx, ty):
        e = [p - q for p, q in zip(_warp(a, w, h, s, tx, ty, xs, ys), bv)]
        m = sum(e) / n
        return sum(abs(v - m) for v in e) / n, e

    def local(e):
        m = sum(e) / n
        return _block_max([abs(v - m) for v in e], w - 2 * margin)

    dx, dy = _shift_init(a, b, w, h)
    best = None
    for start in ((1.0, 0.0, 0.0), (1.0, float(dx), float(dy))):
        if best and start == (1.0, 0.0, 0.0):
            continue
        s, tx, ty = start
        r0, _ = residual(s, tx, ty)
        if hinv is not None:
            for _ in range(iters):
                _, e = residual(s, tx, ty)
                g = [sum(map(lambda p, q: p * q, c, e)) for c in cols]
                ds, ddx, ddy = (sum(hinv[r][k] * g[k] for k in range(3)) for r in range(3))
                if not all(map(math.isfinite, (ds, ddx, ddy))) or abs(ds) > 0.5:
                    break
                s, tx, ty = s / (1 + ds), tx - s * ddx / (1 + ds), ty - s * ddy / (1 + ds)
                if abs(ds) < 1e-5 and abs(ddx) < 0.01 and abs(ddy) < 0.01:
                    break
        r, _ = residual(s, tx, ty)
        if r > r0:  # the fit diverged: keep the start point
            r, (s, tx, ty) = r0, start
        if best is None or r < best[0]:
            best = (r, s, tx, ty)
    return best + (local(residual(*best[1:])[1]),)


def _block_max(err, w, size=BLOCK):
    """Largest mean of `err` (a w-wide grid, row-major) over size x size blocks: a person or a
    wave moving in one part of an otherwise still frame."""
    h = len(err) // w
    best = 0.0
    for by in range(0, h - size + 1, size):
        for bx in range(0, w - size + 1, size):
            v = sum(sum(err[(by + y) * w + bx:(by + y) * w + bx + size]) for y in range(size)) / (size * size)
            best = max(best, v)
    return best


def _diff(a, b):
    return sum(map(abs, map(int.__sub__, a, b))) / len(a)


# ------------------------------------------------------------------ classification

def _median(v):
    v = sorted(v)
    n = len(v)
    if not n:
        return 0.0
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def stride_for(frames):
    return max(1, min(STRIDE, frames - 3 if frames >= 6 else frames - 1))


def pair_indices(start, frames, pairs=PAIRS, stride=None):
    """Frame indices k (pairs k, k + stride) spread evenly inside [start, start + frames),
    avoiding the first and last frame next to a cut when the slot is long enough."""
    stride = stride or stride_for(frames)
    lo, hi = start, start + frames - 1 - stride          # k + stride must stay inside the slot
    if frames >= 6:
        lo, hi = start + 1, start + frames - 2 - stride
    if hi < lo:
        return []
    n = min(pairs, hi - lo + 1)
    if n == 1:
        return [lo]
    return sorted({lo + round(i * (hi - lo) / (n - 1)) for i in range(n)})


def measure(frames, ks, w, h, fps, stride=STRIDE):
    """Measure pairs (k, k + stride) of decoded gray frames. Returns the per-slot numbers."""
    diffs, resid, locs, zooms, pans_x, pans_y = [], [], [], [], [], []
    for k in ks:
        a, b = frames[k], frames[k + stride]
        d = _diff(a, b)
        diffs.append(d)
        if d == 0:
            for v in (resid, locs, zooms, pans_x, pans_y):
                v.append(0.0)
            continue
        r, s, tx, ty, loc = fit(a, b, w, h)
        resid.append(r)
        locs.append(loc)
        zooms.append((-math.log(s) if s > 0 else 0.0) / stride)   # > 0: zooming in
        pans_x.append(tx / stride)
        pans_y.append(ty / stride)
    if not ks:
        return None
    return {
        "pairs": len(ks),
        "stride": stride,
        "residual": round(_median(resid), 3),
        "local": round(_median(locs), 3),
        "difference": round(_median(diffs), 3),
        "still": round(sum(d < FROZEN for d in diffs) / len(diffs), 3),
        "zoom_rate": round(_median(zooms) * float(fps), 4),               # ln scale per second
        "pan": [round(_median(pans_x) * float(fps) / w, 4),               # frame widths per second
                round(_median(pans_y) * float(fps) / w, 4)],
    }


def decide(m):
    """Numbers from `measure` -> (type, confidence)."""
    if m is None:
        return "video", "none"
    short = m.get("stride", STRIDE) < STRIDE
    if m["still"] >= 0.8:
        return "photo", "low" if short else "high"
    r = m["residual"]
    if r <= PHOTO_MAX:
        kind, conf = "photo", ("high" if r <= SURE_PHOTO else "low")
    elif r >= VIDEO_MIN:
        kind, conf = "video", ("high" if r >= SURE_VIDEO else "low")
    else:
        kind, conf = ("photo" if r - PHOTO_MAX < VIDEO_MIN - r else "video"), "low"
    if kind == "photo":
        if (abs(m["zoom_rate"]) < STILL_MOTION and max(map(abs, m["pan"])) < STILL_MOTION
                and m["difference"] >= GRAIN and m["still"] < 0.5):
            return "video", "low"          # changes without moving: grain / flicker
        if m.get("local", 0) >= LOCAL_MIN and m["local"] >= LOCAL_RATIO * max(r, 0.05):
            return "video", "low"          # one part of a still frame moves
    return kind, ("low" if short else conf)


def motion_label(kind, m):
    if m is None:
        return "too short to measure"
    if kind == "video":
        speed = math.hypot(*m["pan"])
        return "moving camera" if speed >= CAMERA_MOVE else "steady shot"
    if m["still"] >= 0.8:
        return "still"
    parts = []
    z = m["zoom_rate"]
    if abs(z) >= ZOOM_SLOW:
        parts.append(("fast " if abs(z) >= ZOOM_FAST else "slow ") + ("zoom in" if z > 0 else "zoom out"))
    px, py = m["pan"]
    if max(abs(px), abs(py)) >= PAN_MIN:
        if abs(px) >= abs(py):
            parts.append("pan right" if px > 0 else "pan left")
        else:
            parts.append("pan down" if py > 0 else "pan up")
    return " + ".join(parts) or "still"


def _slot_entry(slot, m, override=None):
    kind, conf = decide(m)
    entry = {"index": slot["index"], "type": override or kind, "detected": kind, "override": override,
             "confidence": conf, "motion": motion_label(kind, m),
             "length": slot["length"], "min_clip": slot["length"]}
    entry.update({k: v for k, v in (m or {"pairs": 0}).items()})
    return entry


def classify_frames(frames, slots, w, h, fps, overrides=None):
    overrides = overrides or {}
    out = []
    for s in slots:
        stride = stride_for(s["frames"])
        ks = [k for k in pair_indices(s["start_frame"], s["frames"], stride=stride) if k + stride < len(frames)]
        m = measure(frames, ks, w, h, fps, stride) if ks else None
        out.append(_slot_entry(s, m, overrides.get(s["index"])))
    return out


def analyze(video, template, overrides=None):
    """`media_type` section for a template (needs its `template.slots`) and its reference video."""
    t = template["template"]
    old = template.get("media_type") or {}
    if overrides is None:
        overrides = {e["index"]: e["override"] for e in old.get("slots", []) if e.get("override")}
    w, h = analysis_size(t["width"], t["height"])
    frames = decode(video, w, h)
    if not frames:
        raise MediaTypeError(f"no frames decoded from {video}")
    fps = media.fps_fraction(t["fps"])
    entries = classify_frames(frames, t["slots"], w, h, fps, overrides)
    refine_still_types(video, frames, t["slots"], entries)
    section = {"version": VERSION,
               "slots": entries,
               "thresholds": {"photo_max": PHOTO_MAX, "video_min": VIDEO_MIN, "frozen": FROZEN,
                              "analysis": f"{w}x{h}"}}
    _refresh(section)
    return section


def is_black(frame):
    n = len(frame)
    return sum(frame) / n <= BLACK_MEAN and sum(1 for v in frame if v > 60) <= BLACK_BRIGHT * n


def screen_features(frame, w, h):
    """(flat share, hard-edge share) of a sharp gray frame."""
    flat = edge = n = 0
    for y in range(1, h - 1):
        row = y * w
        for i in range(row + 1, row + w - 1):
            c = frame[i]
            d = max(abs(c - frame[i - 1]), abs(c - frame[i + 1]), abs(c - frame[i - w]), abs(c - frame[i + w]))
            flat += d <= 1
            edge += d >= 40
            n += 1
    return flat / max(1, n), edge / max(1, n)


def _sharp_frame(video, t):
    cmd = [media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-ss", f"{max(0.0, t):.4f}", "-i", video,
           "-frames:v", "1", "-an", "-vf", f"scale={SCREEN_W}:{SCREEN_H}:flags=area,format=gray",
           "-f", "rawvideo", "-"]
    data = subprocess.run(cmd, capture_output=True).stdout
    return data if len(data) == SCREEN_W * SCREEN_H else None


def refine_still_types(video, frames, slots, entries):
    """Relabel black slots and still screens (phase 15). Changes `entries` in place."""
    for s, e in zip(slots, entries):
        ks = [k for k in range(s["start_frame"], s["start_frame"] + s["frames"]) if k < len(frames)]
        ks = ks[::max(1, len(ks) // 6)] or ks
        if ks and sum(is_black(frames[k]) for k in ks) >= BLACK_SHARE * len(ks):
            e["detected"], e["motion"] = "black", "black frames"
            e["black_share"] = round(sum(is_black(frames[k]) for k in ks) / len(ks), 2)
        elif e["detected"] == "photo":
            fr = _sharp_frame(video, s["start"] + s["length"] / 2)
            if fr:
                flat, edge = screen_features(fr, SCREEN_W, SCREEN_H)
                e["flat"], e["edges"] = round(flat, 3), round(edge, 3)
                if flat >= SCREEN_FLAT and edge >= SCREEN_EDGE:
                    e["detected"], e["motion"] = "screen", "still screen / UI"
        if not e.get("override"):
            e["type"] = e["detected"]
    return entries


def _refresh(section):
    slots = section["slots"]
    counts = {k: sum(e["type"] == k for e in slots) for k in TYPES}
    section["counts"] = counts
    photos = [e["index"] for e in slots if e["type"] == "photo"]
    unsure = [e["index"] for e in slots if e["confidence"] in ("low", "none") and not e["override"]]
    s = f"{counts['video']} video slot{'s' * (counts['video'] != 1)}, {counts['photo']} photo slot{'s' * (counts['photo'] != 1)}"
    for k in ("black", "screen"):
        if counts[k]:
            s += f", {counts[k]} {k} slot{'s' * (counts[k] != 1)}"
    if photos:
        s += f" (photos: {', '.join(map(str, photos))})"
    if unsure:
        s += f"; unsure about slot{'s' * (len(unsure) != 1)} {', '.join(map(str, unsure))}: check by eye"
    section["summary"] = s


def set_override(section, index, value):
    """Your call beats the heuristic: value 'photo', 'video' or None (= as detected)."""
    if value not in (None,) + TYPES:
        raise MediaTypeError("override must be photo, video, black, screen or auto")
    for e in section["slots"]:
        if e["index"] == int(index):
            e["override"] = value
            e["type"] = value or e["detected"]
            _refresh(section)
            return e
    raise MediaTypeError(f"slot {index} does not exist (1..{len(section['slots'])})")


# ------------------------------------------------------------------ fill checks

def clip_stillness(path, in_point, length, width=1080, height=1920):
    """Measure the part of a video that a slot would use (from in_point, `length` s). Returns the
    `measure` numbers, or None when it can't be read."""
    try:
        info = media.probe(path)
        w, h = analysis_size(info.get("width", width), info.get("height", height))
        fps = info.get("fps") or 30
        n = max(2, int(round(length * float(fps))))
        frames = decode(path, w, h, start=in_point, frames=n)
    except (MediaTypeError, subprocess.CalledProcessError, KeyError, ValueError):
        return None
    if len(frames) < 2:
        return None
    stride = stride_for(len(frames))
    ks = pair_indices(0, len(frames), stride=stride)
    return measure(frames, ks, w, h, fps, stride) if ks else None


def check_fill(entry, slot, fill, duration=None, deep=True):
    """Warnings for one filled slot. `entry` is the slot's media_type entry, `fill` the template
    fill ({"path", "kind", "in"}), `duration` the clip's length if already known."""
    if not fill:
        return []
    out = []
    want, got = entry["type"], fill["kind"]
    if want == "black":           # a blackout: anything (or nothing) can go here
        want = got
    elif want == "screen":        # a still screen: a screenshot or photo is the natural fill
        want = "photo"
    idx, length, in_pt = slot["index"], slot["length"], float(fill.get("in") or 0.0)
    name = os.path.basename(fill.get("path", ""))
    if got != want:
        if want == "video":
            msg = (f"the original used VIDEO here ({entry['motion']}); your photo {name} will be a "
                   f"still for {length:.2f} s. Use a clip of at least {length:.2f} s, or keep the photo on purpose.")
        else:
            msg = (f"the original used a PHOTO here ({entry['motion']}); you dropped a video ({name}). "
                   f"That works, but it will move where the original held still.")
        out.append({"slot": idx, "code": "wrong_type", "level": "warn", "message": f"slot {idx}: " + msg})
    if got == "video":
        if duration is None:
            try:
                duration = media.probe(fill["path"])["duration"]
            except (subprocess.CalledProcessError, KeyError, ValueError, OSError):
                duration = None
        if duration:
            have = duration - in_pt
            if have <= 1e-3:
                out.append({"slot": idx, "code": "bad_in", "level": "error",
                            "message": f"slot {idx}: in-point {in_pt:.2f} s is past the end of {name} "
                                       f"({duration:.2f} s); the slot would show a frozen last frame"})
            elif have + 1e-3 < length:
                out.append({"slot": idx, "code": "too_short", "level": "warn", "short_by": round(length - have, 3),
                            "message": f"slot {idx}: {name} is too short: {have:.2f} s from in-point "
                                       f"{in_pt:.2f} s, the slot needs {length:.2f} s (short by "
                                       f"{length - have:.2f} s; the last frame would be held). Use a clip of at least "
                                       f"{length + in_pt:.2f} s or move the in-point back."})
        if deep and want == "video" and (not duration or duration - in_pt > 1e-3):
            m = clip_stillness(fill["path"], in_pt, min(length, (duration - in_pt) if duration else length))
            if m and (m["still"] >= 0.8 or m["residual"] < LOOKS_STILL):
                out.append({"slot": idx, "code": "looks_still", "level": "info",
                            "message": f"slot {idx}: the part of {name} you picked is almost a still image; "
                                       f"the original's video moved here ({entry['motion']})."})
    return out


def check_template(t, deep=True):
    """All fill warnings of a template that has a `media_type` section."""
    mt = t.get("media_type")
    if not mt:
        return []
    by_index = {e["index"]: e for e in mt["slots"]}
    out = []
    for slot in t["template"]["slots"]:
        e = by_index.get(slot["index"])
        if e and slot.get("fill"):
            out.extend(check_fill(e, slot, slot["fill"], deep=deep))
    return out


# ------------------------------------------------------------------ text

def slot_line(e):
    kind = e["type"].upper()
    conf = "" if e["confidence"] == "high" else f" ({e['confidence']} confidence)"
    over = " [your call]" if e["override"] else ""
    need = (f"needs a clip >= {e['min_clip']:.2f} s" if e["type"] == "video"
            else "black (blackout: leave empty or use a black frame)" if e["type"] == "black"
            else "a screenshot or still graphic" if e["type"] == "screen"
            else f"any photo ({e['motion']})")
    nums = (f"residual {e['residual']:.2f}, difference {e['difference']:.2f}" if e.get("pairs")
            else "not measured")
    return f"  slot {e['index']:>2}  {kind:<6} {e['length']:>6.2f}s  {need}{conf}{over}  [{nums}]"


def summary_text(section):
    lines = ["Photo or video (Layer 4): " + section["summary"]]
    lines += [slot_line(e) for e in section["slots"]]
    return "\n".join(lines)


def warnings_text(warnings):
    if not warnings:
        return "fill check: no problems"
    return "\n".join(f"  {w['level']} [{w['code'].replace('_', ' ')}]: {w['message']}" for w in warnings)
