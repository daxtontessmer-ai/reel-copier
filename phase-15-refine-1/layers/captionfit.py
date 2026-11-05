"""Phase 15: fit your caption into the original's text box, inside the Reels safe area.

Layer 5 (static text) and Layer 13 (animated text) used `carousel.layout`. That estimated glyph widths
as 0.6 x font size, stopped shrinking at half the original size and only kept text 10 px inside the
frame, so longer wording ran off the screen. `fit()` returns the same dict (lines, size, pitch, top,
anchor, height) and:

1. **Measures** every word with the real font (drawtext's own text_w, at a reference size; widths
   scale linearly with size), then checks the final lines exactly at the chosen size.
2. **Wraps** greedily to the safe-area width, balanced over the line count, and **shrinks** until the
   block fits: first more lines (up to the original's + 1) at <= 15 % smaller, then smaller type with
   up to MAX_LINES lines, down to MIN_SIZE px. The block stays at most BLOCK_GROW x the original box's
   height (or BLOCK_SHARE of the screen). Only at MIN_SIZE is a word longer than a line broken.
3. **Places** the block like the original (same alignment; top / middle / bottom of the box), then
   moves it inside the safe area: SAFE_X of the width on each side, SAFE_TOP / SAFE_BOTTOM of the
   height (Instagram's header and caption/buttons), counting the label box's padding.

Stdlib + ffmpeg only.
"""

import math

from . import carousel as car

SAFE_X = 0.06              # side margins (share of the width)
SAFE_TOP = 0.08            # top margin (share of the height): the Reels header
SAFE_BOTTOM = 0.16         # bottom margin: caption, music line and buttons
MAX_LINES = 5
MIN_SIZE = 30              # px at 1080 wide: smaller is unreadable on a phone
REF_SIZE = 100             # words are measured at this size, then scaled
FIRST_SHRINK = 0.85        # before going below this share of the original size, try one more line
BLOCK_GROW = 2.5           # the block may grow to this many times the original box's height ...
BLOCK_SHARE = 0.22         # ... or this share of the screen, whichever is bigger
BOX_PAD = 0.3              # drawtext boxborderw = 0.3 x size (Layer 5's label box)
FALLBACK_CHAR_W = {"bold": 0.66, "regular": 0.58}   # if drawtext can't be measured


def safe_area(W, H):
    return SAFE_X * W, SAFE_TOP * H, (1 - SAFE_X) * W, (1 - SAFE_BOTTOM) * H


class _Ruler:
    """Text widths at any size from one measurement of each word at REF_SIZE."""

    def __init__(self, font, weight="bold"):
        self.font, self.cache = font, {}
        self.char_w = FALLBACK_CHAR_W.get(weight, 0.62)
        self.space = None

    def measure(self, words):
        todo = [w for w in dict.fromkeys(words) if w not in self.cache]
        if self.space is None:
            todo += ["x x", "xx"]
        if todo and self.font:
            try:
                from . import textanim
                got = textanim.text_widths(self.font, REF_SIZE, todo)
            except Exception:              # no drawtext: estimate
                got = {}
        else:
            got = {}
        for w in todo:
            self.cache[w] = got.get(w) or len(w) * self.char_w * REF_SIZE
        if self.space is None:
            self.space = max(0.15 * REF_SIZE, self.cache["x x"] - self.cache["xx"])

    def line(self, words, size):
        return (sum(self.cache[w] for w in words) + self.space * max(0, len(words) - 1)) * size / REF_SIZE

    def exact(self, lines, size):
        if not self.font:
            return {l: self.line(l.split(), size) for l in lines}
        try:
            from . import textanim
            return textanim.text_widths(self.font, size, lines)
        except Exception:
            return {l: self.line(l.split(), size) for l in lines}


def _break_word(word, ruler, size, room):
    """Split a word that is wider than a whole line into pieces that fit."""
    ruler.measure(list(word))                      # every character once (one ffmpeg call)
    out, cur, w = [], "", 0.0
    for ch in word:
        cw = ruler.cache[ch] * size / REF_SIZE
        if cur and w + cw > room:
            out.append(cur)
            cur, w = ch, cw
        else:
            cur, w = cur + ch, w + cw
    if cur:
        out.append(cur)
    ruler.measure(out)
    return out


def _wrap(words, ruler, size, room):
    """Greedy lines that fit `room` px at `size`, then re-balanced over the same line count."""
    lines, cur = [], []
    for w in words:
        if cur and ruler.line(cur + [w], size) > room:
            lines.append(cur)
            cur = [w]
        else:
            cur = cur + [w]
    if cur:
        lines.append(cur)
    n = len(lines)
    if n > 1:
        # balance: aim every line at the average width, never wider than room
        total = ruler.line(words, size)
        target = total / n
        bal, cur = [], []
        for k, w in enumerate(words):
            left_lines = n - len(bal)
            if cur and left_lines > 1 and (ruler.line(cur + [w], size) > room
                                          or ruler.line(cur + [w], size) > target * 1.12):
                bal.append(cur)
                cur = [w]
            else:
                cur = cur + [w]
        bal.append(cur)
        if len(bal) == n and all(ruler.line(l, size) <= room for l in bal):
            lines = bal
    return lines


def fit(c, it, text, font=None):
    """Lines, font size and positions (output px) of one text item with your wording, kept inside the
    safe area. Same keys as `carousel.layout`, plus width, safe and fitted (what was changed)."""
    W, H = c["width"], c["height"]
    if font is None:
        bold, regular = car._font_files()
        font = bold if it.get("weight", "bold") == "bold" else (regular or bold)
    sx0, sy0, sx1, sy1 = safe_area(W, H)
    size0 = max(MIN_SIZE, int(round(it["font_size"])))
    orig_lines = max(1, len(it.get("lines") or [1]))
    pitch_em = it.get("line_pitch", size0 * 1.2) / max(1, it["font_size"])
    line_em = it.get("line_em", car.LINE_EM)
    pad_k = BOX_PAD if it.get("box") else 0.04          # label box padding, else a little for outlines
    ruler = _Ruler(font, it.get("weight", "bold"))

    explicit = "\n" in text
    paras = [p.split() for p in text.split("\n")] if explicit else [text.split()]
    words = [w for p in paras for w in p]
    if not words:
        return {"lines": [], "size": size0, "pitch": pitch_em * size0, "top": sy0, "anchor": W / 2,
                "height": 0, "width": 0, "safe": [sx0, sy0, sx1, sy1], "fitted": {}}
    ruler.measure(words)

    max_h = min(sy1 - sy0, max(BLOCK_GROW * it["h"] * H, BLOCK_SHARE * H))

    def attempt(size, max_lines):
        pad = pad_k * size
        room = (sx1 - sx0) - 2 * pad
        lines, broke = [], False
        for p in paras:
            ws = []
            for w in p:
                if ruler.line([w], size) > room:
                    broke = True
                    ws += _break_word(w, ruler, size, room) if size <= MIN_SIZE else [w]
                else:
                    ws.append(w)
            lines += _wrap(ws, ruler, size, room) if ws else [[]]
        pitch = pitch_em * size
        height = (len(lines) - 1) * pitch + line_em * size + 2 * pad
        ok = len(lines) <= max_lines and height <= max_h and (not broke or size <= MIN_SIZE)
        return ok, [" ".join(l) for l in lines], pitch

    size, chosen = size0, None
    k = 0
    while True:
        size = max(MIN_SIZE, int(size0 * (0.96 ** k)))
        cap = orig_lines + 1 if size >= FIRST_SHRINK * size0 else MAX_LINES
        if explicit:
            cap = max(cap, len(paras))
        ok, lines, pitch = attempt(size, cap)
        if ok or size == MIN_SIZE:
            chosen = (size, lines, pitch)
            break
        k += 1
    size, lines, pitch = chosen
    # exact check at the chosen size (kerning, real advance widths)
    pad = pad_k * size
    room = (sx1 - sx0) - 2 * pad
    widths = ruler.exact(lines, size)
    widest = max(widths.values(), default=0)
    if widest > room and size > MIN_SIZE:
        size = max(MIN_SIZE, int(size * room / widest))
        pad = pad_k * size
        pitch = pitch_em * size
        widths = ruler.exact(lines, size)
        widest = max(widths.values(), default=0)
    height = (len(lines) - 1) * pitch + line_em * size

    # place like the original, then inside the safe area
    bx0, by0, bw, bh = it["x"] * W, it["y"] * H, it["w"] * W, it["h"] * H
    pos = it.get("position", "top")
    top = by0 + bh - height if pos == "bottom" else by0 + bh / 2 - height / 2 if pos == "middle" else by0
    top = max(sy0 + pad, min(sy1 - pad - height, top))
    align = it.get("align", "center")
    anchor = {"left": bx0, "center": bx0 + bw / 2, "right": bx0 + bw}.get(align, bx0 + bw / 2)
    lo, hi = sx0 + pad, sx1 - pad
    if align == "left":
        anchor = max(lo, min(hi - widest, anchor))
    elif align == "right":
        anchor = max(lo + widest, min(hi, anchor))
    else:
        anchor = max(lo + widest / 2, min(hi - widest / 2, anchor))
    fitted = {}
    if size < it["font_size"]:
        fitted["shrunk_from"] = int(round(it["font_size"]))
    if len(lines) != orig_lines:
        fitted["lines_from"] = orig_lines
    return {"lines": lines, "size": int(size), "pitch": pitch, "top": top, "anchor": anchor, "height": height,
            "width": widest, "widths": widths, "safe": [sx0, sy0, sx1, sy1], "fitted": fitted,
            "line_em": line_em}


def inside_safe(lay, align, W, H, pad=0.0):
    """True if every line of a fitted layout lies inside the safe area (for tests and checks)."""
    sx0, sy0, sx1, sy1 = safe_area(W, H)
    for i, l in enumerate(lay["lines"]):
        w = lay["widths"].get(l, 0)
        x0 = {"left": lay["anchor"], "center": lay["anchor"] - w / 2, "right": lay["anchor"] - w}[align]
        if x0 < sx0 - 1 or x0 + w > sx1 + 1:
            return False
    return lay["top"] >= sy0 - 1 and lay["top"] + lay["height"] <= sy1 + 1


def block_rect(lay, align):
    """(x0, y0, x1, y1) of a fitted block in output px."""
    w = lay.get("width", 0)
    x0 = {"left": lay["anchor"], "center": lay["anchor"] - w / 2, "right": lay["anchor"] - w}.get(align, lay["anchor"] - w / 2)
    return x0, lay["top"], x0 + w, lay["top"] + lay["height"]


def _hit(a, b, gap):
    return a[0] < b[2] + gap and b[0] < a[2] + gap and a[1] < b[3] + gap and b[1] < a[3] + gap


def _free_top(want, height, occupied, lo, hi):
    """The top closest to `want` where [top, top + height] avoids every occupied (y0, y1) band, or None."""
    bands = sorted(occupied)
    gaps, y = [], lo
    for b0, b1 in bands:
        if b0 > y:
            gaps.append((y, b0))
        y = max(y, b1)
    if hi > y:
        gaps.append((y, hi))
    best = None
    for g0, g1 in gaps:
        if g1 - g0 >= height:
            top = max(g0, min(g1 - height, want))
            if best is None or abs(top - want) < abs(best - want):
                best = top
    return best


def fit_all(c, items, text_of, font_of):
    """fit() for every item with wording, then captions that are on screen at the same time are kept
    from overlapping: each caption takes the free band (between the captions already placed that it
    would touch) closest to its own place, inside the safe area; if no band is tall enough it is
    shrunk (down to MIN_SIZE). Returns {item id: layout}; a moved layout has `moved_from`."""
    W, H = c["width"], c["height"]
    sx0, sy0, sx1, sy1 = safe_area(W, H)
    lays, placed = {}, []
    for it in sorted(items, key=lambda i: (i["start"], i["id"])):
        text = text_of(it)
        if not text:
            continue
        align = it.get("align", "center")
        live = [r for p, r in placed if p["start"] < it["end"] - 1e-3 and it["start"] < p["end"] - 1e-3]
        cur = it
        for _ in range(6):
            lay = fit(c, cur, text, font_of(it))
            gap = 0.25 * lay["size"]
            x0, _, x1, _ = block_rect(lay, align)
            occ = [(r[1] - gap, r[3] + gap) for r in live if x0 < r[2] + gap and r[0] < x1 + gap]
            top = _free_top(lay["top"], lay["height"], occ, sy0, sy1) if occ else lay["top"]
            if top is not None:
                break
            if lay["size"] <= MIN_SIZE:
                lay["overlaps"] = True
                top = lay["top"]
                break
            cur = dict(cur, font_size=max(MIN_SIZE, lay["size"] * 0.8))
        if abs(top - lay["top"]) > 0.5:
            lay["moved_from"] = round(lay["top"], 1)
            lay["top"] = top
        if cur is not it:
            lay["fitted"]["shrunk_from"] = int(round(it["font_size"]))
        lays[it["id"]] = lay
        placed.append((it, block_rect(lay, align)))
    return lays
