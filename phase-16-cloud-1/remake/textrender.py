"""Render one text item as an RGBA sprite that matches a measured ink box.

The font size and letter spacing are fitted so the rendered ink box has the measured width and height.
A soft drop shadow (offset, blur radius, opacity) can be added under the glyphs.
"""
import functools
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT_DIRS = ["/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.fonts")]
DEFAULT_FONT = "InterDisplay-Black"


@functools.lru_cache(None)
def font_path(name=DEFAULT_FONT):
    if os.path.isfile(name):
        return name
    want = name.lower().replace(" ", "")
    for d in FONT_DIRS:
        for root, _, files in os.walk(d):
            for f in files:
                if os.path.splitext(f)[0].lower().replace(" ", "") == want:
                    return os.path.join(root, f)
    raise FileNotFoundError(name)


@functools.lru_cache(4096)
def _font(path, size):
    return ImageFont.truetype(path, size)


def draw_ink(text, size, tracking, font=DEFAULT_FONT, scale=1):
    """Return an L image with the text's ink tightly cropped, and the font used (size*scale)."""
    f = _font(font_path(font), int(round(size * scale)))
    tr = tracking * size * scale
    # lay out glyph by glyph so tracking (extra spacing, fraction of the size) is applied
    widths = [f.getlength(c) for c in text]
    total = sum(widths) + tr * max(0, len(text) - 1)
    asc, desc = f.getmetrics()
    W = int(total + 4 * size * scale) + 4
    H = int((asc + desc) * 1.6) + 4
    im = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(im)
    x = 2 * size * scale
    for c, w in zip(text, widths):
        d.text((x, asc * 0.3), c, font=f, fill=255)
        x += w + tr
    bb = im.getbbox()
    return im.crop(bb) if bb else im.crop((0, 0, 1, 1))


def fit(text, box_w, box_h, font=DEFAULT_FONT):
    """Find (size, tracking) whose ink box is box_w x box_h."""
    # size from height first (ink height is proportional to size), then tracking from width
    probe = draw_ink(text, 100, 0.0, font)
    size = min(600.0, max(4.0, 100.0 * box_h / max(1, probe.height)))
    tracking = 0.0
    for _ in range(4):
        im = draw_ink(text, size, tracking, font)
        size = min(600.0, size * box_h / max(1, im.height))
        im = draw_ink(text, size, tracking, font)
        tracking = max(-0.3, min(0.5, tracking))
        if len(text) > 1:
            tracking += (box_w - im.width) / (len(text) - 1) / size
    return round(size, 2), round(tracking, 4)


def sprite(item, ss=2):
    """RGBA numpy sprite (h, w, 4) and its top-left (x, y) in the frame for a text item."""
    x0, y0, x1, y1 = item["box"]
    size, tracking = item.get("size"), item.get("tracking")
    if size is None:
        size, tracking = fit(item["text"], x1 - x0, y1 - y0, item.get("font", DEFAULT_FONT))
        item["size"], item["tracking"] = size, tracking
    ink = draw_ink(item["text"], size, tracking, item.get("font", DEFAULT_FONT), scale=ss)
    if item.get("lock_box", True):
        ink = ink.resize((max(1, x1 - x0), max(1, y1 - y0)), Image.LANCZOS)   # exact measured box
    else:
        ink = ink.resize((max(1, ink.width // ss), max(1, ink.height // ss)), Image.LANCZOS)
    a = np.asarray(ink, np.float32) / 255.0
    rgb = np.array(item.get("rgb", [255, 255, 255]), np.float32)
    ol = item.get("outline")
    if ol:
        r = max(1, int(round(ol.get("width", 3))))
        pad = r + 2
        h, w = a.shape
        big = np.zeros((h + 2 * pad, w + 2 * pad), np.float32)
        big[pad:pad + h, pad:pad + w] = a
        oa = np.asarray(Image.fromarray((big * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(2 * r + 1)),
                        np.float32) / 255.0
        ocol = np.array(ol.get("rgb", [0, 0, 0]), np.float32)
        alpha = np.maximum(big, oa)
        col = (big[..., None] * rgb + ((1 - big) * oa)[..., None] * ocol) / np.maximum(alpha, 1e-6)[..., None]
        return np.concatenate([col, alpha[..., None]], axis=2), (x0 - pad, y0 - pad)
    sh = item.get("shadow")
    if not sh:
        out = np.zeros(a.shape + (4,), np.float32)
        out[..., :3] = rgb
        out[..., 3] = a
        return out, (x0, y0)
    blur, op = float(sh.get("blur", 6)), float(sh.get("opacity", 0.5))
    dx, dy = int(sh.get("dx", 0)), int(sh.get("dy", 0))
    pad = int(blur * 3) + max(abs(dx), abs(dy)) + 2
    h, w = a.shape
    big = np.zeros((h + 2 * pad, w + 2 * pad), np.float32)
    big[pad + dy:pad + dy + h, pad + dx:pad + dx + w] = a
    sha = np.asarray(Image.fromarray((big * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(blur)),
                     np.float32) / 255.0 * op
    ta = np.zeros_like(big)
    ta[pad:pad + h, pad:pad + w] = a
    alpha = ta + sha * (1 - ta)
    srgb = np.array(sh.get("rgb", [0, 0, 0]), np.float32)
    col = (ta[..., None] * rgb + (sha * (1 - ta))[..., None] * srgb) / np.maximum(alpha, 1e-6)[..., None]
    out = np.concatenate([col, alpha[..., None]], axis=2)
    return out, (x0 - pad, y0 - pad)


def composite(frame, spr, xy):
    """Alpha-composite an RGBA float sprite onto a uint8 RGB frame (in place-safe copy)."""
    x, y = xy
    H, W = frame.shape[:2]
    h, w = spr.shape[:2]
    sx0, sy0 = max(0, -x), max(0, -y)
    fx0, fy0 = max(0, x), max(0, y)
    fx1, fy1 = min(W, x + w), min(H, y + h)
    if fx1 <= fx0 or fy1 <= fy0:
        return frame
    s = spr[sy0:sy0 + fy1 - fy0, sx0:sx0 + fx1 - fx0]
    region = frame[fy0:fy1, fx0:fx1].astype(np.float32)
    a = s[..., 3:4]
    frame[fy0:fy1, fx0:fx1] = np.clip(region * (1 - a) + s[..., :3] * a + 0.5, 0, 255).astype(np.uint8)
    return frame
