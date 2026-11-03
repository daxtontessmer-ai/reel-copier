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
        if c == "white":
            mm = crop.min(axis=2) > 150
        else:
            mm = crop.max(axis=2) < 110
        m[Y0:Y1, X0:X1] |= mm.astype(np.uint8)
    if grow:
        m = cv2.dilate(m, np.ones((2 * grow + 1, 2 * grow + 1), np.uint8))
    if shadow_grow:
        m = cv2.dilate(m, np.ones((2 * shadow_grow + 1, 2 * shadow_grow + 1), np.uint8))
    return m


def make(spec, outdir, video=None):
    video = video or spec["reference"]
    pdir = os.path.join(outdir, "plates")
    os.makedirs(pdir, exist_ok=True)
    slots = spec["slots"]
    items = spec["text"]
    fade_frames = set()
    for fd in spec.get("fades", []):
        fade_frames.update(range(fd["start"], fd["end"]))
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
            s["fill"] = {"path": os.path.relpath(p, outdir), "in": 0}
        act = [it for it in items if it["start"] <= k < it["end"]]
        if act:
            sg = 6 if any(it.get("shadow") for it in act) else 0
            m = text_mask(f, act, shadow_grow=sg)
            if m.any():
                f = cv2.inpaint(np.ascontiguousarray(f), m, 7, cv2.INPAINT_TELEA)
        writers[i].write(f)
    for w in writers.values():
        w.close()
    return spec
