"""Layer 4 add-on: copy an Instagram carousel (swipe-left photo post) into a blank template.

Input: the downloaded slides, or phone screenshots of them, in swipe order.
Output: a carousel template JSON with the same number of slides and the same aspect ratio,
and for every slide its text blocks as editable placeholders (position, size, line count,
colour, box, weight, alignment). You drop in your photos, type your wording, and `export`
writes numbered JPGs/PNGs at Instagram's size, ready to post as a carousel.

Everything is ffmpeg + Python stdlib. There is **no OCR** here (no local OCR engine is allowed
in this phase), so the *wording* can't be read from the pixels: each block gets a placeholder
("line 1: ~3 words") and the real wording comes from you (page, `carousel text`, or a
`<slide>.txt` file next to the slide). Placement, size and style are measured.

How it measures (all on the slide scaled to 540 px wide):
  screenshot crop   Instagram shows the post edge to edge, while app chrome (header, icons,
                    caption) has side margins. Rows whose outer columns differ from the app's
                    background colour are post rows; the longest run of them, snapped to the
                    nearest Instagram aspect, is the slide. A file already at a post aspect
                    (1:1, 4:5, 3:4, 1.91:1) is used as is.
  text lines        pixels with a strong luma step (>= EDGE) are counted in 6x6 cells; dense
                    cells with high contrast are joined along rows (letters -> words -> lines),
                    split into lines at empty rows, and kept only if they look like type: two
                    tones (stroke + background) with a consistent stroke colour and >= 4 strokes
                    across the middle row.
  blocks            lines that are close vertically, similar in height and overlapping
                    horizontally form one block (a title, a paragraph).
  style             font size from the line height, text colour = the minority tone, a box if
                    the block sits on a uniform patch that differs from its surroundings, bold
                    from the stroke width, alignment from the line edges.
"""

import json
import math
import os
import shutil
import subprocess
import tempfile

from . import media

VERSION = 1
ASPECTS = {"1:1": (1080, 1080), "4:5": (1080, 1350), "3:4": (1080, 1440), "1.91:1": (1080, 566)}
SLIDE_TOLERANCE = 0.03     # a file within 3 % of a post aspect is a slide, not a screenshot
SNAP_TOLERANCE = 0.08      # a found post area within 8 % of an aspect is snapped to it
MAX_SLIDES = 20            # Instagram's carousel limit

CROP_W = 360               # screenshot analysis width
UI_DIFF = 28               # colour distance from the app background that counts as post
A_W = 540                  # text analysis width
EDGE = 60                  # luma step over 2 px that counts as a stroke edge
CELL = 6
CELL_EDGES = 5             # edge pixels per cell ...
CELL_RANGE = 70            # ... and luma range in the cell
LONG_RUN = 60              # straight edge runs this long (px at 540) are borders, not type
JOIN_GAP = 4               # cells bridged along a row (letter and word gaps)
MIN_LINE_H = 7             # analysis px (14 px at 1080)
TWO_TONE = 60              # luma separation of stroke and background
STROKE_STD = 0.22          # stroke tone consistency: luma std <= this x the two tones' separation
MIN_STROKES = 4            # stroke crossings along the line's middle rows
LINE_EM = 0.75             # measured line height / font size: capitals or no descenders ...
LINE_EM_DESC = 0.92        # ... and lowercase with descenders (calibrated on DejaVu Sans Bold)
CHAR_W = 0.60              # average glyph width / font size (for fitting your wording)
BOLD_RATIO = 0.14          # stroke width / font size at or above this = bold (regular ~0.10, bold ~0.19)


class CarouselError(ValueError):
    pass


# ------------------------------------------------------------------ image io

def image_size(path):
    info = media.probe(path)
    if "width" not in info:
        raise CarouselError(f"{os.path.basename(path)} is not an image")
    return info["width"], info["height"]


def decode_rgb(path, w, h, crop=None):
    """One frame of an image as rgb24 bytes at w x h (optionally cropped first: x, y, cw, ch)."""
    vf = f"crop={crop[2]}:{crop[3]}:{crop[0]}:{crop[1]}," if crop else ""
    cmd = [media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", path, "-frames:v", "1",
           "-vf", f"{vf}scale={w}:{h}:flags=area,format=rgb24", "-f", "rawvideo", "-"]
    res = subprocess.run(cmd, capture_output=True)
    if res.returncode != 0 or len(res.stdout) < w * h * 3:
        raise CarouselError(f"ffmpeg could not read {path}: {res.stderr.decode(errors='replace').strip()}")
    return res.stdout[:w * h * 3]


def _gray(rgb):
    return [(299 * r + 587 * g + 114 * b) // 1000 for r, g, b in zip(rgb[0::3], rgb[1::3], rgb[2::3])]


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(c)))) for c in rgb)


def _rgb_of_hex(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def nearest_aspect(w, h):
    r = w / h
    name = min(ASPECTS, key=lambda k: abs(math.log(r / (ASPECTS[k][0] / ASPECTS[k][1]))))
    want = ASPECTS[name][0] / ASPECTS[name][1]
    return name, abs(r / want - 1)


# ------------------------------------------------------------------ screenshot -> post area

def _mode_colour(pixels):
    """Most common colour (quantised to 16 levels per channel) and the mean of its members."""
    bins = {}
    for p in pixels:
        k = (p[0] >> 4, p[1] >> 4, p[2] >> 4)
        e = bins.get(k)
        if e is None:
            bins[k] = [1, p[0], p[1], p[2]]
        else:
            e[0] += 1
            e[1] += p[0]
            e[2] += p[1]
            e[3] += p[2]
    n, r, g, b = max(bins.values())
    return (r / n, g / n, b / n), n / max(1, len(pixels))


def _dist(a, b):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def find_post(path):
    """Crop box (x, y, w, h) in source pixels, whether it's a screenshot, the aspect name, and
    warnings."""
    sw, sh = image_size(path)
    name, off = nearest_aspect(sw, sh)
    if off <= SLIDE_TOLERANCE:
        return (0, 0, sw, sh), False, name, []
    w = CROP_W
    h = max(1, int(round(w * sh / sw)))
    rgb = decode_rgb(path, w, h)
    px = lambda x, y: tuple(rgb[(y * w + x) * 3:(y * w + x) * 3 + 3])  # noqa: E731
    band = max(2, h // 12)   # status bar / header and the bottom nav are app chrome
    bg, _ = _mode_colour([px(x, y) for y in list(range(band)) + list(range(h - band, h)) for x in range(0, w, 3)])
    post = []
    for y in range(h):
        edge = [px(x, y) for x in (0, 1, 2, w - 3, w - 2, w - 1)]
        post.append(sum(_dist(p, bg) > UI_DIFF for p in edge) >= 2)
    # longest run of post rows (bridging gaps of up to 2 rows)
    best, start, gap = (0, 0, 0), None, 0
    for y, on in enumerate(post + [False] * 3):
        if on:
            if start is None:
                start = y
            gap, end = 0, y
        elif start is not None:
            gap += 1
            if gap > 2:
                if end - start + 1 > best[0]:
                    best = (end - start + 1, start, end)
                start, gap = None, 0
    run, y0, y1 = best
    warnings = []
    if run < 0.2 * h:
        warnings.append(f"{os.path.basename(path)}: couldn't find the post inside the screenshot "
                        f"(the post's edges match the app background); using the whole image. "
                        f"Pass --crop X,Y,W,H to set it.")
        return (0, 0, sw, sh), True, name, warnings
    k = sw / w
    top, height = int(round(y0 * k)), int(round(run * k))
    name, off = nearest_aspect(sw, height)
    if off <= SNAP_TOLERANCE:
        want = int(round(sw * ASPECTS[name][1] / ASPECTS[name][0]))
        top = max(0, min(sh - want, top + (height - want) // 2 if off > 0.02 else top))
        height = min(want, sh - top)
    else:
        warnings.append(f"{os.path.basename(path)}: post area {sw}x{height} isn't an Instagram aspect; "
                        f"using {name}")
    return (0, top, sw, height), True, name, warnings


def parse_crop(text):
    try:
        x, y, w, h = (int(v) for v in text.split(","))
    except ValueError:
        raise CarouselError("--crop must be X,Y,W,H in source pixels")
    if w <= 0 or h <= 0 or x < 0 or y < 0:
        raise CarouselError("--crop must have positive width and height")
    return x, y, w, h


# ------------------------------------------------------------------ text detection

def _edges(g, w, h):
    """Per-pixel stroke-edge flags (bytearray)."""
    e = bytearray(w * h)
    for y in range(1, h - 1):
        row = y * w
        for x in range(1, w - 1):
            i = row + x
            if abs(g[i + 1] - g[i - 1]) >= EDGE or abs(g[i + w] - g[i - w]) >= EDGE:
                e[i] = 1
    return e


def _drop_long_runs(e, w, h, run=LONG_RUN):
    """Remove straight edge runs longer than any glyph stroke: the borders of a label box, a
    frame or a horizon. (A tight box is handled later by `_trim`.)"""
    kill = []
    for y in range(h):
        row, x = y * w, 0
        while x < w:
            if e[row + x]:
                x1 = x
                while x1 < w and e[row + x1]:
                    x1 += 1
                if x1 - x >= run:
                    kill.extend(range(row + x, row + x1))
                x = x1
            else:
                x += 1
    for x in range(w):
        y = 0
        while y < h:
            if e[y * w + x]:
                y1 = y
                while y1 < h and e[y1 * w + x]:
                    y1 += 1
                if y1 - y >= run:
                    kill.extend(k * w + x for k in range(y, y1))
                y = y1
            else:
                y += 1
    for i in kill:
        e[i] = 0


def _cells(g, e, w, h):
    cw, ch = w // CELL, h // CELL
    grid = bytearray(cw * ch)
    for cy in range(ch):
        for cx in range(cw):
            n, lo, hi = 0, 255, 0
            for y in range(cy * CELL, cy * CELL + CELL):
                i = y * w + cx * CELL
                n += sum(e[i:i + CELL])
                seg = g[i:i + CELL]
                lo, hi = min(lo, min(seg)), max(hi, max(seg))
            if n >= CELL_EDGES and hi - lo >= CELL_RANGE:
                grid[cy * cw + cx] = 1
    # join letters and words along rows
    for cy in range(ch):
        row = cy * cw
        last = None
        for cx in range(cw):
            if grid[row + cx]:
                if last is not None and 1 < cx - last <= JOIN_GAP + 1:
                    for k in range(last + 1, cx):
                        grid[row + k] = 2
                last = cx
    return grid, cw, ch


def _components(grid, cw, ch):
    seen = bytearray(cw * ch)
    comps = []
    for start in range(cw * ch):
        if not grid[start] or seen[start]:
            continue
        stack, seen[start] = [start], 1
        x0 = x1 = start % cw
        y0 = y1 = start // cw
        while stack:
            i = stack.pop()
            x, y = i % cw, i // cw
            x0, x1, y0, y1 = min(x0, x), max(x1, x), min(y0, y), max(y1, y)
            for j in ((i - 1) if x > 0 else -1, (i + 1) if x < cw - 1 else -1, i - cw, i + cw):
                if 0 <= j < cw * ch and grid[j] and not seen[j]:
                    seen[j] = 1
                    stack.append(j)
        comps.append((x0 * CELL, y0 * CELL, (x1 + 1) * CELL, (y1 + 1) * CELL))
    return comps


def _split_lines(e, w, box):
    """Split a component box into text lines at rows without edges."""
    x0, y0, x1, y1 = box
    counts = [sum(e[y * w + x0:y * w + x1]) for y in range(y0, y1)]
    lines, start, quiet = [], None, 0
    for k, c in enumerate(counts + [0, 0]):
        if c >= 2:
            if start is None:
                start = k
            quiet, end = 0, k
        elif start is not None:
            quiet += 1
            if quiet >= 2:
                lines.append((start + y0, end + y0 + 1))
                start, quiet = None, 0
    out = []
    for ly0, ly1 in lines:
        cols = [x for x in range(x0, x1) if any(e[y * w + x] for y in range(ly0, ly1))]
        if cols:
            out.append((cols[0], ly0, cols[-1] + 1, ly1))
    return out


def _merge_row_pieces(lines):
    """Join pieces of one text line that the cell grid split (a wide word gap, a digit)."""
    lines = sorted(lines)
    merged = True
    while merged:
        merged = False
        for i, a in enumerate(lines):
            for j in range(i + 1, len(lines)):
                b = lines[j]
                ov = min(a[3], b[3]) - max(a[1], b[1])
                lh = max(a[3] - a[1], b[3] - b[1])
                gap = max(a[0], b[0]) - min(a[2], b[2])
                if ov >= 0.5 * min(a[3] - a[1], b[3] - b[1]) and gap <= lh:
                    lines[i] = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))
                    del lines[j]
                    merged = True
                    break
            if merged:
                break
    return lines


def _two_means(vals):
    lo, hi = float(min(vals)), float(max(vals))
    for _ in range(8):
        mid = (lo + hi) / 2
        a = [v for v in vals if v < mid]
        b = [v for v in vals if v >= mid]
        if not a or not b:
            break
        lo, hi = sum(a) / len(a), sum(b) / len(b)
    mid = (lo + hi) / 2
    return lo, hi, mid


def _trim(g, w, line, mid):
    """Shrink a line box past rows/columns that are one tone only: the edge of a tight label
    box, or the photo just outside it, which the edge map counts as part of the line."""
    x0, y0, x1, y1 = line

    def mixed(pix):
        dark = sum(v < mid for v in pix) / len(pix)
        return 0.03 < dark < 0.97
    for _ in range(2):
        while x1 - x0 > 2 and not mixed([g[y * w + x0] for y in range(y0, y1)]):
            x0 += 1
        while x1 - x0 > 2 and not mixed([g[y * w + x1 - 1] for y in range(y0, y1)]):
            x1 -= 1
        while y1 - y0 > 2 and not mixed(g[y0 * w + x0:y0 * w + x1]):
            y0 += 1
        while y1 - y0 > 2 and not mixed(g[(y1 - 1) * w + x0:(y1 - 1) * w + x1]):
            y1 -= 1
    return x0, y0, x1, y1


def _std(v):
    if not v:
        return 0.0
    m = sum(v) / len(v)
    return math.sqrt(sum((x - m) ** 2 for x in v) / len(v))


def _line_info(g, rgb, w, line):
    """Two-tone test + stroke stats of one candidate line. None if it doesn't look like type."""
    x0, y0, x1, y1 = line
    if y1 - y0 < MIN_LINE_H or x1 - x0 < 0.5 * (y1 - y0):
        return None
    lo, hi, mid = _two_means([g[y * w + x] for y in range(y0, y1) for x in range(x0, x1)])
    if hi - lo < TWO_TONE:
        return None
    x0, y0, x1, y1 = line = _trim(g, w, line, mid)
    lh = y1 - y0
    if lh < MIN_LINE_H or x1 - x0 < 0.5 * lh:
        return None
    idx = [y * w + x for y in range(y0, y1) for x in range(x0, x1)]
    vals = [g[i] for i in idx]
    dark = [v for v in vals if v < mid]
    light = [v for v in vals if v >= mid]
    stroke_dark = len(dark) <= len(light)
    stroke_vals = dark if stroke_dark else light
    frac = len(stroke_vals) / len(vals)
    if not 0.04 <= frac <= 0.6 or _std(stroke_vals) > STROKE_STD * (hi - lo):
        return None
    # stroke crossings and run widths across the middle half of the line
    crossings, runs = [], []
    for y in range(y0 + lh // 4, y1 - lh // 4):
        n, run = 0, 0
        for x in range(x0, x1):
            on = (g[y * w + x] < mid) == stroke_dark
            if on:
                run += 1
            elif run:
                n += 1
                runs.append(run)
                run = 0
        if run:
            n += 1
            runs.append(run)
        crossings.append(n)
    if not crossings or sorted(crossings)[len(crossings) // 2] < MIN_STROKES:
        return None
    runs.sort()
    stroke_w = runs[len(runs) // 2] if runs else 1
    sel = [i for i in idx if (g[i] < mid) == stroke_dark and abs(g[i] - (lo if stroke_dark else hi)) <= (hi - lo) * 0.3]
    bsel = [i for i in idx if (g[i] < mid) != stroke_dark and abs(g[i] - (hi if stroke_dark else lo)) <= (hi - lo) * 0.3]
    mean = lambda ids: [sum(rgb[3 * i + c] for i in ids) / max(1, len(ids)) for c in range(3)]  # noqa: E731
    # words: gaps in the column profile wider than a third of the line height
    words, gap = 1, 0
    for x in range(x0, x1):
        if any((g[y * w + x] < mid) == stroke_dark for y in range(y0, y1)):
            if gap >= max(2, lh // 3):
                words += 1
            gap = 0
        else:
            gap += 1
    # capitals fill the line top to bottom; lowercase with descenders leaves the top (ascenders
    # only) and the bottom (descenders only) sparse, so its height is a bigger share of the em
    dens = [sum((g[y * w + x] < mid) == stroke_dark for x in range(x0, x1)) for y in range(y0, y1)]
    zone = lambda a, b: sum(dens[int(a * lh):max(int(a * lh) + 1, int(b * lh))]) / max(1, int(b * lh) - int(a * lh))  # noqa: E731
    mid_d = zone(0.35, 0.65) or 1
    desc = zone(0.0, 0.2) < 0.55 * mid_d and zone(0.8, 1.0) < 0.55 * mid_d
    return {"box": line, "stroke_w": stroke_w, "color": mean(sel or idx), "bg": mean(bsel or idx),
            "words": words, "em": LINE_EM_DESC if desc else LINE_EM}


def _group_blocks(lines):
    lines = sorted(lines, key=lambda l: (l["box"][1], l["box"][0]))
    blocks = []
    for ln in lines:
        x0, y0, x1, y1 = ln["box"]
        h = y1 - y0
        for b in blocks:
            last = b[-1]["box"]
            lh = last[3] - last[1]
            if (0 <= y0 - last[3] <= 0.9 * max(h, lh) and max(h, lh) <= 1.7 * min(h, lh)
                    and max(x0, last[0]) < min(x1, last[2])):
                b.append(ln)
                break
        else:
            blocks.append([ln])
    return blocks


def _box_style(rgb, g, w, h, bx, text_bg, lh):
    """Is the block on a uniform patch (a label box) that differs from what's around it?"""
    x0, y0, x1, y1 = bx
    p = max(2, int(lh * 0.25))

    def ring(a, b):
        ids = []
        for y in range(max(0, y0 - b), min(h, y1 + b)):
            for x in range(max(0, x0 - b), min(w, x1 + b)):
                d = max(x0 - x, x - x1 + 1, y0 - y, y - y1 + 1)
                if a < d <= b:
                    ids.append(y * w + x)
        return ids
    inner, outer = ring(0, p), ring(int(p * 2.5), int(p * 4.5))
    if not inner or not outer:
        return None
    ig = [g[i] for i in inner]
    og = [g[i] for i in outer]
    imode = sorted(ig)[len(ig) // 2]
    core = [i for i in inner if abs(g[i] - imode) <= 20] or inner
    imean = [sum(rgb[3 * i + c] for i in core) / len(core) for c in range(3)]
    omean = [sum(rgb[3 * i + c] for i in outer) / len(outer) for c in range(3)]
    uniform = sum(abs(v - imode) <= 20 for v in ig) / len(ig)
    around = sum(abs(v - imode) <= 20 for v in og) / len(og)
    if uniform >= 0.85 and _dist(imean, text_bg) < 50 and (around < 0.6 or _dist(imean, omean) > 40):
        return imean
    return None


def _align(lines, slide_w):
    x0s = [l[0] for l in lines]
    x1s = [l[2] for l in lines]
    cxs = [(a + b) / 2 for a, b in zip(x0s, x1s)]
    cx = (min(x0s) + max(x1s)) / 2
    if len(lines) >= 2:
        spread = {"left": _std(x0s), "center": _std(cxs), "right": _std(x1s)}
        best = min(spread, key=spread.get)
        if max(x1s) - min(x1s) > 0.04 * slide_w or max(x0s) - min(x0s) > 0.04 * slide_w:
            return best
    if abs(cx - slide_w / 2) < 0.04 * slide_w:
        return "center"
    if min(x0s) > 0.4 * slide_w and max(x1s) > 0.85 * slide_w:
        return "right"
    return "left"


def _position(cy, h):
    return "top" if cy < h / 3 else "bottom" if cy > 2 * h / 3 else "middle"


def detect_text(rgb, w, h, out_w, out_h):
    """Text blocks of an rgb24 slide (w x h analysis pixels), in output pixels (out_w x out_h)."""
    g = _gray(rgb)
    e = _edges(g, w, h)
    _drop_long_runs(e, w, h)
    grid, cw, ch = _cells(g, e, w, h)
    for i in range(w * h):   # keep only the edges of text-like cells (drops box borders)
        if e[i]:
            cx, cy = (i % w) // CELL, (i // w) // CELL
            if cx >= cw or cy >= ch or grid[cy * cw + cx] != 1:
                e[i] = 0
    raw = [line for comp in _components(grid, cw, ch) for line in _split_lines(e, w, comp)]
    cand = []
    for line in _merge_row_pieces(raw):
            info = _line_info(g, rgb, w, line)
            if info and line[3] - line[1] <= 0.3 * h:
                cand.append(info)
    kx, ky = out_w / w, out_h / h
    blocks = []
    for n, blk in enumerate(_group_blocks(cand), 1):
        boxes = [l["box"] for l in blk]
        bx = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
        heights = sorted(b[3] - b[1] for b in boxes)
        lh = heights[len(heights) // 2]
        colour = [sum(l["color"][c] for l in blk) / len(blk) for c in range(3)]
        text_bg = [sum(l["bg"][c] for l in blk) / len(blk) for c in range(3)]
        box = _box_style(rgb, g, w, h, bx, text_bg, lh)
        stroke = sorted(l["stroke_w"] for l in blk)[len(blk) // 2]
        # line spacing: tops and bottoms both move with ascenders/descenders, so take the median
        # of both sets of steps
        steps = sorted([boxes[i + 1][k] - boxes[i][k] for i in range(len(boxes) - 1) for k in (1, 3)])
        pitch = (steps[(len(steps) - 1) // 2] + steps[len(steps) // 2]) / 2 if steps else None
        em = sorted(l["em"] for l in blk)[len(blk) // 2]
        font = lh * ky / em
        blocks.append({
            "x": round(bx[0] / w, 4), "y": round(bx[1] / h, 4),
            "w": round((bx[2] - bx[0]) / w, 4), "h": round((bx[3] - bx[1]) / h, 4),
            "lines": [{"x": round(b[0] / w, 4), "y": round(b[1] / h, 4), "w": round((b[2] - b[0]) / w, 4),
                       "h": round((b[3] - b[1]) / h, 4), "words": l["words"]} for b, l in zip(boxes, blk)],
            "font_size": int(round(font)),
            "line_em": em,
            "line_pitch": int(round(pitch * ky)) if pitch else int(round(font * 1.2)),
            "color": _hex(colour),
            "box": _hex(box) if box else None,
            "weight": "bold" if stroke * em / lh >= BOLD_RATIO else "regular",
            "align": _align(boxes, w),
            "position": _position((bx[1] + bx[3]) / 2, h),
            "wording": None,
        })
    blocks.sort(key=lambda b: (b["y"], b["x"]))
    for n, b in enumerate(blocks, 1):
        b["id"] = n
        b["placeholder"] = "\n".join(f"line {k}: ~{l['words']} word{'s' * (l['words'] != 1)}"
                                     for k, l in enumerate(b["lines"], 1))
    return blocks


def slide_background(rgb):
    pixels = list(zip(rgb[0::3], rgb[1::3], rgb[2::3]))
    colour, share = _mode_colour(pixels)
    return _hex(colour), share


# ------------------------------------------------------------------ template

def read_sidecar(path):
    """Wording from `<slide>.txt`: one block per paragraph (blank line between), top to bottom."""
    side = os.path.splitext(path)[0] + ".txt"
    if not os.path.isfile(side):
        return None
    with open(side, encoding="utf-8") as f:
        paras = [p.strip("\n") for p in f.read().replace("\r\n", "\n").split("\n\n")]
    return [p for p in paras if p.strip()]


def analyze_slide(path, index, crop=None, aspect=None):
    sw, sh = image_size(path)
    warnings = []
    if crop:
        x, y, cw, ch = crop
        if x + cw > sw or y + ch > sh:
            raise CarouselError(f"--crop {crop} is outside {os.path.basename(path)} ({sw}x{sh})")
        screenshot = (cw, ch) != (sw, sh)
        name, _ = nearest_aspect(cw, ch)
    else:
        crop, screenshot, name, warnings = find_post(path)
    out_w, out_h = ASPECTS[aspect or name]
    ah = max(1, int(round(A_W * crop[3] / crop[2])))
    rgb = decode_rgb(path, A_W, ah, crop=crop)
    blocks = detect_text(rgb, A_W, ah, out_w, out_h)
    bg, share = slide_background(rgb)
    wording = read_sidecar(path)
    if wording:
        for b, text in zip(blocks, wording):
            b["wording"] = text
        if len(wording) != len(blocks):
            warnings.append(f"slide {index}: {os.path.basename(os.path.splitext(path)[0])}.txt has "
                            f"{len(wording)} paragraph(s) but {len(blocks)} text block(s) were found")
    return {"index": index, "source": os.path.abspath(path), "source_size": [sw, sh], "crop": list(crop),
            "screenshot": screenshot, "aspect": name, "background": bg,
            "solid_background": share >= 0.55, "text": blocks, "fill": None, "warnings": warnings}


def build(paths, crop=None, name=None):
    if not paths:
        raise CarouselError("no slides given")
    if len(paths) > MAX_SLIDES:
        raise CarouselError(f"{len(paths)} slides: Instagram carousels hold at most {MAX_SLIDES}")
    slides = [analyze_slide(p, i, crop) for i, p in enumerate(paths, 1)]
    names = [s["aspect"] for s in slides]
    aspect = max(set(names), key=lambda k: (names.count(k), -names.index(k)))
    warnings = [w for s in slides for w in s.pop("warnings")]
    for s in slides:
        if s["aspect"] != aspect:
            warnings.append(f"slide {s['index']} is {s['aspect']} but the carousel is {aspect} "
                            f"(Instagram crops every slide to the first one's shape)")
            redo = analyze_slide(s["source"], s["index"], tuple(s["crop"]), aspect)
            redo.pop("warnings")
            s.update(redo)
    w, h = ASPECTS[aspect]
    c = {"version": VERSION, "kind": "carousel", "name": name or "",
         "aspect": aspect, "width": w, "height": h, "count": len(slides), "slides": slides,
         "warnings": warnings}
    c["summary"] = summary_line(c)
    return {"carousel": c}


def summary_line(c):
    blocks = sum(len(s["text"]) for s in c["slides"])
    shots = sum(s["screenshot"] for s in c["slides"])
    return (f"{c['count']} slide{'s' * (c['count'] != 1)}, {c['aspect']} ({c['width']}x{c['height']}), "
            f"{blocks} text block{'s' * (blocks != 1)}" + (f", {shots} from screenshots" if shots else ""))


def get_slide(c, index):
    if not 1 <= int(index) <= len(c["slides"]):
        raise CarouselError(f"slide {index} does not exist (1..{len(c['slides'])})")
    return c["slides"][int(index) - 1]


def fill(c, index, path):
    s = get_slide(c, index)
    if not os.path.isfile(path):
        raise CarouselError(f"no such file: {path}")
    if media.kind_of(path) != "photo":
        raise CarouselError(f"{os.path.basename(path)} is not a photo (carousel slides are photos)")
    s["fill"] = {"path": os.path.abspath(path), "kind": "photo"}
    warnings = []
    try:
        pw, ph = image_size(path)
        if pw < c["width"] * 0.75 and ph < c["height"] * 0.75:
            warnings.append(f"slide {index}: {os.path.basename(path)} is only {pw}x{ph}; it will look soft "
                            f"at {c['width']}x{c['height']}")
    except (subprocess.CalledProcessError, CarouselError):
        pass
    return warnings


def set_text(c, index, block, text):
    s = get_slide(c, index)
    if not 1 <= int(block) <= len(s["text"]):
        raise CarouselError(f"slide {index} has no text block {block} (1..{len(s['text'])})")
    s["text"][int(block) - 1]["wording"] = text.replace("\\n", "\n") if text else None


def add_text(c, index, text, x=0.1, y=0.1, size=64, color="#ffffff"):
    """A new block the detector missed (or that you want)."""
    s = get_slide(c, index)
    lines = text.replace("\\n", "\n").split("\n")
    lh = size * LINE_EM / c["height"]
    s["text"].append({"id": len(s["text"]) + 1, "x": x, "y": y, "w": 0.8, "h": lh * len(lines) * 1.3,
                      "lines": [{"x": x, "y": y + k * lh * 1.3, "w": 0.8, "h": lh, "words": len(l.split())}
                                for k, l in enumerate(lines)],
                      "font_size": size, "line_em": LINE_EM, "line_pitch": int(size * 1.2), "color": color, "box": None,
                      "weight": "bold", "align": "left", "position": _position(y + lh, 1.0),
                      "wording": "\n".join(lines), "placeholder": "", "added": True})


# ------------------------------------------------------------------ export

def wrap(text, n_lines, max_chars=None):
    """Your wording as lines: explicit newlines win; otherwise balanced over the original's line
    count (and more lines if a line would be far too long)."""
    if "\n" in text:
        return [l.strip() for l in text.split("\n")]
    words = text.split()
    if not words:
        return []
    n = max(1, n_lines)
    if max_chars:
        n = max(n, math.ceil(len(text) / max_chars))
    n = min(n, len(words))
    target = len(text) / n
    lines, cur = [], ""
    for wd in words:
        cand = (cur + " " + wd).strip()
        if cur and len(cand) > target * 1.15 and len(lines) < n - 1:
            lines.append(cur)
            cur = wd
        else:
            cur = cand
    lines.append(cur)
    return lines


def _font_files():
    bold = media.find_font()
    regular = None
    for cand in ("/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                 "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"):
        if os.path.isfile(cand):
            regular = cand
            break
    return bold, regular or bold


def layout(c, b, text):
    """Lines, font size and positions (output px) of one block with your wording."""
    W, H = c["width"], c["height"]
    bx0, by0 = b["x"] * W, b["y"] * H
    bw, bh = b["w"] * W, b["h"] * H
    size = b["font_size"]
    margin = 0.05 * W              # your wording may grow up to the slide's side margins
    if b["align"] == "center":
        room = max(bw, 2 * min(bx0 + bw / 2, W - bx0 - bw / 2) - 2 * margin)
    elif b["align"] == "right":
        room = max(bw, bx0 + bw - margin)
    else:
        room = max(bw, W - bx0 - margin)
    lines = wrap(text, len(b["lines"]), max_chars=max(4, int(room / (CHAR_W * size))))
    longest = max((len(l) for l in lines), default=1)
    if longest * CHAR_W * size > room:
        size = max(int(b["font_size"] * 0.5), int(room / (CHAR_W * max(1, longest))))
    pitch = b["line_pitch"] * size / b["font_size"]
    lh = size * b.get("line_em", LINE_EM)
    total = (len(lines) - 1) * pitch + lh
    if b["position"] == "bottom":
        top = by0 + bh - total
    elif b["position"] == "middle":
        top = by0 + bh / 2 - total / 2
    else:
        top = by0
    top = max(10, min(H - total - 10, top))
    anchor = {"left": bx0, "center": bx0 + bw / 2, "right": bx0 + bw}[b["align"]]
    return {"lines": lines, "size": size, "pitch": pitch, "top": top, "anchor": anchor, "height": total}


def _ff_colour(c):
    return "0x" + c.lstrip("#")


def export_slide(c, s, out_path, placeholders=False, tmp=None):
    W, H = c["width"], c["height"]
    ff = media.find_tool("ffmpeg")
    bold, regular = _font_files()
    warnings = []
    chains = []
    if s.get("fill"):
        inputs = ["-i", s["fill"]["path"]]
        chains.append(f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,format=rgb24")
    else:
        colour = s["background"] if s["solid_background"] else "#222222"
        inputs = ["-f", "lavfi", "-i", f"color=c={_ff_colour(colour)}:s={W}x{H}:d=1"]
        chains.append("[0:v]format=rgb24")
        if not s["solid_background"]:
            warnings.append(f"slide {s['index']}: no photo dropped in (the original had a photo here)")
    for k, b in enumerate(s["text"]):
        text = b.get("wording")
        if not text and placeholders:
            text = f"TEXT {b['id']}"
        if not text:
            warnings.append(f"slide {s['index']}: text block {b['id']} has no wording yet; left out")
            continue
        if not bold:
            warnings.append("no font found for drawtext; text left out")
            break
        lay = layout(c, b, text)
        font = bold if b["weight"] == "bold" else regular
        box = (f":box=1:boxcolor={_ff_colour(b['box'])}@1:boxborderw={int(lay['size'] * 0.3)}"
               if b.get("box") else "")   # a label box behind each line, like Instagram's text style
        for i, line in enumerate(lay["lines"]):
            tf = os.path.join(tmp, f"s{s['index']}b{k}l{i}.txt")
            with open(tf, "w", encoding="utf-8") as f:
                f.write(line)
            x = {"left": f"{lay['anchor']:.1f}", "center": f"{lay['anchor']:.1f}-text_w/2",
                 "right": f"{lay['anchor']:.1f}-text_w"}[b["align"]]
            chains.append(f"drawtext=fontfile='{font}':textfile='{tf}':fontsize={lay['size']}:"
                          f"fontcolor={_ff_colour(b['color'])}:x={x}:y={lay['top'] + i * lay['pitch']:.1f}{box}")
    graph = ",".join(chains) + "[out]"
    ext = os.path.splitext(out_path)[1].lower()
    codec = ["-q:v", "2"] if ext in (".jpg", ".jpeg") else []
    cmd = [ff, "-y", "-v", "error", "-nostdin", *inputs, "-filter_complex", graph, "-map", "[out]",
           "-frames:v", "1", *codec, out_path]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise CarouselError(f"ffmpeg failed on slide {s['index']}: {res.stderr.strip()}")
    return warnings


def export(template, out_dir, fmt="jpg", placeholders=False, prefix=""):
    """Numbered slides (01.jpg, 02.jpg, ...) ready to post, plus a result dict."""
    c = template["carousel"]
    if fmt not in ("jpg", "png"):
        raise CarouselError("format must be jpg or png")
    os.makedirs(out_dir, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="carousel_")
    files, warnings = [], []
    try:
        for s in c["slides"]:
            out = os.path.join(out_dir, f"{prefix}{s['index']:02d}.{fmt}")
            warnings += export_slide(c, s, out, placeholders, tmp)
            files.append(out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    sizes = []
    for f in files:
        sizes.append(image_size(f))
    ok = all(sz == (c["width"], c["height"]) for sz in sizes) and 2 <= len(files) <= MAX_SLIDES
    return {"files": files, "count": len(files), "size": [c["width"], c["height"]], "aspect": c["aspect"],
            "format": fmt, "ready": ok, "warnings": warnings,
            "check": (f"{len(files)} slides, all {c['width']}x{c['height']} {fmt.upper()}, numbered in swipe order"
                      if ok else "NOT ready: " + ("a carousel needs 2 to 20 slides" if not 2 <= len(files) <= MAX_SLIDES
                                                  else "slide sizes differ"))}


def compare_sheet(template, exported, out_path, thumb_w=270):
    """Originals (cropped to the post) on top, your exported slides below."""
    c = template["carousel"]
    th = int(round(thumb_w * c["height"] / c["width"]))
    th += th % 2
    args, labels = [], []
    for i, s in enumerate(c["slides"]):
        x, y, w, h = s["crop"]
        args += ["-i", s["source"]]
        labels.append(f"[{i}:v]crop={w}:{h}:{x}:{y},scale={thumb_w}:{th},setsar=1,pad={thumb_w + 8}:{th + 8}:4:4:0x222222[o{i}]")
    n = len(c["slides"])
    for i, f in enumerate(exported):
        args += ["-i", f]
        labels.append(f"[{n + i}:v]scale={thumb_w}:{th},setsar=1,pad={thumb_w + 8}:{th + 8}:4:4:0x2563eb[e{i}]")
    if n > 1:
        labels.append("".join(f"[o{i}]" for i in range(n)) + f"hstack=inputs={n}[top]")
        labels.append("".join(f"[e{i}]" for i in range(n)) + f"hstack=inputs={n}[bot]")
    else:
        labels.append("[o0]null[top]")
        labels.append("[e0]null[bot]")
    labels.append("[top][bot]vstack=inputs=2[out]")
    subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", *args, "-filter_complex",
                    ";".join(labels), "-map", "[out]", "-frames:v", "1", "-q:v", "3", out_path],
                   check=True, capture_output=True)
    return out_path


# ------------------------------------------------------------------ text

def summary_text(template):
    c = template["carousel"]
    out = [f"Carousel (Layer 4 add-on): {c['summary']}"]
    for s in c["slides"]:
        x, y, w, h = s["crop"]
        src = os.path.basename(s["source"])
        out.append(f"  slide {s['index']:>2}  {src}" + (f"  [screenshot, post at {x},{y} {w}x{h}]" if s["screenshot"] else "")
                   + (f"  solid {s['background']}" if s["solid_background"] else "  photo")
                   + (f"  -> {os.path.basename(s['fill']['path'])}" if s.get("fill") else ""))
        for b in s["text"]:
            words = b["wording"].replace("\n", " / ") if b.get("wording") else f"[{b['placeholder'].replace(chr(10), '; ')}]"
            out.append(f"      text {b['id']}: {b['position']}, {len(b['lines'])} line(s), {b['font_size']} px "
                       f"{b['weight']}, {b['align']}, {b['color']}" + (f" on box {b['box']}" if b.get("box") else "")
                       + f" at x {b['x']:.2f} y {b['y']:.2f} w {b['w']:.2f}: {words}")
        if not s["text"]:
            out.append("      no text")
    for w in c.get("warnings", []):
        out.append("  warning: " + w)
    return "\n".join(out)


def load(path):
    with open(path, encoding="utf-8") as f:
        t = json.load(f)
    if "carousel" not in t:
        raise CarouselError(f"{path} is not a carousel template")
    return t


def save(t, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    t["carousel"]["summary"] = summary_line(t["carousel"])
    with open(path, "w", encoding="utf-8") as f:
        json.dump(t, f, indent=2)
