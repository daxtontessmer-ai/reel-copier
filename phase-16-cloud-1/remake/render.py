"""Render a remake spec to a video: slots (fill clips), matte transitions, fades, text, picture-in-picture,
and the audio (the original song from t=0, or a swapped track)."""
import os

import numpy as np
from PIL import Image

from . import textrender as tr
from .frames import Writer, probe, read_frames


class Clip:
    """Sequential reader with clamping: get(j) for non-decreasing j; j<0 gives frame 0, j>=len the last."""

    def __init__(self, path, W, H, fps_out):
        self.path, self.W, self.H = path, W, H
        info = probe(path)
        self.fps = info["fps"]
        self.ratio = self.fps / fps_out
        self.gen = read_frames(path)
        self.k = -1
        self.cur = None
        self.first = None
        self.done = False

    def _fit(self, f):
        h, w = f.shape[:2]
        if (w, h) == (self.W, self.H):
            return f
        s = max(self.W / w, self.H / h)        # cover, centre crop
        im = Image.fromarray(f).resize((max(self.W, round(w * s)), max(self.H, round(h * s))), Image.LANCZOS)
        x = (im.width - self.W) // 2
        y = (im.height - self.H) // 2
        return np.asarray(im.crop((x, y, x + self.W, y + self.H)))

    def get(self, t_out):
        j = max(0, int(round(t_out * self.ratio)))
        while self.k < j and not self.done:
            try:
                self.cur = self._fit(next(self.gen))
                self.k += 1
                if self.first is None:
                    self.first = self.cur
            except StopIteration:
                self.done = True
        return self.cur


def _matte(tr_spec, frame_idx, W, H, base):
    fr = next(f for f in tr_spec["frames"] if f["frame"] == frame_idx)
    if "rect" in fr:
        m = np.zeros((H, W), np.float32)
        x0, y0, x1, y1 = fr["rect"]
        m[int(round(y0 * H)):int(round(y1 * H)), int(round(x0 * W)):int(round(x1 * W))] = 1
        return m
    im = Image.open(os.path.join(base, fr["raster"])).convert("L").resize((W, H), Image.BILINEAR)
    return np.asarray(im, np.float32) / 255.0


def _pip_box(p, W, H):
    w = int(round(p.get("size", 0.33) * W))
    src = p.get("_aspect")
    h = int(round(w / src)) if src else int(round(w * H / W))
    mx = int(round(p.get("margin", 0.04) * W))
    corner = p.get("corner", "top-right")
    if "x" in p and "y" in p:
        x, y = int(round(p["x"] * W)), int(round(p["y"] * H))
    else:
        x = mx if "left" in corner else W - mx - w
        y = mx if "top" in corner else H - mx - h
    return x, y, w, h


def _rounded_mask(w, h, r):
    m = np.ones((h, w), np.float32)
    if r <= 0:
        return m
    yy, xx = np.mgrid[0:h, 0:w]
    for cx, cy in ((r, r), (w - r - 1, r), (r, h - r - 1), (w - r - 1, h - r - 1)):
        sel = ((xx < r) if cx == r else (xx > w - r - 1)) & ((yy < r) if cy == r else (yy > h - r - 1))
        d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
        m[sel] = np.clip(r + 0.5 - d[sel], 0, 1)
    return m


def _in(slot, fps):
    """The fill's in-point (seconds) in output frames."""
    return int(round(float(slot["fill"].get("in", 0)) * fps))


def render(spec, out, base=None, crf=12):
    base = base or os.path.dirname(os.path.abspath(out))
    W, H, n = spec["w"], spec["h"], spec["n_frames"]
    fps = spec["fps_num"] / spec["fps_den"]
    clips = {}
    for s in spec["slots"]:
        p = s["fill"]["path"]
        clips[s["index"]] = Clip(p if os.path.isabs(p) else os.path.join(base, p), W, H, fps)
    pips = []
    for p in spec.get("pip", []):
        path = p["path"] if os.path.isabs(p["path"]) else os.path.join(base, p["path"])
        c = Clip(path, 0, 0, fps)
        info = probe(path)
        p = dict(p)
        p["_aspect"] = p.get("aspect") or info["w"] / info["h"]
        x, y, w, h = _pip_box(p, W, H)
        c.W, c.H = w, h
        bw = int(round(p.get("border", 0) * W)) if p.get("border", 0) < 1 else int(p["border"])
        rad = int(round(p.get("radius", 0) * w)) if p.get("radius", 0) < 1 else int(p["radius"])
        p.update(_clip=c, _box=(x, y, w, h), _mask=_rounded_mask(w + 2 * bw, h + 2 * bw, rad + bw if rad else 0),
                 _inner=_rounded_mask(w, h, rad), _bw=bw)
        pips.append(p)
    trans = {}
    for t in spec.get("transitions", []):
        for f in range(t["start"], t["end"]):
            trans[f] = t
    fades = {}
    for fd in spec.get("fades", []):
        for i, f in enumerate(range(fd["start"], fd["end"])):
            fades[f] = fd["gains"][i] if fd.get("gains") else (1 - (i + 1) / (fd["end"] - fd["start"]))
    sprites = {}
    au = spec.get("audio") or {}
    audio = au.get("swap") or au.get("source")
    if audio and not os.path.isabs(audio):
        audio = os.path.join(base, audio)
    wr = Writer(out, W, H, spec["fps_num"], spec["fps_den"], crf=crf, audio=audio,
                audio_offset=float(au.get("offset", 0.0)) if not au.get("swap") else float(au.get("swap_offset", 0.0)))
    slots = spec["slots"]
    for t in range(n):
        if t in trans:
            T = trans[t]
            A = slots[T["from_slot"]]
            B = slots[T["to_slot"]]
            fa = clips[A["index"]].get(t - A["start"] + _in(A, fps))
            fb = clips[B["index"]].get(t - B["start"] + _in(B, fps))
            m = _matte(T, t, W, H, base)[..., None]
            frame = (fb.astype(np.float32) * m + fa.astype(np.float32) * (1 - m))
            frame = np.clip(frame + 0.5, 0, 255).astype(np.uint8)
        else:
            s = next((s for s in slots if s["start"] <= t < s["end"]), slots[-1])
            # a frame between two slots that no transition claims: hold the previous slot
            frame = clips[s["index"]].get(t - s["start"] + _in(s, fps)).copy()
        if t in fades:
            frame = np.clip(frame.astype(np.float32) * fades[t] + 0.5, 0, 255).astype(np.uint8)
        for p in pips:
            if p.get("start", 0) <= t / fps < p.get("end", 1e9):
                x, y, w, h = p["_box"]
                pf = p["_clip"].get(t - int(round(p.get("start", 0) * fps)) + int(round(p.get("in", 0) * fps)))
                if pf is None:
                    continue
                bw = p["_bw"]
                if bw:
                    col = np.array(p.get("border_rgb", [255, 255, 255]), np.float32)
                    mk = p["_mask"][..., None]
                    reg = frame[y - bw:y + h + bw, x - bw:x + w + bw].astype(np.float32)
                    frame[y - bw:y + h + bw, x - bw:x + w + bw] = (reg * (1 - mk) + col * mk + 0.5).astype(np.uint8)
                mk = p["_inner"][..., None]
                reg = frame[y:y + h, x:x + w].astype(np.float32)
                frame[y:y + h, x:x + w] = (reg * (1 - mk) + pf.astype(np.float32) * mk + 0.5).astype(np.uint8)
        for i, it in enumerate(spec.get("text", [])):
            if it["start"] <= t < it["end"]:
                if i not in sprites:
                    sprites[i] = tr.sprite(it)
                tr.composite(frame, *sprites[i])
        wr.write(frame)
    wr.close()
    return out
