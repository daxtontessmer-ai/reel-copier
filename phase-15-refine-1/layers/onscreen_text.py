"""Layer 5: on-screen text: wording, position, size, colour, style and timing, as editable placeholders.

How a reel's text is found (stdlib + ffmpeg only):

1. **Coarse pass.** Every 4th frame is decoded at 540x960. Every 8th frame gets the carousel
   text detector (Layer 4's `carousel.py`, unchanged). It sees only *static* edges: edges whose
   pixels are the same 4 frames before or after. Overlay text sits still while the footage moves,
   so moving background can't form fake lines or break real ones.
2. **Tracks.** Each detected block starts a track with a colour mask: the pixels in its box
   that have the text's colour (M) and the ones that clearly don't (B). On every 4th frame the
   track is *present* when `share of M still text-coloured - share of B now text-coloured >= 0.5`.
   That keeps the item alive through frames where the detector misses it, and ends it when the
   wording changes in the same place (the old mask stops matching).
3. **Refine.** Each start and end is pinned to the exact frame with the same presence test on
   every frame around it (native fps), so timing is frame-accurate.

Style per item: the median over its detections of box, font size, line count, colour, label box,
weight and alignment (see `carousel.detect_text`).

Wording: read with **tesseract** if a local `tesseract` binary is on PATH (optional; never
downloaded). Otherwise from a sidecar `<reel>.text.txt` (one paragraph per item, in time order), or
typed by you (`text set`). Without wording, each item keeps a placeholder like `line 1: ~3 words`.
"""

import multiprocessing
import os
import shutil
import subprocess
import tempfile
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from fractions import Fraction

from . import captionfit
from . import carousel as car
from . import media

VERSION = 1                  # results identical to phase 14 (phase 15 only made it faster)
A_W, A_H = 540, 960          # analysis size (the carousel detector is calibrated at 540 wide)
OUT_W, OUT_H = 1080, 1920    # template / render size
STEP = 4                     # coarse pass: every 4th frame (presence) ...
DETECT_EVERY = 2             # ... and the detector on every 2nd of those (every 8th frame)
STATIC_DIFF = 20             # luma change that counts as "moved" for the static-edge gate
MASK_IN = 40                 # rgb distance from the text colour: a text pixel ...
MASK_OUT = 110               # ... and clearly not one
MIN_MASK = 20                # pixels needed in M and B for a usable mask
PRESENT = 0.5                # presence score threshold
CLOSE_AFTER = 2              # absent on this many coarse samples in a row: the item is over
MIN_DURATION = 0.3           # shorter items are dropped (s)
MIN_HITS = 2                 # detections needed, unless the item lasts >= 1 s
REFINE_WIN = 32              # frames per refinement window (phase 15: 32 x 4 instead of 16 x 8, the
MAX_REFINE = 4               # same 128-frame walk, half the decodes; ~4 s at 30 fps)
SELECT_TERMS = 40            # at most this many between() terms per ffmpeg select (the parser fails past ~100)
FIELDS = ("x", "y", "w", "h", "font_size", "color", "box", "weight", "align", "position",
          "start", "end", "wording")


class TextLayerError(ValueError):
    pass


# ---------------------------------------------------------------- decoding

def _decode(video, frames, w=A_W, h=A_H):
    """Yield (n, rgb24 bytes) for the frame numbers in `frames` (sorted, unique), in order."""
    frames = sorted(set(frames))
    if not frames:
        return
    # select= takes a sum of between() ranges; merge consecutive numbers into ranges
    ranges, a, b = [], frames[0], frames[0]
    for n in frames[1:]:
        if n == b + 1:
            b = n
        else:
            ranges.append((a, b))
            a = b = n
    ranges.append((a, b))
    # phase 15: in chunks of SELECT_TERMS ranges (one ffmpeg each, stopped after its last frame)
    for k in range(0, len(ranges), SELECT_TERMS):
        part = ranges[k:k + SELECT_TERMS]
        expr = "+".join(f"between(n\\,{a}\\,{b})" for a, b in part)
        nums = [n for n in frames if part[0][0] <= n <= part[-1][1]]
        yield from _pipe(video, f"select='{expr}',scale={w}:{h}", nums, w, h)


class _SeekMismatch(Exception):
    pass


def cfr_info(video):
    """(fps Fraction, start s) for a constant-frame-rate video (seekable by frame number), else None."""
    try:
        out = subprocess.run([media.find_tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream=r_frame_rate,avg_frame_rate,start_time", "-of", "json", video],
                             capture_output=True, text=True, timeout=60).stdout
        import json
        st = json.loads(out)["streams"][0]
        r, a = Fraction(st["r_frame_rate"]), Fraction(st["avg_frame_rate"])
    except (subprocess.SubprocessError, OSError, KeyError, IndexError, ValueError, ZeroDivisionError):
        return None
    if not r or r != a:
        return None
    return r, float(st.get("start_time") or 0.0)


def _pipe_seek(video, ranges, step, w, h, cfr):
    """Yield (n, rgb) for the frames in `ranges` [(a, b) inclusive] that are multiples of `step`, by
    seeking (-ss) instead of decoding from the start. Frame n = round((t - start) * fps): exact for
    CFR video; raises _SeekMismatch if the frame count comes out different (callers fall back)."""
    fps, start = cfr
    nums = [n for a, b in ranges for n in range(a + (-a) % step, b + 1, step)]
    if not nums:
        return
    idx = f"round((t-{start:.6f})*{fps.numerator}/{fps.denominator})"
    expr = "+".join(f"between({idx}\\,{a}\\,{b})" for a, b in ranges)
    if step > 1:
        expr = f"({expr})*not(mod({idx}\\,{step}))"
    t0 = max(0.0, start + (nums[0] - 0.5) / float(fps))
    cmd = [media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-ss", f"{t0:.6f}", "-copyts", "-i", video,
           "-vf", f"select='{expr}',scale={w}:{h}", "-fps_mode", "passthrough", "-an",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    size = w * h * 3
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    got = 0
    try:
        for n in nums:
            buf = p.stdout.read(size)
            if len(buf) < size:
                break
            got += 1
            yield n, buf
    finally:
        p.stdout.close()
        p.kill()
        p.wait()
    if got != len(nums):
        raise _SeekMismatch(f"{got} frames for {len(nums)}")


def coarse_step(fps):
    """Frames between coarse samples. Kept at STEP for every frame rate: scaling it with fps (tried in
    phase 15) loses short auto-captions on 60 fps reels; the parallel/seeking decode pays for it."""
    return STEP


def workers_default():
    v = os.environ.get("REELCOPIER_WORKERS")
    return max(1, int(v)) if v and v.isdigit() else min(8, os.cpu_count() or 1)


def _detect_chunk(video, a, b, step, cfr=None):
    """Text blocks on the detection frames in [a, b) (needs the coarse frames around them).

    Streams: only the previous, current and next coarse frames are held."""
    lo, hi = max(0, a - step), b + step
    out = {}

    def run(frames):
        win = []
        for n, rgb in frames:
            win.append((n, rgb, car._gray(rgb)))
            if len(win) == 3:
                done(win[0], win[1], win[2])
                win.pop(0)
        if len(win) == 2:
            done(win[0], win[1], None)
        elif len(win) == 1:
            done(None, win[0], None)

    def done(prev, cur, nxt):
        n, rgb, g = cur
        if a <= n < b and (n // step) % DETECT_EVERY == 1:
            pg = prev[2] if prev and prev[0] == n - step else None
            out[n] = detect_blocks(rgb, g, _static(pg, g, nxt[2] if nxt else None))

    if cfr:
        try:
            run(_pipe_seek(video, [(lo, hi)], step, A_W, A_H, cfr))
            return out
        except _SeekMismatch:
            out.clear()
    vf = f"select='between(n\\,{lo}\\,{hi})*not(mod(n\\,{step}))',scale={A_W}:{A_H}"
    run(_pipe(video, vf, list(range(lo + (-lo) % step, hi + 1, step)), A_W, A_H))
    return out


def parallel_blocks(video, total, step, workers):
    """{frame: blocks} for every detection frame, the reel split into `workers` time chunks."""
    unit = step * DETECT_EVERY
    size = max(unit, -(-total // workers // unit) * unit)
    chunks = [(a, min(total, a + size)) for a in range(0, total, size)]
    out = {}
    cfr = cfr_info(video)
    ctx = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(max_workers=min(workers, len(chunks)), mp_context=ctx) as ex:
        for res in ex.map(_detect_chunk, [video] * len(chunks), [a for a, _ in chunks], [b for _, b in chunks],
                          [step] * len(chunks), [cfr] * len(chunks)):
            out.update(res)
    return out


def _decode_every(video, step, w=A_W, h=A_H, total=None):
    count = range(0, total, step) if total else None
    yield from _pipe(video, f"select='not(mod(n\\,{step}))',scale={w}:{h}", count, w, h, step=step)


def _pipe(video, vf, numbers, w, h, step=None):
    cmd = [media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", video, "-vf", vf,
           "-fps_mode", "passthrough", "-an", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    size = w * h * 3
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        k = 0
        it = iter(numbers) if numbers is not None else None
        while True:
            buf = p.stdout.read(size)
            if len(buf) < size:
                break
            if it is not None:
                n = next(it, None)
                if n is None:
                    break
            else:
                n = k * step
            k += 1
            yield n, buf
    finally:
        p.stdout.close()
        p.kill()
        p.wait()


# ---------------------------------------------------------------- detection on one frame

def _static(g_prev, g, g_next):
    """Pixels that didn't move vs the frame before or after (no neighbour = static)."""
    out = bytearray(len(g))
    for i, v in enumerate(g):
        if (g_prev is None or abs(g_prev[i] - v) <= STATIC_DIFF) or (g_next is None or abs(g_next[i] - v) <= STATIC_DIFF):
            out[i] = 1
    return out


def detect_blocks(rgb, g, static, w=A_W, h=A_H):
    """`carousel.detect_text`, with only static edges counted. Boxes in analysis pixels too."""
    e = car._edges(g, w, h)
    for i in range(w * h):
        if e[i] and not static[i]:
            e[i] = 0
    car._drop_long_runs(e, w, h)
    grid, cw, ch = car._cells(g, e, w, h)
    for i in range(w * h):
        if e[i]:
            cx, cy = (i % w) // car.CELL, (i // w) // car.CELL
            if cx >= cw or cy >= ch or grid[cy * cw + cx] != 1:
                e[i] = 0
    raw = [line for comp in car._components(grid, cw, ch) for line in car._split_lines(e, w, comp)]
    cand = []
    for line in car._merge_row_pieces(raw):
        info = car._line_info(g, rgb, w, line)
        if info and line[3] - line[1] <= 0.3 * h:
            cand.append(info)
    kx, ky = OUT_W / w, OUT_H / h
    blocks = []
    for blk in car._group_blocks(cand):
        boxes = [l["box"] for l in blk]
        bx = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
        lh = sorted(b[3] - b[1] for b in boxes)[len(boxes) // 2]
        colour = [sum(l["color"][c] for l in blk) / len(blk) for c in range(3)]
        text_bg = [sum(l["bg"][c] for l in blk) / len(blk) for c in range(3)]
        box = car._box_style(rgb, g, w, h, bx, text_bg, lh)
        stroke = sorted(l["stroke_w"] for l in blk)[len(blk) // 2]
        steps = sorted([boxes[i + 1][k] - boxes[i][k] for i in range(len(boxes) - 1) for k in (1, 3)])
        pitch = (steps[(len(steps) - 1) // 2] + steps[len(steps) // 2]) / 2 if steps else None
        em = sorted(l["em"] for l in blk)[len(blk) // 2]
        font = lh * ky / em
        blocks.append({
            "px": bx, "rgb": colour,
            "x": bx[0] / w, "y": bx[1] / h, "w": (bx[2] - bx[0]) / w, "h": (bx[3] - bx[1]) / h,
            "lines": [{"x": round(b[0] / w, 4), "y": round(b[1] / h, 4), "w": round((b[2] - b[0]) / w, 4),
                       "h": round((b[3] - b[1]) / h, 4), "words": l["words"]} for b, l in zip(boxes, blk)],
            "font_size": font, "line_em": em,
            "line_pitch": pitch * ky if pitch else font * 1.2,
            "color": car._hex(colour), "box": car._hex(box) if box else None,
            "weight": "bold" if stroke * em / lh >= car.BOLD_RATIO else "regular",
            "align": car._align(boxes, w),
        })
    return blocks


# ---------------------------------------------------------------- presence masks

def _dist2(rgb, i, c):
    j = 3 * i
    return (rgb[j] - c[0]) ** 2 + (rgb[j + 1] - c[1]) ** 2 + (rgb[j + 2] - c[2]) ** 2


def make_mask(rgb, box, colour, w=A_W, h=A_H, pad=2):
    """Text-coloured (M) and clearly-not (B) pixels inside a block's box, or None if too few."""
    x0, y0 = max(0, int(box[0]) - pad), max(0, int(box[1]) - pad)
    x1, y1 = min(w, int(box[2]) + pad), min(h, int(box[3]) + pad)
    m, b = [], []
    for y in range(y0, y1):
        for x in range(x0, x1):
            i = y * w + x
            d = _dist2(rgb, i, colour)
            if d <= MASK_IN ** 2:
                m.append(i)
            elif d >= MASK_OUT ** 2:
                b.append(i)
    if len(m) < MIN_MASK or len(b) < MIN_MASK:
        return None
    return {"m": m, "b": b, "c": [int(round(v)) for v in colour]}


def presence(mask, rgb):
    c, r2 = mask["c"], MASK_IN ** 2
    hit_m = sum(1 for i in mask["m"] if _dist2(rgb, i, c) <= r2)
    hit_b = sum(1 for i in mask["b"] if _dist2(rgb, i, c) <= r2)
    return hit_m / len(mask["m"]) - hit_b / len(mask["b"])


def _overlap(a, b):
    """Intersection over the smaller box's area (boxes as x0, y0, x1, y1)."""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return ix * iy / small if small > 0 else 0.0


# ---------------------------------------------------------------- the reel

def _track_pass(video, total, step=STEP, blocks=None):
    """Coarse pass: tracks with their detections, first/last present coarse frame.

    `blocks` ({frame: blocks}, from parallel_blocks) replaces the detector run here."""
    tracks, open_ = [], []
    buf = []   # [(n, rgb, gray)] rolling: prev, cur, next

    def process(prev, cur, nxt):
        n, rgb, g = cur
        for tr in list(open_):
            if presence(tr["mask"], rgb) >= PRESENT:
                tr["last"], tr["misses"] = n, 0
            else:
                tr["misses"] += 1
                if tr["misses"] >= CLOSE_AFTER:
                    open_.remove(tr)
        if (n // step) % DETECT_EVERY != 1:
            return
        if blocks is not None:
            found = blocks.get(n, [])
        else:
            found = detect_blocks(rgb, g, _static(prev[2] if prev else None, g, nxt[2] if nxt else None))
        for blk in found:
            mine = [tr for tr in open_ if tr["last"] == n and _overlap(tr["px"], blk["px"]) >= 0.5]
            if mine:
                mine[0]["hits"].append(blk)
                continue
            mask = make_mask(rgb, blk["px"], blk["rgb"])
            if mask is None:
                continue
            tr = {"first": n, "last": n, "misses": 0, "px": blk["px"], "mask": mask, "hits": [blk]}
            tracks.append(tr)
            open_.append(tr)

    for n, rgb in _decode_every(video, step, total=total):
        buf.append((n, rgb, car._gray(rgb) if blocks is None else None))
        if len(buf) == 2:
            process(None, buf[0], buf[1])
        elif len(buf) == 3:
            process(buf[0], buf[1], buf[2])
            buf.pop(0)
    if len(buf) == 2:
        process(buf[0], buf[1], None)
    elif len(buf) == 1:
        process(None, buf[0], None)
    return tracks


def _refine(video, tracks, total):
    """Exact first and last frame of each track: walk out frame by frame while it's present."""
    todo = []
    for tr in tracks:
        tr["start_frame"], tr["end_frame"] = tr["first"], tr["last"]   # end_frame inclusive here
        todo += [(tr, -1), (tr, +1)]
    for _ in range(MAX_REFINE):
        if not todo:
            break
        want = {}
        for tr, d in todo:
            edge = tr["start_frame"] if d < 0 else tr["end_frame"]
            frames = range(edge - 1, max(-1, edge - 1 - REFINE_WIN), -1) if d < 0 else \
                range(edge + 1, min(total, edge + 1 + REFINE_WIN))
            want[(id(tr), d)] = list(frames)
        users = {}
        for tr, d in todo:
            for n in want[(id(tr), d)]:
                users.setdefault(n, []).append(tr)
        pres = _presences(video, users, total)
        nxt = []
        for tr, d in todo:
            fr = want[(id(tr), d)]
            done = not fr
            for n in fr:
                if (id(tr), n) not in pres or pres[(id(tr), n)] < PRESENT:
                    done = True
                    break
                if d < 0:
                    tr["start_frame"] = n
                else:
                    tr["end_frame"] = n
            if not done:
                nxt.append((tr, d))
        todo = nxt


def _presences(video, users, total):
    """{(id(track), n): presence} for every frame n and the tracks that need it. Frames are measured
    as they are decoded (never all held in memory); CFR reels are read by seeking, cluster by cluster,
    several ffmpeg at a time."""
    out = {}
    needed = sorted(users)
    if not needed:
        return out

    def measure(frames):
        res = {}
        for n, rgb in frames:
            for tr in users.get(n, ()):
                res[(id(tr), n)] = presence(tr["mask"], rgb)
        return res

    cfr = cfr_info(video)
    if not cfr:
        out.update(measure(_decode(video, needed)))
        return out
    ranges, a, b = [], needed[0], needed[0]
    for n in needed[1:]:
        if n == b + 1:
            b = n
        else:
            ranges.append((a, b))
            a = b = n
    ranges.append((a, b))
    gap = int(2 * float(cfr[0]))                       # ranges closer than ~2 s share one ffmpeg
    clusters = [[ranges[0]]]
    for r in ranges[1:]:
        if r[0] - clusters[-1][-1][1] <= gap and len(clusters[-1]) < SELECT_TERMS:
            clusters[-1].append(r)
        else:
            clusters.append([r])

    def one(cl):
        try:
            return measure(_pipe_seek(video, cl, 1, A_W, A_H, cfr))
        except _SeekMismatch:
            return measure(_decode(video, [n for x, y in cl for n in range(x, y + 1)]))

    with ThreadPoolExecutor(max_workers=workers_default()) as ex:
        for res in ex.map(one, clusters):
            out.update(res)
    return out


def _median(vals):
    vals = sorted(vals)
    return vals[len(vals) // 2] if vals else None


def _majority(vals):
    return max(set(vals), key=lambda v: (vals.count(v), str(v))) if vals else None


def _edge_mode(vals, prefer, tol=0.012):
    """The value most others agree with (within tol); ties go to `prefer` (min/max)."""
    support = [(sum(1 for w in vals if abs(w - v) <= tol), v) for v in vals]
    top = max(n for n, _ in support)
    v = prefer(v for n, v in support if n == top)
    return _median([w for w in vals if abs(w - v) <= tol])


def _item_from_track(tr, fps):
    hits = tr["hits"]
    boxed = [h for h in hits if h["box"]]
    if len(boxed) >= max(2, len(hits) / 3):
        # text on a label box: detections without the box read the box itself as the "text"
        hits = boxed
    n_lines = _majority([len(h["lines"]) for h in hits])
    best = [h for h in hits if len(h["lines"]) == n_lines]
    rep = sorted(best, key=lambda h: h["font_size"])[len(best) // 2]
    colour = [_median([h["rgb"][c] for h in hits]) for c in range(3)]
    boxes = [h["box"] for h in hits]
    box_colour = _majority([b for b in boxes if b]) if sum(1 for b in boxes if b) * 2 > len(boxes) else None
    font = _median([h["font_size"] for h in best])
    # Over busy footage a detection may drop a word or take in a bit of background, but that moves
    # one edge at a time: the true left and right edges are the ones that keep coming back.
    x0 = _edge_mode([h["x"] for h in best], prefer=min)
    x1 = _edge_mode([h["x"] + h["w"] for h in best], prefer=max)
    align = car._align([(x0 * A_W, 0, x1 * A_W, 1)], A_W) if n_lines == 1 else \
        _majority([h["align"] for h in best])
    geo = {"x": x0, "w": x1 - x0, "align": align}
    start = tr["start_frame"] / fps
    end = (tr["end_frame"] + 1) / fps
    item = {
        "x": round(geo["x"], 4), "y": round(_median([h["y"] for h in best]), 4),
        "w": round(geo["w"], 4), "h": round(_median([h["h"] for h in best]), 4),
        "lines": rep["lines"],
        "font_size": int(round(font)),
        "line_em": rep["line_em"],
        "line_pitch": int(round(rep["line_pitch"] * font / rep["font_size"])),
        "color": car._hex(colour),
        "box": box_colour,
        "weight": _majority([h["weight"] for h in hits]),
        "align": geo["align"],
        "start_frame": tr["start_frame"], "end_frame": tr["end_frame"] + 1,
        "start": round(start, 3), "end": round(end, 3), "duration": round(end - start, 3),
        "detections": len(hits),
        "confidence": "high" if len(hits) >= 3 else "low",
    }
    item["position"] = car._position((item["y"] + item["h"] / 2) * OUT_H, OUT_H)
    return item


def describe(it):
    lines = len(it["lines"])
    bits = [it["weight"], it["color"], f"{it['font_size']} px", f"{lines} line{'s' * (lines != 1)}",
            {"center": "centred", "left": "left-aligned", "right": "right-aligned"}[it["align"]],
            it["position"]]
    if it.get("box"):
        bits.append(f"on a {it['box']} label box")
    return ", ".join(bits)


def _placeholder(it):
    return "\n".join(f"line {k}: ~{l['words']} word{'s' * (l['words'] != 1)}" for k, l in enumerate(it["lines"], 1))


def tesseract_path():
    return shutil.which("tesseract")


def ocr_item(video, it, tesseract):
    """Wording of one item from a full-size frame in its middle, via the local tesseract CLI."""
    info = media.probe(video)
    W, H = info["width"], info["height"]
    pad = 0.01
    x, y = max(0.0, it["x"] - pad), max(0.0, it["y"] - pad)
    w, h = min(1.0 - x, it["w"] + 2 * pad), min(1.0 - y, it["h"] + 2 * pad)
    mid = (it["start"] + it["end"]) / 2
    tmp = tempfile.mkdtemp(prefix="reelcopier5-ocr-")
    try:
        png = os.path.join(tmp, "crop.png")
        subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-ss", f"{mid:.3f}", "-i", video,
                        "-frames:v", "1", "-vf", f"crop={int(w * W)}:{int(h * H)}:{int(x * W)}:{int(y * H)},format=gray",
                        png], check=True, capture_output=True)
        res = subprocess.run([tesseract, png, "stdout", "--psm", "6"], capture_output=True, text=True, timeout=60)
        if res.returncode != 0:
            return None
        text = "\n".join(l.strip() for l in res.stdout.splitlines() if l.strip())
        return text or None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def sidecar_path(video):
    return os.path.splitext(video)[0] + ".text.txt"


def read_sidecar(video):
    p = sidecar_path(video)
    return _paragraphs(p) if os.path.isfile(p) else None


def _paragraphs(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    paras, cur = [], []
    for line in text.splitlines():
        if line.strip():
            cur.append(line.strip())
        elif cur:
            paras.append("\n".join(cur))
            cur = []
    if cur:
        paras.append("\n".join(cur))
    return paras


def _slot_of(template, t):
    if not template or "template" not in template:
        return None
    for s in template["template"]["slots"]:
        if s["start"] - 1e-6 <= t < s["end"] - 1e-6:
            return s["index"]
    return template["template"]["slots"][-1]["index"] if t >= 0 else None


def assign_slots(section, template):
    for it in section["items"]:
        it["slot"] = _slot_of(template, it["start"])


def analyze(video, template=None, ocr=True, workers=None):
    """The `onscreen_text` section for a reference reel."""
    info = media.probe(video)
    fps = float(info["fps"])
    total = int(template["template"]["frames"]) if template and "template" in template else \
        (info.get("nb_frames") or int(round(info["duration"] * fps)))
    step = coarse_step(fps)
    workers = workers or workers_default()
    blocks = parallel_blocks(video, total, step, workers) if workers > 1 else None
    tracks = _track_pass(video, total, step, blocks)
    _refine(video, tracks, total)
    items = []
    for tr in tracks:
        dur = (tr["end_frame"] + 1 - tr["start_frame"]) / fps
        if dur < MIN_DURATION or (len(tr["hits"]) < MIN_HITS and dur < 1.0):
            continue
        items.append(_item_from_track(tr, fps))
    items = _dedupe(items)
    items.sort(key=lambda it: (it["start"], it["y"], it["x"]))
    tess = tesseract_path() if ocr else None
    side = read_sidecar(video)
    for k, it in enumerate(items, 1):
        it["id"] = k
        it["slot"] = _slot_of(template, it["start"])
        it["placeholder"] = _placeholder(it)
        it["style"] = describe(it)
        it["wording"], it["wording_source"] = None, None
        if side and k <= len(side):
            it["wording"], it["wording_source"] = side[k - 1], "sidecar"
        elif tess:
            try:
                text = ocr_item(video, it, tess)
            except (subprocess.SubprocessError, OSError):
                text = None
            if text:
                it["wording"], it["wording_source"] = text, "ocr"
        it["original_wording"] = it["wording"]
    section = {"version": VERSION, "enabled": True, "fps": fps, "width": OUT_W, "height": OUT_H,
               "items": items, "ocr": "tesseract" if tess else None,
               "sidecar": os.path.basename(sidecar_path(video)) if side else None}
    section["summary"] = summary_line(section)
    return section


def _dedupe(items):
    """Two tracks of the same item (e.g. lines seeded separately) overlapping in time and space."""
    out = []
    for it in sorted(items, key=lambda i: -i["detections"]):
        box = (it["x"], it["y"], it["x"] + it["w"], it["y"] + it["h"])
        dup = False
        for o in out:
            ob = (o["x"], o["y"], o["x"] + o["w"], o["y"] + o["h"])
            overlap_t = min(it["end"], o["end"]) - max(it["start"], o["start"])
            ov = _overlap(box, ob)
            # same item twice, or a weak one (a bad merge of the text with the background)
            if overlap_t > 0.5 * min(it["duration"], o["duration"]) and \
                    (ov > 0.5 or (ov > 0.25 and it["detections"] <= 2 < o["detections"])):
                dup = True
                break
        if not dup:
            out.append(it)
    return out


def summary_line(section):
    items = section["items"]
    if not items:
        return "no on-screen text found"
    named = sum(1 for i in items if i.get("wording"))
    return (f"{len(items)} on-screen text item{'s' * (len(items) != 1)}, "
            f"{named} with wording ({section.get('ocr') or 'no OCR'})")


def summary_text(section):
    out = ["On-screen text: " + section["summary"]]
    for it in section["items"]:
        word = (it.get("wording") or it["placeholder"]).replace("\n", " / ")
        out.append(f"  T{it['id']}  {it['start']:5.2f}–{it['end']:5.2f} s  slot {it.get('slot') or '-':<2}  "
                   f"x {it['x']:.2f} y {it['y']:.2f}  {it['style']}  \"{word}\""
                   + ("  [low confidence]" if it.get("confidence") == "low" else ""))
    return "\n".join(out)


# ---------------------------------------------------------------- editing

def get_item(section, item_id):
    for it in section["items"]:
        if it["id"] == item_id:
            return it
    raise TextLayerError(f"no text item {item_id} (have {', '.join(str(i['id']) for i in section['items']) or 'none'})")


def _hexcolour(v):
    v = str(v).strip()
    if not v.startswith("#"):
        v = "#" + v
    if len(v) != 7 or any(ch not in "0123456789abcdefABCDEF" for ch in v[1:]):
        raise TextLayerError(f"not a colour: {v!r} (use #rrggbb)")
    return v.lower()


def edit(section, item_id, duration=None, **changes):
    """Change any placeholder field of an item. Validated; returns the item."""
    it = get_item(section, item_id)
    new = dict(it)
    for k, v in changes.items():
        if v is None:
            continue
        if k not in FIELDS:
            raise TextLayerError(f"can't edit {k!r}")
        if k in ("x", "y", "w", "h"):
            v = float(v)
            if not 0.0 <= v <= 1.0:
                raise TextLayerError(f"{k} must be between 0 and 1 (share of the frame)")
            v = round(v, 4)
        elif k == "font_size":
            v = int(v)
            if not 8 <= v <= 400:
                raise TextLayerError("font size must be 8–400 px")
        elif k == "color":
            v = _hexcolour(v)
        elif k == "box":
            v = None if str(v).lower() in ("", "none", "off") else _hexcolour(v)
        elif k == "weight" and v not in ("bold", "regular"):
            raise TextLayerError("weight is bold or regular")
        elif k == "align" and v not in ("left", "center", "right"):
            raise TextLayerError("align is left, center or right")
        elif k == "position" and v not in ("top", "middle", "bottom"):
            raise TextLayerError("position is top, middle or bottom")
        elif k in ("start", "end"):
            v = round(max(0.0, float(v)), 3)
        elif k == "wording":
            v = str(v).replace("\\n", "\n").strip()[:500] or None
        new[k] = v
    if new["end"] <= new["start"]:
        raise TextLayerError("end must be after start")
    if duration is not None and new["start"] >= duration:
        raise TextLayerError(f"start is past the end of the reel ({duration:.2f} s)")
    if "font_size" in changes and changes["font_size"] is not None and it["font_size"]:
        new["line_pitch"] = int(round(it["line_pitch"] * new["font_size"] / it["font_size"]))
    new["duration"] = round(new["end"] - new["start"], 3)
    new["style"] = describe(new)
    it.update(new)
    return it


def set_wording(section, item_id, text):
    return edit(section, item_id, wording=text if text else "")


def add_item(section, wording, start, end, x=0.1, y=0.1, size=72, color="#ffffff", weight="bold",
             align="left", box=None):
    lines = (wording or "TEXT").replace("\\n", "\n").split("\n")
    longest = max(len(l) for l in lines)
    w = min(0.95, longest * car.CHAR_W * size / OUT_W)
    pitch = int(round(size * 1.2))
    h = ((len(lines) - 1) * pitch + size * car.LINE_EM) / OUT_H
    it = {"id": max((i["id"] for i in section["items"]), default=0) + 1,
          "x": 0, "y": 0, "w": round(w, 4), "h": round(h, 4),
          "lines": [{"x": round(x, 4), "y": round(y + k * pitch / OUT_H, 4), "w": round(len(l) * car.CHAR_W * size / OUT_W, 4),
                     "h": round(size * car.LINE_EM / OUT_H, 4), "words": len(l.split())} for k, l in enumerate(lines)],
          "font_size": size, "line_em": car.LINE_EM, "line_pitch": pitch, "color": "#ffffff", "box": None,
          "weight": "bold", "align": "left", "position": "top", "start": 0.0, "end": 1.0, "duration": 1.0,
          "start_frame": None, "end_frame": None, "detections": 0, "confidence": "manual", "slot": None,
          "wording": None, "wording_source": "you", "original_wording": None}
    it["placeholder"] = _placeholder(it)
    section["items"].append(it)
    try:
        edit(section, it["id"], x=x, y=y, color=color, weight=weight, align=align, box=box or "",
             start=start, end=end, wording=wording)
    except TextLayerError:
        section["items"].remove(it)
        raise
    it["position"] = car._position((it["y"] + it["h"] / 2) * OUT_H, OUT_H)
    it["style"] = describe(it)
    section["summary"] = summary_line(section)
    return it


def remove_item(section, item_id):
    section["items"].remove(get_item(section, item_id))
    section["summary"] = summary_line(section)


def apply_page_items(section, items, duration=None):
    """Edits sent by the page: [{id, field: value..., removed?}] or [{new: true, ...}] for added items.

    Unknown ids raise; fields outside FIELDS are ignored."""
    for upd in items or []:
        if upd.get("new"):
            add_item(section, upd.get("wording") or "", float(upd.get("start", 0)), float(upd.get("end", 1)),
                     x=float(upd.get("x", 0.1)), y=float(upd.get("y", 0.1)), size=int(upd.get("font_size", 72)),
                     color=upd.get("color", "#ffffff"), weight=upd.get("weight", "bold"),
                     align=upd.get("align", "left"), box=upd.get("box"))
        elif upd.get("removed"):
            remove_item(section, int(upd["id"]))
        else:
            edit(section, int(upd["id"]), duration=duration, **{k: upd[k] for k in FIELDS if k in upd})
    section["summary"] = summary_line(section)
    return section


# ---------------------------------------------------------------- checks + render

def check(section):
    """Warnings for your wording: missing, or long enough to be shrunk to fit."""
    out = []
    c = {"width": section.get("width", OUT_W), "height": section.get("height", OUT_H)}
    for it in section["items"]:
        if not it.get("wording"):
            out.append({"item": it["id"], "code": "no_wording", "level": "info",
                        "message": f"T{it['id']} ({it['start']:.2f}–{it['end']:.2f} s): no wording yet, left out of the render"})
            continue
        lay = captionfit.fit(c, it, it["wording"])     # phase 15: measured, wrapped, inside the safe area
        if len(lay["lines"]) > len(it["lines"]) and "\n" not in it["wording"]:
            out.append({"item": it["id"], "code": "more_lines", "level": "info",
                        "message": f"T{it['id']}: your wording wraps to {len(lay['lines'])} lines "
                                   f"(the original has {len(it['lines'])})"})
        if lay["size"] < 0.8 * it["font_size"]:
            out.append({"item": it["id"], "code": "shrunk", "level": "warn",
                        "message": f"T{it['id']}: your wording is longer than the original's; it shrinks from "
                                   f"{it['font_size']} to {lay['size']} px to fit"})
    return out


def _esc(path):
    return path.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def drawtext_filters(section, tmp, placeholders=False):
    """drawtext filters for every item with wording (timed with enable=), plus warnings."""
    W, H = section.get("width", OUT_W), section.get("height", OUT_H)
    c = {"width": W, "height": H}
    bold, regular = car._font_files()
    chains, warnings = [], []
    if not bold:
        return [], ["no font found for drawtext; on-screen text left out"]
    # phase 15: measured, wrapped and shrunk into the safe area; simultaneous captions don't overlap
    lays = captionfit.fit_all(c, section["items"],
                              lambda i: i.get("wording") or (f"TEXT {i['id']}" if placeholders else None),
                              lambda i: bold if i["weight"] == "bold" else (regular or bold))
    for it in section["items"]:
        text = it.get("wording") or (f"TEXT {it['id']}" if placeholders else None)
        if not text:
            continue
        font = bold if it["weight"] == "bold" else (regular or bold)
        lay = lays[it["id"]]
        box = (f":box=1:boxcolor=0x{it['box'].lstrip('#')}@1:boxborderw={int(lay['size'] * 0.3)}"
               if it.get("box") else "")
        en = f"gte(t\\,{it['start'] - 0.001:.4f})*lt(t\\,{it['end'] - 0.001:.4f})"
        for i, line in enumerate(lay["lines"]):
            tf = os.path.join(tmp, f"t{it['id']}l{i}.txt")
            with open(tf, "w", encoding="utf-8") as f:
                f.write(line)
            x = {"left": f"{lay['anchor']:.1f}", "center": f"{lay['anchor']:.1f}-text_w/2",
                 "right": f"{lay['anchor']:.1f}-text_w"}[it["align"]]
            chains.append(f"drawtext=fontfile='{_esc(font)}':textfile='{_esc(tf)}':fontsize={lay['size']}:"
                          f"fontcolor=0x{it['color'].lstrip('#')}:x={x}:y={lay['top'] + i * lay['pitch']:.1f}{box}"
                          f":enable='{en}'")
    return chains, warnings


def overlay(src, out, section, crf=18, preset="medium", placeholders=False):
    """Burn the text items into a rendered MP4 (audio copied). Returns warnings."""
    tmp = tempfile.mkdtemp(prefix="reelcopier5-")
    try:
        chains, warnings = drawtext_filters(section, tmp, placeholders=placeholders)
        if not chains:
            if os.path.abspath(src) != os.path.abspath(out):
                shutil.copyfile(src, out)
            return warnings
        part = out + ".text.mp4"
        cmd = [media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", src,
               "-vf", ",".join(chains + ["format=yuv420p"]), "-map", "0:v", "-map", "0:a?",
               "-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-c:a", "copy",
               "-movflags", "+faststart", part]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            if os.path.exists(part):
                os.remove(part)
            raise RuntimeError(f"ffmpeg text pass failed: {res.stderr.strip()[-2000:]}")
        os.replace(part, out)
        return warnings
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
