"""Render an edit template (or a phase-16 remake spec) to a video.

Base slots play their fill clips (speed curve applied unless the fill is `pretimed`), matte transitions
(inset / cut-out) composite the next slot inside the matte, whip pans / flashes / fades are synthesised,
overlay and PiP layers are placed in their (keyframed) boxes, then the text, the colour grade and the export
size. Audio: the original song from t=0 (with offset), a swapped track, or none.
"""
import os

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from . import textrender as tr
from .frames import Writer, probe, read_frames

IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".heic")


def cover(f, W, H, crop=None):
    """Scale to cover WxH and centre-crop. `crop` = [x0,y0,x1,y1] fractions of the source to use first."""
    if crop:
        # edges rounded to the nearest pixel: int() made DeDAu's 1080 px box (0.2188-0.7812 of 1920) 1079 px, so
        # every frame was stretched by one pixel and came out soft
        h, w = f.shape[:2]
        x0, y0, x1, y1 = (int(round(v * s)) for v, s in zip(crop, (w, h, w, h)))
        f = f[y0:max(y0 + 1, y1), x0:max(x0 + 1, x1)]
    h, w = f.shape[:2]
    if (w, h) == (W, H):
        return f
    s = max(W / w, H / h)
    nw, nh = max(W, int(round(w * s))), max(H, int(round(h * s)))
    r = cv2.resize(f, (nw, nh), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
    x, y = (nw - W) // 2, (nh - H) // 2
    return r[y:y + H, x:x + W]


def placeholder(W, H, label):
    im = Image.new("RGB", (W, H), (38, 42, 52))
    d = ImageDraw.Draw(im)
    try:
        f = ImageFont.truetype(tr.font_path(), max(14, H // 12))
    except Exception:
        f = ImageFont.load_default()
    d.text((W // 2, H // 2), label, font=f, fill=(170, 180, 200), anchor="mm")
    return np.asarray(im)


class Source:
    """Frames of one slot's fill at output-frame offsets i (relative to the slot start); clamps at both ends."""

    def __init__(self, fill, W, H, fps, base, label, speed=None):
        self.W, self.H, self.fps = W, H, fps
        self.speed = speed
        self.crop = (fill or {}).get("crop")
        self.still = None
        self.alpha = None           # a transparent PNG (a graphic: arrow, label) keeps its own alpha
        self.gen = None
        self.fill = fill
        self.tf = None              # the shot's colour step (shot_look), applied to every decoded frame
        self._base = base
        if not fill or not fill.get("path"):
            self.still = placeholder(W, H, label)
            return
        p = fill["path"] if os.path.isabs(fill["path"]) else os.path.join(base, fill["path"])
        self.pretimed = bool(fill.get("pretimed"))
        self.inp = float(fill.get("in", 0.0))
        if p.lower().endswith(IMG_EXT):
            im = ImageOps.exif_transpose(Image.open(p))     # a phone photo shown upright, as the planner saw it
            if im.mode in ("RGBA", "LA") or "transparency" in im.info:
                rgba = cover(np.asarray(im.convert("RGBA")), W, H, self.crop)
                self.still, self.alpha = np.ascontiguousarray(rgba[..., :3]), rgba[..., 3].astype(np.float32) / 255
            else:
                self.still = cover(np.asarray(im.convert("RGB")), W, H, self.crop)
            return
        info = probe(p)
        self.cfps = info["fps"]
        self.gen = read_frames(p)
        self.k, self.cur, self.done = -1, None, False
        self._table = None

    def _src_time(self, i):
        if self.pretimed or not self.speed or all(abs(k["rate"] - 1) < 1e-6 for k in self.speed):
            return self.inp + i / self.fps
        if self._table is None:
            from .template import rate_at
            n = 1 + int(60 * self.fps)
            acc, tab = 0.0, [0.0]
            for j in range(1, n):
                acc += rate_at(self.speed, (j - 0.5) / self.fps) / self.fps
                tab.append(acc)
            self._table = tab
        if i <= 0:
            return self.inp + i / self.fps
        return self.inp + self._table[min(i, len(self._table) - 1)]

    def get(self, i):
        if self.still is not None:
            return self.still
        j = max(0, int(round(self._src_time(i) * self.cfps)))
        fresh = False
        while self.k < j and not self.done:
            try:
                self.cur = cover(next(self.gen), self.W, self.H, self.crop)
                self.k += 1
                fresh = True
            except StopIteration:
                self.done = True
        if fresh and self.tf is not None:
            self.cur = apply_look(self.cur, self.tf)
        return self.cur if self.cur is not None else placeholder(self.W, self.H, "")

    def set_look(self, tf):
        self.tf = tf
        if self.still is not None and tf is not None:
            self.still = apply_look(self.still, tf)


class Boxed:
    """A slot that plays inside the template's canvas box (letterbox bars, a video on a black card): the fill
    covers the box and the rest of the frame is the canvas colour. The original reel's own footage (plates,
    cut from the full finished frame) is cropped to the box first, so the regression stays pixel-exact."""

    def __init__(self, fill, W, H, fps, base, label, speed, canvas):
        bx = canvas["box"]
        self.x0, self.y0 = int(round(bx[0] * W)), int(round(bx[1] * H))
        self.x1, self.y1 = int(round(bx[2] * W)), int(round(bx[3] * H))
        if fill and _is_original_fill(fill) and not fill.get("crop"):
            fill = dict(fill, crop=list(bx))
        elif fill and fill.get("path") and canvas.get("fit", "clip") == "clip":
            # The user's own clip keeps its own shape instead of being cut to the original's box (DeDAu's box is a
            # 1080 x 1080 square, so every horizontal clip came out square). A horizontal clip gets a box as wide
            # as the original box's long side (1080 x 608 for 16:9); a vertical clip gets that box flipped on its
            # side (608 x 1080). The box hangs from the original box's top edge (right under the caption on the
            # bars) and is centred across. The whole picture shows: no crop. canvas["fit"] = "box" keeps the
            # original box (and the planner's crop) for a template that wants it.
            box = _clip_box(fill, base, self.x0, self.y0, self.x1, self.y1, W, H)
            if box:
                self.x0, self.y0, self.x1, self.y1 = box
                fill = {k: v for k, v in fill.items() if k != "crop"}
        self.src = Source(fill, self.x1 - self.x0, self.y1 - self.y0, fps, base, label, speed)
        self.bg = np.zeros((H, W, 3), np.uint8)
        self.bg[:] = canvas.get("rgb", [0, 0, 0])
        self.alpha = None
        self.fill = self.src.fill

    def get(self, i):
        f = self.bg.copy()
        f[self.y0:self.y1, self.x0:self.x1] = self.src.get(i)
        return f

    def set_look(self, tf):
        self.src.set_look(tf)


def clip_aspect(path):
    """Width / height of a clip or photo as it is shown (phone rotation and EXIF orientation applied), or None."""
    try:
        if path.lower().endswith(IMG_EXT):
            with Image.open(path) as im:
                w, h = im.size
                if (im.getexif() or {}).get(0x0112) in (5, 6, 7, 8):      # EXIF orientation: turned 90 degrees
                    w, h = h, w
        else:
            info = probe(path)
            w, h = info["w"], info["h"]
        return w / h if w and h else None
    except Exception:
        return None


def _clip_box(fill, base, x0, y0, x1, y1, W, H):
    """The box a user's clip plays in on a canvas template: its own shape, the original box's long side as its
    long side, hanging from the original box's top edge, centred across (see Boxed). None = keep the box."""
    p = fill["path"] if os.path.isabs(fill["path"]) else os.path.join(base, fill["path"])
    a = clip_aspect(p)
    if not a:
        return None
    bw, bh = x1 - x0, y1 - y0
    if abs(a - bw / max(1, bh)) < 0.03:              # the clip already has the box's shape
        return None
    L = max(bw, bh)
    if a >= 1:                                       # horizontal: wide box (flat side down)
        w = min(L, W)
        h = min(H, int(round(w / a)))
    else:                                            # vertical: the same box flipped on its side
        h = min(L, H)
        w = min(W, int(round(h * a)))
    w, h = max(2, w - w % 2), max(2, h - h % 2)
    cx = (x0 + x1) // 2
    nx0 = min(max(0, cx - w // 2), W - w)
    ny0 = min(max(0, y0), H - h)
    return nx0, ny0, nx0 + w, ny0 + h


def _matte(t, f, W, H, base):
    fr = next(x for x in t["frames"] if x["frame"] == f)
    if "alpha" in fr:                     # a dissolve: the whole frame at one opacity
        return np.full((H, W), float(fr["alpha"]), np.float32)
    if "rect" in fr:
        m = np.zeros((H, W), np.float32)
        x0, y0, x1, y1 = fr["rect"]
        m[int(round(y0 * H)):int(round(y1 * H)), int(round(x0 * W)):int(round(x1 * W))] = 1
        return m
    if "polys" in fr:
        m = np.zeros((H, W), np.float32)
        for p in fr["polys"]:
            cv2.fillPoly(m, [np.round(np.array(p) * [W, H]).astype(np.int32)], 1.0)
        return m
    im = Image.open(os.path.join(base, fr["raster"])).convert("L").resize((W, H), Image.BILINEAR)
    return np.asarray(im, np.float32) / 255.0


def _is_original_fill(fill):
    p = ((fill or {}).get("path") or "").replace("\\", "/")
    return bool((fill or {}).get("original")) or p.startswith("plates/") or "/targets/" in p


def _user_matte(T, f, fb, W, H, base, B, cache, fa=None, A=None):
    """A subject transition (cut-out / layered / carry, `layers.py`) on user footage: the subject is traced in
    the user's own shot (`segment.py`), with hard edges, where it is in that shot, so it does not jump at the
    hand-off; a layered reveal adds the template's band; "carry" keeps the OLD shot's subject over the new one.
    The original's raster is kept when the subject's shot plays the original footage, or when the transition
    says `matte_source: "original"`. Returns the matte (where B shows) or None."""
    from .layers import SUBJECT_TYPES, rect_mask
    if T.get("type") not in SUBJECT_TYPES or T.get("matte_source") == "original":
        return None
    carry = T.get("type") == "carry" or T.get("side") == "carry"
    own = A if carry else B
    if _is_original_fill((own or {}).get("fill")):
        return None
    fr = next((x for x in T["frames"] if x["frame"] == f), None)
    if fr is None or "raster" not in fr:
        return None
    key = id(T)
    if key not in cache:
        from .layers import transition_kind
        from .segment import UserMatte
        cache[key] = UserMatte(T, W, H, _raster_area(fr, base), kind=transition_kind(T))
    src = fa if carry else fb
    # the original's subject silhouette on this frame: the shape an object reveal (or an off-size person) takes
    tm = None
    if fr.get("subject") and os.path.exists(os.path.join(base, fr["subject"])):
        tm = np.asarray(Image.open(os.path.join(base, fr["subject"])).convert("L")) > 127
        if carry:
            tm = None                      # a carried subject is the OLD shot's person, traced as before
    band = rect_mask(fr["band"], H, W) if fr.get("band") else None
    m = cache[key].get(src, tm=tm, band=band)
    if T.get("_user_matte_mode") not in ("segment", "shape", "object"):       # found on any frame -> the subject was cut out
        T["_user_matte_mode"] = cache[key].mode
    T["_subject_kind"] = cache[key].kind
    if cache[key].why:
        T["_matte_why"] = cache[key].why
    if cache[key].sample is not None and "_matte_sample" not in T:
        T["_matte_sample"] = cache[key].sample
    T.setdefault("_drawn", {})[f] = {"subject": m > 0.5, "soft": m}
    if carry:
        return 1.0 - m
    if fr.get("band"):
        band = rect_mask(fr["band"], H, W).astype(np.float32)
        T["_drawn"][f]["band"] = fr["band"]
        m = np.maximum(m, band)
        T["_drawn"][f]["soft"] = m
    return m


def _stroke(frame, T, f, W, H):
    """The measured outline (`T["stroke"]`, never assumed) around the drawn subject."""
    st = T.get("stroke")
    if not st:
        return frame
    d = (T.get("_drawn") or {}).get(f)
    if d is None:                          # the original's own subject (a render with the original footage)
        fr = next((x for x in T["frames"] if x["frame"] == f), {})
        if not fr.get("subject") or not T.get("_base"):
            return frame
        im = Image.open(os.path.join(T["_base"], fr["subject"])).convert("L").resize((W, H), Image.NEAREST)
        d = {"subject": np.asarray(im) > 127}
    if not d["subject"].any():
        return frame
    s = d["subject"].astype(np.uint8)
    r = int(st["width"])
    ring = (cv2.dilate(s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))) > 0) & (s == 0)
    a = cv2.GaussianBlur(ring.astype(np.float32), (0, 0), 0.7)[..., None]
    col = np.array(st["rgb"], np.float32)
    return np.clip(frame.astype(np.float32) * (1 - a) + col * a + 0.5, 0, 255).astype(np.uint8)


def _raster_area(fr, base):
    try:
        im = Image.open(os.path.join(base, fr["raster"])).convert("L")
        return float((np.asarray(im) > 127).mean())
    except OSError:
        return 0.3


def _rounded(w, h, r):
    m = np.ones((h, w), np.float32)
    if r <= 0:
        return m
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx = np.clip(xx, r, w - 1 - r)
    cy = np.clip(yy, r, h - 1 - r)
    d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    return np.clip(r + 0.5 - d, 0, 1).astype(np.float32)


def _box_at(o, f, W, H):
    """Overlay box (x, y, w, h) in pixels at output frame f, interpolating keyframes."""
    keys = o.get("keys")
    if keys:
        if f <= keys[0]["frame"]:
            k = keys[0]
        elif f >= keys[-1]["frame"]:
            k = keys[-1]
        else:
            a = max((k for k in keys if k["frame"] <= f), key=lambda k: k["frame"])
            b = min((k for k in keys if k["frame"] >= f), key=lambda k: k["frame"])
            if a.get("hold") and b["frame"] != f:
                b = a
            u = 0 if b["frame"] == a["frame"] else (f - a["frame"]) / (b["frame"] - a["frame"])
            k = {c: a[c] + u * (b[c] - a[c]) for c in ("x", "y", "w", "h")}
            k["opacity"] = a.get("opacity", 1) + u * (b.get("opacity", 1) - a.get("opacity", 1))
        return int(round(k["x"])), int(round(k["y"])), max(2, int(round(k["w"]))), max(2, int(round(k["h"]))), \
            float(k.get("opacity", o.get("opacity", 1.0)))
    # PiP by corner / size / margin (fractions of the width)
    w = int(round(o.get("size", 0.33) * W))
    asp = o.get("aspect") or (W / H)
    h = int(round(w / asp))
    mx = int(round(o.get("margin", 0.04) * W))
    corner = o.get("corner", "top-right")
    if o.get("x") is not None and o.get("y") is not None:
        x, y = int(round(o["x"] * W)), int(round(o["y"] * H))
    else:
        x = mx if "left" in corner else W - mx - w
        y = mx if "top" in corner else H - mx - h
    return x, y, w, h, float(o.get("opacity", 1.0))


def _blend_into(frame, img, x, y, mask):
    H, W = frame.shape[:2]
    h, w = img.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
    if x1 <= x0 or y1 <= y0:
        return
    sub = img[y0 - y:y1 - y, x0 - x:x1 - x].astype(np.float32)
    m = mask[y0 - y:y1 - y, x0 - x:x1 - x][..., None]
    reg = frame[y0:y1, x0:x1].astype(np.float32)
    frame[y0:y1, x0:x1] = np.clip(reg * (1 - m) + sub * m + 0.5, 0, 255).astype(np.uint8)


def _shift_blur(img, dx_px, blur_px):
    M = np.float32([[1, 0, dx_px], [0, 1, 0]])
    out = cv2.warpAffine(img, M, (img.shape[1], img.shape[0]), borderMode=cv2.BORDER_REFLECT)
    k = int(abs(blur_px))
    if k >= 2:
        ker = np.ones((1, k), np.float32) / k
        out = cv2.filter2D(out, -1, ker, borderType=cv2.BORDER_REFLECT)
    return out


def _pan_window(pan, tt, W, H):
    """The pan's crop window (x0, y0, w, h) in a W x H frame at slot time tt."""
    from .template import PAN_MARGIN
    keys = pan["keys"]
    x, y = keys[-1]["x"], keys[-1]["y"]
    if tt <= keys[0]["t"]:
        x, y = keys[0]["x"], keys[0]["y"]
    for a, b in zip(keys[:-1], keys[1:]):
        if a["t"] <= tt <= b["t"]:
            u = (tt - a["t"]) / max(1e-9, b["t"] - a["t"])
            x, y = a["x"] + u * (b["x"] - a["x"]), a["y"] + u * (b["y"] - a["y"])
            break
    w, h = int(round(W / PAN_MARGIN)), int(round(H / PAN_MARGIN))
    x0 = int(round((W - w) / 2 * (1 + x)))
    y0 = int(round((H - h) / 2 * (1 + y)))
    return min(max(0, x0), W - w), min(max(0, y0), H - h), w, h


def _pan(frame, pan, tt):
    """The template's camera move on the user's clip: a window PAN_MARGIN smaller than the frame slides along
    the measured path."""
    H, W = frame.shape[:2]
    x0, y0, w, h = _pan_window(pan, tt, W, H)
    return cv2.resize(frame[y0:y0 + h, x0:x0 + w], (W, H), interpolation=cv2.INTER_LINEAR)


def _zoom(frame, keys, tt):
    """Crop-zoom by the template's magnification at time tt (a push-in / pull-back on the user's clip)."""
    m = keys[0]["mag"]
    for a, b in zip(keys[:-1], keys[1:]):
        if a["t"] <= tt <= b["t"]:
            u = (tt - a["t"]) / max(1e-9, b["t"] - a["t"])
            m = a["mag"] + u * (b["mag"] - a["mag"])
            break
    else:
        if tt > keys[-1]["t"]:
            m = keys[-1]["mag"]
    if m <= 1.001:
        return frame
    H, W = frame.shape[:2]
    w, h = int(round(W / m)), int(round(H / m))
    x0, y0 = (W - w) // 2, (H - h) // 2
    return cv2.resize(frame[y0:y0 + h, x0:x0 + w], (W, H), interpolation=cv2.INTER_LINEAR)


def _vec_blur(img, ox, oy, bx, by):
    """Shift by (ox, oy) px and motion-blur along (bx, by) px (a diagonal whip)."""
    M = np.float32([[1, 0, ox], [0, 1, oy]])
    out = cv2.warpAffine(img, M, (img.shape[1], img.shape[0]), borderMode=cv2.BORDER_REFLECT)
    L = int(np.hypot(bx, by))
    if L >= 2:
        k = np.zeros((2 * L + 1, 2 * L + 1), np.float32)
        ux, uy = bx / max(1e-6, np.hypot(bx, by)), by / max(1e-6, np.hypot(bx, by))
        for tt in np.linspace(-L / 2, L / 2, 2 * L + 1):
            k[int(round(L + tt * uy)), int(round(L + tt * ux))] = 1
        k /= k.sum()
        out = cv2.filter2D(out, -1, k, borderType=cv2.BORDER_REFLECT)
    return out


def grade(frame, g):
    if not g:
        return frame
    b, c, s, t = g.get("brightness", 0.0), g.get("contrast", 1.0), g.get("saturation", 1.0), g.get("temperature", 0.0)
    if b == 0 and c == 1 and s == 1 and t == 0:
        return frame
    f = frame.astype(np.float32)
    f = (f - 128) * c + 128 + b * 255
    if s != 1:
        gray = f.mean(axis=2, keepdims=True)
        f = gray + (f - gray) * s
    if t:
        f[..., 0] += t * 25
        f[..., 2] -= t * 25
    return np.clip(f + 0.5, 0, 255).astype(np.uint8)


def reel_look(frame, rl):
    """The reel's grade on a user clip: Lab chroma scaled to the reel's spread (never boosted above 1.1x) and
    shifted halfway toward the reel's tint."""
    lab = cv2.cvtColor(frame, cv2.COLOR_RGB2LAB).astype(np.float32)
    for c, ks, km in ((1, "a_std", "a"), (2, "b_std", "b")):
        ch = lab[..., c]
        m, sd = float(ch.mean()), float(ch.std()) + 1e-3
        k = float(np.clip(rl[ks] / sd, 0.3, 1.1))
        lab[..., c] = 128 + (ch - m) * k + (m - 128) * k + 0.5 * (rl[km] - 128 - (m - 128) * k)
    return cv2.cvtColor(np.clip(lab, 0, 255).astype(np.uint8), cv2.COLOR_LAB2RGB)


def match_look(frame, look):
    """Reinhard colour transfer (Lab mean/std) toward the original slot's look."""
    if not look:
        return frame
    lab = cv2.cvtColor(frame, cv2.COLOR_RGB2LAB).astype(np.float32)
    m, s = lab.reshape(-1, 3).mean(0), lab.reshape(-1, 3).std(0) + 1e-3
    lab = (lab - m) / s * np.array(look["std"], np.float32) + np.array(look["mean"], np.float32)
    return cv2.cvtColor(np.clip(lab, 0, 255).astype(np.uint8), cv2.COLOR_LAB2RGB)


LOOK_L = 0.8          # share of the way a user clip's mean lightness moves toward the original shot's
LOOK_AB = 0.55        # ... and its mean colour (Lab a/b)
LOOK_AB_MAX = 12.0    # the colour shift never exceeds this (OpenCV Lab units): a tint, not a recolour
LOOK_C = 0.5          # share of the way a clip's contrast (lightness spread) moves toward the original shot's
LOOK_C_RANGE = (0.75, 1.25)   # the contrast factor stays inside this: phone footage, not a re-exposure


def _lab_stats(frames):
    """[L, a, b, lightness spread]: the mean colour over all frames, and the mean per-frame spread of L."""
    labs = [cv2.cvtColor(np.ascontiguousarray(f), cv2.COLOR_RGB2LAB).reshape(-1, 3).astype(np.float64)
            for f in frames]
    mean = np.concatenate(labs).mean(axis=0)
    return np.append(mean, np.mean([x[:, 0].std() for x in labs]))


def original_looks(spec, base):
    """{slot index: Lab mean of the original shot's footage}: the reference reel, every 3rd frame of each shot,
    inside the canvas box only (the template's own `look` includes the black bars: DeDAu's lightness spread 93).
    {} when the reference reel is not on this computer."""
    from . import assets
    try:
        ref = assets.reference(spec)
    except (FileNotFoundError, KeyError, TypeError):
        return {}
    W, H = spec["w"], spec["h"]
    sw = 90
    sh = int(round(sw * H / W / 2)) * 2
    bx = (spec.get("canvas") or {}).get("box") or [0, 0, 1, 1]
    x0, y0, x1, y1 = int(bx[0] * sw), int(bx[1] * sh), max(int(bx[0] * sw) + 1, int(bx[2] * sw)), \
        max(int(bx[1] * sh) + 1, int(bx[3] * sh))
    per = {}
    by_frame = {}
    for s in spec["slots"]:
        for k in range(s["start"] + 1, s["end"], 3):
            by_frame[k] = s["index"]
    for k, f in enumerate(read_frames(ref, sw, sh)):
        if k in by_frame:
            per.setdefault(by_frame[k], []).append(f[y0:y1, x0:x1])
    return {i: _lab_stats(fs) for i, fs in per.items() if fs}


def _user_frames(src, n_frames):
    """A few frames of a slot's fill as it will be shown (cropped / covered), without touching src's decoder."""
    if src.still is not None:
        return [src.still[::8, ::8]]
    p = src.fill["path"] if os.path.isabs(src.fill["path"]) else os.path.join(src._base, src.fill["path"])
    t0 = max(0.0, src._src_time(0))
    dur = max(1.0 / src.fps, src._src_time(max(1, n_frames - 1)) - t0)
    out = []
    step = max(1, int(round(dur * src.cfps / 6)))
    for j, f in enumerate(read_frames(p, start=t0, count=int(np.ceil(dur * src.cfps)) + 1)):
        if j % step == 0:
            out.append(cover(f, src.W, src.H, src.crop)[::8, ::8])
    return out


def shot_look(src, want, n_frames):
    """The colour step for one user clip: a lightness curve (a gamma, so blacks stay black and highlights do not
    clip) that moves the clip's mean lightness LOOK_L of the way to the original shot's, then a stretch about that
    mean that moves its contrast LOOK_C of the way (car-interior clips are darker and harsher than the outdoor
    originals: DdttsZCqYA5 shot 7 spread 34 vs 19), and a/b shifted LOOK_AB of the way (at most LOOK_AB_MAX).
    Returns (L lookup table, da, db) or None."""
    fr = _user_frames(src, n_frames)
    if not fr:
        return None
    have = _lab_stats(fr)
    goal_l = have[0] + LOOK_L * (want[0] - have[0])
    mu = float(np.clip(have[0], 8, 247)) / 255.0
    g = float(np.clip(np.log(np.clip(goal_l, 8, 247) / 255.0) / np.log(mu), 0.55, 1.6))
    curve = 255.0 * (np.arange(256) / 255.0) ** g
    # where the clip's pixels land after the gamma: the stretch and the final offset are measured there
    ls = [curve[cv2.cvtColor(np.ascontiguousarray(f), cv2.COLOR_RGB2LAB)[..., 0]] for f in fr]
    m_g = float(np.mean([x.mean() for x in ls]))
    s_g = float(np.mean([x.std() for x in ls]))
    k = 1.0
    if len(want) > 3 and s_g > 1:
        k = float(np.clip((s_g + LOOK_C * (want[3] - s_g)) / s_g, *LOOK_C_RANGE))
    lut = np.clip(goal_l + k * (curve - m_g) + 0.5, 0, 255).astype(np.uint8)
    da, db = (float(np.clip(LOOK_AB * (want[c] - have[c]), -LOOK_AB_MAX, LOOK_AB_MAX)) for c in (1, 2))
    return lut, da, db


def apply_look(frame, tf):
    lut, da, db = tf
    lab = cv2.cvtColor(frame, cv2.COLOR_RGB2LAB)
    lab[..., 0] = cv2.LUT(lab[..., 0], lut)
    ab = lab[..., 1:].astype(np.int16) + np.array([round(da), round(db)], np.int16)
    lab[..., 1:] = np.clip(ab, 0, 255).astype(np.uint8)
    return cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)


def _text_alpha(it, f, fps):
    an = (it.get("animation") or {})
    typ, nfr = an.get("type", "none"), int(an.get("frames", 4))
    k = f - it["start"]
    if typ in ("fade", "fade-in") and k < nfr:
        return (k + 1) / (nfr + 1), 0, 1.0
    if typ == "pop" and k < nfr:
        return 1.0, 0, 0.6 + 0.4 * (k + 1) / (nfr + 1)
    if typ == "slide-up" and k < nfr:
        return (k + 1) / (nfr + 1), int(30 * (1 - (k + 1) / (nfr + 1))), 1.0
    if typ == "zoom" and an.get("scale"):          # measured growth (a card line zooming in), share of final size
        v = an["scale"][0][1]
        for off, sh in an["scale"]:
            if k >= off:
                v = sh
            else:
                break
        return 1.0, 0, float(v)
    return 1.0, 0, 1.0


def _reveal(it, f):
    """Share of a type-on word drawn at frame f (animation {"type": "type-on", "reveal": [[offset, share]]},
    measured on the original); 1.0 for any other text."""
    an = it.get("animation") or {}
    rev = an.get("reveal")
    if an.get("type") != "type-on" or not rev:
        return 1.0
    k = f - it["start"]
    v = 0.0
    for off, share in rev:
        if k >= off:
            v = share
        else:
            break
    return float(v)


def _cursor(it, f):
    """Where the typing cursor stands at frame f, as a share of the word's box (None: not shown)."""
    an = it.get("animation") or {}
    cur = an.get("cursor")
    if an.get("type") != "type-on" or not cur or f < it["start"]:
        return None
    v = -1
    for off, x in cur:
        if f - it["start"] >= off:
            v = x
        else:
            break
    return None if v is None or v < 0 else float(v)


def _contrast(it, frame, groups=None):
    """Text over the user's footage must stay readable: if the text colour is too close to what is behind it
    (the first frame it shows), give it an outline in the opposite colour.
    A build-up block (`contrast_group`, auto.apply_words) decides once for all its words, on the median of the whole
    block's area: one look for the block, not white outlines on the words a passing hand happened to cover."""
    g = it.get("contrast_group")
    if g and groups is not None:
        if g["id"] not in groups:
            x0, y0, x1, y1 = [int(v) for v in g["box"]]
            reg = frame[max(0, y0):y1, max(0, x0):x1]
            ol = None
            if reg.size:
                lum = float(np.median(reg.astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)))
                tl = float(np.dot(it.get("rgb", [255, 255, 255]), [0.299, 0.587, 0.114]))
                if (tl >= 128 and tl - lum < 70) or (tl < 128 and lum - tl < 70):
                    ol = {"width": 0.05, "rgb": [0, 0, 0] if tl >= 128 else [255, 255, 255], "auto": True}
            groups[g["id"]] = ol
        ol = groups[g["id"]]
        if ol:
            it["outline"] = dict(ol, width=max(2, int(round((it["box"][3] - it["box"][1]) * ol["width"]))))
        else:
            it["outline"] = None
        return
    x0, y0, x1, y1 = [int(v) for v in it["box"]]
    H, W = frame.shape[:2]
    pad = max(4, (y1 - y0) // 3)
    reg = frame[max(0, y0 - pad):min(H, y1 + pad), max(0, x0 - pad):min(W, x1 + pad)]
    if reg.size == 0:
        return
    lum = reg.astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
    tl = float(np.dot(it.get("rgb", [255, 255, 255]), [0.299, 0.587, 0.114]))
    bg_lo, bg_hi = float(np.percentile(lum, 10)), float(np.percentile(lum, 90))
    if tl >= 128:
        bad = tl - bg_hi < 70
    else:
        bad = bg_lo - tl < 70
    if bad and tl >= 128:
        # white words on a bright background: a soft dark halo, not a hard black outline (DfBga review: the
        # original's captions are plain white; a 7 % outline read as a different, harder caption style)
        it["shadow"] = {"blur": max(2.0, round((y1 - y0) * 0.09, 1)), "opacity": 0.95, "rgb": [0, 0, 0],
                        "auto": True}
    elif bad:
        it["outline"] = {"width": max(2, int(round((y1 - y0) * 0.07))), "rgb": [255, 255, 255], "auto": True}


def render(spec, out, base=None, crf=None, progress=None, info=None):
    from . import skills
    spec = skills.prepare(spec)          # pills left off are omitted; all-on is the same object
    base = base or os.path.dirname(os.path.abspath(out))
    tr.add_font_dir(os.path.join(base, "fonts"))
    au = spec.get("audio") or {}
    if au.get("swap") and au.get("snap_beats"):
        # cuts that were on the original song's beats move to the swapped song's beats (remake/beats.py)
        from . import beats
        song = au["swap"] if os.path.isabs(au["swap"]) else os.path.join(base, au["swap"])
        orig = au.get("original") and (au["original"] if os.path.isabs(au["original"]) else os.path.join(base, au["original"]))
        spec, rows = beats.snap(spec, song, float(au.get("offset", 0.0)), orig if orig and os.path.isfile(orig) else None)
        spec["audio"] = dict(au, snap_beats=False)
        if info is not None:
            info["beat_snap"] = rows
    W, H, n = spec["w"], spec["h"], spec["n_frames"]
    fps = spec["fps_num"] / spec["fps_den"]
    slots = spec["slots"]
    canvas = spec.get("canvas") if (spec.get("canvas") or {}).get("box") else None
    if canvas:
        src = {s["index"]: Boxed(s.get("fill"), W, H, fps, base, f"Slot {s.get('id', s['index'] + 1)}",
                                 s.get("speed"), canvas) for s in slots}
    else:
        src = {s["index"]: Source(s.get("fill"), W, H, fps, base, f"Slot {s.get('id', s['index'] + 1)}",
                                  s.get("speed")) for s in slots}
    if skills.enabled(spec, "color") and not (spec.get("grade") or {}).get("match_reel"):
        # the user's clip in each shot is pulled toward that shot's light and colour in the original
        want = None
        for s in slots:
            f = s.get("fill") or {}
            if not f.get("path") or _is_original_fill(f) or f.get("card") or s.get("kind") == "card" \
                    or (s.get("grade") or {}).get("match_original"):
                continue
            want = original_looks(spec, base) if want is None else want
            sx = src[s["index"]]
            if s["index"] in want:
                sx.set_look(shot_look(sx.src if isinstance(sx, Boxed) else sx, want[s["index"]], s["end"] - s["start"]))
    slot_at = [None] * n
    for s in slots:
        for f in range(s["start"], min(n, s["end"])):
            slot_at[f] = s
    last = slots[0]
    for f in range(n):          # frames no slot claims (inside a matte transition): the slot that follows
        if slot_at[f] is None:
            slot_at[f] = next((s for s in slots if s["start"] > f), last)
        last = slot_at[f]
    mattes = {}
    user_mattes = {}
    for t in spec.get("transitions", []):
        for f in range(t["start"], t["end"]):
            mattes[f] = t
    fx = {}
    for t in spec.get("fx", []) + [dict(fd, type="fade") for fd in spec.get("fades", [])]:
        if t["type"] == "cut":
            continue
        for f in range(t["start"], t["end"]):
            fx.setdefault(f, []).append(t)
    overlays = []
    for o in list(spec.get("overlays", [])) + list(spec.get("pip", [])):
        o = dict(o)
        fill = o.get("fill") or ({"path": o["path"], "in": o.get("in", 0)} if o.get("path") else None)
        if o.get("start") is not None and o.get("end") is not None and "frame0" not in o:
            o["frame0"], o["frame1"] = int(round(o["start"] * fps)), int(round(min(o["end"], n / fps) * fps))
        o["_src"] = None if o.get("hidden") else fill
        o["_label"] = o.get("label", "Overlay")
        overlays.append(o)
    ov_src = {}
    sprites = {}
    contrast_groups = {}                  # build-up block -> its one outline decision (_contrast)
    game_state = {}
    g_all = spec.get("grade") or {}
    exp = spec.get("export") or {}
    OW, OH = int(exp.get("width", W)), int(exp.get("height", H))
    au = spec.get("audio") or {}
    audio, aoff = None, float(au.get("offset", 0.0))
    if au.get("swap"):
        audio = au["swap"]
    elif au.get("use_original", True):
        audio = au.get("original") or au.get("source")
    if audio and not os.path.isabs(audio):
        audio = os.path.join(base, audio)
    wr = Writer(out, OW, OH, spec["fps_num"], spec["fps_den"], crf=crf or int(exp.get("crf", 12)),
                audio=audio, audio_offset=aoff)
    for t in range(n):
        s = slot_at[t]
        if t in mattes:
            T = mattes[t]
            A, B = slots[T["from_slot"]], slots[T["to_slot"]]
            fa = src[A["index"]].get(t - A["start"])
            fb = src[B["index"]].get(t - B["start"])
            m = _user_matte(T, t, fb, W, H, base, B, user_mattes, fa=fa, A=A)
            if m is None:
                m = _matte(T, t, W, H, base)
            if info is not None:
                info.setdefault("mattes", {})[t] = m          # what was drawn (the own-clips test checks it)
            m = m[..., None]
            frame = np.clip(fb.astype(np.float32) * m + fa.astype(np.float32) * (1 - m) + 0.5, 0, 255).astype(np.uint8)
            T.setdefault("_base", base)
            frame = _stroke(frame, T, t, W, H)
        else:
            frame = src[s["index"]].get(t - s["start"]).copy()
            if s.get("zoom") and not _is_original_fill(s.get("fill")):
                sb = src[s["index"]]
                if isinstance(sb, Boxed):         # zoom the footage inside its box, not the bars / caption
                    frame[sb.y0:sb.y1, sb.x0:sb.x1] = _zoom(frame[sb.y0:sb.y1, sb.x0:sb.x1].copy(), s["zoom"],
                                                            (t - s["start"]) / fps)
                else:
                    frame = _zoom(frame, s["zoom"], (t - s["start"]) / fps)
            if s.get("pan") and not s.get("pan_off") and not _is_original_fill(s.get("fill")) \
                    and not isinstance(src[s["index"]], Boxed):
                frame = _pan(frame, s["pan"], (t - s["start"]) / fps)
        if s.get("grade", {}).get("match_original") and s.get("look"):
            frame = match_look(frame, s["look"])
        elif g_all.get("match_reel") and g_all.get("reel_look") and not _is_original_fill(s.get("fill")):
            frame = reel_look(frame, g_all["reel_look"])
        for e in fx.get(t, []):
            if e["type"] == "whip" and e.get("shifts_xy"):
                c, sv = e["cut"], e["shifts_xy"]
                i = t - e["start"]
                if t < c:
                    ox, oy = sum(v[0] for v in sv[: i + 1]), sum(v[1] for v in sv[: i + 1])
                else:
                    ox, oy = -sum(v[0] for v in sv[i + 1:]), -sum(v[1] for v in sv[i + 1:])
                frame = _vec_blur(frame, ox * W, oy * H, sv[i][0] * W, sv[i][1] * H)
                continue
            if e["type"] == "whip":
                c, sh = e["cut"], e["shifts"]
                i = t - e["start"]
                if t < c:
                    off = sum(sh[: i + 1])
                else:
                    off = -sum(sh[i + 1:])
                if e.get("axis") == "y":
                    frame = np.ascontiguousarray(np.transpose(_shift_blur(np.ascontiguousarray(np.transpose(frame, (1, 0, 2))),
                                                                            off * H, sh[i] * H), (1, 0, 2)))
                else:
                    frame = _shift_blur(frame, off * W, sh[i] * W)
            elif e["type"] == "flash":
                frame = np.clip(frame.astype(np.float32) * 0.2 + 255 * 0.8, 0, 255).astype(np.uint8)
            elif e["type"] == "fade":
                i = t - e["start"]
                gn = e["gains"][i] if e.get("gains") else 1 - (i + 1) / (e["end"] - e["start"])
                col = np.array(e.get("color", [0, 0, 0]), np.float32)
                frame = np.clip(frame.astype(np.float32) * gn + col * (1 - gn) + 0.5, 0, 255).astype(np.uint8)
        for j, o in enumerate(overlays):
            if o["_src"] is None:
                continue
            spans = o.get("appear") or [[o.get("frame0", 0), o.get("frame1", n)]]
            off, shown = None, 0
            for a_, b_ in spans:
                if a_ <= t < b_:
                    off = shown + t - a_
                    break
                shown += b_ - a_
            if off is None:
                continue
            x, y, w, h, op = _box_at(o, t, W, H)
            if o.get("backdrop") is not None:    # a layout on a plain background (letterbox, framed collage)
                frame[:] = np.clip(frame * (1 - op) + np.array(o["backdrop"], np.float32) * op, 0, 255).astype(np.uint8)
            key = (j, w, h)
            if key not in ov_src:
                ov_src[key] = Source(o["_src"], w, h, fps, base, o["_label"], o.get("speed"))
            img = ov_src[key].get(off)
            r = o.get("radius", 0)
            rad = int(round(r * w)) if r < 1 else int(r)
            bw = o.get("border", 0)
            bw = int(round(bw * W)) if 0 < bw < 1 else int(bw)
            if bw:
                col = np.array(o.get("border_rgb", [255, 255, 255]), np.uint8)
                bimg = np.empty((h + 2 * bw, w + 2 * bw, 3), np.uint8)
                bimg[:] = col
                _blend_into(frame, bimg, x - bw, y - bw, _rounded(w + 2 * bw, h + 2 * bw, rad + bw if rad else 0) * op)
            am = _rounded(w, h, rad) * op
            if o.get("shape"):                   # a layout window that is not a box (tilted panes)
                from .layouts import shape_mask, visible
                show = visible(o, off)               # staggered panes: only the windows shown so far
                skey = ("shape", j, w, h, show)
                if skey not in ov_src:
                    ov_src[skey] = shape_mask(o, w, h, show)
                am = am * ov_src[skey]
            if ov_src[key].alpha is not None:
                am = am * ov_src[key].alpha
            _blend_into(frame, img, x, y, am)
            if o.get("kind") == "card" and not _is_original_fill(o.get("fill")):
                from . import cards                  # the user's words and photo on the rebuilt card
                cards.draw(frame, (x, y, w, h), o, base)
            if o.get("chrome") and not _is_original_fill(o.get("fill")):
                from . import social                 # the embedded post's app frame, drawn (not copied)
                social.draw_chrome(frame, (x, y, w, h), o["chrome"])
        if spec.get("effects"):
            from . import game
            game.draw(frame, t, spec["effects"], game_state, fps, base_is_original=_is_original_fill(s.get("fill")))
        for i, it in enumerate(spec.get("text", [])):
            if it.get("hidden") or not it.get("text") or not (it["start"] <= t < it["end"]):
                continue
            if it.get("auto_contrast") and "outline" not in it and "shadow" not in it:
                _contrast(it, frame, contrast_groups)
            key = (i, it["text"], it.get("size"), it.get("font"), tuple(it.get("rgb", [])), tuple(it["box"]),
                   it.get("lock_box", True), it.get("glyph"))
            if sprites.get(i, (None,))[0] != key:
                sprites[i] = (key, tr.sprite(it, base=base))
            spr, xy = sprites[i][1]
            a, dy, sc = _text_alpha(it, t, fps)
            rv = _reveal(it, t)
            if rv < 1:                                   # typewriter: only the letters typed so far
                spr = spr.copy()
                cols = np.nonzero(spr[..., 3].max(axis=0) > 0)[0]
                if len(cols):
                    spr[:, int(cols[0] + rv * (cols[-1] + 1 - cols[0])):, 3] = 0
            if a < 1 or dy or sc != 1:
                spr = spr.copy()
                if sc != 1:
                    h0, w0 = spr.shape[:2]
                    spr = cv2.resize(spr, (max(1, int(w0 * sc)), max(1, int(h0 * sc))))
                    cen = (it.get("animation") or {}).get("center")
                    if cen:                        # the whole line zooms about its centre, each word with it
                        cx_ = cen[0] + (xy[0] + w0 / 2 - cen[0]) * sc
                        cy_ = cen[1] + (xy[1] + h0 / 2 - cen[1]) * sc
                        xy = (int(round(cx_ - spr.shape[1] / 2)), int(round(cy_ - spr.shape[0] / 2)))
                    else:
                        xy = (xy[0] + (w0 - spr.shape[1]) // 2, xy[1] + (h0 - spr.shape[0]) // 2)
                spr[..., 3] *= a
                xy = (xy[0], xy[1] + dy)
            tr.composite(frame, spr, xy)
            cx = _cursor(it, t)
            if cx is not None:                           # the typing cursor: a white block just after the letters
                x0, y0, x1, y1 = [int(v) for v in it["box"]]
                wcur = max(2, int(0.45 * (y1 - y0)))
                cols = np.nonzero(spr[..., 3].max(axis=0) > 0.3)[0] if rv < 1 else []
                # after the typed edge (the user's line is not the original's width), else where it was measured
                X = int(xy[0] + cols[-1] + 0.15 * (y1 - y0)) if len(cols) else int(x0 + cx * (x1 - x0)) - wcur // 2
                frame[max(0, y0):max(0, y1), max(0, X):max(0, X + wcur)] = 255
        frame = grade(frame, g_all)
        if (OW, OH) != (W, H):
            frame = cover(frame, OW, OH)
        wr.write(frame)
        if progress and t % 24 == 0:
            progress(t / n)
    wr.close()
    return out
