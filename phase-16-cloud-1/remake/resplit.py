"""Second pass over a caption track: split words the segmenter merged, restore words it threw away.

* split: inside one caption word's span, the caption band's white mask may still change all at once
  (one word replaced by the next of a similar width: "more" -> "sales"). Where it changes (half the pixels
  differ) and then holds, the item is cut; each part is read again (`captions._read_many`, glyph-checked
  dictionary readings) and keeps the item's style. Parts that cannot be read leave the item as it was.
* restore: a rejected candidate in the caption band, read with high confidence as a dictionary word, while
  no caption word is on screen, is put back.
"""
import re

import numpy as np

from . import captions as cp
from .frames import read_frames


def _region(it, W):
    x0, y0, x1, y1 = it["box"]
    w = x1 - x0
    pad = max(6, (y1 - y0) // 5)
    return int(max(0, x0 - 0.6 * w)), int(max(0, y0 - pad)), int(min(W, x1 + 0.6 * w)), int(y1 + pad)


def split_captions(tpl, video, min_len=6, log=None):
    items = tpl.get("text") or []
    W = tpl["w"]
    cand = [i for i, it in enumerate(items) if it.get("track") == "caption" and it["end"] - it["start"] >= min_len]
    if not cand:
        return []
    want = {}
    for i in cand:
        for k in range(items[i]["start"] - 1, items[i]["end"]):
            want.setdefault(k, []).append(i)
    crops = {i: {} for i in cand}
    last = max(want)
    for k, f in enumerate(read_frames(video)):
        for i in want.get(k, []):
            r = _region(items[i], W)
            crops[i][k] = (r, f[r[1]:r[3], r[0]:r[2]].copy())
        if k >= last:
            break
    new_items, done = [], []
    for i in cand:
        it = items[i]
        s, e = it["start"], it["end"]
        # plain bright pixels on the word's own rows: a white shirt below the line stays out of the region
        masks = {k: c[1].min(axis=2) > 205 for k, c in crops[i].items()}
        ch = {}
        for k in range(s + 1, e):
            a, b = masks.get(k - 1), masks.get(k)
            if a is None or b is None:
                continue
            ch[k] = (a ^ b).sum() / max(1, (a | b).sum())
        cuts = [k for k in range(s + 2, e - 1) if ch.get(k, 0) > 0.4 and ch.get(k + 1, 1) < 0.15
                and ch.get(k - 1, 1) < 0.2]
        if not cuts:
            continue
        bounds = [s] + cuts + [e]
        parts = []
        for a, b in zip(bounds[:-1], bounds[1:]):
            if b - a < 2:
                parts = []
                break
            ks = [k for k in range(a + min(1, b - a - 1), b) if k in masks][:3]
            before = masks.get(a - 1)
            bins, box = [], None
            for k in ks:
                m = masks[k]
                (rx0, ry0, _, _), _c = crops[i][k]
                import scipy.ndimage as ndi
                lab, n = ndi.label(m)
                if not n:
                    continue
                new = m & ~before if before is not None else m
                touch = np.unique(lab[new])
                keep = np.isin(lab, touch[touch > 0]) if len(touch) > 1 else m
                # the word: components on the caption line (the biggest row band)
                ys, xs = np.nonzero(keep)
                if len(ys) < 30:
                    continue
                cy = np.median(ys)
                hh = it["box"][3] - it["box"][1]
                keep &= (np.abs(np.arange(m.shape[0]) - cy) < 0.9 * hh)[:, None]
                ys, xs = np.nonzero(keep)
                if len(ys) < 30:
                    continue
                bx = [int(xs.min()), int(ys.min()), int(xs.max() + 1), int(ys.max() + 1)]
                bins.append(keep[bx[1]:bx[3], bx[0]:bx[2]])
                if box is None:      # the caption line's rows; the new word's own width
                    box = [bx[0] + rx0, it["box"][1], bx[2] + rx0, it["box"][3]]
            if not bins or box is None:
                parts = []
                break
            txt, conf, giou = cp._read_many(bins)
            w = re.sub(r"[^A-Za-z0-9']", "", txt)
            # the cut itself is the evidence that a new word is there: a confident dictionary reading
            # is enough (the plain-bright mask carries outline/shadow fringes, so glyph IoU runs low)
            if not w or not cp.in_lexicon(w) or not (conf >= 80 or (conf >= 50 and giou >= 0.5)):
                parts = []
                break
            parts.append((a, b, txt.strip(), conf, giou, box))
        if len(parts) < 2:
            continue
        for a, b, txt, conf, giou, box in parts:
            n = {k: v for k, v in it.items() if not k.startswith("glyph") and k not in
                 ("original_text", "original_box", "original_style", "orig_fit", "size", "tracking")}
            box = _natural_box(txt, box, n.get("font_fallback") if n.get("font") == "original" else n.get("font"))
            n.update(start=a, end=b, text=txt, conf=conf, glyph_iou=giou, box=box, split_from=it["text"])
            if n.get("font") == "original":
                n["font"] = it.get("font_fallback") or "InterDisplay-Black"
            new_items.append(n)
        done.append(i)
        if log:
            log(f"split '{it['text']}' {s}-{e} -> " + ", ".join(f"'{p[2]}' {p[0]}-{p[1]}" for p in parts))
    keep = [it for j, it in enumerate(items) if j not in set(done)]
    tpl["text"] = sorted(keep + new_items, key=lambda x: (x["start"], x["box"][1], x["box"][0]))
    return new_items


def restore(tpl, min_conf=85, log=None):
    """Rejected caption-band candidates read confidently as dictionary words while no caption is shown."""
    caps = [t for t in tpl.get("text", []) if t.get("track") == "caption"]
    if len(caps) < 8:
        return []
    y0 = np.percentile([c["box"][1] for c in caps], 10)
    y1 = np.percentile([c["box"][3] for c in caps], 90)
    cx = np.median([(c["box"][0] + c["box"][2]) / 2 for c in caps])
    back = []
    for r in list(tpl.get("text_rejected", [])):
        t = re.sub(r"[^A-Za-z0-9']", "", r.get("text", ""))
        x0, ry0, x1, ry1 = r["box"]
        mid = (ry0 + ry1) / 2
        hc = np.median([c["box"][3] - c["box"][1] for c in caps])
        if len(t) < 3 or not t.isalpha() or " " in r.get("text", "").strip() or not cp.in_lexicon(t) \
                or r.get("conf", 0) < min_conf or not (y0 - 20 <= mid <= y1 + 20) \
                or abs((x0 + x1) / 2 - cx) > 0.12 * tpl["w"] or not 2 <= r["end"] - r["start"] <= 20 \
                or not 0.7 * hc <= ry1 - ry0 <= 1.4 * hc or r.get("glyph_iou", 1) < 0.5:
            continue
        if any(c["start"] < r["end"] and r["start"] < c["end"] for c in tpl["text"] if c.get("track") == "caption"):
            continue
        n = dict(r, track="caption", restored=True)
        n.pop("rejected_because", None)
        tpl["text"].append(n)
        tpl["text_rejected"].remove(r)
        back.append(n)
        if log:
            log(f"restored '{r['text']}' {r['start']}-{r['end']} (conf {r.get('conf')})")
    tpl["text"].sort(key=lambda x: (x["start"], x["box"][1], x["box"][0]))
    return back


def _natural_box(txt, box, font):
    """The word's box at the caption line's height and the font's own letter spacing, centred where the
    word was (the bright-pixel box carries outline fringes that would stretch the letters)."""
    from . import textrender as tr
    font = font or tr.DEFAULT_FONT
    x0, y0, x1, y1 = box
    ink = tr.draw_ink(txt, 100, 0.0, font)
    w = ink.width * (y1 - y0) / max(1, ink.height)
    cx = (x0 + x1) / 2
    return [int(round(cx - w / 2)), y0, int(round(cx + w / 2)), y1]


def normalize_line(tpl, log=None):
    """Caption words share one line and one size. A word whose measured box is off (taller or shorter than
    the font draws that word at the line's size by > 25 %, e.g. something above the line was boxed with
    it) gets the box the font gives it: on the line's baseline, at the line's size, its own width,
    centred where it was. The line's size and baseline come from the words whose glyphs matched well."""
    from . import textrender as tr
    from .auto import _vbox
    caps = [t for t in tpl.get("text", []) if t.get("track") == "caption"]
    if len(caps) < 8:
        return 0
    fontof = lambda t: t.get("font_fallback") if t.get("font") == "original" else (t.get("font") or tr.DEFAULT_FONT)  # noqa: E731
    word = lambda t: (t.get("original_text") or t.get("text") or "").strip()  # noqa: E731
    good = [t for t in caps if t.get("glyph_iou", 0) >= 0.6 and len(word(t)) >= 2]
    if len(good) < 5:
        return 0
    sizes, bases = [], []
    for t in good:
        f = fontof(t)
        top, bot = _vbox(word(t), 100, f)
        s = 100 * (t["box"][3] - t["box"][1]) / max(1, bot - top)
        sizes.append(s)
        bases.append(t["box"][3] - bot * s / 100)
    S, B = float(np.median(sizes)), float(np.median(bases))
    n = 0
    for t in caps:
        w = word(t)
        if len(w) < 3 or w.upper() == w or t.get("glyph_iou", 0) >= 0.6:
            continue                     # short / all-caps readings are often case slips; good glyphs stay
        f = fontof(t)
        top, bot = _vbox(w, S, f)
        exp_h = bot - top
        x0, y0, x1, y1 = t["box"]
        if abs((y1 - y0) - exp_h) <= 0.25 * exp_h and abs(y1 - (B + bot)) <= 0.25 * exp_h:
            continue
        ink = tr.draw_ink(w, S, 0.0, f)
        cx = (x0 + x1) / 2
        t["box"] = [int(round(cx - ink.width / 2)), int(round(B + top)), int(round(cx + ink.width / 2)),
                    int(round(B + bot))]
        if t.get("original_box"):
            t["original_box"] = list(t["box"])
        if t.get("font") == "original":           # the captured glyphs were cut from the wrong box
            t["font"] = f
            for k in ("glyph", "glyph_text", "glyph_box", "glyph_at"):
                t.pop(k, None)
        t["box_fixed"] = True
        n += 1
        if log:
            log(f"'{w}' {t['start']}: box {[x0, y0, x1, y1]} -> {t['box']}")
    return n
