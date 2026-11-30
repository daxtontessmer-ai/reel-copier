"""Fill footage for an exact remake when only the finished reel exists.

There is no raw footage for the target reels, so each slot's clip is cut from the reel itself:
* only the slot's own frames (never the frames of a transition or a fade, which mix in other material);
* with the on-screen text the spec lists painted out (OpenCV inpainting under a dilated text mask).
The render then has to put the text, the transitions and the fades back on its own.
"""
import os

import cv2
import numpy as np

from .frames import Writer, read_frames
from .text import COLOURS


def text_mask(frame, items, grow=5, shadow_grow=0):
    H, W = frame.shape[:2]
    m = np.zeros((H, W), np.uint8)
    for it in items:
        x0, y0, x1, y1 = it["box"]
        pad = 8 + shadow_grow
        X0, Y0, X1, Y1 = max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)
        crop = frame[Y0:Y1, X0:X1]
        # the text colour plus its anti-aliased edge: loosen the threshold a little
        c = it["colour"]
        if c in ("white", "outlined"):
            mm = crop.min(axis=2) > 150
            if c == "outlined":
                mm |= crop.max(axis=2) < 90
        else:
            mm = crop.max(axis=2) < 110
        m[Y0:Y1, X0:X1] |= mm.astype(np.uint8)
    if grow:
        m = cv2.dilate(m, np.ones((2 * grow + 1, 2 * grow + 1), np.uint8))
    if shadow_grow:
        m = cv2.dilate(m, np.ones((2 * shadow_grow + 1, 2 * shadow_grow + 1), np.uint8))
    return m


def make(spec, outdir, video=None, key="fill"):
    """Cut each slot's own clean frames out of the reference into plates/slotNN.mp4 and set slot[key].
    Frames of matte transitions, whips, flashes and fades are left out (the render rebuilds them).
    Also stores each slot's colour look (Lab mean/std) for 'match original grade'."""
    video = video or spec["reference"]
    pdir = os.path.join(outdir, "plates")
    os.makedirs(pdir, exist_ok=True)
    slots = spec["slots"]
    items = spec["text"]
    fade_frames = set()
    for fd in spec.get("fades", []) + [e for e in spec.get("fx", []) if e["type"] != "cut"]:
        fade_frames.update(range(fd["start"], fd["end"]))
    looks = {}
    # base pixels under overlay layers: the clean background from elsewhere in the same base group
    from . import overlays as ovm
    from .render import _box_at
    bg = ovm.background_patches(spec, video) if spec.get("overlays") else {}
    ov_at = {}
    for o in spec.get("overlays") or []:
        for a, b in (o.get("appear") or [[o["frame0"], o["frame1"]]]):
            for f in range(a, b):
                ov_at.setdefault(f, []).append(o)
    W, H = spec["w"], spec["h"]
    writers = {}
    for k, f in enumerate(read_frames(video)):
        s = next((s for s in slots if s["start"] <= k < s["end"]), None)
        if s is None or k in fade_frames:
            continue
        i = s["index"]
        if i not in writers:
            p = os.path.join(pdir, f"slot{i:02d}.mp4")
            writers[i] = Writer(p, W, H, spec["fps_num"], spec["fps_den"], crf=8)
            # if the slot's first frames are a transition, the plate starts later: a negative in-point
            s[key] = {"path": os.path.relpath(p, outdir), "in": round(-(k - s["start"]) * spec["fps_den"] /
                                                                     spec["fps_num"], 6),
                      "pretimed": True, "original": True}
        for o in ov_at.get(k, []):
            x, y, w, h, _ = _box_at(o, k, W, H)
            if o.get("kind") == "graphic":
                gm = _graphic_mask(o, outdir, W, H, x, y, w, h)
                if gm is not None:
                    f = cv2.inpaint(np.ascontiguousarray(f), gm, 5, cv2.INPAINT_TELEA)
                continue
            if o["id"] in bg and bg[o["id"]].shape[:2] == f[y:y + h, x:x + w].shape[:2]:
                f = f.copy()
                f[y:y + h, x:x + w] = bg[o["id"]]
            else:
                m = np.zeros((H, W), np.uint8)
                m[max(0, y - 2):y + h + 2, max(0, x - 2):x + w + 2] = 1
                f = cv2.inpaint(np.ascontiguousarray(f), m, 5, cv2.INPAINT_TELEA)
        act = [it for it in items if it["start"] <= k < it["end"]]
        if act:
            sg = 6 if any(it.get("shadow") for it in act) else 0
            m = text_mask(f, act, shadow_grow=sg)
            if m.any():
                f = cv2.inpaint(np.ascontiguousarray(f), m, 7, cv2.INPAINT_TELEA)
        writers[i].write(f)
        if k % 3 == 0:
            lab = cv2.cvtColor(f[::8, ::8], cv2.COLOR_RGB2LAB).reshape(-1, 3).astype(np.float64)
            looks.setdefault(i, []).append((lab.mean(0), lab.std(0)))
    for w in writers.values():
        w.close()
    for s in slots:
        if s["index"] in looks:
            ms = np.array([a for a, _ in looks[s["index"]]]).mean(0)
            ss = np.array([b for _, b in looks[s["index"]]]).mean(0)
            s["look"] = {"mean": [round(float(v), 2) for v in ms], "std": [round(float(v), 2) for v in ss]}
    return spec


_GM = {}


def _graphic_mask(o, outdir, W, H, x, y, w, h):
    """Full-frame uint8 mask of a graphic overlay's opaque pixels (grown a little), for inpainting."""
    key = (o["id"], x, y, w, h)
    if key not in _GM:
        from PIL import Image
        src = (o.get("original_fill") or o.get("fill") or {}).get("path")
        if not src:
            return None
        p = src if os.path.isabs(src) else os.path.join(outdir, src)
        al = np.asarray(Image.open(p).convert("RGBA").resize((w, h)))[..., 3] > 20
        m = np.zeros((H, W), np.uint8)
        m[y:y + h, x:x + w] = al[:max(0, min(h, H - y)), :max(0, min(w, W - x))]
        _GM[key] = cv2.dilate(m, np.ones((7, 7), np.uint8))
    return _GM[key]
