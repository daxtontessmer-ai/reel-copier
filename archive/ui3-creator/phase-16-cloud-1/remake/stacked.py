"""Build-up text: words that appear one after another and stay until the shot ends (kinetic intros).

Per pixel, the frame from which it is text-coloured until the end of the shot (its onset). Pixels of
the background are either not text-coloured at the end, or were so from the shot's first frame; pixels of
a word share the word's reveal frame. Letters = connected pixels with the same onset (±2 frames); words =
letters next to each other on a line with the same onset. Each word is read on the shot's last frame,
only within its own onset pixels (so a dark rock touching a black word does not join it).
"""
import os

os.environ.setdefault("OMP_THREAD_LIMIT", "1")

import cv2
import numpy as np

from .frames import read_frames

CLASSES = {
    "black": lambda f: f.max(axis=2) < 40,
    "white": lambda f: f.min(axis=2) > 215,
}


def _onsets(masks):
    """Frame index from which each pixel stays on until the end; -1 if off at the end."""
    stay = np.flip(np.logical_and.accumulate(np.flip(masks, 0), 0), 0)
    on_end = stay[-1]
    return np.where(on_end, stay.argmax(0), -1)


def _words(onset, min_h, tol=2):
    import scipy.ndimage as ndi
    m = onset > 0
    lab, n = ndi.label(m, structure=np.ones((3, 3)))
    if n == 0:
        return []
    objs = ndi.find_objects(lab)
    comps = []
    for i, sl in enumerate(objs, 1):
        sub = lab[sl] == i
        npx = int(sub.sum())
        if npx < 6:
            continue
        on = int(np.median(onset[sl][sub]))
        # a letter: most of its pixels share the onset
        if (np.abs(onset[sl][sub] - on) <= tol).mean() < 0.7:
            continue
        comps.append({"sl": sl, "id": i, "on": on, "px": npx,
                      "box": [sl[1].start, sl[0].start, sl[1].stop, sl[0].stop]})
    # group letters into words: same onset, overlapping rows, gap < 0.45 x height
    comps.sort(key=lambda c: c["box"][0])
    words = []
    for c in comps:
        x0, y0, x1, y1 = c["box"]
        h = y1 - y0
        best = None
        for w in words:
            if abs(w["on"] - c["on"]) > tol:
                continue
            X0, Y0, X1, Y1 = w["box"]
            H = Y1 - Y0
            ov = min(y1, Y1) - max(y0, Y0)
            if ov < 0.3 * min(h, H) and not (X0 <= x0 and x1 <= X1):
                continue
            gap = x0 - X1
            if gap < 0.22 * max(1, min(h, H)):     # tight-tracked letters touch; words are further apart
                best = w
                break
        if best is None:
            words.append({"on": c["on"], "box": list(c["box"]), "ids": [c["id"]], "px": c["px"]})
        else:
            b = best["box"]
            best["box"] = [min(b[0], x0), min(b[1], y0), max(b[2], x1), max(b[3], y1)]
            best["ids"].append(c["id"])
            best["px"] += c["px"]
    out = []
    for w in words:
        x0, y0, x1, y1 = w["box"]
        h, wd = y1 - y0, x1 - x0
        if h < min_h or wd < 2:
            continue
        dens = w["px"] / float(h * wd)
        if dens < 0.15 or dens > 0.85:
            continue
        w["mask"] = np.isin(lab[y0:y1, x0:x1], w["ids"])
        out.append(w)
    return out


def detect(video, cuts, n_frames, scale=2, min_words=3, min_shot=24):
    """Text items (same keys as text.detect, `track`: "stacked") for shots whose text builds up."""
    bounds = [0] + list(cuts) + [n_frames]
    shots = [(s, e) for s, e in zip(bounds[:-1], bounds[1:]) if e - s >= min_shot]
    if not shots:
        return []
    items = []
    gen = read_frames(video)
    k = 0
    for s, e in shots:
        smalls, last = [], None
        while k < e:
            f = next(gen)
            if k >= s:
                smalls.append(f[::scale, ::scale])
                last = f
            k += 1
        sm = np.stack(smalls)
        for cname, fn in CLASSES.items():
            masks = np.stack([fn(x) for x in sm])
            onset = _onsets(masks)
            ws = _words(onset, min_h=max(6, sm.shape[1] // 90))
            if len(ws) < min_words:
                continue
            # the shot's text builds up only if the words come at several different times
            if len({w["on"] // 3 for w in ws}) < min_words:
                continue
            full = fn(last)
            for w in ws:
                x0, y0, x1, y1 = [v * scale for v in w["box"]]
                guide = np.repeat(np.repeat(w["mask"], scale, 0), scale, 1)
                guide = cv2.dilate(guide.astype(np.uint8), np.ones((2 * scale + 1, 2 * scale + 1), np.uint8)) > 0
                gm = np.zeros(full.shape, bool)
                gm[y0:y0 + guide.shape[0], x0:x0 + guide.shape[1]] = guide[:full.shape[0] - y0, :full.shape[1] - x0]
                px = full & gm
                if px.sum() < 20:
                    continue
                ys, xs = np.nonzero(px)
                box = [int(xs.min()), int(ys.min()), int(xs.max() + 1), int(ys.max() + 1)]
                rgb = [int(v) for v in np.median(last[px], axis=0)]
                items.append({"colour": cname, "start": s + int(w["on"]), "end": e, "shot_end": e, "box": box,
                              "rgb": rgb, "track": "stacked",
                              "_crop": px[box[1]:box[3], box[0]:box[2]]})
    from concurrent.futures import ProcessPoolExecutor
    from .captions import _read_many
    with ProcessPoolExecutor(os.cpu_count() or 2) as ex:
        res = list(ex.map(_read_many, [[it["_crop"]] for it in items], chunksize=4))
    for it, (txt, conf, giou) in zip(items, res):
        it.pop("_crop")
        it["text"], it["conf"], it["glyph_iou"] = txt, conf, giou
    # keep a shot's build-up only if it reads as words (not a texture that darkens bit by bit)
    good = {}
    for it in items:
        if it["conf"] >= 80 and it["glyph_iou"] >= 0.6 and len(it["text"]) >= 2:
            good[(it["shot_end"], it["colour"])] = good.get((it["shot_end"], it["colour"]), 0) + 1
    return [it for it in items if good.get((it["shot_end"], it["colour"]), 0) >= min_words]


def merge(generic, stacked):
    """Stacked words replace generic items of the same colour that overlap them in the same shot."""
    from .text import _iou_or_inside
    out = [it for it in generic if not any(
        st["colour"] == it["colour"] and st["shot_end"] == it.get("shot_end", it["end"]) and
        _iou_or_inside(st["box"], it["box"]) for st in stacked)]
    return sorted(out + stacked, key=lambda x: (x["start"], x["box"][1], x["box"][0]))
