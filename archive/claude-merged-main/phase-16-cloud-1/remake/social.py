"""Generated social-media graphics (never the original account's pixels):

* reel chrome over an embedded post: back arrow and "+" at the top, a right-hand column of action icons with
  counts (like, comment, repost, send), an avatar circle and the handle along the bottom. Drawn as simple
  white line icons with a soft shadow, scaled to the inset box. Words: chrome["handle"], chrome["counts"]
  (from `@post<n> = handle | 1.2K | 34 | 5 | 12` in the words file).
"""
import functools
import math

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import textrender as tr


@functools.lru_cache(16)
def _font(px, name="InterDisplay-SemiBold"):
    try:
        return ImageFont.truetype(tr.font_path(name), max(8, int(px)))
    except Exception:
        return ImageFont.truetype(tr.font_path(), max(8, int(px)))


def _icon(kind, s):
    """A white line icon on transparent, s x s (RGBA float 0-1)."""
    S = s * 4
    im = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(im)
    lw = max(2, int(S * 0.085))
    c = S / 2
    if kind == "heart":
        r = S * 0.22
        d.ellipse([c - 2 * r + lw, S * 0.18, c + lw / 2, S * 0.18 + 2 * r], fill=255)
        d.ellipse([c - lw / 2, S * 0.18, c + 2 * r - lw, S * 0.18 + 2 * r], fill=255)
        d.polygon([(c - 2 * r + lw * 1.1, S * 0.18 + r * 1.3), (c + 2 * r - lw * 1.1, S * 0.18 + r * 1.3),
                   (c, S * 0.86)], fill=255)
    elif kind == "comment":
        d.ellipse([S * 0.12, S * 0.12, S * 0.88, S * 0.84], outline=255, width=lw)
        d.polygon([(S * 0.18, S * 0.72), (S * 0.12, S * 0.92), (S * 0.36, S * 0.82)], fill=255)
    elif kind == "repost":
        d.arc([S * 0.12, S * 0.18, S * 0.88, S * 0.82], 200, 340, fill=255, width=lw)
        d.arc([S * 0.12, S * 0.18, S * 0.88, S * 0.82], 20, 160, fill=255, width=lw)
        d.polygon([(S * 0.80, S * 0.22), (S * 0.92, S * 0.42), (S * 0.68, S * 0.42)], fill=255)
        d.polygon([(S * 0.20, S * 0.78), (S * 0.08, S * 0.58), (S * 0.32, S * 0.58)], fill=255)
    elif kind == "send":
        pts = [(S * 0.12, S * 0.20), (S * 0.90, S * 0.14), (S * 0.50, S * 0.88), (S * 0.42, S * 0.52)]
        d.line(pts + [pts[0]], fill=255, width=lw, joint="curve")
        d.line([(S * 0.42, S * 0.52), (S * 0.90, S * 0.14)], fill=255, width=lw)
    elif kind == "back":
        d.line([(S * 0.62, S * 0.15), (S * 0.30, S * 0.5), (S * 0.62, S * 0.85)], fill=255, width=lw)
    elif kind == "plus":
        d.line([(c, S * 0.15), (c, S * 0.85)], fill=255, width=lw)
        d.line([(S * 0.15, c), (S * 0.85, c)], fill=255, width=lw)
    im = im.resize((s, s), Image.LANCZOS)
    a = np.asarray(im, np.float32) / 255
    out = np.zeros((s, s, 4), np.float32)
    out[..., :3] = 255
    out[..., 3] = a
    return out


def _put(frame, rgba, x, y, shadow=True):
    from .textrender import composite
    if shadow:
        sh = rgba.copy()
        sh[..., :3] = 0
        sh[..., 3] = cv2.GaussianBlur(sh[..., 3], (0, 0), max(1, rgba.shape[0] / 18)) * 0.45
        composite(frame, sh, (int(x + 1), int(y + 2)))
    composite(frame, rgba, (int(x), int(y)))


def _text(txt, px, rgb=(255, 255, 255)):
    f = _font(px)
    w = int(f.getlength(txt)) + 4
    im = Image.new("L", (max(1, w), int(px * 1.4)), 0)
    ImageDraw.Draw(im).text((2, 0), txt, font=f, fill=255)
    a = np.asarray(im, np.float32) / 255
    out = np.zeros(a.shape + (4,), np.float32)
    out[..., :3] = rgb
    out[..., 3] = a
    return out


def draw_chrome(frame, box, ch):
    """Draw reel chrome into the inset box (x, y, w, h) of frame (in place)."""
    x, y, w, h = [int(v) for v in box]
    s = max(12, int(0.075 * w))
    ix = x + int(ch.get("icon_x", 0.915) * w) - s // 2
    counts = list(ch.get("counts") or [])
    ys = ch.get("icons_y") or [0.54, 0.645, 0.75, 0.855]
    for i, (kind, fy) in enumerate(zip(("heart", "comment", "repost", "send"), ys)):
        ic = _icon(kind, s)
        if kind == "heart" and ch.get("liked", True):
            ic[..., :3] = (255, 48, 64)
        _put(frame, ic, ix, y + fy * h - s / 2)
        if i < len(counts) and counts[i]:
            t = _text(str(counts[i]), s * 0.36)
            _put(frame, t, ix + s / 2 - t.shape[1] / 2, y + fy * h + s * 0.55)
    if ch.get("back_and_plus", True):
        _put(frame, _icon("back", s), x + 0.07 * w, y + 0.035 * h)
        _put(frame, _icon("plus", s), x + 0.93 * w - s, y + 0.035 * h)
    if ch.get("handle_row", True):
        r = int(s * 0.62)
        cy = y + 0.955 * h
        av = np.zeros((2 * r, 2 * r, 4), np.float32)
        yy, xx = np.mgrid[:2 * r, :2 * r]
        d = np.hypot(xx - r + 0.5, yy - r + 0.5)
        av[..., :3] = 245
        av[..., 3] = np.clip(r - d, 0, 1)
        handle = (ch.get("handle") or "").strip()
        _put(frame, av, x + 0.04 * w, cy - r)
        if handle:
            ini = _text(handle.lstrip("@")[:1].upper(), r * 1.1, (30, 30, 30))
            _put(frame, ini, x + 0.04 * w + r - ini.shape[1] / 2, cy - ini.shape[0] / 2 - r * 0.05, shadow=False)
            t = _text(handle, s * 0.42)
            _put(frame, t, x + 0.04 * w + 2 * r + s * 0.3, cy - t.shape[0] / 2)
    return frame
