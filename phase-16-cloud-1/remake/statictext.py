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
    k = cv2.dilate(k, np.ones((max(1, int(hs * 0.25)), max(3, int(hs * 1.2))), np.uint8))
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
    """OCR one word crop (both polarities, and the clean ink mask alone; RapidOCR may run its own detector and
    drop parts): best read."""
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


def _read_line(gray, white):
    """OCR a whole line, keeping the spaces between words."""
    from .text import _rapid_rec
    best = ("", 0.0)
    for inv in (False, True):
        im = 255 - gray if inv else gray
        sc = 48 / max(1, im.shape[0])
        im = cv2.resize(im, (max(1, int(im.shape[1] * sc)), 48), interpolation=cv2.INTER_AREA)
        pad = int(np.median(np.concatenate([im[0], im[-1]])))
        im = cv2.copyMakeBorder(im, 20, 20, 24, 24, cv2.BORDER_CONSTANT, value=pad)
        t, c = _rapid_rec(im)
        if c > best[1] and t.strip():
            best = (" ".join(t.split()), c)
    return best


def detect(video, tpl=None, samples=60, min_on=0.6, frange=None, contrast=70):
    """frange=(a, b): look only at frames a..b (a caption that stays over several shots, then changes)."""
    info = probe(video)
    W, H = info["w"], info["h"]
    n = (tpl or {}).get("n_frames") or info.get("nb_frames") or int(info["duration"] * info["fps"])
    fa, fb = frange or (0, n)
    step = max(1, (fb - fa) // samples)
    idx, small, full = [], [], []
    fps = info["fps"]
    # seek to the span (a long reel read from frame 0 for every span took 20+ min on DZ0du)
    it_ = read_frames(video, start=fa / fps, count=fb - fa) if frange and fa > 0 else read_frames(video)
    for i, f in enumerate(it_, start=fa if (frange and fa > 0) else 0):
        if i >= fb:
            break
        if i >= fa and (i - fa) % step == 0:
            idx.append(i)
            small.append(cv2.cvtColor(cv2.resize(f, (W // S, H // S), interpolation=cv2.INTER_AREA),
                                      cv2.COLOR_RGB2GRAY))
            if len(full) < 9 and (i - fa) % (step * max(1, samples // 9)) == 0 or frange and len(full) < 16:
                full.append(f)
    g = np.stack(small).astype(np.int16)
    spread = np.percentile(g, 95, axis=0) - np.percentile(g, 5, axis=0)
    med = np.median(g, axis=0).astype(np.uint8)
    bg = cv2.medianBlur(med, 31).astype(np.int16)
    ink = (spread < 25) & (np.abs(med.astype(np.int16) - bg) > contrast)
    # light-on-dark or dark-on-light only where the surroundings are plain (bars, a card), or the ink is
    # bright white / near black (a caption over footage)
    ink &= (med > 190) | (med < 50)
    medf = np.median(np.stack(full), axis=0).astype(np.uint8)
    items = []
    for x0, y0, x1, y1 in _lines(ink):
        X0, Y0, X1, Y1 = x0 * S, y0 * S, min(W, x1 * S), min(H, y1 * S)
        m = 6
        oy, ox = max(0, Y0 - m), max(0, X0 - m)
        crop = medf[oy:Y1 + m, ox:X1 + m]
        if frange:
            # over changing footage (a caption over a moving shirt) the median smears the background: read the
            # sampled frame where the line stands out most
            def _contrast(fr):
                gg = cv2.cvtColor(fr[oy:Y1 + m, ox:X1 + m], cv2.COLOR_RGB2GRAY).astype(np.float32)
                return float(np.percentile(gg, 99) - np.median(gg))
            crop = max(full, key=_contrast)[oy:Y1 + m, ox:X1 + m]
        gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
        bgv = float(np.median(gray))
        hi, lo = float(np.percentile(gray, 99)), float(np.percentile(gray, 1))
        white = hi - bgv > bgv - lo
        li = ink[y0:y1, x0:x1]
        if li.any():
            # the still ink itself says which it is (over a dark shirt a white caption's frame can look inverted)
            white = float(med[y0:y1, x0:x1][li].mean()) > 128
            inkv = hi if white else lo
        inkv = hi if white else lo
        lm = (gray > (inkv + bgv) / 2) if white else (gray < (inkv + bgv) / 2)
        # only static pixels (the crop can reach into the footage next to the caption)
        stat = cv2.resize((spread < 25).astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST)
        if not frange:
            lm &= cv2.erode(stat, np.ones((5, 5), np.uint8))[oy:oy + lm.shape[0], ox:ox + lm.shape[1]] > 0
        else:
            # one shot / a few shots: the line's own still pixels, not eroded (a handheld 1-px jitter would
            # erase thin strokes), and only near the ink the line was found from
            near = cv2.dilate(cv2.resize(ink.astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST),
                              np.ones((9, 9), np.uint8))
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
        start = fa if ks[0] <= fa + step else ks[0]
        end = fb if ks[-1] >= idx[-1] else min(fb, ks[-1] + step)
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
        words = [w_ for w_ in words if w_[1] >= 30]          # a speck read as one letter at conf 8
        if words and max(len(w_[0]) for w_ in words) >= 8:
            # small type: word gaps too narrow to split on; read the whole line and keep its spaces
            t, c = _read_line(gray[max(0, int(rows.min()) - 4):int(rows.max()) + 5], white)
            parts = t.split()
            if len(parts) > len(words) and c >= np.mean([w_[1] for w_ in words]) - 10:
                bx = [min(w_[2][0] for w_ in words), min(w_[2][1] for w_ in words),
                      max(w_[2][2] for w_ in words), max(w_[2][3] for w_ in words)]
                tot = sum(len(p_) for p_ in parts) + 0.6 * (len(parts) - 1)
                x, words = bx[0], []
                for p_ in parts:
                    w_ = (bx[2] - bx[0]) * len(p_) / tot
                    words.append((p_, c, [int(x), bx[1], int(x + w_), bx[3]]))
                    x += w_ + (bx[2] - bx[0]) * 0.6 / tot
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


def best_font_spread(video, items, n=8, candidates=None):
    """`best_font` over up to n captions spread across the reel, each on its own middle frame: one frame of one
    caption over white water picked DejaVuSerif for DZ0du's plain sans captions."""
    groups = {}
    for it in items:
        groups.setdefault((it["start"], it["end"]), []).append(it)
    keys = sorted(groups)
    if not keys:
        return None, 0
    pick = [keys[int(i)] for i in np.unique(np.linspace(0, len(keys) - 1, min(n, len(keys))).astype(int))]
    want = {(a + b) // 2: groups[(a, b)] for a, b in pick}
    frames = {}
    for k, f in enumerate(read_frames(video)):
        if k in want:
            frames[k] = cv2.cvtColor(f, cv2.COLOR_RGB2GRAY)
        if k >= max(want):
            break
    return best_font([it for k in frames for it in want[k]], None, candidates,
                     grays={id(it): frames[k] for k in frames for it in want[k]})


def font_check(tpl, video, slack=0.05):
    """The shipped stand-in font (`font_fallback`, what the user's words are drawn in) against the best
    installed font, both scored by `best_font_spread` on the original: Ddtts shipped InterDisplay-Black (0.37,
    picked on one frame) while SemiBold scores 0.63. FAIL when another font beats the shipped one by > slack."""
    items = [dict(it, text=it.get("original_text") or it.get("glyph_text") or it.get("text") or "")
             for it in tpl.get("text", []) if it.get("track") == "static" and it.get("font_fallback")
             and it.get("card_slot") is None]
    items = [it for it in items if it["text"].strip()]
    if not items:
        return {"pass": True, "items": 0}
    shipped = max({it["font_fallback"] for it in items}, key=[it["font_fallback"] for it in items].count)
    _, s_ship = best_font_spread(video, items, candidates=[shipped])
    best, s_best = best_font_spread(video, items)
    return {"pass": s_ship >= s_best - slack, "items": len(items), "shipped": shipped, "shipped_score": round(s_ship, 3),
            "best": best, "best_score": round(s_best, 3)}


def best_font(items, video_frame, candidates=None, grays=None):
    """The installed font whose drawing of each word matches the captured ink best (serif vs sans): IoU of
    the word drawn at its box size against the binarised ink, averaged over the words. `grays`: a grey frame
    per item (id) instead of one frame for all."""
    from . import textrender as tr
    cands = candidates or ["LiberationSerif-Regular", "DejaVuSerif", "Caladea-Regular", "InterDisplay-Regular", "InterDisplay-Medium",
                           "InterDisplay-SemiBold", "InterDisplay-Black", "LiberationSans-Regular", "DejaVuSans"]
    gray = cv2.cvtColor(video_frame, cv2.COLOR_RGB2GRAY) if video_frame is not None else None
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
            g_ = grays.get(id(it)) if grays else gray
            if g_ is None:
                continue
            crop = g_[y0:y1, x0:x1]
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


FONT_CANDS = ["LiberationSerif-Regular", "DejaVuSerif", "Caladea-Regular", "InterDisplay-Regular", "InterDisplay-Medium",
              "InterDisplay-SemiBold", "InterDisplay-Black", "LiberationSans-Regular", "DejaVuSans"]


def caption_spans(video, tpl, per_slot=8):
    """Spans of consecutive shots that share one static caption (Ddtts: "bro, i need a girlfriend" over two
    shots, "same bro" over two, "what we really need:" over seven): per shot, the lines of bright/dark ink that
    do not move while the footage does; consecutive shots whose lines sit in the same place form a span.
    Returns [(start_frame, end_frame)]: spans of shots, and single moving shots with a still line."""
    info = probe(video)
    W, H = info["w"], info["h"]
    want = {}
    for s_ in tpl["slots"]:
        if s_["end"] - s_["start"] < 6:
            continue
        for k in np.linspace(s_["start"] + 1, s_["end"] - 2, per_slot).astype(int):
            want[int(k)] = s_["index"]
    by = {}
    for i, f in enumerate(read_frames(video, w=W // S, h=H // S)):
        if i in want:
            by.setdefault(want[i], []).append(cv2.cvtColor(f, cv2.COLOR_RGB2GRAY))
    lines = {}
    for si, fs in by.items():
        g = np.stack(fs).astype(np.int16)
        spread = g.max(axis=0) - g.min(axis=0)
        med = np.median(g, axis=0).astype(np.uint8)
        bg = cv2.medianBlur(med, 31).astype(np.int16)
        ink = (spread < 30) & (np.abs(med.astype(np.int16) - bg) > 60) & ((med > 190) | (med < 50))
        moving = float((spread > 30).mean())
        lines[si] = [(L, ink[L[1]:L[3], L[0]:L[2]]) for L in _lines(ink)] if moving > 0.3 else None

    def same(la, lb):
        # one caption line: rows overlap by half and the columns overlap (its readable part varies by shot)
        for x, mx in la:
            for y, my in lb:
                ov_y = min(x[3], y[3]) - max(x[1], y[1])
                if ov_y >= 0.5 * min(x[3] - x[1], y[3] - y[1]) and min(x[2], y[2]) > max(x[0], y[0]):
                    # ... and the same words: the inks agree where both were read
                    X0, Y0, X1, Y1 = max(x[0], y[0]), max(x[1], y[1]), min(x[2], y[2]), min(x[3], y[3])
                    a_ = cv2.dilate(mx[Y0 - x[1]:Y1 - x[1], X0 - x[0]:X1 - x[0]].astype(np.uint8), np.ones((3, 3)))
                    b_ = my[Y0 - y[1]:Y1 - y[1], X0 - y[0]:X1 - y[0]]
                    if b_.sum() == 0 or (a_.astype(bool) & b_).sum() / b_.sum() >= 0.6:
                        return True
        return False
    slots = sorted([s_ for s_ in tpl["slots"]], key=lambda s_: s_["index"])
    spans, cur, cur_lines = [], None, None
    for s_ in slots:
        L = lines.get(s_["index"])
        if L is None:                                   # a still / unread shot: carried by the span around it
            if cur:
                cur[1] = s_["end"]
            continue
        if cur and same(cur_lines, L):
            cur[1] = s_["end"]
            cur_lines = L
            cur[2] += 1
        else:
            if cur and cur[2] >= 2:
                spans.append((cur[0], cur[1]))
            cur, cur_lines = ([s_["start"], s_["end"], 1], L) if L else (None, None)
    if cur and cur[2] >= 2:
        spans.append((cur[0], cur[1]))
    # a moving shot with a still line of its own (a caption for one shot) is a span by itself
    for s_ in slots:
        L = lines.get(s_["index"])
        if L and not any(a <= s_["start"] and s_["end"] <= b for a, b in spans):
            spans.append((s_["start"], s_["end"]))
    spans.sort()
    return spans


def _iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - ix
    return ix / u if u else 0.0


def merge_runs(items):
    """The same words read in consecutive spans (one caption over two shots read shot by shot) -> one item."""
    out = []
    for it in sorted(items, key=lambda q: (q["start"], q["box"][0])):
        if it.get("read") == "band":         # band captions are already one item per word per caption
            out.append(dict(it))
            continue
        for o in out:
            if o.get("line_box") and it.get("line_box") and _iou(o["line_box"], it["line_box"]) < 0.8:
                continue                  # the same word in another line ("real" in "with real fear" / "and real danger")
            if _iou(o["box"], it["box"]) < 0.75:
                continue                  # moved: a new caption that happens to repeat the word ("what if ...")
            if o["text"].lower() == it["text"].lower() and abs(o["end"] - it["start"]) <= 2 and \
                    min(o["box"][2], it["box"][2]) > max(o["box"][0], it["box"][0]) and \
                    min(o["box"][3], it["box"][3]) > max(o["box"][1], it["box"][1]):
                o["end"] = o["shot_end"] = max(o["end"], it["end"])
                break
        else:
            out.append(dict(it))
    return out


def caption_segments(video, tpl, step=2, min_len=8):
    """Phrase captions that change on their own beat, not with the cuts (DZ0du: a short phrase every ~1 s over
    shots of 2-5 s): in the band where white text pops on most (`captions.find_band`), the text mask of every
    2nd frame; a new segment starts where the mask changes (overlap < 40 %) or goes blank. Returns
    [(start_frame, end_frame)] of segments >= min_len frames with text in them."""
    info = probe(video)
    W, H = info["w"], info["h"]
    full = {}
    prof = None
    for k, f in enumerate(read_frames(video, w=W // S, h=H // S)):
        if k % step:
            continue
        g = cv2.cvtColor(f, cv2.COLOR_RGB2GRAY)
        th = cv2.morphologyEx(g, cv2.MORPH_TOPHAT, np.ones((9, 9), np.uint8))
        m = (g > 190) & (th > 40)
        full[k] = np.packbits(m, axis=1)
        prof = m.sum(axis=1).astype(np.float64) if prof is None else prof + m.sum(axis=1)
    if prof is None or prof.max() <= 0:
        return []
    # the caption band: the rows where small bright marks show up most (a line of text), at most 12 % tall
    sm = np.convolve(prof, np.ones(7) / 7, "same")
    p_ = int(np.argmax(sm))
    y0 = y1 = p_
    while y0 > 0 and sm[y0 - 1] > 0.25 * sm[p_]:
        y0 -= 1
    while y1 < len(sm) - 1 and sm[y1 + 1] > 0.25 * sm[p_]:
        y1 += 1
    if y1 - y0 + 1 > 0.12 * len(sm):
        return []
    pad = max(2, (y1 - y0) // 3)
    y0, y1 = max(0, y0 - pad), min(len(sm), y1 + pad + 1)
    masks = {k: np.unpackbits(v, axis=1)[:, :W // S].astype(bool)[y0:y1] for k, v in full.items()}
    caption_segments.band = (y0 * S, y1 * S)
    cuts = {s_["start"] for s_ in tpl["slots"]}
    segs, cur, last = [], None, None
    for k in sorted(masks):
        m = masks[k]
        on = m.sum() >= 30
        if cur is not None:
            a = cv2.dilate(last.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
            same = on and (a & m).sum() >= 0.4 * max(1, m.sum()) and (a & m).sum() >= 0.4 * max(1, last.sum())
            if not same:
                segs.append((cur, k))
                cur = None
        if on and cur is None:
            cur = k
        if on:
            last = m
    if cur is not None:
        segs.append((cur, max(masks) + 1))
    # a cut may also change the caption between two samples: split there too
    out = []
    for a, b in segs:
        cs = sorted(c for c in cuts if a < c < b)
        pts = [a] + cs + [b]
        for p, q in zip(pts[:-1], pts[1:]):
            if q - p >= min_len:
                out.append((p, q))
    return out


def read_segment(video, tpl, a, b, band, persist=0.6):
    """One phrase caption in band rows (full-res y0, y1) over frames a..b: its ink = small bright marks present in
    >= 60 % of the segment's frames; read as a whole line on the frame where it stands out most; words get
    boxes in proportion to their letters across the ink's extent. Returns text items (track "static")."""
    info = probe(video)
    W, H = info["w"], info["h"]
    y0, y1 = band
    n = b - a
    ks = set(np.linspace(a, b - 1, min(12, n)).astype(int).tolist())
    crops, masks = [], []
    for k, f in enumerate(read_frames(video, start=a / info["fps"], count=n) if a > 0 else read_frames(video), start=a):
        if k >= b:
            break
        if k in ks:
            c = f[y0:y1]
            g = cv2.cvtColor(c, cv2.COLOR_RGB2GRAY)
            th = cv2.morphologyEx(g, cv2.MORPH_TOPHAT, np.ones((15, 15), np.uint8))
            crops.append(c)
            masks.append((g > 185) & (th > 35))
    if len(masks) < 3:
        return []
    ink = np.mean(masks, axis=0) >= persist
    ink = cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)).astype(bool)
    if ink.sum() < 60:
        return []
    # the line: ink columns joined across word gaps
    rows = np.nonzero(ink.sum(axis=1) >= 2)[0]
    cols = np.nonzero(ink.any(axis=0))[0]
    lx0, lx1, ly0, ly1 = int(cols.min()), int(cols.max()) + 1, int(rows.min()), int(rows.max()) + 1
    if lx1 - lx0 < 2 * (ly1 - ly0):
        return []
    def _ct(c):
        g = cv2.cvtColor(c[ly0:ly1, lx0:lx1], cv2.COLOR_RGB2GRAY).astype(np.float32)
        return float(np.percentile(g, 99) - np.median(g))
    best = max(crops, key=_ct)
    m = 6
    gray = cv2.cvtColor(best[max(0, ly0 - m):ly1 + m, max(0, lx0 - m):lx1 + m], cv2.COLOR_RGB2GRAY)
    t, c = _read_line(gray, True)
    parts = t.split()
    if not parts or c < 60 or sum(ch.isalnum() for ch in t) < 2:
        return []
    tot = sum(len(p_) for p_ in parts) + 0.6 * (len(parts) - 1)
    x, items = float(lx0), []
    for i, p_ in enumerate(parts):
        w_ = (lx1 - lx0) * len(p_) / tot
        items.append({"colour": "white", "start": int(a), "end": int(b), "shot_end": int(b),
                      "box": [int(x), y0 + ly0, int(x + w_), y0 + ly1], "line_box": [lx0, y0 + ly0, lx1, y0 + ly1],
                      "word_in_line": i, "track": "static", "text": p_, "conf": round(c, 1),
                      "rgb": [int(v) for v in np.median(best[ly0:ly1, lx0:lx1][ink[ly0:ly1, lx0:lx1]], axis=0)],
                      "label": "phrase caption"})
        x += w_ + (lx1 - lx0) * 0.6 / tot
    return items


def card_text(video, tpl):
    """Words on plain title cards (DZ0du: yellow lines on black): on a card anything that differs from the card's
    colour is ink, whatever its colour. Read on the card's last decoded frame (a typed line is complete there);
    one line per ink row group; lines that type on get a reveal (`type_on`). Returns text items (track "static",
    the ink's own colour)."""
    cards = [s_ for s_ in tpl["slots"] if s_.get("kind") == "card"]
    if not cards:
        return []
    lastf, most = {}, {}
    stop = max(s_["end"] for s_ in cards)
    for k, f in enumerate(read_frames(video)):
        if k >= stop:
            break
        for s_ in cards:
            if s_["start"] <= k < s_["end"]:
                # the frame with the most ink, the latest on a tie: a typed line is complete near the end, but the
                # reel may fade to black on its last frames (DZ0du "to make mountains out of molehills.")
                bg = np.array(s_["card"]["rgb"], np.float32)
                c = int((np.abs(f[::4, ::4].astype(np.float32) - bg).max(axis=2) > 60).sum())
                if c >= 0.98 * most.get(s_["index"], 0):
                    lastf[s_["index"]] = f
                    most[s_["index"]] = max(c, most.get(s_["index"], 0))
    best = {}
    for s_ in cards:
        f = lastf.get(s_["index"])
        if f is None:
            continue
        n_ink = int((np.abs(f.astype(np.float32) - np.array(s_["card"]["rgb"], np.float32)).max(axis=2) > 60).sum())
        if n_ink > best.get(s_["index"], (-1, None, None))[0]:
            best[s_["index"]] = (n_ink, f, s_)
    items = []
    for n_ink, f, s_ in best.values():
        if n_ink < 50:
            continue
        bg = np.array(s_["card"]["rgb"], np.float32)
        ink = np.abs(f.astype(np.float32) - bg).max(axis=2) > 60
        ink &= ~_cursor_px(f)                       # a typing cursor block is not a letter
        ink = cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
        small_ink = cv2.resize(ink, (ink.shape[1] // S, ink.shape[0] // S), interpolation=cv2.INTER_NEAREST)
        for x0, y0, x1, y1 in _lines(small_ink.astype(bool)):
            X0, Y0, X1, Y1 = x0 * S, y0 * S, x1 * S, y1 * S
            m = 6
            crop = f[max(0, Y0 - m):Y1 + m, max(0, X0 - m):X1 + m]
            gray = np.ascontiguousarray(np.abs(crop.astype(np.float32) - bg).max(axis=2).clip(0, 255).astype(np.uint8))
            t, c = _det_read(f[max(0, Y0 - 3 * m):Y1 + 3 * m, max(0, X0 - 3 * m):X1 + 3 * m])
            t2, c2 = _read_line(gray, True)
            if c2 > c + 5 and len(t2.split()) >= len(t.split()):     # the detector keeps the spaces
                t, c = t2, c2
            parts = t.split()
            if not parts or c < 60:
                continue
            li = ink[Y0:Y1, X0:X1].astype(bool)
            px = f[Y0:Y1, X0:X1][li].astype(np.float32)
            if len(px):
                strong = px[px.max(axis=1) >= np.percentile(px.max(axis=1), 70)]     # glyph cores, not edges
                rgb = [int(v) for v in np.median(strong, axis=0)]
            else:
                rgb = [255, 255, 255]
            rows = np.nonzero(li.any(axis=1))[0]
            cols = np.nonzero(li.any(axis=0))[0]
            lx0, lx1 = X0 + int(cols.min()), X0 + int(cols.max()) + 1
            ly0, ly1 = Y0 + int(rows.min()), Y0 + int(rows.max()) + 1
            tot = sum(len(p_) for p_ in parts) + 0.6 * (len(parts) - 1)
            x = float(lx0)
            # the words' own ink spans when the gaps split the line into as many words as were read (a letter-
            # count split put the boxes off the letters, and the glyph capture failed on every card word)
            sp_ = _word_spans(li)
            snap = [(X0 + a_, X0 + b_) for a_, b_ in sp_] if len(sp_) == len(parts) else None
            for i, p_ in enumerate(parts):
                w_ = (lx1 - lx0) * len(p_) / tot
                bx0, bx1 = (snap[i][0] - 1, snap[i][1] + 1) if snap else (int(x), int(x + w_))
                items.append({"colour": "white", "start": int(s_["start"]), "end": int(s_["end"]),
                              "shot_end": int(s_["end"]), "box": [int(bx0), ly0, int(bx1), ly1],
                              "line_box": [lx0, ly0, lx1, ly1], "word_in_line": i, "track": "static",
                              "text": p_, "conf": round(c, 1), "rgb": rgb, "label": "title card text",
                              "card_slot": s_["index"]})
                x += w_ + (lx1 - lx0) * 0.6 / tot
    type_on(video, items, cards)
    return items


def _detector():
    global _DET
    try:
        _DET
    except NameError:
        _DET = None
    if _DET is None:
        from rapidocr_onnxruntime import RapidOCR
        _DET = RapidOCR()
    return _DET


def _det_read(rgb):
    """Text detector + reader on an RGB crop: the pieces left to right joined with spaces, mean confidence 0-100
    (the recognizer alone on a whole line drops spaces: "tomake", "ofnothing.")."""
    res, _ = _detector()(np.ascontiguousarray(rgb[..., ::-1]))
    ps = sorted(((min(p[0] for p in b), " ".join(str(t).split()), float(sc)) for b, t, sc in res or []
                 if float(sc) >= 0.5), key=lambda q: q[0])
    if not ps:
        return "", 0.0
    return " ".join(p[1] for p in ps), 100 * float(np.mean([p[2] for p in ps]))


def _cursor_px(f):
    """White pixels (all channels high): a typing cursor block next to coloured letters."""
    return f.min(axis=2) > 200


def type_on(video, items, cards):
    """Typewriter text on a card (DZ0du "to make mountains out of molehills." types on letter by letter, a white
    cursor block after it). Per line, frame by frame: the right edge of the letters (cursor excluded) and their
    height. It TYPES when the left edge and the height hold while the right edge grows from under 60 % of the
    line (a line that zooms in grows in height too: DZ0du "to create fears out of nothing."). Each word then
    starts when the edge reaches it and gets `animation` {"type": "type-on", "reveal": [[offset, share]],
    "cursor": [[offset, x share or -1]]}."""
    lines = {}
    for it in items:
        if it.get("card_slot") is not None:
            lines.setdefault((it["card_slot"], tuple(it["line_box"])), []).append(it)
    if not lines:
        return
    spans = {s_["index"]: s_ for s_ in cards}
    want = {}
    for key in lines:
        s_ = spans[key[0]]
        for k in range(s_["start"], s_["end"]):
            want.setdefault(k, []).append(key)
    meas = {key: [] for key in lines}
    stop = max(want) + 1
    for k, f in enumerate(read_frames(video)):
        if k >= stop:
            break
        for key in want.get(k, []):
            lx0, ly0, lx1, ly1 = key[1]
            h = ly1 - ly0
            r = (max(0, lx0 - 2 * h), max(0, ly0 - h), min(f.shape[1], lx1 + 2 * h), min(f.shape[0], ly1 + h))
            crop = f[r[1]:r[3], r[0]:r[2]]
            bg = np.array(spans[key[0]]["card"]["rgb"], np.float32)
            ink = np.abs(crop.astype(np.float32) - bg).max(axis=2) > 60
            cur = ink & _cursor_px(crop)
            ink &= ~cur
            ink = cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)).astype(bool)
            if ink.sum() < 10:
                meas[key].append((k, None, None, None, None))
                continue
            ys, xs = np.nonzero(ink)
            cx = None
            if cur.sum() >= 0.2 * h * h:                 # a cursor block: where it stands
                cx = int(np.median(np.nonzero(cur)[1])) + r[0]
            meas[key].append((k, int(xs.min()) + r[0], int(xs.max()) + 1 + r[0],
                              int(np.percentile(ys, 98) - np.percentile(ys, 2)), cx))
    for key, its in lines.items():
        rows = [m for m in meas[key] if m[1] is not None]
        if len(rows) < 4:
            continue
        lx0, _, lx1, _ = key[1]
        W_ = lx1 - lx0
        hs = [m[3] for m in rows if m[2] - m[1] > 0.5 * W_]
        hfin = float(np.median(hs)) if hs else float(rows[-1][3])
        first = rows[0]
        typing = (first[2] - lx0 < 0.6 * W_ and abs(first[1] - lx0) <= 0.3 * hfin
                  and all(abs(m[1] - lx0) <= 0.3 * hfin for m in rows)
                  and all(m[3] >= 0.6 * hfin for m in rows if m[2] - m[1] > 2 * hfin))
        if not typing:
            _zoom(its, rows, key[1])
            continue
        edge, best = {}, lx0
        for k, x0_, x1_, h_, cx in rows:
            best = max(best, x1_)
            edge[k] = best                                # typing only adds letters
        cur_at = {m[0]: m[4] for m in meas[key]}
        for it in its:
            wx0, wx1 = it["box"][0], it["box"][2]
            sh = [(k, float(np.clip((e - wx0) / max(1, wx1 - wx0), 0, 1))) for k, e in sorted(edge.items())]
            on = [k for k, v in sh if v > 0.08]
            if not on:
                continue
            st0 = on[0]
            rev, lastv = [], -1.0
            for k, v in sh:
                if k < st0:
                    continue
                v = round(v, 3)
                if abs(v - lastv) >= 0.02 or (v >= 0.97 and lastv < 0.97):
                    rev.append([int(k - st0), 1.0 if v >= 0.97 else v])
                    lastv = v
                if v >= 0.97:
                    break
            # the cursor rides after the last word drawn so far
            cur = [[int(k - st0), round((c - wx0) / max(1, wx1 - wx0), 3) if c is not None and wx0 - 4 <= c <= wx1 + 0.8 * hfin else -1]
                   for k, c in sorted(cur_at.items()) if k >= st0]
            it["start"] = int(st0)
            it["animation"] = {"type": "type-on", "reveal": rev, "cursor": _runs(cur)}


def _zoom(its, rows, line):
    """A card line that grows in place (DZ0du "to create fears out of nothing.": ~15 % over 1.3 s): width and
    height both grow about one centre. Its words get `animation` {"type": "zoom", "scale": [[offset, share of
    the final size]], "center": [x, y]} (the line's centre, measured on the final frame)."""
    ws = [(k, (x1 - x0), (x0 + x1) / 2) for k, x0, x1, h, _ in rows]
    wf = float(np.median([w for _, w, _ in ws[-3:]]))
    if wf <= 0 or ws[0][1] > 0.95 * wf:
        return
    hs = [h for *_, h, _ in rows]
    if hs[0] > 0.97 * float(np.median(hs[-3:])):         # wider but not taller: not a zoom
        return
    lx0, ly0, lx1, ly1 = line
    sc, last = [], None
    for k, w, _ in ws:
        v = round(min(1.0, w / wf), 3)
        if last is None or abs(v - last) >= 0.005:
            sc.append([int(k - its[0]["start"]), v])
            last = v
    for it in its:
        it["animation"] = {"type": "zoom", "scale": sc, "center": [(lx0 + lx1) / 2, (ly0 + ly1) / 2]}


def _runs(seq):
    """[[offset, value]] keeping only the changes."""
    out = []
    for k, v in seq:
        if not out or out[-1][1] != v:
            out.append([k, v])
    return out


def _rows_of(res, y_off, band, W=None, min_conf=0.72, centred_conf=0.6):
    """RapidOCR detections (box, text, score) on a band crop -> caption rows [(y_mid, [(x0, y0, x1, y1, text,
    conf)])]: pieces whose height is a caption line's and whose centre is inside the band, joined by row. A short
    centred word ("bro", "do") reads with less confidence: centred on the frame it needs only `centred_conf`
    (a logo on a shirt off to the side does not pass)."""
    ps = []
    for b, t, s in res or []:
        s = float(s)
        t = " ".join(str(t).split())
        xs, ys = [p[0] for p in b], [p[1] for p in b]
        x0, x1, y0, y1 = int(min(xs)), int(max(xs)), int(min(ys)) + y_off, int(max(ys)) + y_off
        centred = W is not None and abs((x0 + x1) / 2 - W / 2) < 0.06 * W
        if s < (centred_conf if centred else min_conf) or sum(ch.isalnum() for ch in t) < 2:
            continue
        if not (band[0] <= (y0 + y1) / 2 <= band[1]):
            continue
        ps.append([x0, y0, x1, y1, t, s])
    if not ps:
        return []
    hm = float(np.median([p[3] - p[1] for p in ps]))
    ps = [p for p in ps if 0.6 * hm <= p[3] - p[1] <= 1.6 * hm]
    rows = []
    for p in sorted(ps, key=lambda p: (p[1] + p[3]) / 2):
        ym = (p[1] + p[3]) / 2
        if rows and abs(rows[-1][0] - ym) < 0.5 * hm:
            rows[-1][1].append(p)
        else:
            rows.append([ym, [p]])
    for r in rows:
        r[1].sort(key=lambda p: p[0])
    return rows


def _norm(t):
    import re
    return re.sub(r"[^a-z0-9 ]", "", t.lower().replace("'", "")).strip()


def _sim(a, b):
    import difflib
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    if a.replace(" ", "").startswith(b.replace(" ", "")) or b.replace(" ", "").startswith(a.replace(" ", "")):
        return 1.0                              # a line typing on: each read is a prefix of the next
    return difflib.SequenceMatcher(None, a.replace(" ", ""), b.replace(" ", "")).ratio()


def _tight(box, masks, cy0, persist=0.5):
    """The detector's line box has padding above and below the letters (a font fitted to it came out too big and too
    heavy: InterDisplay-Black at 55 px for DZ0du's ~38 px Medium-weight captions). Tighten it to the caption's own
    ink: bright marks present in >= half the caption's frames, inside the box; unchanged if too little holds."""
    if not masks:
        return box
    x0, y0, x1, y1 = box
    ys0, ys1 = max(0, (y0 - cy0) // S), max(0, (y1 - cy0) // S + 1)
    xs0, xs1 = max(0, x0 // S), x1 // S + 1
    ink = np.mean([m_[ys0:ys1, xs0:xs1] for m_ in masks], axis=0) >= persist
    rows = np.nonzero(ink.sum(axis=1) >= max(2, 0.01 * ink.shape[1]))[0]
    cols = np.nonzero(ink.any(axis=0))[0]
    if len(rows) < 3 or len(cols) < 3 or ink.sum() < 30:
        return box
    t = [xs0 * S + int(cols.min()) * S - 2, cy0 + (ys0 + int(rows.min())) * S - 2,
         xs0 * S + (int(cols.max()) + 1) * S + 2, cy0 + (ys0 + int(rows.max()) + 1) * S + 2]
    # never grow, and keep most of the width (a word lost to the water is still in the detector's box)
    if t[2] - t[0] < 0.8 * (x1 - x0):
        t[0], t[2] = x0, x1
    return [max(x0, t[0]), max(y0, t[1]), min(x1, t[2]), min(y1, t[3])]


def _joins(prev, cur):
    """The read `cur` continues the caption read as `prev`: alike text, or the same line typing on (the new read
    EXTENDS the old one). A shorter line that the old one starts with is a new caption ("what if..." after
    "what if we miss the flight?": joined as one, the glyph capture over both failed)."""
    a, b = _norm(prev).replace(" ", ""), _norm(cur).replace(" ", "")
    if a and b and (a.startswith(b) or b.startswith(a)):
        return len(b) >= len(a) - 1
    return _sim(prev, cur) >= 0.6


def band_ocr(video, tpl, band, step=4, skip=()):
    """Phrase captions over moving, bright footage (DZ0du: white words over white water and pale rock, where no
    ink mask holds): the text DETECTOR + reader on the caption band every `step` frames (it finds the words
    whatever is behind them), runs of alike reads = one caption, the change frame between two runs = where the
    band's bright marks change most, the caption's text = the read most of its samples agree with (the longest
    for a line that types on). `skip`: (start, end) spans to leave out (plain cards have their own reader).
    Returns text items (track "static", label "phrase caption"), one per word, boxes from the detector's line
    boxes split in proportion to the letters."""
    det = _detector()
    info = probe(video)
    W, H = info["w"], info["h"]
    n = tpl.get("n_frames") or info.get("nb_frames")
    by0, by1 = band
    bh = by1 - by0
    cy0, cy1 = max(0, int(by0 - 1.2 * bh)), min(H, int(by1 + 1.2 * bh))       # room for a second line
    core = (by0 - 0.9 * bh, by1 + 0.9 * bh)
    skipf = lambda k: any(a <= k < b for a, b in skip)  # noqa: E731
    reads, marks = {}, {}
    for k, f in enumerate(read_frames(video)):
        if k >= n:
            break
        crop = f[cy0:cy1]
        g = cv2.cvtColor(crop[::S, ::S], cv2.COLOR_RGB2GRAY)
        th = cv2.morphologyEx(g, cv2.MORPH_TOPHAT, np.ones((9, 9), np.uint8))
        marks[k] = (g > 185) & (th > 35)
        if k % step == 0 and not skipf(k):
            res, _ = det(np.ascontiguousarray(crop[..., ::-1]))
            reads[k] = _rows_of(res, cy0, core, W)
    ks = sorted(reads)
    text_of = {k: " / ".join(" ".join(p[4] for p in r[1]) for r in reads[k]) for k in ks}
    runs, cur = [], []
    for k in ks:
        t = text_of[k]
        if cur and t and _joins(text_of[cur[-1]], t) and k - cur[-1] <= 2 * step:
            cur.append(k)
            continue
        if cur:
            runs.append(cur)
        cur = [k] if t else []
    if cur:
        runs.append(cur)

    def change(lo, hi):
        """The frame in (lo, hi] where the band's marks change most (the caption switching)."""
        best, bk = -1.0, hi
        for k in range(lo + 1, hi + 1):
            if k not in marks or k - 1 not in marks:
                continue
            a, b = marks[k - 1], marks[k]
            d = float((a ^ b).sum()) / max(1.0, float((a | b).sum()))
            if d > best:
                best, bk = d, k
        return bk

    cuts = sorted({s_["start"] for s_ in tpl["slots"]})
    items = []
    for ri, r in enumerate(runs):
        prev_end = runs[ri - 1][-1] if ri else None
        nxt = runs[ri + 1][0] if ri + 1 < len(runs) else None
        if prev_end is not None and r[0] - prev_end <= 2 * step:
            a = change(prev_end, r[0])
        else:
            a = 0 if r[0] < step else change(max(0, r[0] - step), r[0])
        if nxt is not None and nxt - r[-1] <= 2 * step:
            b = change(r[-1], nxt)
        else:
            b = n if r[-1] + step >= n else change(r[-1], min(n - 1, r[-1] + step))
        for c in cuts:                       # a caption that switches on a cut switches exactly there
            if abs(c - a) <= 2:
                a = c
            if abs(c - b) <= 2:
                b = c
        if skipf((a + b) // 2) or b - a < 4:
            continue
        # the caption's text: the read most samples agree with; the longest when it types on
        cand = [k for k in r if reads[k]]
        typing = len(cand) >= 2 and all(_norm(text_of[x]).replace(" ", "") != _norm(text_of[y]).replace(" ", "")
                                         and _norm(text_of[y]).replace(" ", "").startswith(
                                             _norm(text_of[x]).replace(" ", "")[:max(1, len(_norm(text_of[x])) - 2)])
                                         for x, y in zip(cand, cand[1:]))
        def score(k):
            agree = sum(_sim(text_of[k], text_of[o]) >= 0.85 for o in cand)
            one = -sum(len(rr[1]) - 1 for rr in reads[k])          # one detector box per line reads cleanest
            conf = float(np.mean([p[5] for rr in reads[k] for p in rr[1]]))
            return (len(_norm(text_of[k])) if typing else agree, one, conf)
        kbest = max(cand, key=score)
        for li, (ym, ps) in enumerate(reads[kbest]):
            # one item per caption LINE, boxed by the detector: word boxes split out of it (by letter count or by
            # ink gaps over moving water) cut letters off the captured glyphs and off the painted-out plates
            text = " ".join(p[4] for p in ps).strip()
            if not text:
                continue
            box = [min(p[0] for p in ps), min(p[1] for p in ps), max(p[2] for p in ps), max(p[3] for p in ps)]
            box = _tight(box, [marks[k] for k in range(a, b) if k in marks], cy0)
            items.append({"colour": "white", "start": int(a), "end": int(b), "shot_end": int(b),
                          "box": box, "line_box": list(box), "word_in_line": 0, "line": li, "line_item": True,
                          "track": "static", "text": text,
                          "conf": round(100 * float(np.mean([p[5] for p in ps])), 1), "rgb": [255, 255, 255],
                          "label": "phrase caption (one line)", "reader": "band_ocr"})
    return items


_DET = None


def _band_ocr(crop, up=2, min_score=0.6):
    """Text lines in a band crop (RGB): RapidOCR detection + recognition on the crop scaled up `up` times (small
    caption text reads far better big). Returns [(text, score, [x0, y0, x1, y1] in crop px)]."""
    global _DET
    if _DET is None:
        from rapidocr_onnxruntime import RapidOCR
        _DET = RapidOCR()
    big = cv2.resize(np.ascontiguousarray(crop[..., ::-1]), None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC)
    res, _ = _DET(big)
    out = []
    for box, txt, sc in res or []:
        txt = " ".join(str(txt).split())
        if float(sc) < min_score or sum(ch.isalnum() for ch in txt) < 2:
            continue
        xs, ys = [p[0] / up for p in box], [p[1] / up for p in box]
        out.append((txt, float(sc), [int(min(xs)), int(min(ys)), int(round(max(xs))), int(round(max(ys)))]))
    return out


def _norm(t):
    import re
    return re.sub(r"[^a-z0-9]", "", t.lower())


def _rows(reads, line_h):
    """OCR pieces -> caption rows (pieces whose vertical centres are within half a line), each row
    (text joined left to right, mean score, union box, #pieces), top to bottom."""
    reads = [r for r in reads if 0.6 * line_h <= r[2][3] - r[2][1] <= 1.6 * line_h]
    rows = []
    for r in sorted(reads, key=lambda r: (r[2][1] + r[2][3]) / 2):
        c = (r[2][1] + r[2][3]) / 2
        for row in rows:
            if abs(c - row["c"]) < 0.5 * line_h:
                row["p"].append(r)
                break
        else:
            rows.append({"c": c, "p": [r]})
    out = []
    for row in rows:
        p = sorted(row["p"], key=lambda r: r[2][0])
        b = [min(r[2][0] for r in p), min(r[2][1] for r in p), max(r[2][2] for r in p), max(r[2][3] for r in p)]
        txt = p[0][0]
        for q, prev in zip(p[1:], p[:-1]):
            txt = _join_pieces(txt, q[0], q[2][0] < prev[2][2])
        out.append((txt, float(np.mean([r[1] for r in p])), b, len(p)))
    return out


def _join_pieces(a, b, overlap):
    """Two OCR pieces of one line, left to right. Detection boxes that overlap read the letters in between twice
    ("like when I t" + "travel", "experiences" + "s you have"): the side where the doubled letters are a
    fragment of their own (a 1-4 letter token) loses them."""
    a, b = a.rstrip(), b.lstrip()
    if overlap:
        for k in range(min(4, len(a), len(b)), 0, -1):
            if a[-k:].lower() != b[:k].lower():
                continue
            ta, tb = a.split()[-1], b.split()[0]
            if len(ta) == k and len(a.split()) > 1:
                return a[:-k].rstrip() + " " + b
            if len(tb) == k and len(b.split()) > 1:
                return a + " " + b[k:].lstrip()
    return a + " " + b


def _same_caption(a, b):
    """Two band reads (a before b) show the same caption: alike text, or b goes on from a (typing)."""
    from difflib import SequenceMatcher
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return False
    if na == nb or SequenceMatcher(None, na, nb).ratio() >= 0.8:
        return True
    return len(na) >= 3 and len(nb) > len(na) and nb.startswith(na)


def band_track(video, tpl, band, frange=None, step=3, pad=60):
    """Phrase captions in the caption band read by OCR, not by ink masks: every `step`th frame of the band (+-pad
    rows) is read (detection + recognition, 2x); reads whose text changes start a new caption; each boundary is
    then found to the frame by reading the frames in between. Works where the text's ink cannot be told from
    bright footage (white text over water or sky). Text that grows by prefix is typed (typewriter, with the frame
    where typing ends). Returns text items (track "static", label "phrase caption")."""
    info = probe(video)
    W, H = info["w"], info["h"]
    y0, y1 = max(0, band[0] - pad), min(H, band[1] + pad)
    a0, b0 = frange or (0, 10 ** 9)
    samp = {}
    for k, f in enumerate(read_frames(video)):
        if k >= b0:
            break
        if k >= a0 and (k - a0) % step == 0:
            samp[k] = _band_ocr(f[y0:y1])
    hs = [r[2][3] - r[2][1] for v in samp.values() for r in v]
    if len(hs) < 3:
        return []
    line_h = float(np.median(hs))
    rows = {k: _rows(v, line_h) for k, v in samp.items()}
    text_of = {k: " / ".join(r[0] for r in v) for k, v in rows.items()}
    # captions: runs of samples whose reads are the same caption (blank samples end a run)
    # (one blank or junk sample inside a caption does not end it: the next read decides)
    ks = sorted(rows)
    runs, cur = [], None
    for n, k in enumerate(ks):
        t = text_of[k]
        if not t and cur is not None and n + 1 < len(ks) and text_of[ks[n + 1]] and \
                _same_caption(text_of[cur[-1]], text_of[ks[n + 1]]):
            continue
        if cur is not None and not (t and _same_caption(text_of[cur[-1]], t)):
            runs.append(cur)
            cur = None
        if t:
            cur = (cur or []) + [k]
    if cur:
        runs.append(cur)
    runs = [r for r in runs if len(r) >= 2 or max(rr[1] for rr in rows[r[0]]) >= 0.7]
    if not runs:
        return []
    # each boundary to the frame: the frames between the last sample of one run and the next sample
    need = {}
    for r in runs:
        for k in range(r[0] - step + 1, r[0]):
            need[k] = r
        for k in range(r[-1] + 1, r[-1] + step):
            need[k] = r
    extra = {}
    for k, f in enumerate(read_frames(video)):
        if k > max(need, default=-1):
            break
        if k in need and k >= 0:
            extra[k] = " / ".join(r_[0] for r_ in _rows(_band_ocr(f[y0:y1]), line_h))
    spans = []
    for r in runs:
        ref = text_of[r[len(r) // 2]]
        s = r[0]
        while s - 1 in extra and extra[s - 1] and (_same_caption(extra[s - 1], ref) or _norm(extra[s - 1]) and
                                                   _norm(text_of[r[0]]).startswith(_norm(extra[s - 1]))) \
                and s - 1 > r[0] - step:
            s -= 1
        e = r[-1] + 1
        while e in extra and extra[e] and _same_caption(ref, extra[e]) and e < r[-1] + step:
            e += 1
        spans.append((s, e, r))
    for i in range(1, len(spans)):            # neighbours never overlap
        if spans[i][0] < spans[i - 1][1]:
            spans[i] = (spans[i - 1][1], spans[i][1], spans[i][2])
    # the frames to measure each caption on
    want = {}
    for s, e, r in spans:
        best = max(r, key=lambda k: (len(_norm(text_of[k])), all(row[3] == 1 for row in rows[k]),
                                     np.mean([row[1] for row in rows[k]])))
        want.setdefault(best, []).append((s, e, r))
    items = []
    for k, f in enumerate(read_frames(video)):
        if k > max(want):
            break
        for s, e, r in want.get(k, []):
            items += _caption_items(f, y0, k, rows, text_of, s, e, r, line_h)
    # one caption style per reel: a word whose polarity was a close call takes the majority's
    sure = [it["colour"] for it in items if it.pop("_clear")]
    if sure:
        maj = max(set(sure), key=sure.count)
        for it in items:
            if it.pop("_unsure", False) and it["colour"] != maj:
                it["colour"] = maj
                it["rgb"] = it.pop("_rgb_" + maj)
    for it in items:
        it.pop("_rgb_white", None)
        it.pop("_rgb_black", None)
    return items


def _caption_items(f, y0, k, rows, text_of, s, e, r, line_h):
    """Word items for one band caption read best on frame k: per row, the text (most common clean read of the
    run; a row that was always read in pieces is read again whole), the ink box, words split at the ink gaps."""
    from collections import Counter
    lens = [len(_norm(text_of[q])) for q in r]
    typed = lens[0] < 0.7 * max(lens) and lens == sorted(lens)
    typed_end = next((q for q in r if len(_norm(text_of[q])) >= max(lens)), r[-1])
    out = []
    for ri, (t, sc, b, npieces) in enumerate(rows[k]):
        cands, first = Counter(), {}
        for q in r:
            for row in rows[q]:
                if abs((row[2][1] + row[2][3]) / 2 - (b[1] + b[3]) / 2) < 0.5 * line_h:
                    cands[_norm(row[0])] += row[1]
                    first.setdefault(_norm(row[0]), row[0])
        text = t if typed or not cands else first[cands.most_common(1)[0][0]]
        # the ink inside the detected box: thin marks brighter (or darker) than their surroundings
        X0, Y0, X1, Y1 = b[0], y0 + b[1], b[2], y0 + b[3]
        crop = f[Y0:Y1, X0:X1]
        g = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
        ker = np.ones((15, 15), np.uint8)
        light = cv2.morphologyEx(g, cv2.MORPH_TOPHAT, ker)
        dark = cv2.morphologyEx(g, cv2.MORPH_BLACKHAT, ker)
        # polarity: the true ink breaks into letter-sized pieces; the other polarity's marks are the gaps between
        # letters, which run into the background (white caption with a shadow, over bright water, on a black card:
        # all count right). A close call (< 2x) takes the reel's majority below.
        def _letters(m_):
            n_, _, st_, _ = cv2.connectedComponentsWithStats(m_.astype(np.uint8), 8)
            return sum(1 for q in range(1, n_) if 0.3 * g.shape[0] <= st_[q, 3] <= 1.15 * g.shape[0] and st_[q, 4] >= 6)
        nw, nb = _letters(light > 35), _letters(dark > 35)
        white = nw >= nb
        clear = max(nw, nb) >= 4 and max(nw, nb) >= 2 * max(1, min(nw, nb))   # a 2-3 letter word decides nothing
        alt = {}
        for name, im in (("white", light), ("black", dark)):
            m_ = im > 35
            if m_.any():                 # the stroke cores (brightest / darkest 30 %), not the edges' blend
                px = crop[m_].astype(np.float32)
                lum = px @ np.array([0.299, 0.587, 0.114], np.float32)
                core = px[lum >= np.percentile(lum, 70)] if name == "white" else px[lum <= np.percentile(lum, 30)]
                alt[name] = [int(v) for v in np.median(core, axis=0)]
            else:
                alt[name] = [255, 255, 255] if name == "white" else [0, 0, 0]
        ink = (light if white else dark) > 35
        ink = cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)).astype(bool)
        if ink.sum() < 20:
            continue
        # rows: the line's body (rows with a real share of the ink; footage specks above/below do not count)
        rc = ink.sum(axis=1)
        ys_ = np.nonzero(rc >= 0.12 * rc.max())[0]
        ink[:ys_.min()] = False
        ink[ys_.max() + 1:] = False
        xs_ = np.nonzero(ink.any(axis=0))[0]
        lx0, lx1, ly0, ly1 = X0 + int(xs_.min()), X0 + int(xs_.max()) + 1, Y0 + int(ys_.min()), Y0 + int(ys_.max()) + 1
        rgb = alt["white" if white else "black"]
        parts = text.split()
        if not parts:
            continue
        sub = ink[ly0 - Y0:ly1 - Y0, lx0 - X0:lx1 - X0]
        spans_ = _word_spans(sub)
        if len(spans_) != len(parts):
            tot = sum(len(p_) for p_ in parts) + 0.6 * (len(parts) - 1)
            spans_, x = [], 0.0
            for p_ in parts:
                w_ = (lx1 - lx0) * len(p_) / tot
                spans_.append((int(x), int(x + w_)))
                x += w_ + (lx1 - lx0) * 0.6 / tot
        # never cut a letter: each letter-sized ink piece goes to the word whose span holds its centre, and the
        # word's box grows to cover its pieces (a proportional split used to slice "mind" into "mincl")
        n_, lab_, st_, _ = cv2.connectedComponentsWithStats(sub.astype(np.uint8), 8)
        grown = [list(sp) for sp in spans_]
        for q in range(1, n_):
            qx, qw = int(st_[q, 0]), int(st_[q, 2])
            if st_[q, 4] < 4 or qw > 0.6 * sub.shape[1]:
                continue
            c_ = qx + qw / 2
            j = min(range(len(spans_)), key=lambda j: 0 if spans_[j][0] <= c_ < spans_[j][1] else
                    min(abs(c_ - spans_[j][0]), abs(c_ - spans_[j][1])))
            grown[j][0], grown[j][1] = min(grown[j][0], qx), max(grown[j][1], qx + qw)
        for j in range(1, len(grown)):          # neighbours meet at most halfway into their gap
            if grown[j][0] < grown[j - 1][1]:
                mid = (spans_[j - 1][1] + spans_[j][0]) // 2
                grown[j - 1][1], grown[j][0] = max(grown[j - 1][0] + 1, mid), mid
        spans_ = [tuple(g_) for g_ in grown]
        for i, (p_, (sx0, sx1)) in enumerate(zip(parts, spans_)):
            it = {"colour": "white" if white else "black", "start": int(s), "end": int(e), "shot_end": int(e),
                  "box": [lx0 + int(sx0), ly0, lx0 + int(sx1), ly1], "line_box": [lx0, ly0, lx1, ly1],
                  "word_in_line": i, "row": ri, "track": "static", "text": p_, "conf": round(100 * sc, 1),
                  "rgb": rgb, "label": "phrase caption", "read": "band", "_clear": clear, "_unsure": not clear,
                  "_rgb_white": alt["white"], "_rgb_black": alt["black"]}
            if typed:
                # typed left to right: this word starts when the typing reaches it
                n_all = sum(len(q) for q in parts)
                done = sum(len(q) for q in parts[:i])
                rate = (typed_end - s) / max(1, n_all)
                it["start"] = int(round(s + done * rate))
                it["animation"] = {"type": "type", "frames": max(1, int(round(len(p_) * rate))),
                                   "rate": round(rate, 3), "cursor": True}
                it["last_typed"] = i == len(parts) - 1
            out.append(it)
    return out
