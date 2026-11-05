"""Own-clips test: render a template with unrelated footage and check the edit landed on it.

Every slot (one clip per A-roll group, dropped like the UI does) and every footage overlay gets a synthetic
clip of its own flat colour with a barcode of the clip's frame number (two strips: the bits and their
complement). The template is rendered twice, the second time with every fill pixel inverted (255 - v).
Then, frame by frame against the original reel:

* leftovers: pixels that are the same in both renders (so they did not come from the fills) and look like
  the original, outside the template's own text and graphics, must not be there;
* layout: each pixel's fill colour must be the one the template puts there: the slot's clip (cut timing),
  B inside / A outside each matte transition, each overlay inside its (keyframed) box, IoU per overlay;
* whip pans must blur the user's frames sideways, fades must follow the template's gains;
* speed: the decoded clip frame number must follow the slot's speed curve (ramps, slow motion, A-roll sync).
"""
import json
import os
import tempfile

import cv2
import numpy as np
from PIL import Image

from . import assets
from . import render as rd
from .frames import Writer, read_frames
from .template import rate_at

LEVELS = (20, 80, 175, 235)
PALETTE = [(r, g, b) for r in LEVELS for g in LEVELS for b in LEVELS
           if len({r, g, b}) > 1 and max(r, g, b) - min(r, g, b) >= 95]
CLIP_FPS = 30
BITS = 12
BAR_X = (0.2, 0.8)
BAR_Y = ((0.84, 0.88), (0.89, 0.93))
AW = 360                      # analysis width


def _frame(w, h, colour, idx, barcode=True):
    f = np.empty((h, w, 3), np.uint8)
    f[:] = colour
    if barcode:
        x0, x1 = int(BAR_X[0] * w), int(BAR_X[1] * w)
        bw = (x1 - x0) / BITS
        for s, (ya, yb) in enumerate(BAR_Y):
            for b in range(BITS):
                on = (idx >> (BITS - 1 - b)) & 1
                f[int(ya * h):int(yb * h), int(x0 + b * bw):int(x0 + (b + 1) * bw)] = 255 if on ^ s else 0
    return f


def _media(path, w, h, colour, seconds, photo, invert, barcode=True):
    w, h = max(16, w - w % 2), max(16, h - h % 2)
    if photo:
        f = _frame(w, h, colour, 0, barcode)
        Image.fromarray(255 - f if invert else f).save(path)
        return path
    wr = Writer(path, w, h, CLIP_FPS, 1, crf=10)
    for i in range(int(np.ceil(seconds * CLIP_FPS)) + 1):
        f = _frame(w, h, colour, i, barcode)
        wr.write(255 - f if invert else f)
    wr.close()
    return path


def fill(tpl, mdir, invert=False):
    """Fill every slot and footage overlay with synthetic media. Returns (tpl, legend)."""
    tpl = assets.clear_fills(json.loads(json.dumps(tpl)))
    W, H = tpl["w"], tpl["h"]
    cb = (tpl.get("canvas") or {}).get("box")
    if cb:                              # slots play inside a box: clips of the box's shape (the barcode stays in)
        W, H = W * (cb[2] - cb[0]), H * (cb[3] - cb[1])
    cw = 480 if W >= H else int(480 * W / H)
    ch = int(round(cw * H / W))
    legend, k = {"slot": {}, "overlay": {}}, 0
    done = {}
    for s in tpl["slots"]:
        g = s.get("group")
        if g and g in done:
            mem0 = done[g]
            s["fill"] = {"path": mem0["fill"]["path"], "in": round(s["t0"] - mem0["t0"], 3)}
            legend["slot"][s["index"]] = legend["slot"][mem0["index"]]
            continue
        mem = [x for x in tpl["slots"] if g and x.get("group") == g] or [s]
        photo = s.get("kind") == "photo" and not g
        secs = max(x["t0"] - mem[0]["t0"] + x.get("needs_seconds", x["duration"]) for x in mem) + 1.0
        p = os.path.join(mdir, f"slot{s['id']:02d}{'i' if invert else ''}.{'png' if photo else 'mp4'}")
        _media(p, cw, ch, PALETTE[k], secs, photo, invert)
        s["fill"] = {"path": p, "in": 0.0}
        legend["slot"][s["index"]] = k
        if g:
            done[g] = s
        k += 1
    for o in tpl.get("overlays") or []:
        if o.get("kind") == "graphic":
            continue
        kk = o["keys"][0]
        ow, oh = int(kk["w"]), int(kk["h"])
        sc = min(1.0, 360 / max(ow, oh))
        photo = o.get("kind") == "photo"
        n = sum(b - a for a, b in (o.get("appear") or [[o["frame0"], o["frame1"]]]))
        p = os.path.join(mdir, f"layer{o['id']:02d}{'i' if invert else ''}.{'png' if photo else 'mp4'}")
        _media(p, int(ow * sc), int(oh * sc), PALETTE[k], n / tpl["fps"] + 1, photo, invert, barcode=False)
        o["fill"] = {"path": p, "in": 0.0}
        legend["overlay"][o["id"]] = k
        k += 1
    return tpl, legend


def _expected_src(s, i, fps):
    """Clip frame number slot `s` shows at its output frame i (independent integration of the rate keys)."""
    inp = float(s["fill"].get("in", 0.0))
    keys = s.get("speed") or []
    if i <= 0 or not keys or all(abs(x["rate"] - 1) < 1e-6 for x in keys):
        return (inp + i / fps) * CLIP_FPS
    ts = (np.arange(1, i + 1) - 0.5) / fps
    return (inp + sum(rate_at(keys, t) for t in ts) / fps) * CLIP_FPS


def _decode(fr, box):
    """Barcode in `box` (x0, y0, x1, y1, analysis px) -> clip frame number, or None if unreadable."""
    x0, y0, x1, y1 = box
    g = fr.astype(np.float32).mean(axis=2)
    bw = (BAR_X[1] - BAR_X[0]) * (x1 - x0) / BITS
    out = []
    for ya, yb in BAR_Y:
        ys = slice(int(y0 + (ya + 0.01) * (y1 - y0)), int(y0 + (yb - 0.01) * (y1 - y0)))
        v = []
        for b in range(BITS):
            xs = slice(int(x0 + BAR_X[0] * (x1 - x0) + (b + 0.3) * bw), int(x0 + BAR_X[0] * (x1 - x0) + (b + 0.7) * bw))
            m = float(np.median(g[ys, xs])) if g[ys, xs].size else 128
            if 70 < m < 185:
                return None
            v.append(m >= 185)
        out.append(v)
    if any(a == b for a, b in zip(*out)):
        return None
    return int("".join("1" if b else "0" for b in out[0]), 2)


def run(wd, outdir, keep_video=None, sabotage=None, song=None):
    """`sabotage` = a slot id to leave on the original reel's own footage (checks that the test catches it).
    `song` = a different song: the template's cuts are snapped to its beats first (remake/beats.py), and every
    check runs against the snapped timing; plus each on-beat cut must land within 1 frame of the new song's onsets."""
    tpl = json.load(open(os.path.join(wd, "template.json")))
    assets.ensure(tpl, wd, plates=False)
    W, H, n = tpl["w"], tpl["h"], tpl["n_frames"]
    fps = tpl["fps_num"] / tpl["fps_den"]
    ah = int(round(AW * H / W / 2)) * 2
    sx, sy = AW / W, ah / H
    os.makedirs(outdir, exist_ok=True)
    mdir = tempfile.mkdtemp(prefix="ownclips_", dir=outdir)
    ta, legend = fill(tpl, mdir)
    tb, _ = fill(tpl, mdir, invert=True)
    if sabotage is not None:
        for T in (ta, tb):
            s = next(x for x in T["slots"] if x["id"] == int(sabotage))
            s["fill"] = {"path": assets.reference(tpl), "in": s["t0"], "pretimed": True}
    ra, rb = os.path.join(mdir, "a.mp4"), os.path.join(mdir, "b.mp4")
    beat_rows = None
    if song:
        from . import beats
        orig = os.path.join(wd, (tpl.get("audio") or {}).get("original") or "audio/original.m4a")
        ta, beat_rows = beats.snap(ta, song, 0.0, orig if os.path.isfile(orig) else None)
        tb = beats.apply(tb, beat_rows)
        for T in (ta, tb):
            T["audio"] = dict(T["audio"], swap=os.path.abspath(song), snap_beats=False, offset=0.0)
        onset_f = beats.onsets(song, 0.0, n / fps)[0] * fps
    rd.render(ta, ra, base=wd, crf=14)
    rd.render(tb, rb, base=wd, crf=14)
    pal = np.array(PALETTE, np.float32)
    slots = ta["slots"]
    slot_at = {}
    for s in slots:
        for f in range(s["start"], s["end"]):
            slot_at[f] = s
    mattes = {f: T for T in ta.get("transitions", []) for f in range(T["start"], T["end"])}
    fx = {}
    for e in ta.get("fx", []):
        if e["type"] != "cut":
            for f in range(e["start"], e["end"]):
                fx.setdefault(f, []).append(e)
    ovs = [o for o in ta.get("overlays") or []]
    for o in ovs:
        o.setdefault("frame0", int(round(o.get("start", 0) * fps)))
        o.setdefault("frame1", int(round(o.get("end", n / fps) * fps)))
    gal = {}
    for o in ovs:
        if o.get("kind") == "graphic" and o.get("fill"):
            gal[o["id"]] = np.asarray(Image.open(os.path.join(wd, o["fill"]["path"])).convert("RGBA"))[..., 3] > 20
    # template graphics (arrow, labels) are excluded from the leftover check, so check them on their own:
    # every part of their alpha must look drawn (white / black / saturated), not filmed (overlays._flat_parts)
    from .overlays import _flat_parts
    gcheck = {}
    for o in ovs:
        if o.get("kind") == "graphic" and o.get("fill"):
            im = np.asarray(Image.open(os.path.join(wd, o["fill"]["path"])).convert("RGBA"))
            al = im[..., 3] > 128
            kept = _flat_parts(al, im[..., :3])
            gcheck[o["id"]] = round(float(kept.sum() / max(1, al.sum())), 4)
    cbox = (ta.get("canvas") or {}).get("box")
    if cbox:      # footage box in analysis px; outside it the frame must stay the canvas colour (bars)
        CB = (int(round(cbox[0] * AW)), int(round(cbox[1] * ah)), int(round(cbox[2] * AW)), int(round(cbox[3] * ah)))
        outside = np.ones((ah, AW), bool)
        outside[max(0, CB[1] - 2):CB[3] + 2, max(0, CB[0] - 2):CB[2] + 2] = False
        crgb = np.array(ta["canvas"].get("rgb", [0, 0, 0]), np.int16)
    else:
        CB = (0, 0, AW, ah)
    bw_, bh_ = CB[2] - CB[0], CB[3] - CB[1]
    rep = {"graphics": gcheck, "canvas": [], "leak": [], "layout": [], "overlay_iou": {}, "matte_iou": {}, "whip": [], "fade": [], "speed": {}}
    sharp_ref = {}
    prev_mean = None
    gen = zip(read_frames(ra, AW, ah), read_frames(rb, AW, ah), read_frames(assets.reference(tpl), AW, ah))
    for t, (A, B, R) in enumerate(gen):
        Ai, Bi, Ri = A.astype(np.int16), B.astype(np.int16), R.astype(np.int16)
        excl = np.zeros((ah, AW), bool)
        for it in ta.get("text") or []:
            if not it.get("hidden") and it["start"] <= t < it["end"]:
                x0, y0, x1, y1 = it["box"]
                p = 14
                excl[max(0, int((y0 - p) * sy)):int((y1 + p) * sy) + 1, max(0, int((x0 - p) * sx)):int((x1 + p) * sx) + 1] = True
        # expected fill index per pixel: -2 = don't care
        exp = np.full((ah, AW), -2, np.int32)
        s = slot_at.get(t)
        user_cut = False
        if t in mattes:
            T = mattes[t]
            fr_ = next((x for x in T["frames"] if x["frame"] == t), {})
            user_cut = T.get("type") in ("cutout", "layered", "carry") and "raster" in fr_ and T.get("matte_source") != "original"
            if user_cut:
                # the cut-out is cut from the user's own clip (segment.py), not the original's silhouette:
                # every pixel must be A's or B's fill, and B must show as a real reveal (3-90 % of the frame)
                exp[:] = -3
            else:
                m = cv2.resize(rd._matte(T, t, W, H, wd), (AW, ah), interpolation=cv2.INTER_AREA)
                exp[:] = np.where(m > 0.5, legend["slot"][T["to_slot"]], legend["slot"][T["from_slot"]])
            bar_slots = [T["from_slot"], T["to_slot"]]
        elif s is not None:
            exp[:] = legend["slot"][s["index"]]
            bar_slots = [s["index"]]
        else:
            bar_slots = []
        for y01 in BAR_Y:
            exp[CB[1] + int(y01[0] * bh_) - 2:CB[1] + int(y01[1] * bh_) + 3,
                CB[0] + int(BAR_X[0] * bw_) - 2:CB[0] + int(BAR_X[1] * bw_) + 3] = -2
        if s is not None and s.get("zoom") and t not in mattes:
            exp[CB[1] + int(0.55 * bh_):CB[3]] = -2   # a crop-zoom moves the barcode: its band is not layout
        if cbox:
            exp[outside] = -2
            ok_ = (np.abs(Ai - crgb).max(axis=2) < 30) | excl
            rep["canvas"].append(round(float(ok_[outside].mean()), 4))
        boxes = {}
        for o in ovs:
            spans = o.get("appear") or [[o["frame0"], o["frame1"]]]
            if not any(a <= t < b for a, b in spans) or not o.get("fill") or o.get("hidden"):
                continue
            x, y, w, h, _ = rd._box_at(o, t, W, H)
            bx = (int(x * sx), int(y * sy), int((x + w) * sx), int((y + h) * sy))
            if o.get("kind") == "graphic":
                al = cv2.resize(gal[o["id"]].astype(np.uint8), (max(1, bx[2] - bx[0]), max(1, bx[3] - bx[1])),
                                interpolation=cv2.INTER_NEAREST) > 0
                al = cv2.dilate(al.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
                sub = excl[max(0, bx[1]):bx[3], max(0, bx[0]):bx[2]]
                sub |= al[:sub.shape[0], :sub.shape[1]]
                continue
            exp[max(0, bx[1]):bx[3], max(0, bx[0]):bx[2]] = legend["overlay"][o["id"]]
            boxes[o["id"]] = bx
        exp[excl] = -2
        # leftovers: not from the fills, looks like the original, not the template's text/graphics
        same = np.abs(Ai - Bi).max(axis=2) < 16
        orig = np.abs(Ai - Ri).max(axis=2) < 30
        dark = Ai.max(axis=2) < 40
        leak = cv2.morphologyEx((same & orig & ~excl & ~dark).astype(np.uint8), cv2.MORPH_OPEN,
                                np.ones((3, 3), np.uint8)) > 0
        lf = float(leak.mean())
        rep["leak"].append(round(lf, 5))
        # fill colour per pixel (render A; invert-check with B keeps only pixels that came from a fill)
        d = ((A.astype(np.float32)[..., None, :] - pal[None, None]) ** 2).sum(-1)
        cls = np.where(d.min(-1) < 45 ** 2, d.argmin(-1), -1)
        edge = cv2.dilate((cv2.Laplacian(exp.astype(np.float32), cv2.CV_32F) != 0).astype(np.uint8),
                          np.ones((5, 5), np.uint8)) > 0
        care = (exp >= 0) & ~edge
        kinds = {e["type"] for e in fx.get(t, [])}
        if user_cut:
            T = mattes[t]
            ab = (legend["slot"][T["from_slot"]], legend["slot"][T["to_slot"]])
            either = exp == -3
            if either.any() and not kinds & {"whip", "flash", "fade"}:
                rep["layout"].append((t, round(float(np.isin(cls[either], ab).mean()), 4)))
                share = float((cls[either] == ab[1]).mean())
                # the user's subject (3-90 % of the frame) or, with no person in the shot, nothing (a hard cut):
                # never an invented shape in between
                rep["matte_iou"].setdefault(T["start"], []).append(1.0 if (0.03 <= share <= 0.9 or share <= 0.001) else 0.0)
        elif care.any() and not kinds & {"whip", "flash", "fade"}:
            rep["layout"].append((t, round(float((cls[care] == exp[care]).mean()), 4)))
        for oid, bx in boxes.items():
            if kinds & {"whip", "flash", "fade"}:
                continue
            got = cls == legend["overlay"][oid]
            want = np.zeros_like(got)
            want[max(0, bx[1]):bx[3], max(0, bx[0]):bx[2]] = True
            want &= ~excl
            got &= ~excl
            iou = float((got & want).sum() / max(1, (got | want).sum()))
            rep["overlay_iou"].setdefault(oid, []).append(iou)
        if t in mattes and not kinds and not user_cut:
            T = mattes[t]
            got = (cls == legend["slot"][T["to_slot"]]) & (exp != -2)
            want = (exp == legend["slot"][T["to_slot"]])
            rep["matte_iou"].setdefault(T["start"], []).append(float((got & want).sum() / max(1, (got | want).sum())))
        # whip: the barcode's vertical edges smear sideways (horizontal gradient energy drops)
        # whip: the barcode's edges smear along the camera move (gradient energy in both axes drops)
        _g = A.astype(np.float32).mean(2)
        _gx, _gy = np.diff(_g, axis=1)[:-1], np.diff(_g, axis=0)[:, :-1]
        dirE = lambda ux, uy, X=_gx, Y=_gy: float(np.abs(ux * X + uy * Y).mean())  # noqa: E731
        if s is not None and not kinds and t not in mattes:
            sharp_ref[s["index"]] = (_gx, _gy)
        for e in fx.get(t, []):
            if e["type"] == "whip":
                i = t - e["start"]
                sv = (e.get("shifts_xy") or [[e["shifts"][i], 0]] * len(e["shifts"]))[i]
                if e.get("axis") == "y" and not e.get("shifts_xy"):
                    sv = [0, e["shifts"][i]]
                nn = max(1e-9, float(np.hypot(sv[0], sv[1])))
                ux, uy = sv[0] / nn, sv[1] / nn
                gx = dirE(ux, uy)                        # edge energy along the camera move
                rf = sharp_ref.get(slot_at[e["start"] - 1]["index"]) if e["start"] > 0 else None
                ref_gx = float(np.abs(ux * rf[0] + uy * rf[1]).mean()) if rf is not None else None
                rep["whip"].append({"frame": t, "shift": float(np.hypot(sv[0], sv[1])), "gx": round(gx, 3),
                                    "gx_ref": round(ref_gx, 3) if ref_gx else None})
            if e["type"] == "fade":
                i = t - e["start"]
                if i == 0:
                    rep["fade_base"] = prev_mean
                gn = e["gains"][i] if e.get("gains") else 1 - (i + 1) / (e["end"] - e["start"])
                rep["fade"].append({"frame": t, "gain": round(gn, 3), "mean": float(A.mean())})
        # speed: decode the clip frame number on full-frame slots
        if s is not None and t not in mattes and not kinds and s.get("kind") != "photo" and not s.get("zoom") and \
                not str(s["fill"]["path"]).endswith(".png"):
            box = CB
            if s.get("pan") and not s.get("pan_off") and not cbox:
                # the renderer slides a crop window over the clip (`render._pan`): follow the barcode through it
                px0, py0, pw, ph = rd._pan_window(s["pan"], (t - s["start"]) / fps, W, H)
                px0, py0, pw, ph = px0 * sx, py0 * sy, pw * sx, ph * sy
                box = (round((CB[0] - px0) * AW / pw), round((CB[1] - py0) * ah / ph),
                       round((CB[2] - px0) * AW / pw), round((CB[3] - py0) * ah / ph))
            # an overlay over the barcode (De_Aq's posts cover the A-roll's lower part) hides it: not a reading
            bw0, bh0 = box[2] - box[0], box[3] - box[1]
            bars = (int(box[0] + BAR_X[0] * bw0), int(box[1] + BAR_Y[0][0] * bh0),
                    int(box[0] + BAR_X[1] * bw0), int(box[1] + BAR_Y[-1][1] * bh0))
            hid = excl[max(0, bars[1]):bars[3], max(0, bars[0]):bars[2]].any() or any(
                b[0] < bars[2] and bars[0] < b[2] and b[1] < bars[3] and bars[1] < b[3] for b in boxes.values())
            if hid:
                rep.setdefault("speed_covered", {}).setdefault(s["id"], 0)
                rep["speed_covered"][s["id"]] += 1
            else:
                v = _decode(A, box)
                e = _expected_src(s, t - s["start"], fps)
                rep["speed"].setdefault(s["id"], []).append((t, v, round(e, 2)))
        prev_mean = float(A.mean())
    if keep_video:
        os.makedirs(os.path.dirname(keep_video), exist_ok=True)
        import subprocess
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", ra, "-vf", f"scale={min(W, 720)}:-2",
                        "-c:v", "libx264", "-crf", "26", "-preset", "medium", "-c:a", "aac", "-b:a", "128k",
                        keep_video], check=True)
    for p in os.listdir(mdir):
        os.remove(os.path.join(mdir, p))
    os.rmdir(mdir)
    res = score(rep, ta, fps)
    if beat_rows is not None:
        on = [r for r in beat_rows if r["on_beat_original"] is not False]
        land = [r for r in on if len(onset_f) and np.abs(onset_f - r["new"]).min() <= 1.0]
        moved = [(r["frame"], r["new"]) for r in beat_rows if r["new"] != r["frame"]]
        res["checks"]["beats"] = {"on_beat_cuts": len(on), "on_new_beat": len(land), "moved": moved,
                                  "pass": len(land) >= 0.8 * len(on)}
        res["pass"] = res["pass"] and res["checks"]["beats"]["pass"]
    return res


def score(rep, tpl, fps):
    res = {"id": tpl.get("id"), "checks": {}}
    C = res["checks"]
    lk = rep["leak"]
    bad = [i for i, v in enumerate(lk) if v > 0.002]
    C["leftovers"] = {"max_frac": max(lk) if lk else 0, "frames_over_0.2%": len(bad),
                      "worst_frames": sorted(range(len(lk)), key=lambda i: -lk[i])[:5], "pass": not bad}
    lay = rep["layout"]
    badl = [(t, a) for t, a in lay if a < 0.97]
    C["layout"] = {"frames": len(lay), "mean": round(float(np.mean([a for _, a in lay])), 4) if lay else None,
                   "frames_below_0.97": len(badl), "worst": sorted(badl, key=lambda x: x[1])[:6], "pass": not badl}
    oi = {k: (round(float(np.mean(v)), 3), round(float(np.min(v)), 3)) for k, v in rep["overlay_iou"].items()}
    C["overlays"] = {"iou_mean_min": oi, "pass": all(m >= 0.9 for _, m in oi.values())}
    mi = {k: (round(float(np.mean(v)), 3), round(float(np.min(v)), 3)) for k, v in rep["matte_iou"].items()}
    C["mattes"] = {"iou_mean_min": mi, "n": len(tpl.get("transitions") or []),
                   "pass": len(mi) == len(tpl.get("transitions") or []) and all(m >= 0.85 for m, _ in mi.values())}
    wh = [w for w in rep["whip"] if abs(w["shift"]) * tpl["w"] >= 8 and w["gx_ref"]]
    C["whip"] = {"frames": rep["whip"], "pass": all(w["gx"] < 0.75 * w["gx_ref"] for w in wh)
                 and len(wh) >= sum(1 for e in tpl.get("fx", []) if e["type"] == "whip")}
    fd = rep["fade"]
    if fd:
        # gains are relative to the unfaded picture: the frame before the fade is the reference
        base = rep.get("fade_base") or fd[0]["mean"] / max(fd[0]["gain"], 1e-3)
        errs = [abs(f["mean"] / base - f["gain"]) for f in fd]
        C["fade"] = {"frames": len(fd), "max_gain_err": round(max(errs), 3), "pass": max(errs) < 0.1}
    cv_ = rep.get("canvas") or []
    C["canvas"] = {"min_plain_frac": min(cv_) if cv_ else None, "pass": not cv_ or min(cv_) >= 0.98}
    C["graphics"] = {"drawn_frac": rep["graphics"], "pass": all(v >= 0.99 for v in rep["graphics"].values())}
    sp = {}
    allok = True
    for sid, rows in rep["speed"].items():
        dec = [(t, v, e) for t, v, e in rows if v is not None]
        good = [1 for t, v, e in dec if abs(v - e) <= 1.01]
        s = next(x for x in tpl["slots"] if x["id"] == sid)
        ramp = s.get("speed_kind") not in ("normal", "still", None)
        ok = len(rows) > 0 and (len(dec) >= 0.5 * len(rows)) and len(good) >= 0.95 * max(1, len(dec))
        sp[sid] = {"frames": len(rows), "decoded": len(dec), "on_curve": len(good), "ramp": ramp, "pass": ok}
        allok &= ok
    C["speed"] = {"slots": sp, "covered_frames": rep.get("speed_covered", {}), "pass": allok}
    res["pass"] = all(c["pass"] for c in C.values())
    return res


def summary(res):
    L = [f"own-clips {res['id']}: {'PASS' if res['pass'] else 'FAIL'}"]
    C = res["checks"]
    L.append(f"  leftovers: max {C['leftovers']['max_frac'] * 100:.3f} % of a frame, "
             f"{C['leftovers']['frames_over_0.2%']} frames over 0.2 % -> {'PASS' if C['leftovers']['pass'] else 'FAIL'}")
    L.append(f"  layout (fill colour where the template puts it): mean {C['layout']['mean']}, "
             f"{C['layout']['frames_below_0.97']}/{C['layout']['frames']} frames < 0.97 "
             f"-> {'PASS' if C['layout']['pass'] else 'FAIL'} {C['layout']['worst'][:3]}")
    L.append(f"  overlays IoU (mean, min): {C['overlays']['iou_mean_min']} -> {'PASS' if C['overlays']['pass'] else 'FAIL'}")
    L.append(f"  mattes IoU (mean, min): {C['mattes']['iou_mean_min']} -> {'PASS' if C['mattes']['pass'] else 'FAIL'}")
    L.append(f"  whip: {[(w['frame'], w['gx'], w['gx_ref']) for w in C['whip']['frames']]} -> "
             f"{'PASS' if C['whip']['pass'] else 'FAIL'}")
    L.append(f"  graphics drawn, not footage (alpha kept by the flat-colour rule): {C['graphics']['drawn_frac']} "
             f"-> {'PASS' if C['graphics']['pass'] else 'FAIL'}")
    if "fade" in C:
        L.append(f"  fade: max gain error {C['fade']['max_gain_err']} -> {'PASS' if C['fade']['pass'] else 'FAIL'}")
    bad = {k: v for k, v in C["speed"]["slots"].items() if not v["pass"]}
    ramps = [k for k, v in C["speed"]["slots"].items() if v["ramp"]]
    L.append(f"  speed: {len(C['speed']['slots'])} video slots decoded, ramps on slots {ramps}, "
             f"barcode under an overlay (frames per slot) {C['speed']['covered_frames']}, "
             f"failing {bad} -> {'PASS' if C['speed']['pass'] else 'FAIL'}")
    if C.get("canvas", {}).get("min_plain_frac") is not None:
        L.append(f"  canvas bars stay plain (min share of bar pixels): {C['canvas']['min_plain_frac']} -> "
                 f"{'PASS' if C['canvas']['pass'] else 'FAIL'}")
    if "beats" in C:
        B = C["beats"]
        L.append(f"  beats: {B['on_new_beat']}/{B['on_beat_cuts']} on-beat cuts on a beat of the new song, "
                 f"moved {B['moved']} -> {'PASS' if B['pass'] else 'FAIL'}")
    return "\n".join(L)
