"""Edit template: a reel's analysed timeline turned into numbered, fillable slots.

template.json = the remake spec (`analyze.py`) plus, per base slot, what clip it expects (photo or video,
orientation, length) and its speed curve; typed transitions (cut, whip, inset, cut-out, fade); overlay/PiP
layers; text; audio; colour grade; export settings; and the slot thumbnails. `render.py` renders it with
whatever clips are dropped into the slots.
"""
import json
import os
import subprocess

import cv2
import numpy as np
from PIL import Image

from . import analyze as an
from . import overlays as ov
from .frames import load_all, probe, read_frames

VERSION = 1


def motion(small):
    """Per frame k (change from k-1 into k): global shift (fraction of width/height), flow median (px at
    the small size), mean abs diff, sharpness."""
    g = [cv2.cvtColor(np.ascontiguousarray(x), cv2.COLOR_RGB2GRAY) for x in small]
    h, w = g[0].shape
    win = cv2.createHanningWindow((w, h), cv2.CV_32F)
    out = [{"dx": 0.0, "dy": 0.0, "resp": 1.0, "flow": 0.0, "diff": 0.0}]
    for k in range(1, len(g)):
        a, b = g[k - 1].astype(np.float32), g[k].astype(np.float32)
        diff = float(np.abs(b - a).mean())
        (dx, dy), r = cv2.phaseCorrelate(a.copy(), b.copy(), win)
        fl = cv2.calcOpticalFlowFarneback(g[k - 1], g[k], None, 0.5, 3, 9, 3, 5, 1.1, 0)
        # zoom: the flow's radial part, flow ~ s * (p - centre) + t  ->  s = scale change per frame
        if k == 1:
            yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
            rx, ry = xx - (w - 1) / 2, yy - (h - 1) / 2
            rr = (rx * rx + ry * ry).sum()
        fx, fy = fl[..., 0] - fl[..., 0].mean(), fl[..., 1] - fl[..., 1].mean()
        zs = float((fx * rx + fy * ry).sum() / rr)
        out.append({"dx": round(dx / w, 4), "dy": round(dy / h, 4), "resp": round(float(r), 3),
                    "flow": round(float(np.median(np.linalg.norm(fl, axis=2))), 3), "diff": round(diff, 3),
                    "zoom": round(zs, 5)})
    return out


def slot_kind(mo, s, e):
    d = [m["diff"] for m in mo[s + 1:e]]
    if not d:
        return "video"
    return "photo" if np.median(d) < 0.35 and max(d) < 1.5 else "video"


def speed_curve(mo, s, e, fps):
    """Relative playback-rate keyframes for a slot from its motion profile. A steady shot is rate 1; a ramp
    shows as motion that rises (or falls) steadily by > 2.5x. Rates are relative to the fastest part."""
    f = np.array([m["flow"] for m in mo[s + 1:e]], np.float64)
    if len(f) < 10 or f.max() < 0.3:
        return [{"t": 0.0, "rate": 1.0}], None
    k = 5
    sm = np.convolve(np.pad(f, (k // 2, k // 2), mode="edge"), np.ones(k) / k, mode="valid")
    lo, hi = np.percentile(sm, 10), np.percentile(sm, 90)
    if hi < 2.5 * max(lo, 0.02):
        return [{"t": 0.0, "rate": 1.0}], None
    # a ramp is a steady trend: log-motion fits a line well and changes > 3x end to end
    n = len(sm)
    x = np.arange(n) / fps
    y = np.log(np.maximum(sm, 0.02))
    A = np.vstack([x, np.ones(n)]).T
    coef, res, *_ = np.linalg.lstsq(A, y, rcond=None)
    fit = A @ coef
    r2 = 1 - ((y - fit) ** 2).sum() / max(1e-9, ((y - y.mean()) ** 2).sum())
    span = abs(coef[0]) * (x[-1] - x[0])
    if r2 < 0.75 or span < np.log(3):
        return [{"t": 0.0, "rate": 1.0}], None
    kind = "ramp-up" if coef[0] > 0 else "ramp-down"
    sm = np.exp(fit)
    hi = sm.max()
    keys = []
    step = max(1, int(round(fps / 4)))
    for i in range(0, n, step):
        keys.append({"t": round(i / fps, 3), "rate": round(float(np.clip(sm[i] / hi, 0.1, 1.0)), 3)})
    keys.append({"t": round((n - 1) / fps, 3), "rate": round(float(np.clip(sm[-1] / hi, 0.1, 1.0)), 3)})
    return keys, kind


def classify_transition(t, spec, workdir):
    """dissolve (global alpha), panels (several tilted quads), inset (axis boxes: a PiP reveal), wipe (a simple
    convex shape that grows), cutout (a subject silhouette)."""
    fr = t["frames"]
    if t.get("kind") == "dissolve" or all("alpha" in f for f in fr):
        return "dissolve"
    if sum("polys" in f and len(f["polys"]) >= 2 for f in fr) >= max(1, 0.3 * len(fr)):
        return "panels"
    if all("rect" in f or "polys" in f for f in fr):
        return "inset"                     # one box or band (straight or slightly tilted): a PiP-style reveal
    # mostly one steady box with a few frames the fitter could not square (the band's content matched the old
    # shot there: DZ-In 3.47 s, a split screen with the next shot in the bottom 39 %): a box, not a silhouette
    rects = [f["rect"] for f in fr if "rect" in f]
    if len(rects) >= 0.6 * len(fr):
        med = np.median(np.array(rects), axis=0)
        def _iou(a, b):
            ix = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
            return ix / max(1e-9, (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - ix)
        if all(_iou(r, med) > 0.85 for r in rects):
            for f in fr:
                if "raster" in f:
                    f.pop("raster")
                    f["rect"] = [round(float(v), 4) for v in med]
            return "inset"
    import cv2
    areas, solid = [], []
    for f in fr:
        if "raster" not in f:
            continue
        m = np.asarray(Image.open(os.path.join(workdir, f["raster"])).convert("L")) > 127
        areas.append(m.mean())
        cs, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if cs:
            c = max(cs, key=cv2.contourArea)
            hull = cv2.contourArea(cv2.convexHull(c))
            solid.append(cv2.contourArea(c) / max(1.0, hull))
    grows = len(areas) >= 3 and all(b >= a - 0.01 for a, b in zip(areas[:-1], areas[1:])) and areas[-1] > 1.5 * areas[0]
    if grows and solid and np.median(solid) > 0.93:
        return "wipe"
    return "cutout"


def zoom_curve(mo, s, e, fps):
    """In-shot zoom (push-in / pull-back): the per-frame scale change integrated over the slot. Kept when the
    picture's scale changes by >= 8 % steadily (log-scale fits a line, r2 >= 0.8). Returns keyframes
    [{t, mag}]: magnification relative to the widest moment (>= 1), applied to the user's clip as a crop-zoom."""
    zs = np.array([m.get("zoom", 0.0) for m in mo[s + 1:e]], np.float64)
    if len(zs) < 8:
        return None
    zs = np.clip(zs, -0.08, 0.08)
    cum = np.concatenate([[0.0], np.cumsum(np.log1p(zs))])
    if abs(cum[-1] - cum[0]) < np.log(1.08):
        return None
    x = np.arange(len(cum))
    A = np.vstack([x, np.ones_like(x)]).T
    coef, *_ = np.linalg.lstsq(A, cum, rcond=None)
    fit = A @ coef
    r2 = 1 - ((cum - fit) ** 2).sum() / max(1e-9, ((cum - cum.mean()) ** 2).sum())
    same_way = float(np.mean(np.sign(zs) == np.sign(cum[-1] - cum[0])))
    if r2 < 0.8 and same_way < 0.65:          # a steady (or accelerating) push-in / pull-back, not jitter
        return None
    mag = np.exp(cum - cum.min())
    step = max(1, int(round(fps / 6)))
    keys = [{"t": round(i / fps, 3), "mag": round(float(mag[i]), 3)} for i in range(0, len(mag), step)]
    if keys[-1]["t"] != round((len(mag) - 1) / fps, 3):
        keys.append({"t": round((len(mag) - 1) / fps, 3), "mag": round(float(mag[-1]), 3)})
    return keys


PAN_MARGIN = 1.18          # crop-pan window: the clip is magnified this much so the window can travel


def pan_curve(mo, s, e, fps):
    """A camera move inside a shot (e.g. the camera following thrown pearls into the sky): the global shift
    integrated over the slot. Kept when the picture travels >= 0.25 of the frame in one direction for >= 0.5 s
    (whips are separate). Returns keyframes [{t, x, y}]: the crop window's centre offset as a fraction of the
    travel room (-1..1), so on the user's clip the same move is made by sliding a slightly magnified window."""
    dx = np.array([m.get("dx", 0.0) for m in mo[s + 1:e]], np.float64)
    dy = np.array([m.get("dy", 0.0) for m in mo[s + 1:e]], np.float64)
    if len(dx) < max(8, int(0.5 * fps)):
        return None
    cx, cy = np.concatenate([[0.0], np.cumsum(dx)]), np.concatenate([[0.0], np.cumsum(dy)])
    tot = max(abs(cx[-1]), abs(cy[-1]))
    if tot < 0.25 or tot / (len(dx) / fps) < 0.12:     # a slow handheld drift is not a camera move
        return None
    # content moving left = camera turning right: the window slides right, scaled into the travel room
    sc = 1.0 / max(tot, 1e-6)
    step = max(1, int(round(fps / 6)))
    keys = [{"t": round(i / fps, 3), "x": round(float(np.clip(-cx[i] * sc, -1, 1)), 3),
             "y": round(float(np.clip(-cy[i] * sc, -1, 1)), 3)} for i in range(0, len(cx), step)]
    # centre the travel: start at one side, end at the other
    for axis in ("x", "y"):
        v = np.array([k[axis] for k in keys])
        if np.ptp(v) > 0:
            mid = (v.max() + v.min()) / 2
            for k in keys:
                k[axis] = round(float((k[axis] - mid) / max(1e-6, np.ptp(v) / 2)), 3) if np.ptp(v) > 0.2 else 0.0
    return {"keys": keys, "travel": round(float(tot), 3), "dx": round(float(cx[-1]), 3), "dy": round(float(cy[-1]), 3)}


def whips(mo, cuts, n, min_speed=0.045, axis="dx"):
    """A whip pan: >= 3 consecutive frames of fast global motion (> 4.5% of the width per frame) in one
    direction, with or around a cut. Returns [{start, end, cut, direction, shifts[]}]."""
    out = []
    sp = np.array([m[axis] for m in mo])
    other = np.array([m["dy" if axis == "dx" else "dx"] for m in mo])
    k = 1
    while k < n:
        if abs(sp[k]) >= min_speed and k not in cuts:
            j = k
            sign = np.sign(sp[k])
            while j + 1 < n and (abs(sp[j + 1]) >= min_speed * 0.5 or (j + 1) in cuts) and \
                    (np.sign(sp[j + 1]) == sign or (j + 1) in cuts):
                j += 1
            if j - k + 1 >= 3:
                inside = [c for c in cuts if k - 2 <= c <= j + 2]
                if inside:
                    c = inside[0]
                    # the synthetic part sits around the cut (3 frames each side); the rest of the fast
                    # motion is the clips' own camera move
                    s, e = max(1, k - 1, c - 3), min(n, j + 1, c + 3)
                    out.append({"type": "whip", "start": s, "end": e, "cut": c,
                                "axis": "x" if axis == "dx" else "y",
                                "direction": ("left" if sign < 0 else "right") if axis == "dx" else
                                ("up" if sign < 0 else "down"),
                                "shifts": [round(float(sp[f]), 4) for f in range(s, e)],
                                # the camera's full move per frame (a whip is often diagonal): x and y
                                "shifts_xy": [[round(float(sp[f] if axis == "dx" else other[f]), 4),
                                               round(float(other[f] if axis == "dx" else sp[f]), 4)]
                                              for f in range(s, e)]})
            k = j + 1
        else:
            k += 1
    return out


def flashes(small, cuts):
    """A white flash: luma jumps > 35% over both neighbours for 1-3 frames at/near a cut."""
    lu = small.reshape(len(small), -1).mean(axis=1)
    out = []
    for c in cuts:
        for f in range(max(1, c - 2), min(len(lu) - 1, c + 3)):
            if lu[f] > 1.35 * max(lu[f - 1], 1) and lu[f] > 1.35 * max(lu[f + 1], 1) and lu[f] > 170:
                out.append({"type": "flash", "start": f, "end": f + 1, "cut": c, "peak": round(float(lu[f]), 1)})
    return out


def _thumb(frame, path, w=240):
    im = Image.fromarray(frame)
    im.thumbnail((w, w * 2))
    im.save(path, quality=85)


def _orient(w, h):
    return "landscape" if w > h * 1.1 else ("portrait" if h > w * 1.1 else "square")


def build(video, workdir, name=None, do_text=True):
    os.makedirs(workdir, exist_ok=True)
    spec = an.analyze(video, workdir, do_text=do_text)
    info = probe(video)
    W, H, n = spec["w"], spec["h"], spec["n_frames"]
    fps = spec["fps_num"] / spec["fps_den"]
    sh = int(round(an.SMALL_W * H / W / 2)) * 2
    small = load_all(video, an.SMALL_W, sh)
    mo = motion(small)
    cuts = [s["start"] for s in spec["slots"][1:]]
    tpl = dict(spec)
    tpl["template_version"] = VERSION
    tpl["id"] = os.path.basename(os.path.normpath(workdir))
    tpl["name"] = name or (os.path.splitext(os.path.basename(video))[0] + " Template")
    tpl["fps"] = round(fps, 4)
    tpl["duration"] = round(n / fps, 3)
    # typed transitions
    tl = []
    for t in spec["transitions"]:
        t = dict(t)
        t["type"] = classify_transition(t, spec, workdir)
        t["layers"] = [len(f["polys"]) if "polys" in f else (1 if ("rect" in f or "raster" in f) else 0)
                       for f in t["frames"]]
        t["label"] = {"inset": "next clip inset in a box over the previous one (PiP reveal)",
                      "panels": f"next clip in {max(t['layers'])} tilted panes over the previous one",
                      "cutout": "the next clip's subject cut out over the previous one",
                      "wipe": "a shape wipe into the next clip",
                      "dissolve": "dissolve: the next clip over a fading ghost of the previous one"}[t["type"]]
        tl.append(t)
    wh = whips(mo, set(cuts), n)
    for w in whips(mo, set(cuts), n, axis="dy"):          # a tilt-whip, unless the same cut already has a pan-whip
        same = [x for x in wh if x["cut"] == w["cut"]]
        if not same:
            wh.append(w)
        elif sum(abs(v) for v in w["shifts"]) > sum(abs(v) for v in same[0]["shifts"]):
            wh[wh.index(same[0])] = w
    tl += wh
    tl += flashes(small, cuts)
    for fd in spec["fades"]:
        tl.append({"type": "fade", "kind": fd["kind"], "start": fd["start"], "end": fd["end"],
                   "gains": fd["gains"], "color": [0, 0, 0]})
    covered = set()
    for t in tl:
        covered.update(range(t["start"], t["end"] + 1))
    for c in cuts:
        if c not in covered:
            tl.append({"type": "cut", "start": c, "end": c, "cut": c})
    tl.sort(key=lambda t: (t["start"], t["type"]))
    for i, t in enumerate(tl):
        t["id"] = i + 1
        t["t0"], t["t1"] = round(t["start"] / fps, 3), round(t["end"] / fps, 3)
    MT = ("inset", "panels", "cutout", "wipe", "dissolve")
    tpl["transitions"] = [t for t in tl if t["type"] in MT]   # rendered as mattes / blends
    tpl["fx"] = [t for t in tl if t["type"] not in MT]
    tpl["timeline"] = tl
    tpl.pop("fades", None)
    # base slots
    tdir = os.path.join(workdir, "thumbs")
    os.makedirs(tdir, exist_ok=True)
    mids = {}
    for s in spec["slots"]:
        mids[(s["start"] + s["end"] - 1) // 2] = s["index"]
    for k, f in enumerate(read_frames(video)):
        if k in mids:
            _thumb(f, os.path.join(tdir, f"slot{mids[k] + 1:02d}.jpg"))
    for s in tpl["slots"]:
        a, b = s["start"], s["end"]
        s["id"] = s["index"] + 1
        s["role"] = "base"
        s["kind"] = slot_kind(mo, a, b)
        s["orientation"] = _orient(W, H)
        s["t0"], s["t1"] = round(a / fps, 3), round(b / fps, 3)
        s["frames"] = b - a
        s["duration"] = round((b - a) / fps, 3)
        keys, ramp = speed_curve(mo, a, b, fps) if s["kind"] == "video" else ([{"t": 0.0, "rate": 1.0}], None)
        s["speed"] = keys
        s["speed_kind"] = ramp or ("still" if s["kind"] == "photo" else "normal")
        # a whip's own motion is not a zoom: measure between the whips that touch this slot
        za, zb = a, b
        for w in wh:
            if w["start"] <= a < w["end"]:
                za = max(za, w["end"] + 1)
            if a < w["start"] < b:
                zb = min(zb, w["start"])
        z = zoom_curve(mo, za, zb, fps) if zb - za >= 8 else None
        if z and za > a:
            for kk in z:
                kk["t"] = round(kk["t"] + (za - a) / fps, 3)
        if z:
            s["zoom"] = z
            s["label"] = s.get("label", "")
        pc = pan_curve(mo, za, zb, fps) if zb - za >= 8 else None
        if pc:
            for kk in pc["keys"]:
                kk["t"] = round(kk["t"] + (za - a) / fps, 3)
            s["pan"] = pc
        # source length a clip needs at this speed curve
        s["needs_seconds"] = round(_src_seconds(keys, s["duration"]), 2)
        s["thumb"] = f"thumbs/slot{s['id']:02d}.jpg"
        s["fill"] = None
        s["original_fill"] = None
        s["grade"] = {"match_original": False}
        s["label"] = (f"Slot {s['id']}: {s['kind']}, full frame, {W}x{H}, {s['t0']:.2f}-{s['t1']:.2f} s"
                      + (f", {ramp}" if ramp else ""))
    # base groups: footage that comes back (an A-roll): one clip fills them all, in sync
    # footage in a box on plain bars / a card (DeDAu): grouping, overlays and text look inside / outside it
    from . import canvas as cvs
    cv = cvs.detect(video)
    if cv:
        tpl["canvas"] = cv
    plain_cards(tpl, workdir, small)
    tpl["groups"] = []
    for gi, g in enumerate(ov.base_groups(small, tpl["slots"], canvas=tpl.get("canvas"))):
        g = [i for i in g if tpl["slots"][i].get("kind") != "card"]
        if len(g) < 3:
            continue
        name = "A-roll" if gi == 0 else f"A-roll {gi + 1}"
        tpl["groups"].append({"name": name, "slots": [tpl["slots"][i]["index"] for i in g]})
        for i in g:
            tpl["slots"][i]["group"] = name
            tpl["slots"][i]["label"] += f", {name} (one clip, in sync)"
    tpl["overlays"] = ov.detect(video, tpl, small)
    tpl["overlays"] += ov.graphics(video, tpl, workdir)
    tpl["text_rejected"] = []
    tpl["text"] = clean_text(tpl.get("text", []), tpl["overlays"], W, H, tpl["text_rejected"])
    if do_text:
        add_static_text(tpl, video)
    # audio: extract the original
    adir = os.path.join(workdir, "audio")
    os.makedirs(adir, exist_ok=True)
    apath = os.path.join(adir, "original.m4a")
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", video, "-vn", "-c:a", "copy", apath])
    tpl["audio"] = {"original": "audio/original.m4a", "use_original": True, "swap": None, "offset": 0.0,
                    "gain_db": 0.0, "source": os.path.abspath(video)}
    tpl["grade"] = {"brightness": 0.0, "contrast": 1.0, "saturation": 1.0, "temperature": 0.0,
                    "match_original": False}
    tpl["export"] = {"aspect": "native", "width": W, "height": H, "fps_num": spec["fps_num"],
                     "fps_den": spec["fps_den"], "crf": 16}
    tpl["motion"] = mo
    save(tpl, workdir)
    return tpl


def plain_cards(tpl, workdir, small=None):
    """A shot that is one flat colour (DZ0du's black title cards, Lab lightness spread < 12 and no colour spread)
    is a CARD: drawn as that colour (`cards/slotNN.png`), never filled with the user's footage and never part
    of an A-roll (three black cards had been grouped as a "talking head")."""
    os.makedirs(os.path.join(workdir, "cards"), exist_ok=True)
    for s in tpl["slots"]:
        lk = s.get("look")
        if small is not None and s["end"] > s["start"]:
            fr = small[s["start"]:s["end"]]
            labs = cv2.cvtColor(np.ascontiguousarray(np.median(fr, axis=0).astype(np.uint8)), cv2.COLOR_RGB2LAB)
            px = labs.reshape(-1, 3).astype(np.float32)
            lk = {"mean": px.mean(axis=0).tolist(), "std": px.std(axis=0).tolist()}
        if not lk or lk["std"][0] >= 12 or lk["std"][1] >= 2 or lk["std"][2] >= 3:
            continue
        lab = np.uint8([[[min(255, max(0, round(v))) for v in lk["mean"]]]])
        rgb = [int(v) for v in cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)[0, 0]]
        rel = os.path.join("cards", f"slot{s['id']:02d}.png")
        Image.new("RGB", (16, 16), tuple(rgb)).save(os.path.join(workdir, rel))
        s["kind"] = "card"
        s["card"] = {"rgb": rgb, "path": rel}
        s["label"] = s.get("label", "") + f", plain card rgb{tuple(rgb)}"


def _merge_band_captions(st, bt):
    """Band-OCR captions into the held-caption items: a band line that the span readers already have (same time,
    same row, alike words) keeps theirs; a different read of the same place and time is replaced by the band's."""
    from .statictext import _norm
    lines = {}
    for it in bt:
        lines.setdefault((it["line_box"][1], it.get("row", 0), it["line_box"][0], it["end"]), []).append(it)
    out = list(st)
    for ln in lines.values():
        ln.sort(key=lambda q: q["word_in_line"])
        a, b = min(q["start"] for q in ln), max(q["end"] for q in ln)
        ly0, ly1 = ln[0]["line_box"][1], ln[0]["line_box"][3]
        hit = [o for o in out if o["start"] < b and a < o["end"] and
               min(o["box"][3], ly1) - max(o["box"][1], ly0) > 0.4 * (ly1 - ly0)]
        text = " ".join(q["text"] for q in ln)
        # the ink readers' words are kept only when they read the very same letters (theirs are often glued or
        # garbled over footage: "dosomething", "istarts.")
        def words_(t):
            return [_norm(w) for w in t.split() if _norm(w)]
        if hit and words_(" ".join(o["text"] for o in sorted(hit, key=lambda o: o["box"][0]))) == words_(text):
            continue
        out = [o for o in out if o not in hit] + ln
    return out


def add_static_text(tpl, video):
    """Text on screen the whole time (a caption on the bars, a title): the pop-on detector misses it. Its words
    replace pop-on items they overlap; the stand-in font is the installed one that draws them most alike."""
    from . import statictext
    st = statictext.detect(video, tpl)
    # captions that stay over a few shots and then change (one per span of shots)
    for a, b in statictext.caption_spans(video, tpl):
        if any(it["start"] <= a and b <= it["end"] for it in st):
            continue
        got = statictext.detect(video, tpl, samples=30, frange=(a, b), contrast=40)
        if not got:                     # the words changed inside the span: read it shot by shot
            for s_ in tpl["slots"]:
                if a <= s_["start"] and s_["end"] <= b and s_["end"] - s_["start"] >= 6:
                    got += statictext.detect(video, tpl, samples=20, frange=(s_["start"], s_["end"]), contrast=40)
        st += got
    # phrase captions that change on their own beat (not with the cuts): the caption band read by OCR every few
    # frames (works over bright footage where the ink cannot be told apart); the ink readers if that finds none
    segs = statictext.caption_segments(video, tpl)
    bt = statictext.band_track(video, tpl, statictext.caption_segments.band,
                               frange=(max(0, segs[0][0] - 3), 10 ** 9)) if segs else []
    if bt:
        st = _merge_band_captions(st, bt)
    for a, b in ([] if bt else segs):
        if any(it["start"] <= a + 2 and b - 2 <= it["end"] for it in st):
            continue
        got = statictext.detect(video, tpl, samples=min(20, b - a), frange=(a, b), contrast=40)
        if not got:                    # moving / bright footage behind it: read the band itself
            got = statictext.read_segment(video, tpl, a, b, statictext.caption_segments.band)
        st += got
    st += [it for it in statictext.card_text(video, tpl)
           if not any(o["start"] < it["end"] and it["start"] < o["end"] for o in st)]
    st = statictext.merge_runs(st)
    if not st:
        return
    def ov(a, b):
        ix = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
        return ix / max(1, min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])))
    tpl["text"] = [it for it in tpl.get("text", []) if not any(
        ov(it["box"], s["box"]) > 0.3 and it["start"] < s["end"] and s["start"] < it["end"] for s in st)]
    # the font: scored on the captions whose ink is clearest (plain or dark around white text, light around
    # black), summed over up to 4 of them; the first caption alone may sit over bright sky (DZ0du: InterDisplay-
    # Black at IoU 0.25 for a regular-weight sans)
    groups = {}
    for it in st:
        groups.setdefault((it["start"], it["end"]), []).append(it)
    mids = {(a + b) // 2: g for (a, b), g in groups.items()}
    clear = []
    for k, f in enumerate(read_frames(video)):
        g = mids.get(k)
        if g is not None:
            x0 = min(q["box"][0] for q in g); y0 = min(q["box"][1] for q in g)
            x1 = max(q["box"][2] for q in g); y1 = max(q["box"][3] for q in g)
            m = max(6, (y1 - y0) // 3)
            ring = cv2.cvtColor(f[max(0, y0 - m):y1 + m, max(0, x0 - m):x1 + m], cv2.COLOR_RGB2GRAY).astype(np.float32)
            ring[m:m + (y1 - y0), m:m + (x1 - x0)] = np.nan
            lum = float(np.nanmedian(ring))
            white = sum(q["colour"] != "black" for q in g) * 2 >= len(g)
            clear.append(((255 - lum) if white else lum, -float(np.nanstd(ring)), k, f, g))
        if k >= max(mids):
            break
    clear.sort(key=lambda c: (c[0] + c[1]), reverse=True)
    tot = {}
    for *_, f, g in clear[:4]:
        for fnt, v in statictext.font_scores(g, f, statictext.FONT_CANDS).items():
            tot.setdefault(fnt, []).append(v)
    tot = {k_: float(np.mean(v)) for k_, v in tot.items() if len(v) == len(clear[:4])}
    font, score = (max(tot, key=tot.get), max(tot.values())) if tot else (None, 0)
    for it in st:
        if font:
            it["font"] = font
            it["font_match"] = round(score, 3)
    tpl["text"] = sorted(tpl["text"] + st, key=lambda it: (it["start"], it["box"][1], it["box"][0]))


def clean_text(items, overlays, W, H, rejected=None):
    """Keep real words: drop OCR fragments (one or two odd characters, low confidence, glyphs that do not
    match) and text that sits inside an overlay graphic while it is shown (it belongs to that image)."""
    import re
    from .render import _box_at
    out = []
    for it in items:
        t = it.get("text", "")
        letters = re.sub(r"[^A-Za-z0-9]", "", t)
        conf, giou = it.get("conf", 0), it.get("glyph_iou", 1)
        good = len(letters) >= 2 and (conf >= 70 or (conf >= 55 and giou >= 0.65)) and giou >= 0.5 and \
            (re.search(r"[aeiouyAEIOUY0-9]", letters) is not None) and \
            sum(c.isalnum() or c in " '’,.?!-" for c in t) >= 0.8 * len(t)
        if t.lower() in ("a", "i") and it.get("conf", 0) >= 85:
            good = True
        if it.get("track") in ("caption", "stacked"):
            # a caption-track word: its span and box come from the track, so only the reading is in
            # question: a dictionary word (or a confident reading) whose glyphs match
            from .captions import in_lexicon
            from .verify import TWO
            w = letters.lower()
            lex = in_lexicon(t)
            if len(w) <= 2:
                good = (w in TWO or w in ("a", "i")) and conf >= 60 and giou >= 0.45
            else:
                good = (lex and conf >= 50 and giou >= 0.6) or (lex and giou >= 0.75) or \
                    (lex and conf >= 90 and len(w) >= 4) or (conf >= 90 and giou >= 0.55)
        x0, y0, x1, y1 = it["box"]
        inside = False
        for o in overlays:
            for a, b in (o.get("appear") or [[o["frame0"], o["frame1"]]]):
                if a <= it["start"] < b:
                    x, y, w, h, _ = _box_at(o, it["start"], W, H)
                    if x - 4 <= x0 and y - 4 <= y0 and x1 <= x + w + 4 and y1 <= y + h + 4:
                        inside = True
        if good and not inside:
            out.append(it)
        elif rejected is not None:
            rejected.append(dict(it, rejected_because="inside an overlay" if inside else "low OCR confidence"))
    # one word found by two colour classes (plain white and white-with-outline): keep the plain one
    pref = {"white": 0, "black": 1, "outlined": 2}
    out.sort(key=lambda i: (pref.get(i["colour"], 3), -i.get("conf", 0)))
    keep = []
    for it in out:
        b = it["box"]
        dup = any(o["start"] < it["end"] and it["start"] < o["end"] and
                  _box_overlap(o["box"], b) > 0.3 for o in keep)
        if not dup:
            keep.append(it)
    # a two-letter token is a word only if it is a common two-letter word ("il", "ae" are OCR noise)
    from .verify import TWO
    for i in [i for i in keep if len(re.sub(r"[^A-Za-z0-9]", "", i.get("text", ""))) == 2
              and re.sub(r"[^A-Za-z]", "", i.get("text", "")).lower() not in TWO and not re.search(r"\d", i.get("text", ""))]:
        keep.remove(i)
        if rejected is not None:
            rejected.append(dict(i, rejected_because="a two-letter token that is not a word"))
    # a one-letter word ("a", "I") is only believable on a reel that has other words
    if sum(len(re.sub(r"[^A-Za-z0-9]", "", i.get("text", ""))) >= 2 for i in keep) < 3:
        for i in [i for i in keep if len(re.sub(r"[^A-Za-z0-9]", "", i.get("text", ""))) < 2]:
            keep.remove(i)
            if rejected is not None:
                rejected.append(dict(i, rejected_because="a lone letter (no other text in the reel)"))
    return sorted(keep, key=lambda i: (i["start"], i["box"][1], i["box"][0]))


def _box_overlap(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    m = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return ix / m if m else 0


def _src_seconds(keys, dur):
    """Source seconds consumed by a slot of `dur` output seconds under rate keyframes."""
    ts = np.linspace(0, dur, max(2, int(dur * 50)))
    return float(np.trapezoid([rate_at(keys, t) for t in ts], ts)) if dur > 0 else 0.0


def rate_at(keys, t):
    if not keys:
        return 1.0
    if t <= keys[0]["t"]:
        return keys[0]["rate"]
    for a, b in zip(keys[:-1], keys[1:]):
        if a["t"] <= t <= b["t"]:
            u = (t - a["t"]) / max(1e-9, b["t"] - a["t"])
            return a["rate"] + u * (b["rate"] - a["rate"])
    return keys[-1]["rate"]


def save(tpl, workdir):
    with open(os.path.join(workdir, "template.json"), "w") as f:
        json.dump(tpl, f, indent=1)


def load(workdir):
    with open(os.path.join(workdir, "template.json")) as f:
        return json.load(f)


def summary(tpl):
    lines = [f"{tpl['name']}: {tpl['w']}x{tpl['h']} @ {tpl['fps']} fps, {tpl['duration']} s, "
             f"{len(tpl['slots'])} slots, {len(tpl.get('overlays', []))} overlays, {len(tpl.get('text', []))} text items"]
    for s in tpl["slots"]:
        lines.append("  " + s["label"])
    for o in tpl.get("overlays", []):
        lines.append("  " + o["label"])
    for t in tpl["timeline"]:
        if t["type"] != "cut":
            lines.append(f"  transition {t['id']}: {t['type']} {t['t0']:.2f}-{t['t1']:.2f} s")
    return "\n".join(lines)
