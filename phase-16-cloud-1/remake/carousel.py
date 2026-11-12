"""Photo carousels (Instagram photo posts): copy the layout of each slide, fill it with the user's photos.

A carousel template (`kind: "carousel"`) is a list of slides at 1080x1440 (3:4):
  card       the slide's photo area (the rest is the background colour, e.g. black) and corner radius
  boxes      photo panels inside the card: stacked collages are found as seams, rows (or columns) where the
             picture changes abruptly across most of the width while the rows around them are smooth
  look       per box, the Lab mean/std of the original photo (the grade; applied to user photos at
             `grade_strength`)
  label      the slide's caption: bright text found by a top-hat mask, read by tesseract (kept only as
             `original_text`, never drawn), its box, colour, the closest serif font and a soft shadow
fill(): every box gets a user photo or a still from a user video (best moments, spaced apart), cropped
around its subject (faces), each image used once before any repeats; labels get the user's words.
export(): numbered 3:4 JPGs (01.jpg ...) and a contact sheet, original over yours.
"""
import glob
import json
import os
import re
import subprocess

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from . import textrender as tr

SW, SH = 1080, 1440
SERIFS = ["DejaVuSerif", "LiberationSerif-Regular", "Caladea-Regular", "FreeSerif"]   # soft regular serifs


def _load(path):
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    return np.asarray(im.resize((SW, SH), Image.LANCZOS))


def _card(a):
    """The non-background rectangle and corner radius."""
    bg = np.median(np.concatenate([a[:4].reshape(-1, 3), a[-4:].reshape(-1, 3)]), axis=0)
    diff = np.abs(a.astype(np.int16) - bg.astype(np.int16)).max(axis=2) > 18
    rows = np.nonzero(diff.mean(axis=1) > 0.5)[0]
    cols = np.nonzero(diff.mean(axis=0) > 0.5)[0]
    if not len(rows) or not len(cols):
        return [0, 0, SW, SH], 0, [int(v) for v in bg]
    y0, y1, x0, x1 = int(rows.min()), int(rows.max()) + 1, int(cols.min()), int(cols.max()) + 1
    if y0 < 3 and x0 < 3 and y1 > SH - 3 and x1 > SW - 3:
        return [0, 0, SW, SH], 0, [int(v) for v in bg]
    # radius: along the top row of the card, how far in the background reaches at the corner
    r = 0
    for k in range(0, 80):
        if diff[y0 + k, x0 + k // 3:x0 + k // 3 + 1].any():
            break
    for x in range(x0, x0 + 120):
        if diff[y0, x]:
            r = x - x0
            break
    return [x0, y0, x1, y1], int(r * 1.6), [int(v) for v in bg]


def _seams(a, card, axis=0):
    x0, y0, x1, y1 = card
    m = 30
    if axis == 0:
        sub = a[y0:y1, x0 + m:x1 - m].astype(np.float32)
    else:
        sub = a[y0 + m:y1 - m, x0:x1].astype(np.float32).transpose(1, 0, 2)
    d = np.abs(sub[1:] - sub[:-1]).mean(axis=2)
    dm = d.mean(axis=1)
    out = []
    for y in range(30, len(dm) - 30):
        loc = np.median(np.r_[dm[y - 25:y - 2], dm[y + 3:y + 26]])
        frac = (d[y] > max(12, 3 * loc)).mean()
        if dm[y] > 3 * loc + 5 and frac > 0.35 and dm[y] == dm[y - 5:y + 6].max():
            out.append(y + 1 + (y0 if axis == 0 else x0))
    return out


def _look(a, box):
    x0, y0, x1, y1 = box
    lab = cv2.cvtColor(np.ascontiguousarray(a[y0:y1, x0:x1]), cv2.COLOR_RGB2LAB).reshape(-1, 3).astype(np.float32)
    return {"mean": [round(float(v), 2) for v in lab.mean(0)], "std": [round(float(v), 2) for v in lab.std(0)]}


def _ocr_lines(a):
    """Whole-slide tesseract (sparse text) on the picture's fine detail (picture minus its blur, both
    polarities, two gains): dictionary words read with >= 80 confidence, grouped into lines."""
    from .captions import in_lexicon
    g = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY).astype(np.int16)
    bl = cv2.GaussianBlur(g.astype(np.uint8), (0, 0), 8).astype(np.int16)
    words = []
    env = dict(os.environ, OMP_THREAD_LIMIT="1")
    import tempfile
    for pol in (-1, 1):
        for gain in (4, 8):
            hp = np.clip((g - bl) * pol * gain, 0, 255).astype(np.uint8)
            with tempfile.TemporaryDirectory() as td:
                p = os.path.join(td, "s.png")
                Image.fromarray(255 - hp).save(p)
                out = subprocess.run(["tesseract", p, "-", "--psm", "11", "tsv"], capture_output=True, text=True,
                                     env=env).stdout
            for line in out.splitlines()[1:]:
                c = line.split("\t")
                if len(c) < 12 or float(c[10]) < 80:
                    continue
                w = c[11].strip("“”\"'")
                letters = re.sub(r"[^A-Za-z]", "", w)
                if len(letters) < 2 or not (in_lexicon(w) or w in (":)", ":-)")):
                    continue
                x, y, ww, hh = int(c[6]), int(c[7]), int(c[8]), int(c[9])
                if any(abs(x - o["x"]) < 10 and abs(y - o["y"]) < 10 for o in words):
                    continue
                words.append({"t": w, "x": x, "y": y, "w": ww, "h": hh, "conf": float(c[10]), "pol": pol})
    words.sort(key=lambda o: o["x"])
    lines = []
    for o in words:
        for L in lines:
            last = L[-1]
            if abs((o["y"] + o["h"] / 2) - (last["y"] + last["h"] / 2)) < 0.6 * max(o["h"], last["h"]) and \
                    0 <= o["x"] - (last["x"] + last["w"]) < 2.5 * max(o["h"], last["h"]):
                L.append(o)
                break
        else:
            lines.append([o])
    return lines


def _label(a, boxes):
    """The caption: the best line read by whole-slide OCR on the fine detail; else the best line of bright
    small text (top-hat)."""
    lines = _ocr_lines(a)
    alt = _label_tophat(a, boxes)
    sc = lambda it: it["conf"] * len(re.sub(r"[^A-Za-z]", "", it["original_text"])) if it else -1  # noqa: E731
    first = None
    if lines:
        L = max(lines, key=lambda L: sum(o["conf"] * len(o["t"]) for o in L))
        txt = " ".join(o["t"] for o in L)
        x0, y0 = min(o["x"] for o in L), min(o["y"] for o in L)
        x1, y1 = max(o["x"] + o["w"] for o in L), max(o["y"] + o["h"] for o in L)
        crop = a[y0:y1, x0:x1]
        g = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY).astype(np.int16)
        bl = cv2.GaussianBlur(cv2.cvtColor(a, cv2.COLOR_RGB2GRAY), (0, 0), 8)[y0:y1, x0:x1].astype(np.int16)
        # the polarity the words were read in: hp = (g - blur) * pol, saved inverted -> pol -1 = dark text
        dark = sum(o["pol"] == -1 for o in L) > len(L) / 2
        b = (g - bl) < -12 if dark else (g - bl) > 12
        rgb = [int(v) for v in np.median(crop[b], axis=0)] if b.any() else [255, 255, 255]
        conf = float(np.mean([o["conf"] for o in L]))
        first = _label_item(txt, conf, [x0, y0, x1, y1], b, rgb, boxes)
        if dark:
            first["shadow"] = None
    return max([x for x in (first, alt) if x], key=sc, default=None)


def _label_item(txt, conf, box, b, rgb, boxes):
    font = _pick_font(re.sub(r"[^\x20-\x7e]", "", txt) or txt, b)
    x0, y0, x1, y1 = box
    cx = (x0 + x1) / 2
    align = "center" if abs(cx - SW / 2) < 0.04 * SW else ("left" if cx < SW / 2 else "right")
    in_box = next((i for i, bx in enumerate(boxes) if bx[1] <= (y0 + y1) / 2 < bx[3]), 0)
    return {"original_text": txt, "text": "", "conf": round(conf, 1), "box": [int(v) for v in box], "rgb": rgb,
            "font": font, "align": align, "panel": in_box, "shadow": {"blur": 4, "opacity": 0.35, "dx": 0, "dy": 1}}


def _label_tophat(a, boxes):
    g = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
    th = cv2.morphologyEx(g, cv2.MORPH_TOPHAT, np.ones((31, 31), np.uint8))
    m = ((th > 25) & (a.min(axis=2) > 140)).astype(np.uint8)
    n, lab, st, cen = cv2.connectedComponentsWithStats(m)
    comps = [(st[i, 0], st[i, 1], st[i, 2], st[i, 3]) for i in range(1, n) if 8 <= st[i, 3] <= 70 and st[i, 2] <= 70
             and st[i, 4] >= 12]
    comps.sort(key=lambda c: c[0])                       # left to right; a letter joins the line it continues
    lines = []
    for c in comps:
        cy = c[1] + c[3] / 2
        for L in lines:
            if abs(L["cy"] - cy) < 0.6 * max(c[3], L["h"]) and -5 <= c[0] - L["x1"] < 1.6 * max(c[3], L["h"]):
                L["x1"] = max(L["x1"], c[0] + c[2])
                L["y0"], L["y1"] = min(L["y0"], c[1]), max(L["y1"], c[1] + c[3])
                L["n"] += 1
                L["h"] = max(L["h"], c[3])
                break
        else:
            lines.append({"x0": c[0], "x1": c[0] + c[2], "y0": c[1], "y1": c[1] + c[3], "cy": cy, "n": 1, "h": c[3]})
    best = None
    from .text import ocr_crop
    for L in sorted(lines, key=lambda L: -L["n"])[:12]:
        if L["n"] < 2 or L["x1"] - L["x0"] > 0.8 * SW:
            continue
        pad = 6
        x0, y0, x1, y1 = max(0, L["x0"] - pad), max(0, L["y0"] - pad), min(SW, L["x1"] + pad), min(SH, L["y1"] + pad)
        crop = a[y0:y1, x0:x1]
        b = (cv2.morphologyEx(cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY), cv2.MORPH_TOPHAT, np.ones((31, 31), np.uint8)) > 25) \
            & (crop.min(axis=2) > 140)
        txt, conf = ocr_crop(b, psm=7)
        txt = txt.strip()
        letters = re.sub(r"[^A-Za-z]", "", txt)
        if len(letters) < 3 or conf < 55:
            continue
        sc = conf * len(letters)
        if best is None or sc > best[0]:
            best = (sc, txt, conf, [L["x0"], L["y0"], L["x1"], L["y1"]], b, crop)
    if not best:
        return None
    _, txt, conf, box, b, crop = best
    rgb = [int(v) for v in np.median(crop[b], axis=0)] if b.any() else [255, 255, 255]
    return _label_item(txt, conf, box, b, rgb, boxes)


def _pick_font(txt, mask):
    ys, xs = np.nonzero(mask)
    if not len(ys):
        return SERIFS[0]
    m = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    best = (-1, SERIFS[0])
    from .text import glyph_iou
    for f in SERIFS:
        try:
            tr.font_path(f)
        except FileNotFoundError:
            continue
        best = max(best, (glyph_iou(txt, m, font=f), f))
    return best[1]


def analyze(folder, out_dir, name=None):
    files = sorted(f for f in glob.glob(os.path.join(folder, "*")) if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp")))
    os.makedirs(os.path.join(out_dir, "thumbs"), exist_ok=True)
    slides = []
    for i, p in enumerate(files):
        a = _load(p)
        card, radius, bg = _card(a)
        ys = _seams(a, card, 0)
        xs = _seams(a, card, 1)
        yb = [card[1]] + ys + [card[3]]
        xb = [card[0]] + xs + [card[2]]
        boxes = [[xb[j], yb[k], xb[j + 1], yb[k + 1]] for k in range(len(yb) - 1) for j in range(len(xb) - 1)]
        lab = _label(a, boxes)
        th = f"thumbs/slide{i + 1:02d}.jpg"
        Image.fromarray(a).resize((270, 360)).save(os.path.join(out_dir, th), quality=85)
        slides.append({"id": i + 1, "source": os.path.basename(p), "card": card, "radius": radius, "bg": bg,
                       "boxes": [{"box": b, "look": _look(a, b), "fill": None} for b in boxes],
                       "layout": "single" if len(boxes) == 1 else f"{len(boxes)} stacked" if not xs else f"{len(boxes)} grid",
                       "label": lab, "thumb": th})
    # one carousel, one card: the median inset and corner radius (a dark photo edge can look like background)
    cards = np.array([s_["card"] for s_ in slides])
    med = [int(v) for v in np.median(cards, axis=0)]
    rad = int(np.median([s_["radius"] for s_ in slides]))
    for s_ in slides:
        if any(abs(a_ - b_) > 6 for a_, b_ in zip(s_["card"], med)):
            old = s_["card"]
            s_["card"], s_["radius"] = med, rad
            for b in s_["boxes"]:          # outer panel edges follow the card
                bx = b["box"]
                if bx[0] == old[0]: bx[0] = med[0]
                if bx[1] == old[1]: bx[1] = med[1]
                if bx[2] == old[2]: bx[2] = med[2]
                if bx[3] == old[3]: bx[3] = med[3]
        else:
            s_["radius"] = rad
    # one carousel, one label design: the font most slides matched
    from collections import Counter
    fonts_ = Counter(s["label"]["font"] for s in slides if s.get("label"))
    if fonts_:
        main = fonts_.most_common(1)[0][0]
        for s in slides:
            if s.get("label"):
                s["label"]["font"] = main
    cid = os.path.basename(os.path.normpath(out_dir))
    tpl = {"kind": "carousel", "id": cid, "name": name or f"{cid.replace('carousel_', '')} Carousel Template",
           "w": SW, "h": SH, "reference_dir": os.path.relpath(folder, out_dir), "slides": slides,
           "grade_strength": 0.6, "export": {"quality": 92}}
    fonts = sorted({s["label"]["font"] for s in slides if s.get("label")})
    fd = os.path.join(out_dir, "fonts")
    os.makedirs(fd, exist_ok=True)
    import shutil
    for f in fonts:
        src = tr.font_path(f)
        shutil.copyfile(src, os.path.join(fd, os.path.basename(src)))
    with open(os.path.join(out_dir, "template.json"), "w") as f:
        json.dump(tpl, f, indent=1)
    return tpl


# ----------------------------------------------------------------------------------------------------- fill
def _stills(media, k_per_video=4):
    """Best moments of each video, >= 3 s apart -> (path, t, sample) candidates. A still is a photo someone
    would post: sharper and steadier than the clip's middle (no motion blur), bright enough, and showing
    someone or something (a face / a person, or a calm wide view), not a hand close-up mid-move."""
    out = []
    for m in media:
        if m["kind"] != "video":
            continue
        sm = m["samples"]
        if not sm:
            continue
        med_sh = float(np.median([x["sharp"] for x in sm]))
        med_mo = float(np.median([x["motion"] for x in sm]))

        def post(x):
            v = x.get("still", x["score"])
            v += 0.15 if x.get("face") else 0
            v += 0.1 if x.get("people", 0) >= 1 else 0
            v -= 0.25 if x["sharp"] < med_sh else 0
            v -= 0.2 if x["motion"] > med_mo * 1.5 + 0.01 else 0
            return v
        s = sorted([x for x in sm if post(x) >= 0.5], key=lambda x: -post(x))
        took = []
        for x in s:
            if all(abs(x["t"] - t) >= 3 for t in took):
                took.append(x["t"])
                out.append({"kind": "still", "path": m["path"], "t": x["t"], "w": m["w"], "h": m["h"],
                            "samples": [x], "quality": post(x) * 0.85})
            if len(took) >= k_per_video:
                break
    return out


def fill(tpl, media):
    from .auto import crop_for
    from .skills import enabled
    photos = [dict(m, kind="photo") for m in media if m["kind"] == "photo"]
    stills = _stills(media) if enabled(tpl, "photo_video") else []
    pool = sorted(photos, key=lambda m: -m["quality"]) + sorted(stills, key=lambda m: -m["quality"])
    if not pool and not enabled(tpl, "photo_video"):
        raise RuntimeError("Photo and video mix is off, and there are no photos to fill this carousel")
    uses = {}
    decisions = []
    for s in tpl["slides"]:
        for bi, b in enumerate(s["boxes"]):
            if b.get("fill"):
                continue
            x0, y0, x1, y1 = b["box"]
            asp = (x1 - x0) / max(1, y1 - y0)

            def key(m):
                sa = m["w"] / m["h"]
                fit = 1 - min(1.0, abs(np.log(sa / asp)) / 1.5)
                # full-bleed slides favour photos with a person in them (the hero shots)
                face = 0.15 if m["samples"][0].get("face") and len(s["boxes"]) == 1 else 0
                hero = 0.2 if len(s["boxes"]) == 1 and m["kind"] == "photo" else 0   # full-bleed: a real photo
                return m["quality"] + 0.3 * fit + face + hero - 0.6 * uses.get((m["path"], m.get("t")), 0) \
                    - (0.7 if m["kind"] == "photo" else 0.3) * uses.get(m["path"], 0)
            m = max(pool, key=key)
            uses[(m["path"], m.get("t"))] = uses.get((m["path"], m.get("t")), 0) + 1
            uses[m["path"]] = uses.get(m["path"], 0) + 1
            c = crop_for(dict(m, kind="photo"), 0, 0, asp)
            b["fill"] = {"path": m["path"], "t": m.get("t"), "crop": c, "auto": True}
            decisions.append(f"slide {s['id']} panel {bi + 1} ({x1 - x0}x{y1 - y0}): {os.path.basename(m['path'])}"
                             + (f" still at {m['t']:.2f} s" if m.get("t") is not None else ""))
    return decisions


def apply_words(tpl, words_lines):
    """One label per slide, in order (a line each); '#n = text' sets slide n."""
    items, seq = {}, []
    for line in words_lines:
        mm = re.match(r"^\s*#(\d+)\s*=\s*(.*)$", line)
        if mm:
            items[int(mm.group(1))] = mm.group(2).strip()
        elif line.strip() and not line.strip().startswith("//"):
            seq.append(line.strip())
    k = 0
    for s in tpl["slides"]:
        if not s.get("label"):
            continue
        if s["id"] in items:
            s["label"]["text"] = items[s["id"]]
        elif k < len(seq):
            s["label"]["text"] = seq[k]
            k += 1
        else:
            s["label"]["text"] = ""
        s["label"]["user"] = bool(s["label"]["text"])


# ----------------------------------------------------------------------------------------------------- render
def _image(fill, base):
    p = fill["path"] if os.path.isabs(fill["path"]) else os.path.join(base, fill["path"])
    if fill.get("t") is not None:
        raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{fill['t']:.3f}", "-i", p, "-frames:v", "1",
                              "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True).stdout
        from io import BytesIO
        return np.asarray(Image.open(BytesIO(raw)).convert("RGB"))
    return np.asarray(ImageOps.exif_transpose(Image.open(p)).convert("RGB"))


def render_slide(s, base, strength=0.6, original=None):
    from .render import cover, match_look
    out = np.zeros((SH, SW, 3), np.uint8)
    out[:] = s["bg"]
    card = np.zeros((SH, SW, 3), np.uint8)
    if original is not None and s.get("label"):
        # the test remake: the original's own panels with its label painted out (it is drawn again below)
        x0, y0, x1, y1 = s["label"]["box"]
        g = cv2.cvtColor(original, cv2.COLOR_RGB2GRAY)
        detail = np.abs(g.astype(np.int16) - cv2.GaussianBlur(g, (0, 0), 8).astype(np.int16))
        mk = np.zeros((SH, SW), np.uint8)
        mk[max(0, y0 - 8):y1 + 8, max(0, x0 - 8):x1 + 8] = 1
        mk &= (detail > 10).astype(np.uint8)
        mk = cv2.dilate(mk, np.ones((7, 7), np.uint8))
        original = cv2.inpaint(np.ascontiguousarray(original), mk, 5, cv2.INPAINT_TELEA)
    for b in s["boxes"]:
        x0, y0, x1, y1 = b["box"]
        if original is not None:
            img = original[y0:y1, x0:x1]
        elif b.get("fill"):
            src = _image(b["fill"], base)
            img = cover(src, x1 - x0, y1 - y0, b["fill"].get("crop"))
            if strength > 0 and b.get("look"):
                g = match_look(img, b["look"]).astype(np.float32)
                img = np.clip(img.astype(np.float32) * (1 - strength) + g * strength, 0, 255).astype(np.uint8)
        else:
            from .render import placeholder
            img = placeholder(x1 - x0, y1 - y0, f"slide {s['id']}")
        card[y0:y1, x0:x1] = img
    x0, y0, x1, y1 = s["card"]
    from .render import _rounded
    m = np.zeros((SH, SW), np.float32)
    m[y0:y1, x0:x1] = _rounded(x1 - x0, y1 - y0, s.get("radius", 0))
    out = (card * m[..., None] + out * (1 - m[..., None])).astype(np.uint8)
    lab = s.get("label")
    text = (lab or {}).get("original_text" if original is not None else "text")
    if lab and text:
        it = {"text": text, "box": lab["box"], "rgb": lab["rgb"], "font": lab["font"], "shadow": lab.get("shadow")}
        if original is None or True:
            size, track = tr.fit(lab["original_text"] or text, lab["box"][2] - lab["box"][0], lab["box"][3] - lab["box"][1],
                                 lab["font"])
            ink = tr.draw_ink(text, size, max(-0.05, min(0.1, track)), lab["font"])
            bx0, by0, bx1, by1 = lab["box"]
            w = ink.width
            if lab.get("align") == "center":
                nx = (bx0 + bx1) / 2 - w / 2
            elif lab.get("align") == "right":
                nx = bx1 - w
            else:
                nx = bx0
            nx = max(0.03 * SW, min(SW - w - 0.03 * SW, nx))
            it["box"] = [int(nx), by0, int(nx + w), by0 + ink.height]
        spr, xy = tr.sprite(it)
        tr.composite(out, spr, xy)
    return out


def export(tpl, base, out_dir, original=False):
    os.makedirs(out_dir, exist_ok=True)
    paths = []
    for s in tpl["slides"]:
        orig = _load(os.path.join(base, tpl["reference_dir"], s["source"])) if original else None
        a = render_slide(s, base, tpl.get("grade_strength", 0.6), original=orig)
        p = os.path.join(out_dir, f"{s['id']:02d}.jpg")
        Image.fromarray(a).save(p, quality=tpl.get("export", {}).get("quality", 92))
        paths.append(p)
    return paths


def ready_to_post(tpl, paths, out_dir, max_mb=8.0):
    """The post itself: `post/01.jpg ...` in posting order (sRGB baseline JPEG, 1080x1440 = 3:4, no metadata,
    each under 8 MB, Instagram's limit for a photo), `caption.txt` with the slide labels as a starting caption,
    and a check that all of that holds."""
    import shutil
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    os.makedirs(out_dir)
    out, ok = [], True
    for i, p in enumerate(paths):
        im = Image.open(p).convert("RGB")
        q = os.path.join(out_dir, f"{i + 1:02d}.jpg")
        im.save(q, quality=95, optimize=True, subsampling=0)
        good = im.size == (SW, SH) and os.path.getsize(q) < max_mb * 1e6
        ok &= good
        out.append({"file": os.path.basename(q), "mb": round(os.path.getsize(q) / 1e6, 2), "ok": good})
    labels = [s["label"]["text"] for s in tpl["slides"] if s.get("label") and s["label"].get("text")]
    with open(os.path.join(out_dir, "caption.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(labels) + "\n")
    with open(os.path.join(out_dir, "README.txt"), "w", encoding="utf-8") as f:
        f.write(f"{len(out)} slides, post them in this order (01 first). 1080x1440 (3:4) JPEGs.\n"
                "caption.txt: the slide labels, as a starting caption.\n")
    return {"dir": os.path.basename(out_dir), "slides": out, "ok": bool(ok and len(out) == len(tpl["slides"]))}


def contact(tpl, base, paths, out_jpg, tw=180):
    th = int(tw * SH / SW)
    n = len(paths)
    sheet = Image.new("RGB", (n * tw, 2 * th + 44), (18, 18, 22))
    d = ImageDraw.Draw(sheet)
    for i, (s, p) in enumerate(zip(tpl["slides"], paths)):
        o = Image.open(os.path.join(base, tpl["reference_dir"], s["source"])).convert("RGB").resize((tw, th))
        sheet.paste(o, (i * tw, 22))
        sheet.paste(Image.open(p).resize((tw, th)), (i * tw, th + 44))
        d.text((i * tw + 4, 4), f"original {s['id']}", fill=(220, 220, 230))
        d.text((i * tw + 4, th + 26), f"yours {s['id']}", fill=(220, 220, 230))
    sheet.save(out_jpg, quality=88)
    return out_jpg


# ----------------------------------------------------------------------------------------------------- check
def regress(tpl, base, work):
    """Re-make each slide from its own original panels + the original label, then check: the layout found again
    on the remake (same seams / boxes), the label in the same place, SSIM per slide."""
    paths = export(tpl, base, work, original=True)
    rows, ok = [], True
    for s, p in zip(tpl["slides"], paths):
        a = _load(p)
        o = _load(os.path.join(base, tpl["reference_dir"], s["source"]))
        card, _, _ = _card(a)
        ys = _seams(a, card, 0)
        want = sorted({b["box"][1] for b in s["boxes"]} - {s["card"][1]})
        lay = len(ys) == len(want) and all(abs(a_ - b_) <= 2 for a_, b_ in zip(ys, want))
        g1 = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY).astype(np.float32)
        g2 = cv2.cvtColor(o, cv2.COLOR_RGB2GRAY).astype(np.float32)
        ssim = _ssim(g1, g2)
        lab_ok = True
        if s.get("label"):
            got = _label(a, [b["box"] for b in s["boxes"]])
            lab_ok = bool(got) and abs((got["box"][1] + got["box"][3]) / 2 - (s["label"]["box"][1] + s["label"]["box"][3]) / 2) < 20
        r = {"slide": s["id"], "layout": lay, "seams": ys, "want": want, "ssim": round(ssim, 4), "label": lab_ok,
             "pass": lay and ssim >= 0.9 and lab_ok}
        ok &= r["pass"]
        rows.append(r)
    return {"slides": rows, "pass": ok}


def _ssim(a, b):
    C1, C2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    mu1, mu2 = cv2.GaussianBlur(a, (11, 11), 1.5), cv2.GaussianBlur(b, (11, 11), 1.5)
    s1 = cv2.GaussianBlur(a * a, (11, 11), 1.5) - mu1 ** 2
    s2 = cv2.GaussianBlur(b * b, (11, 11), 1.5) - mu2 ** 2
    s12 = cv2.GaussianBlur(a * b, (11, 11), 1.5) - mu1 * mu2
    m = ((2 * mu1 * mu2 + C1) * (2 * s12 + C2)) / ((mu1 ** 2 + mu2 ** 2 + C1) * (s1 + s2 + C2))
    return float(m.mean())


def normalize_labels(tpl):
    """One label style per carousel: a label box much taller than the others (a misread that took in a
    neighbouring mark, e.g. slide 15) is cut back to the median height on its own baseline."""
    hs = [s["label"]["box"][3] - s["label"]["box"][1] for s in tpl["slides"] if s.get("label") and s["label"].get("box")]
    if len(hs) < 3:
        return
    med = float(np.median(hs))
    for s in tpl["slides"]:
        L = s.get("label")
        if L and L.get("box") and L["box"][3] - L["box"][1] > 1.3 * med:
            x0, y0, x1, y1 = L["box"]
            L["box"] = [x0, int(round(y1 - med)), x1, y1]


def auto(tpl_dir, clips, out_dir, words=None, log=print, keep=None):
    """Zero-touch: fill every panel from the clips folder (photos + video stills), the user's labels, export
    numbered JPGs + a contact sheet + report."""
    from . import media as md
    tpl = json.load(open(os.path.join(tpl_dir, "template.json")))
    from .skills import enabled
    if not enabled(tpl, "carousel"):
        raise RuntimeError("Photo carousel is turned off under Editing Skills")
    tr.add_font_dir(os.path.join(tpl_dir, "fonts"))
    for s in tpl["slides"]:
        for i, b in enumerate(s["boxes"]):
            b["fill"] = (keep or {}).get((s["id"], i))       # panels the user filled by hand stay
        if s.get("label"):
            s["label"]["text"] = ""
    normalize_labels(tpl)
    media = md.scan(clips, cache_dir=os.path.join(out_dir, ".cache"))
    dec = fill(tpl, media)
    wpath = words or next((os.path.join(clips, n) for n in ("words.txt", "labels.txt") if os.path.isfile(os.path.join(clips, n))), None)
    if wpath:
        apply_words(tpl, open(wpath, encoding="utf-8").read().splitlines())
        dec.append(f"labels from {os.path.basename(wpath)}")
    else:
        dec.append("labels: none given, slides have no text (add a words.txt)")
    paths = export(tpl, tpl_dir, os.path.join(out_dir, "slides"))
    post = ready_to_post(tpl, paths, os.path.join(out_dir, "post"))
    sheet = contact(tpl, tpl_dir, paths, os.path.join(out_dir, "contact.jpg"))
    rep = {"template": tpl["name"], "slides": [os.path.relpath(p, out_dir) for p in paths], "contact": "contact.jpg",
           "decisions": dec,
           "checks": {"all_panels_filled": all(b.get("fill") for s in tpl["slides"] for b in s["boxes"]),
                      # every drawn label is the user's (typed or from their words file), never left over
                      "no_original_words": all(not s.get("label") or not s["label"].get("text") or s["label"].get("user")
                                               for s in tpl["slides"]),
                      "3x4": all(Image.open(p).size == (SW, SH) for p in paths),
                      "ready_to_post": post["ok"]}}
    rep["post"] = post
    from . import allvideos
    allvideos.publish_slides(tpl["id"].replace("carousel_", ""), paths, "auto")
    ix = allvideos._load()
    rep["checks"]["in_all_videos"] = all(any(v["sha"] == allvideos._sha(p) for v in ix.values()) for p in paths)
    rep["checks"]["pass"] = all(rep["checks"].values())
    with open(os.path.join(out_dir, "report.json"), "w") as f:
        json.dump(rep, f, indent=1)
    with open(os.path.join(out_dir, "report.md"), "w") as f:
        f.write(f"# Auto carousel: {tpl['name']}\n\n" + "\n".join(f"- {d}" for d in dec) + "\n\n## Checks\n\n" +
                "\n".join(f"- {k}: {'PASS' if v else 'FAIL'}" for k, v in rep["checks"].items() if k != "pass") + "\n")
    return rep
