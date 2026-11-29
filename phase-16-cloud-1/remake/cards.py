"""Graphic cards (ChatGPT round 2 on De_Aq: stat cards, a bar chart and a profile card were filled with the user's
photos, because every static layer was a "photo" slot).

A layer is a CARD when its picture is mostly one flat colour (>= 45 % of its pixels in one 16-level colour bin;
De_Aq's cards 69-86 %, its screenshot/photo layers 6-22 %). A card is rebuilt, not copied:
* base:   the card's own drawing (background, inner panels, coloured bars, dividers) with its words and photos
          painted out (`cards/cardNN.png` in the template: no original words, no original faces);
* lines:  each line of text (box, colour, height), drawn again with the user's words (`@card<n> = line 1 |
          line 2 | ...`, lines in reading order); a line without a word stays empty;
* photos: textured regions (an avatar, round or square) filled with the user's photo, cover-cropped.
The type is kept through the whole pipeline: the planner never puts a photo in a card, and the auto report's
`layer_types` check fails when a card layer renders like a photo.
"""
import os

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from . import textrender as tr

FLAT_SHARE = 0.45


def flat_share(img):
    q = (img[..., :3] // 16).reshape(-1, 3)
    _, cnt = np.unique(q, axis=0, return_counts=True)
    return float(cnt.max() / len(q))


def is_card(img):
    return flat_share(img) >= FLAT_SHARE


def analyze(img):
    """img: RGB uint8 of the layer. -> (base RGB, info dict with lines/photos in card fractions)."""
    h, w = img.shape[:2]
    f = img.astype(np.float32)
    q = (img // 16).reshape(-1, 3)
    vals, inv, cnt = np.unique(q, axis=0, return_inverse=True, return_counts=True)
    bg = f.reshape(-1, 3)[inv.ravel() == int(np.argmax(cnt))].mean(axis=0)
    # local background: what the card looks like without small marks (text) on it
    k = min(101, max(15, int(0.3 * min(w, h)) | 1))
    local = cv2.medianBlur(img, k).astype(np.float32)
    diff = np.abs(f - local).max(axis=2)
    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    # photos: big textured regions
    # photos: blocks with many colours (a photo has dozens per block; text on a flat card two or three plus
    # anti-aliasing), joined into regions
    B = max(8, int(0.03 * min(w, h)))
    gh, gw = h // B, w // B
    div = np.zeros((gh, gw), np.uint8)
    for by in range(gh):
        for bx in range(gw):
            blk = (img[by * B:(by + 1) * B, bx * B:(bx + 1) * B] // 20).reshape(-1, 3)
            div[by, bx] = len(np.unique(blk, axis=0)) >= 8
    # a photo is a solid patch of such blocks; a line of text is only one or two blocks tall
    tm = cv2.morphologyEx(div, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    tm = cv2.morphologyEx(tm, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(tm)
    photos, photo_mask = [], np.zeros((h, w), bool)
    for i in range(1, n):
        x, y, ww, hh, A = st[i] * np.array([B, B, B, B, B * B])
        if A >= 0.03 * w * h and ww >= 0.12 * w and hh >= 0.12 * h and 0.6 <= ww / max(1, hh) <= 1.7:
            fill = A / (ww * hh)
            photos.append({"box": [round(x / w, 4), round(y / h, 4), round(min(w, x + ww) / w, 4),
                                   round(min(h, y + hh) / h, 4)], "circle": bool(fill < 0.9)})
            photo_mask[y:y + hh, x:x + ww] = True
    # text: small high-contrast marks joined into lines
    sat = cv2.cvtColor(img, cv2.COLOR_RGB2HSV)[..., 1]
    marks = (diff > 40) & ~photo_mask
    mk = marks.astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(mk)
    keep = np.zeros((h, w), np.uint8)
    for i in range(1, n):
        x, y, ww, hh, A = st[i]
        if hh > 0.3 * h or hh < 3:
            continue
        reg = lab[y:y + hh, x:x + ww] == i
        if A / (ww * hh) > 0.8 and A > 60 and float(sat[y:y + hh, x:x + ww][reg].mean()) > 80:
            continue                                  # a coloured bar: part of the drawing
        keep[y:y + hh, x:x + ww][reg] = 1
    lines = []
    if keep.any():
        hs = [st[i, 3] for i in range(1, n) if 3 <= st[i, 3] <= 0.3 * h]
        hm = float(np.median(hs)) if hs else 10
        joined = cv2.dilate(keep, np.ones((max(1, int(hm * 0.3)), max(3, int(hm * 0.9))), np.uint8))
        n2, lab2, st2, _ = cv2.connectedComponentsWithStats(joined)
        for i in range(1, n2):
            x, y, ww, hh, A = st2[i]
            inner = keep[y:y + hh, x:x + ww].astype(bool) & (lab2[y:y + hh, x:x + ww] == i)
            if inner.sum() < 12:
                continue
            ys, xs = np.nonzero(inner)
            x0, x1, y0, y1 = x + xs.min(), x + xs.max() + 1, y + ys.min(), y + ys.max() + 1
            if x0 <= 0.02 * w or x1 >= 0.98 * w or y0 <= 0.02 * h or y1 >= 0.98 * h:
                continue                              # anti-aliased corners of the card / frame edge, not text
            rgb = np.median(img[y:y + hh, x:x + ww][inner], axis=0)
            lines.append({"box": [round(x0 / w, 4), round(y0 / h, 4), round(x1 / w, 4), round(y1 / h, 4)],
                          "rgb": [int(v) for v in rgb], "h": round((y1 - y0) / h, 4)})
    # not text: bits of a photo's edge
    lines = [L for L in lines if not any(L["box"][0] < p["box"][2] + 0.05 and L["box"][2] > p["box"][0] - 0.05 and
                                         L["box"][1] < p["box"][3] and L["box"][3] > p["box"][1] for p in photos)]
    # reading order: rows (lines whose vertical centres are within half a line height), then left to right
    lines.sort(key=lambda L: (L["box"][1] + L["box"][3]) / 2)
    rows = []
    for L in lines:
        c = (L["box"][1] + L["box"][3]) / 2
        if rows and abs(c - rows[-1][0]) < 0.5 * max(L["h"], rows[-1][1][0]["h"]):
            rows[-1][1].append(L)
        else:
            rows.append([c, [L]])
    lines = [L for _, r in rows for L in sorted(r, key=lambda q: q["box"][0])]
    # base: words and photos painted out
    paint = cv2.dilate(keep, np.ones((7, 7), np.uint8)).astype(np.float32)
    soft = cv2.GaussianBlur(paint, (0, 0), 1.5)[..., None]
    base = np.clip(img * (1 - soft) + local * soft, 0, 255).astype(np.uint8)   # the card's own colour there
    for p in photos:
        x0, y0, x1, y1 = [int(round(v * s)) for v, s in zip(p["box"], (w, h, w, h))]
        cv2.rectangle(base, (x0, y0), (x1, y1), [int(v) for v in local[(y0 + y1) // 2, max(0, x0 - 3)]], -1)
    info = {"bg": [int(v) for v in bg], "lines": lines, "photos": photos, "flat_share": round(flat_share(img), 3)}
    return base, info


def make(tpl, video, wd, log=None):
    """Find card layers among the template's static layers and build them (see module doc)."""
    from .frames import read_frames
    cands = [o for o in tpl.get("overlays", []) if o.get("kind") in ("photo",) and o.get("appear")]
    if not cands:
        return []
    want = {}
    for o in cands:
        a, b = o["appear"][0]
        want.setdefault((a + b) // 2, []).append(o)
    out = []
    os.makedirs(os.path.join(wd, "cards"), exist_ok=True)
    for k, f in enumerate(read_frames(video)):
        for o in want.get(k, []):
            kk = o["keys"][0]
            img = np.ascontiguousarray(f[kk["y"]:kk["y"] + kk["h"], kk["x"]:kk["x"] + kk["w"]])
            if img.size == 0 or not is_card(img):
                continue
            base, info = analyze(img)
            rel = os.path.join("cards", f"card{o['id']:02d}.png")
            Image.fromarray(base).save(os.path.join(wd, rel))
            info["base"] = rel
            o["kind"] = "card"
            o["card"] = info
            o["label"] = o.get("label", "").replace(": photo", ": card") + f", {len(info['lines'])} text lines" + \
                (f", {len(info['photos'])} photo" if info["photos"] else "")
            out.append(o)
            if log is not None:
                log.append(o["label"])
        if want and k > max(want):
            break
    return out


def _font(px):
    try:
        return ImageFont.truetype(tr.font_path("InterDisplay-SemiBold"), max(8, int(px)))
    except Exception:
        return ImageFont.truetype(tr.font_path(), max(8, int(px)))


def draw(frame, box, o, base_dir):
    """Card layer at box (x, y, w, h): base drawing, the user's photo in photo regions, the user's lines."""
    from .textrender import composite
    x, y, w, h = [int(v) for v in box]
    info = o.get("card") or {}
    for p in info.get("photos", []):
        ph = (o.get("card_photo") or {}).get("path")
        if not ph:
            continue
        pp = ph if os.path.isabs(ph) else os.path.join(base_dir, ph)
        try:
            im = ImageOps.exif_transpose(Image.open(pp)).convert("RGB")
        except Exception:
            continue
        x0, y0, x1, y1 = p["box"]
        pw, phh = max(2, int((x1 - x0) * w)), max(2, int((y1 - y0) * h))
        sc = max(pw / im.width, phh / im.height)
        im = im.resize((max(pw, int(im.width * sc)), max(phh, int(im.height * sc))), Image.LANCZOS)
        l, t = (im.width - pw) // 2, max(0, int((im.height - phh) * 0.3))
        a = np.asarray(im.crop((l, t, l + pw, t + phh)), np.float32)
        al = np.ones((phh, pw), np.float32)
        if p.get("circle"):
            yy, xx = np.mgrid[:phh, :pw]
            r = min(pw, phh) / 2
            al = np.clip(r - np.hypot(xx - pw / 2 + 0.5, yy - phh / 2 + 0.5), 0, 1)
        rgba = np.dstack([a, al])
        composite(frame, rgba, (x + int(x0 * w), y + int(y0 * h)))
    words = o.get("card_text") or []
    for L, txt in zip(info.get("lines", []), words):
        if not txt:
            continue
        x0, y0, x1, y1 = L["box"]
        lh = (y1 - y0) * h
        fnt = _font(lh * 1.25)
        tw = fnt.getlength(txt)
        im = Image.new("L", (int(tw) + 6, int(lh * 1.8) + 4), 0)
        ImageDraw.Draw(im).text((3, 0), txt, font=fnt, fill=255)
        a = np.asarray(im, np.float32) / 255
        ys = np.nonzero(a.max(axis=1) > 0.3)[0]
        if len(ys):
            a = a[ys.min():ys.max() + 1]
        maxw = (1 - x0) * w - 0.03 * w
        if a.shape[1] > maxw > 10:
            s = maxw / a.shape[1]
            a = cv2.resize(a, (int(a.shape[1] * s), max(1, int(a.shape[0] * s))), interpolation=cv2.INTER_AREA)
        rgba = np.zeros(a.shape + (4,), np.float32)
        rgba[..., :3] = L["rgb"]
        rgba[..., 3] = a
        cxl = (x0 + x1) / 2
        centred = abs(cxl * w - (x0 * w + a.shape[1] / 2)) > 0.08 * w and L.get("centred")
        px = x + (cxl * w - a.shape[1] / 2 if centred else x0 * w)
        composite(frame, rgba, (int(px), int(y + y1 * h - a.shape[0])))
    return frame
