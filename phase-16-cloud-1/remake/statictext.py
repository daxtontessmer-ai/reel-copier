"""Text that stays on screen for (most of) the reel: a caption on the bars above a boxed video (DeDAuufgn2C
"Loremaxxing with bro / before marriage nerfes us:"), a title or watermark. The pop-on word detector looks for
text that switches on, so a caption that is there from frame 0 to the end was never found.

Per pixel, the brightness spread over frames sampled across every shot: footage changes from shot to shot, a
static caption does not. Static pixels that stand out from their surroundings (light on dark or dark on light)
form the ink; ink components are grouped into lines, each line read by OCR on its median frame, split into
words at the widest gaps, and given the frames where the line is actually on (its ink matches the median).
Returns text items like the word detector's (track "static")."""
import cv2
import numpy as np

from .frames import probe, read_frames

S = 2            # detect at half size


def _lines(ink, min_h=5, max_h=70):
    """Line boxes (half-size px) from an ink mask: components joined along a row."""
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), 8)
    comps = [st[i] for i in range(1, n)
             if 2 <= st[i, cv2.CC_STAT_HEIGHT] <= max_h and st[i, cv2.CC_STAT_AREA] >= 3]
    if not comps:
        return []
    hs = np.median([c[cv2.CC_STAT_HEIGHT] for c in comps])
    k = np.zeros(ink.shape, np.uint8)
    for c in comps:
        x, y, w, h = c[:4]
        k[y:y + h, x:x + w] = 1
    k = cv2.dilate(k, np.ones((3, max(3, int(hs * 1.2))), np.uint8))     # along the row only: lines stay apart
    n2, _, st2, _ = cv2.connectedComponentsWithStats(k, 8)
    out = []
    for i in range(1, n2):
        x, y, w, h = st2[i, :4]
        if min_h <= h <= max_h and w >= 2.5 * h:
            out.append([int(x), int(y), int(x + w), int(y + h)])
    return out


def _word_spans(mask):
    """Word column spans in a line's ink mask: the column gaps fall into letter gaps and word spaces; split
    at the biggest ratio jump between sorted gap widths (no split when all gaps are alike)."""
    cols = mask.any(axis=0)
    xs = np.nonzero(cols)[0]
    if not len(xs):
        return []
    runs = []                          # (gap width, end of ink before it, start of ink after it)
    for p, q in zip(xs[:-1], xs[1:]):
        if q - p > 1:
            runs.append((int(q - p - 1), int(p) + 1, int(q)))
    rows = np.nonzero(mask.any(axis=1))[0]
    h = rows.max() - rows.min() + 1
    thr = None
    if runs:
        w = sorted(set(r[0] for r in runs))
        jumps = [(b / max(1, a), b) for a, b in zip(w[:-1], w[1:]) if b >= 0.08 * h]
        if jumps:
            ratio, b = max(jumps)
            if ratio >= 1.6:
                thr = b
        elif w[-1] >= 0.15 * h:
            thr = w[-1]
    spans, a = [], int(xs[0])
    for gw, e, st in runs:
        if thr is not None and gw >= thr:
            spans.append((a, e))
            a = st
    spans.append((a, int(xs[-1]) + 1))
    return spans


def _read_word(gray, white, mask=None):
    """OCR one word crop (both polarities; RapidOCR may run its own detector and drop parts): best read."""
    from .text import _rapid_rec
    best = ("", 0.0)
    imgs = [gray, 255 - gray]
    if mask is not None and mask.any():           # the clean ink alone, dark on white
        imgs.append(np.where(mask, 0, 255).astype(np.uint8))
    for im in imgs:
        sc = 48 / max(1, im.shape[0])
        im = cv2.resize(im, (max(1, int(im.shape[1] * sc)), 48), interpolation=cv2.INTER_AREA)
        pad = int(np.median(np.concatenate([im[0], im[-1]])))
        im = cv2.copyMakeBorder(im, 20, 20, 24, 24, cv2.BORDER_CONSTANT, value=pad)
        t, c = _rapid_rec(im)
        t = "".join(t.split())
        if c > best[1] and t:
            best = (t, c)
    return best


def detect(video, tpl=None, samples=60, min_on=0.6, min_span=24):
    """Static text over the whole reel, then per shot span (a caption that stays on through one section,
    DdttsZCqYA5 "bro, i need a girlfriend" / "same bro" / "what we really need:"); the same line in adjacent
    spans is merged into one item."""
    info = probe(video)
    W, H = info["w"], info["h"]
    n = (tpl or {}).get("n_frames") or info.get("nb_frames") or int(info["duration"] * info["fps"])
    spans = [(0, n)]
    if tpl and len(tpl.get("slots") or []) > 1:
        spans += [(sl["start"], sl["end"]) for sl in tpl["slots"] if sl["end"] - sl["start"] >= min_span]
    step = max(1, min(n // samples, min(b - a for a, b in spans) // 12))
    fps = info.get("fps") or 30
    idx, small, full = [], [], {}
    for i, f in enumerate(read_frames(video)):
        if i % step == 0:
            idx.append(i)
            small.append(cv2.cvtColor(cv2.resize(f, (W // S, H // S), interpolation=cv2.INTER_AREA),
                                      cv2.COLOR_RGB2GRAY))
            full[i] = f
    items = []
    for si, (a, b) in enumerate(spans):
        sel = [j for j, k in enumerate(idx) if a <= k < b]
        if len(sel) < 6:
            continue
        sub = sel[::max(1, len(sel) // 60)]
        fsel = [idx[j] for j in sel[::max(1, len(sel) // 5)]][:5]
        found = _scan([idx[j] for j in sub], [small[j] for j in sub], [full[k] for k in fsel], W, H, step,
                      a, b, min_on if si == 0 else 0.9)
        for it in found:
            it["label"] = "static text (on screen the whole time)" if si == 0 else "caption held through the shot"
        items += found
    # merge the same word (text, box) in adjacent / overlapping windows; otherwise a word that overlaps one
    # already kept at the same time is a fragment of it (earlier windows first: the whole-reel scan wins)
    keep = []
    for it in items:
        gap = lambda o: max(it["start"] - o["end"], o["start"] - it["end"])  # noqa: E731
        # the same word: alike text in the same place, back within ~1 s (a window that missed it), or any
        # text in exactly the same box straight after (a misread: "bra?" for "bro\"")
        same = [o for o in keep if (_alike(o["text"], it["text"]) and _iou(o["box"], it["box"]) > 0.6
                                    and gap(o) <= max(step, fps))
                or (_iou(o["box"], it["box"]) > 0.8 and gap(o) <= step)]
        if same:
            o = same[0]
            o["start"], o["end"] = min(o["start"], it["start"]), max(o["end"], it["end"])
            if it["conf"] > o["conf"]:                 # the clearer read of the same word wins
                o.update({k: it[k] for k in ("text", "conf", "box")})
            o["shot_end"] = o["end"]
            continue
        if any(_cover(o["box"], it["box"]) > 0.3 and it["start"] < o["end"] and o["start"] < it["end"]
               for o in keep):
            continue
        keep.append(it)
    _extend(keep, idx, small, n)
    # captions switch with the edit: an on / off frame within one sample step of a cut is that cut
    cuts = sorted({sl["start"] for sl in (tpl or {}).get("slots", [])[1:]})
    for it in keep:
        for key in ("start", "end"):
            near = [c for c in cuts if abs(c - it[key]) <= 2 * step]
            if near:
                it[key] = min(near, key=lambda c: abs(c - it[key]))
        it["shot_end"] = it["end"]
    return sorted(keep, key=lambda x: (x["start"], x["box"][1], x["box"][0]))


def _extend(items, idx, small, n):
    """Frame-accurate on / off: walk each word forward and back from its window while its own strokes (the
    pixels that are ink in the frames where it was found) are still ink-bright (dark) in the next sample. A
    word over a moving white shirt is not "static" in that shot, but its strokes are still there
    (DdttsZCqYA5 "bro\"" through 264-325)."""
    for it in items:
        x0, y0, x1, y1 = [v // S for v in it["box"]]
        sel = [j for j, k in enumerate(idx) if it["start"] <= k < it["end"]]
        if not sel or x1 <= x0 or y1 <= y0:
            continue
        stack = np.stack([small[j][y0:y1, x0:x1] for j in sel]).astype(np.int16)
        med = np.median(stack, axis=0)
        light = it["colour"] != "black"
        strokes = (med > 190) if light else (med < 50)
        if strokes.sum() < 6:
            continue

        def on(j):
            v = small[j][y0:y1, x0:x1][strokes]
            return ((v > 180) if light else (v < 60)).mean() >= 0.85

        j = sel[-1] + 1
        while j < len(idx) and on(j):
            j += 1
        it["end"] = int(n if j >= len(idx) else idx[j])
        it["shot_end"] = it["end"]
        j = sel[0] - 1
        while j >= 0 and on(j):
            j -= 1
        it["start"] = int(0 if j < 0 else idx[j + 1])


def _alike(a, b):
    """The same word read twice ("need" / "need:")."""
    import difflib
    return a == b or difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio() >= 0.75


def _cover(a, b):
    """Overlap as a share of the smaller box."""
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return ix / max(1, min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])))


def _iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - ix
    return ix / u if u else 0.0


def _scan(idx, small, full, W, H, step, lo, hi, min_on):
    """Static text lines in one window of sampled frames (idx: frame numbers, small: half-size grey frames,
    full: a few full-size frames) -> word items on for [lo, hi) where their ink holds."""
    g = np.stack(small).astype(np.int16)
    spread = np.percentile(g, 95, axis=0) - np.percentile(g, 5, axis=0)
    med = np.median(g, axis=0).astype(np.uint8)
    # thin strokes brighter (darker) than their surroundings: a top-hat (black-hat) at about a stroke's scale,
    # not a difference from a smooth background (white text on a bright, busy shot, DdttsZCqYA5 "same bro")
    k = np.ones((15, 15), np.uint8)
    th = cv2.morphologyEx(med, cv2.MORPH_TOPHAT, k).astype(np.int16)
    bh = cv2.morphologyEx(med, cv2.MORPH_BLACKHAT, k).astype(np.int16)
    inks = [(spread < 25) & (med > 190) & (th > 35), (spread < 25) & (med < 50) & (bh > 35)]   # light / dark text
    medf = np.median(np.stack(full), axis=0).astype(np.uint8)
    items = []
    for light, ink, (x0, y0, x1, y1) in [(li == 0, m, ln) for li, m in enumerate(inks) for ln in _lines(m)]:
        X0, Y0, X1, Y1 = x0 * S, y0 * S, min(W, x1 * S), min(H, y1 * S)
        m = 6
        oy, ox = max(0, Y0 - m), max(0, X0 - m)
        crop = medf[oy:Y1 + m, ox:X1 + m]
        gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
        bgv = float(np.median(gray))
        p99, p01 = float(np.percentile(gray, 99)), float(np.percentile(gray, 1))
        white = light                          # from the ink mask that found the line, not the crop's median
        inkv = p99 if white else p01
        bgv = float(np.median(gray[~cv2.dilate(cv2.resize(ink.astype(np.uint8), (W, H))[oy:oy + gray.shape[0],
                                                                                     ox:ox + gray.shape[1]],
                                               np.ones((9, 9), np.uint8)).astype(bool)]) if gray.size else bgv)
        lm = (gray > (inkv + bgv) / 2) if white else (gray < (inkv + bgv) / 2)
        # only static pixels (the crop can reach into the footage next to the caption)
        # (keep pixels next to the static ink: thin strokes on footage would vanish under an erosion)
        near = cv2.dilate(cv2.resize(ink.astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST),
                          np.ones((5, 5), np.uint8))
        lm &= near[oy:oy + lm.shape[0], ox:ox + lm.shape[1]] > 0
        if not lm.any():
            continue
        # frames where the line is on: its ink pixels keep their median value
        on = []
        for k, fr in zip(idx, g):
            mm = ink[y0:y1, x0:x1]
            on.append(bool(mm.any()) and
                      np.abs(fr[y0:y1, x0:x1].astype(np.int16)[mm] - med[y0:y1, x0:x1][mm]).mean() < 25)
        if np.mean(on) < min_on:
            continue
        ks = [k for k, o in zip(idx, on) if o]
        start = lo if ks[0] <= idx[0] + step else ks[0]
        end = hi if ks[-1] >= idx[-1] else min(hi, ks[-1] + step)
        rgb = [int(v) for v in np.median(crop[lm], axis=0)]
        rows = np.nonzero(lm.any(axis=1))[0]
        cols = np.nonzero(lm.any(axis=0))[0]
        lbox = [ox + int(cols.min()), oy + int(rows.min()), ox + int(cols.max()) + 1, oy + int(rows.max()) + 1]
        words = []
        for a, b in _word_spans(lm):
            r = np.nonzero(lm[:, a:b].any(axis=1))[0]
            wy0, wy1 = max(0, int(r.min()) - 4), int(r.max()) + 5
            t, c = _read_word(gray[wy0:wy1, max(0, a - 4):b + 4], white, lm[wy0:wy1, max(0, a - 4):b + 4])
            if t:
                words.append((t, c, [ox + a, oy + int(r.min()), ox + b, oy + int(r.max()) + 1]))
        if not words or np.mean([c for _, c, _ in words]) < 60 or \
                sum(ch.isalnum() for t, _, _ in words for ch in t) < 2:
            continue
        for li, (t, c, box) in enumerate(words):
            items.append({"colour": "white" if white else "black", "start": int(start), "end": int(end),
                          "shot_end": int(end), "box": box, "line_box": lbox, "word_in_line": li,
                          "track": "static", "text": t, "conf": round(c, 1), "rgb": rgb,
                          "label": "static text (on screen the whole time)"})
    return items


def _ink(crop, light):
    """The word's strokes in a full-size grey crop: brighter (darker) than the local background by half the
    way to white (black), and thin (top-hat): on a bright shot a fixed 128 would count the background."""
    k = np.ones((15, 15), np.uint8)
    if not light:
        crop = 255 - crop
    th = cv2.morphologyEx(crop, cv2.MORPH_TOPHAT, k)
    bgp = crop[th < 15]
    bg = float(np.median(bgp)) if bgp.size else 0.0
    return (crop > (255 + bg) / 2) & (th > 20)


def best_font(items, video_frame, candidates=None):
    """The installed font whose drawing of each word matches the captured ink best (serif vs sans): IoU of
    the word drawn at its box size against the binarised ink, averaged over the words."""
    from . import textrender as tr
    cands = candidates or ["LiberationSerif-Regular", "DejaVuSerif", "Caladea-Regular", "InterDisplay-Regular", "InterDisplay-Medium",
                           "InterDisplay-SemiBold", "InterDisplay-Black", "LiberationSans-Regular", "DejaVuSans"]
    gray = cv2.cvtColor(video_frame, cv2.COLOR_RGB2GRAY)
    best, bs = None, -1
    for fnt in cands:
        try:
            tr.font_path(fnt)
        except FileNotFoundError:
            continue
        sc = []
        for it in items:
            x0, y0, x1, y1 = it["box"]
            if x1 - x0 < 4 or y1 - y0 < 4:
                continue
            crop = gray[y0:y1, x0:x1]
            ink = _ink(crop, it["colour"] != "black")
            try:
                size, track = tr.fit(it["text"], x1 - x0, y1 - y0, fnt)
                d = np.asarray(tr.draw_ink(it["text"], size, track, fnt).resize((x1 - x0, y1 - y0))) > 127
            except Exception:
                continue
            sc.append((d & ink).sum() / max(1, (d | ink).sum()))
        if sc and np.mean(sc) > bs:
            best, bs = fnt, float(np.mean(sc))
    return best, bs
