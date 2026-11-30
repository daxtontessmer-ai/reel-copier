"""Layer 7: cover frame. Score frames of a render and suggest the 3 best covers (stdlib + ffmpeg).

Every candidate frame (about 6 per second, not within 3 frames of a cut and never on the brand end
card) gets five scores from 0 to 1. They're plain image measurements on a 180x320 copy of the frame;
nothing is learned and there is no face/OCR model:

  sharp    Laplacian variance (detail/focus), times a penalty for motion against the previous frame
  light    exposure near mid-grey, contrast, and few crushed or blown-out pixels
  subject  a face-like skin-tone blob (YCbCr skin rule + shape), or one compact region that stands
           out in colour/detail from the rest of the frame (a "clear subject")
  text     only when the template has on-screen text with wording: the text is fully on (not fading
           in/out) and has enough contrast against what's behind it
  framing  "nothing cut off": the face/subject doesn't run off the frame edge, it and the text sit
           inside Instagram's 3:4 profile-grid crop, and the frame isn't next to a cut

The total is a weighted mean. The top 3 come from different slots (shots) when there are 3 or more,
so you get 3 different pictures to choose from, not 3 neighbouring frames of one shot.
"""

import math
import os
import shutil
import subprocess

from . import media
from . import template as tpl

VERSION = 1
A_W, A_H = 180, 320          # analysis size (9:16)
S_W, S_H = 90, 160           # skin/subject size
PER_SECOND = 6               # candidate frames per second
CUT_GUARD = 3                # frames either side of a cut that are never candidates
GRID = 0.125                 # Instagram profile grid shows the 3:4 centre: 12.5 % cropped top and bottom
WEIGHTS = {"sharp": 0.30, "light": 0.20, "subject": 0.25, "framing": 0.15, "text": 0.10}
TEXT_SETTLE = 0.15           # s after a text item starts / before it ends when it may still be animating


class CoverError(ValueError):
    pass


def clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


# ---------------------------------------------------------------- decoding

def _frames(video, w=A_W, h=A_H):
    """Yield (frame number, rgb bytes) for every frame of the video at w x h."""
    cmd = [media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", video, "-map", "0:v:0",
           "-vf", f"scale={w}:{h}:flags=area,format=rgb24", "-f", "rawvideo", "-"]
    size = w * h * 3
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    n = 0
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            yield n, buf
            n += 1
    finally:
        proc.stdout.close()
        err = proc.stderr.read().decode(errors="replace")
        proc.stderr.close()
        if proc.wait() != 0 and n == 0:
            raise CoverError(f"ffmpeg could not decode {os.path.basename(video)}: {err.strip()[-400:]}")


def gray_of(rgb):
    r, g, b = rgb[0::3], rgb[1::3], rgb[2::3]
    return [(77 * x + 150 * y + 29 * z) >> 8 for x, y, z in zip(r, g, b)]


def half(rgb, w=A_W, h=A_H):
    """Every other pixel/row: A_W x A_H rgb -> S_W x S_H list of (r, g, b)."""
    out = []
    for y in range(0, h, 2):
        row = rgb[y * w * 3:(y + 1) * w * 3]
        out.extend(zip(row[0::6], row[1::6], row[2::6]))
    return out


# ---------------------------------------------------------------- measurements

def sharpness(g, w=A_W, h=A_H):
    """Variance of the 4-neighbour Laplacian (higher = more fine detail in focus)."""
    vals = []
    for y in range(1, h - 1):
        up, row, dn = g[(y - 1) * w:y * w], g[y * w:(y + 1) * w], g[(y + 1) * w:(y + 2) * w]
        vals.extend(4 * c - l - r - u - d for c, l, r, u, d in zip(row[1:-1], row[:-2], row[2:], up[1:-1], dn[1:-1]))
    m = sum(vals) / len(vals)
    return sum((v - m) ** 2 for v in vals) / len(vals)


def motion(g, prev):
    if prev is None:
        return 0.0
    return sum(abs(a - b) for a, b in zip(g[::3], prev[::3])) / len(g[::3])


def light_stats(g):
    n = len(g)
    mean = sum(g) / n
    std = math.sqrt(sum((v - mean) ** 2 for v in g[::2]) / len(g[::2]))
    dark = sum(1 for v in g if v < 14) / n
    blown = sum(1 for v in g if v > 245) / n
    return mean, std, dark, blown


def _ycc(p):
    r, g, b = p
    y = 0.299 * r + 0.587 * g + 0.114 * b
    return y, 128 - 0.168736 * r - 0.331264 * g + 0.5 * b, 128 + 0.5 * r - 0.418688 * g - 0.081312 * b


def is_skin(p):
    y, cb, cr = _ycc(p)
    return y > 45 and 77 <= cb <= 127 and 135 <= cr <= 173 and p[0] > p[2] and p[0] >= p[1]


def components(mask, w, h):
    """4-connected components of a boolean list: [(area, x0, y0, x1, y1)], biggest first."""
    seen = bytearray(len(mask))
    out = []
    for i, on in enumerate(mask):
        if not on or seen[i]:
            continue
        stack, seen[i] = [i], 1
        area, x0, y0, x1, y1 = 0, w, h, 0, 0
        while stack:
            j = stack.pop()
            area += 1
            x, y = j % w, j // w
            x0, x1, y0, y1 = min(x0, x), max(x1, x), min(y0, y), max(y1, y)
            for k in (j - 1 if x else -1, j + 1 if x < w - 1 else -1, j - w, j + w):
                if 0 <= k < len(mask) and mask[k] and not seen[k]:
                    seen[k] = 1
                    stack.append(k)
        out.append((area, x0, y0, x1, y1))
    out.sort(reverse=True)
    return out


def _edges(box, w, h):
    """Which frame edges a pixel box (x0, y0, x1, y1) touches."""
    x0, y0, x1, y1 = box
    return [n for n, hit in (("left", x0 <= 0), ("right", x1 >= w - 1), ("top", y0 <= 0), ("bottom", y1 >= h - 1)) if hit]


def face_blob(small, w=S_W, h=S_H):
    """The biggest face-like skin-tone blob, or None. Box fractions are of the frame."""
    mask = [is_skin(p) for p in small]
    ys = [0.299 * p[0] + 0.587 * p[1] + 0.114 * p[2] for p in small]
    for area, x0, y0, x1, y1 in components(mask, w, h)[:3]:
        frac = area / (w * h)
        if frac < 0.008:
            break
        bw, bh = x1 - x0 + 1, y1 - y0 + 1
        fill = area / (bw * bh)
        aspect = (bh / h * 16) / (bw / w * 9)   # height/width in real pixels (9:16 frame)
        # skin is smooth: rock, sand, wood grain and fabric in skin colours are not
        d = [abs(ys[i] - ys[i + 1]) for y in range(y0, y1 + 1) for i in range(y * w + x0, y * w + x1)
             if mask[i] and mask[i + 1]]
        texture = sum(d) / max(1, len(d))
        if fill >= 0.35 and 0.6 <= aspect <= 2.6 and texture <= SKIN_TEXTURE:
            return {"area": round(frac, 4), "box": [round(x0 / w, 3), round(y0 / h, 3), round((x1 + 1) / w, 3),
                                                     round((y1 + 1) / h, 3)],
                    "edges": _edges((x0, y0, x1, y1), w, h), "fill": round(fill, 2),
                    "texture": round(texture, 2)}
    return None


SKIN_TEXTURE = 7.0     # max mean step between neighbouring skin pixels (faces measure 2-6)
CELL = 10   # px of the S_W x S_H image per saliency cell -> 9 x 16 cells


def subject_region(small, w=S_W, h=S_H):
    """Cells that stand out from the frame's typical colour and detail. Returns a dict with
    clarity (0..1), the region box (fractions) and which edges it touches."""
    cw, ch = w // CELL, h // CELL
    cells = []
    for cy in range(ch):
        for cx in range(cw):
            px = [_ycc(small[(cy * CELL + y) * w + cx * CELL + x]) for y in range(0, CELL, 2) for x in range(0, CELL, 2)]
            n = len(px)
            my, mb, mr = (sum(p[k] for p in px) / n for k in range(3))
            detail = sum(abs(px[i][0] - px[i - 1][0]) for i in range(1, n)) / (n - 1)
            cells.append((my, mb, mr, detail))
    def median(vals):
        s = sorted(vals)
        return s[len(s) // 2]
    ref = [median([c[k] for c in cells]) for k in range(4)]
    sal = [math.sqrt(0.25 * (c[0] - ref[0]) ** 2 + (c[1] - ref[1]) ** 2 + (c[2] - ref[2]) ** 2) + 1.5 * max(0.0, c[3] - ref[3])
           for c in cells]
    top = max(sal)
    if top < 12:
        return {"clarity": 0.0, "box": None, "edges": [], "area": 0.0}
    mask = [s >= 0.45 * top for s in sal]
    comps = components(mask, cw, ch)
    area, x0, y0, x1, y1 = comps[0]
    total = sum(mask)
    frac = area / (cw * ch)
    concentration = area / total                          # one region, not scattered spots
    contrast = clamp((top - 12) / 40)
    size_ok = 1.0 if 0.04 <= frac <= 0.45 else (0.5 if frac <= 0.65 else 0.15)
    return {"clarity": round(contrast * concentration * size_ok, 3), "area": round(frac, 3),
            "box": [round(x0 / cw, 3), round(y0 / ch, 3), round((x1 + 1) / cw, 3), round((y1 + 1) / ch, 3)],
            "edges": _edges((x0, y0, x1, y1), cw, ch)}


def luminance(c):
    def lin(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(c[0]) + 0.7152 * lin(c[1]) + 0.0722 * lin(c[2])


def contrast_ratio(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def hex_rgb(h):
    h = (h or "#ffffff").lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) if len(h) == 6 else (255, 255, 255)


def ring_colour(rgb, box, w=A_W, h=A_H):
    """Mean colour of a thin ring just outside a text box (what the text sits on)."""
    x0, y0 = int(box[0] * w), int(box[1] * h)
    x1, y1 = int(math.ceil(box[2] * w)), int(math.ceil(box[3] * h))
    pts = []
    for x in range(max(0, x0 - 3), min(w, x1 + 3)):
        for y in (y0 - 3, y1 + 2):
            if 0 <= y < h:
                pts.append((x, y))
    for y in range(max(0, y0), min(h, y1)):
        for x in (x0 - 3, x1 + 2):
            if 0 <= x < w:
                pts.append((x, y))
    if not pts:
        return (128, 128, 128)
    acc = [0, 0, 0]
    for x, y in pts:
        i = (y * w + x) * 3
        for k in range(3):
            acc[k] += rgb[i + k]
    return tuple(a / len(pts) for a in acc)


# ---------------------------------------------------------------- scoring one frame

def score_frame(rgb, prev_gray, text_items, t, near_cut):
    """All scores and the reasons for one A_W x A_H frame. `text_items`: items with wording."""
    g = gray_of(rgb)
    lap = sharpness(g)
    mov = motion(g, prev_gray)
    mean, std, dark, blown = light_stats(g)
    small = half(rgb)
    face = face_blob(small)
    subj = subject_region(small)
    reasons, problems = [], []

    focus = clamp((math.log10(lap + 1) - 1.6) / 1.3)
    shake = clamp((mov - 10) / 40)          # frame-to-frame change: fast camera or subject movement
    sharp = focus * (1 - 0.5 * shake)
    if focus >= 0.7 and shake < 0.2:
        reasons.append("sharp")
    elif focus < 0.4:
        problems.append("soft / out of focus")
    if shake >= 0.3 and focus < 0.7:
        problems.append("motion blur (fast movement)")

    exposure = 1.0 - clamp((abs(mean - 125) - 30) / 70)
    contrast = clamp((std - 18) / 35)
    clipped = clamp((dark + blown - 0.05) / 0.35)
    light = clamp(0.5 * exposure + 0.3 * contrast + 0.2 * (1 - clipped)) * (1 - 0.5 * clipped)
    if mean < 70:
        problems.append("too dark")
    elif mean > 200:
        problems.append("too bright / washed out")
    elif contrast < 0.25:
        problems.append("flat (low contrast)")
    elif light >= 0.75:
        reasons.append("well lit")

    framing = 1.0
    face_score = 0.0
    if face:
        cut = face["edges"]
        top, bottom = face["box"][1], face["box"][3]
        face_score = 1.0 if 0.015 <= face["area"] <= 0.35 else 0.7
        if cut:
            face_score *= 0.6
            framing -= 0.5 if len(cut) == 1 else 0.7
            problems.append(f"face/skin cut off at the {' and '.join(cut)} edge")
        elif top < GRID or bottom > 1 - GRID:
            framing -= 0.25
            problems.append("face partly outside the 3:4 profile-grid crop")
        else:
            reasons.append("face in frame")
    subject = max(face_score, subj["clarity"])
    if subj["clarity"] >= 0.5 and not face:
        reasons.append("clear subject")
    if subj["box"] and subj["clarity"] >= 0.3 and subj["edges"] and not face:
        framing -= 0.1 * len(subj["edges"])
        if len(subj["edges"]) >= 2:
            problems.append("subject runs off the frame")
    if not face and subj["clarity"] < 0.2:
        problems.append("no face or clear subject")

    text, on = None, []
    if text_items:
        for it in text_items:
            if it["start"] <= t < it["end"]:
                on.append(it)
        if not on:
            text = 0.35
        else:
            parts = []
            for it in on:
                box = [it["x"], it["y"], it["x"] + it["w"], it["y"] + it["h"]]
                settled = it["start"] + TEXT_SETTLE <= t <= it["end"] - TEXT_SETTLE
                behind = hex_rgb(it["box"]) if it.get("box") else ring_colour(rgb, box)
                cr = contrast_ratio(hex_rgb(it.get("color")), behind)
                s = clamp((cr - 1.5) / 3.0) * (1.0 if settled else 0.3)
                parts.append(s)
                word = (it.get("wording") or "").replace("\n", " ")[:24]
                if not settled:
                    problems.append(f"text \"{word}\" is fading in/out")
                elif cr < 3:
                    problems.append(f"text \"{word}\" is hard to read ({cr:.1f}:1 contrast)")
                else:
                    reasons.append(f"text \"{word}\" readable ({cr:.1f}:1)")
                if box[1] < GRID or box[3] > 1 - GRID or box[0] < 0.02 or box[2] > 0.98:
                    framing -= 0.3
                    problems.append(f"text \"{word}\" outside the 3:4 profile-grid crop")
            text = min(parts)
    if near_cut:
        framing -= 0.4
        problems.append("next to a cut")

    scores = {"sharp": round(sharp, 3), "light": round(light, 3), "subject": round(subject, 3),
              "framing": round(clamp(framing), 3)}
    if text is not None:
        scores["text"] = round(text, 3)
    w = {k: v for k, v in WEIGHTS.items() if k in scores}
    total = sum(scores[k] * w[k] for k in scores) / sum(w.values())
    return {"score": round(total, 4), "scores": scores,
            "measures": {"laplacian_var": round(lap, 1), "motion": round(mov, 2), "mean_luma": round(mean, 1),
                         "luma_std": round(std, 1), "clipped": round(dark + blown, 3)},
            "face": face, "subject": subj if subj["box"] else None,
            "reasons": reasons, "problems": problems}, g


# ---------------------------------------------------------------- whole video

def cut_frames_of(template, fps):
    """Frame numbers where a new slot starts (slot boundaries of a render, same timing as the format)."""
    return [s["start_frame"] for s in template["template"]["slots"][1:]]


def segments_of(template):
    return [(s["index"], s["start_frame"], s["start_frame"] + s["frames"]) for s in template["template"]["slots"]]


def excluded_ranges(template, fps, mode=None, blend=0.0):
    """Frame ranges that are never a cover: the brand end card (and its dissolve, by loop mode)."""
    fmt = template["template"]["frames"]
    card = template["template"]["end_card"]
    card_n = int(round(card.get("duration", 2.0) * fps)) if card.get("enabled", True) else 0
    out = [(fmt, 10 ** 9)]
    if mode == "overlay" and card_n:
        out.append((fmt - card_n, fmt))
    if mode == "bridge" and blend:
        out.append((0, int(round(blend * fps))))
    return out


def text_items_of(template):
    sec = (template or {}).get("onscreen_text") or {}
    if not sec or sec.get("enabled") is False:
        return []
    return [it for it in sec.get("items", []) if it.get("wording")]


def analyze(video, template=None, *, mode=None, blend=0.0, per_second=PER_SECOND, cuts=None):
    """Score candidate frames of `video` and pick the top 3. `template` (the format that was rendered)
    gives the slot boundaries, end card and text items; without one, Layer 1 finds the cuts."""
    info = media.probe(video)
    if not info.get("width"):
        raise CoverError("no video stream")
    fps = float(info["fps"])
    if template is None and cuts is None:
        try:
            cuts_json = tpl.cuts_from_video(video)
            cuts = [c["frame"] if isinstance(c, dict) else round(c * fps)
                    for c in cuts_json.get("timing", cuts_json).get("cuts", [])]
        except (tpl.TemplateError, ValueError, KeyError):
            cuts = []
    if template is not None:
        cut_frames = cut_frames_of(template, fps)
        segs = segments_of(template)
        skip = excluded_ranges(template, fps, mode, blend)
        items = text_items_of(template)
    else:
        cut_frames = sorted(int(c) for c in cuts or [])
        bounds = [0] + cut_frames + [10 ** 9]
        segs = [(k + 1, bounds[k], bounds[k + 1]) for k in range(len(bounds) - 1)]
        skip, items = [], []
    step = max(1, int(round(fps / per_second)))

    def slot_of(n):
        return next((s for s, a, b in segs if a <= n < b), None)

    cands, prev = [], None
    total = 0
    for n, rgb in _frames(video):
        total = n + 1
        want = n % step == 0 and not any(a <= n < b for a, b in skip)
        near = any(abs(n - c) < CUT_GUARD or n == c - CUT_GUARD for c in cut_frames) or n < 2
        if want and not near:
            res, g = score_frame(rgb, prev, items, n / fps, False)
            res.update(frame=n, time=round(n / fps, 3), slot=slot_of(n))
            cands.append(res)
            prev = g
        elif n % step == step - 1 or want:
            prev = gray_of(rgb)       # the frame before the next candidate, for motion
        else:
            prev = None
    if not cands:
        raise CoverError("no frame could be a cover (video too short, or all end card)")
    top = pick_top(cands, 3)
    best = top[0]
    section = {
        "version": VERSION, "enabled": True, "video": os.path.abspath(video), "fps": round(fps, 4),
        "frames": total, "width": info["width"], "height": info["height"], "step": step,
        "candidates_scored": len(cands), "weights": {k: v for k, v in WEIGHTS.items() if k != "text" or items},
        "text_items": len(items),
        "top": [dict(c, rank=i + 1) for i, c in enumerate(top)],
        "chosen": 1,
        "scores": {"times": [c["time"] for c in cands], "values": [c["score"] for c in cands]},
        "summary": (f"best cover {best['time']:.2f} s (frame {best['frame']}, slot {best['slot']}), score "
                    f"{best['score']:.2f}; {len(top)} suggestion(s) from {len(cands)} frames"),
    }
    return section


def pick_top(cands, k=3, min_gap=1.0):
    """Best candidates, one per slot while there are enough slots, otherwise at least min_gap s apart."""
    ranked = sorted(cands, key=lambda c: -c["score"])
    slots = {c["slot"] for c in cands}
    out = []
    for c in ranked:
        if len(out) == k:
            break
        if len(slots) >= k and any(o["slot"] == c["slot"] for o in out):
            continue
        if any(abs(o["time"] - c["time"]) < min_gap for o in out):
            continue
        out.append(c)
    for c in ranked:          # fewer distinct pictures than k: fill up with what's left
        if len(out) == k:
            break
        if c not in out and all(o["frame"] != c["frame"] for o in out):
            out.append(c)
    return out


# ---------------------------------------------------------------- images

def extract_frame(video, frame, out, fps=None):
    """Full-resolution JPG of one frame (exact frame number)."""
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    res = subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", video,
                          "-vf", f"select=eq(n\\,{int(frame)})", "-frames:v", "1", "-q:v", "2", "-update", "1", out],
                         capture_output=True, text=True)
    if res.returncode != 0 or not os.path.isfile(out):
        raise CoverError(f"could not write {out}: {res.stderr.strip()[-300:]}")
    return out


def cover_paths(video, k=3, folder=None):
    stem = os.path.splitext(os.path.abspath(video))[0]
    if folder:
        stem = os.path.join(os.path.abspath(folder), os.path.basename(stem))
    return stem + "_cover.jpg", [f"{stem}_cover_{i}.jpg" for i in range(1, k + 1)]


def write_images(section, video=None, folder=None):
    """Write <video>_cover_1..3.jpg (the suggestions) and <video>_cover.jpg (the chosen one), next to
    the video or in `folder`."""
    video = video or section["video"]
    section["folder"] = os.path.abspath(folder) if folder else None
    main, picks = cover_paths(video, len(section["top"]), folder)
    for c, path in zip(section["top"], picks):
        extract_frame(video, c["frame"], path)
        c["image"] = path
    choose(section, section.get("chosen", 1), video)
    return main


def choose(section, rank=None, video=None, at=None):
    """Make suggestion `rank` (1-3) the cover, or any time `at` (s) you pick yourself."""
    video = video or section["video"]
    main, _ = cover_paths(video, folder=section.get("folder"))
    if at is not None:
        frame = int(round(float(at) * section["fps"]))
        if not 0 <= frame < section["frames"]:
            raise CoverError(f"--at {at} is outside the video (0..{section['frames'] / section['fps']:.2f} s)")
        extract_frame(video, frame, main)
        section["chosen"] = None
        section["custom"] = {"frame": frame, "time": round(frame / section["fps"], 3)}
    else:
        rank = int(rank)
        if not 1 <= rank <= len(section["top"]):
            raise CoverError(f"suggestion {rank} does not exist (1..{len(section['top'])})")
        c = section["top"][rank - 1]
        if c.get("image") and os.path.isfile(c["image"]):
            shutil.copyfile(c["image"], main)
        else:
            extract_frame(video, c["frame"], main)
        section["chosen"] = rank
        section.pop("custom", None)
    section["cover"] = main
    return main


# ---------------------------------------------------------------- text

def describe(c):
    good = ", ".join(c["reasons"]) or "nothing special"
    bad = ("; but " + ", ".join(c["problems"])) if c["problems"] else ""
    s = c["scores"]
    parts = " ".join(f"{k} {s[k]:.2f}" for k in ("sharp", "light", "subject", "text", "framing") if k in s)
    return f"{c['time']:6.2f} s  frame {c['frame']:4d}  slot {c['slot']}  score {c['score']:.2f}  [{parts}]\n" \
           f"           {good}{bad}"


def summary_text(section):
    lines = ["Cover: " + section["summary"]]
    for c in section["top"]:
        mark = " (chosen)" if section.get("chosen") == c["rank"] else ""
        lines.append(f"  #{c['rank']}{mark} " + describe(c).lstrip())
    if section.get("custom"):
        lines.append(f"  chosen yourself: {section['custom']['time']:.2f} s (frame {section['custom']['frame']})")
    return "\n".join(lines)
