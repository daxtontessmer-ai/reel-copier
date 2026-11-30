"""Layer 1: hard-cut detection.

Decodes the video once through ffmpeg as tiny RGB frames (rawvideo pipe),
scores every frame against the previous one with a blend of
  * mean absolute pixel difference (catches structural changes), and
  * colour-histogram difference (robust to small motion),
then keeps frames whose score is a clear spike above the local activity level
(adaptive threshold), so fast camera moves / whip pans don't become false cuts.

Stdlib only. A cut's time is the timestamp of the FIRST frame of the new clip.
"""

import json
import os
import shutil
import subprocess
from statistics import median

# Analysis frame size (keeps a 9:16 reel's aspect; tiny = fast, still enough detail).
ANALYSIS_W, ANALYSIS_H = 36, 64
HIST_BINS = 16  # per channel

# Detection parameters (tuned on test_reels/Story_RiversAndRoads.mp4, see tests/).
GRID = 3              # regional histograms on a GRID x GRID layout
MAX_SHIFT = 6         # motion compensation search range, analysis pixels (~1/6 frame)
ABS_MIN = 0.08        # score a cut must at least reach (0..1)
RATIO = 2.8           # ... and be RATIO x (local baseline + BASE_PAD)
BASE_PAD = 0.02
WINDOW = 8            # frames on each side used for the local baseline
MIN_GAP_FRAMES = 3    # two cuts can't be closer than this
FLASH_SIMILARITY = 0.35  # if frame i+1 looks like i-1 again, i was a flash, not a cut


class FFmpegNotFound(RuntimeError):
    pass


def find_tool(name):
    """Locate ffmpeg/ffprobe on PATH, falling back to ~/bin (Daxton's Mac setup)."""
    path = shutil.which(name)
    if path:
        return path
    for cand in (os.path.expanduser(f"~/bin/{name}"), f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}"):
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    raise FFmpegNotFound(f"{name} not found on PATH or in ~/bin")


def probe(path):
    """Return basic video stream info: fps, duration, width, height, frame count."""
    out = subprocess.run(
        [find_tool("ffprobe"), "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height,r_frame_rate,avg_frame_rate,duration,nb_frames,start_time",
         "-show_entries", "format=duration", "-of", "json", path],
        capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    s = data["streams"][0]

    def rate(v):
        try:
            n, d = v.split("/")
            return float(n) / float(d) if float(d) else 0.0
        except (ValueError, AttributeError):
            return 0.0

    fps = rate(s.get("avg_frame_rate")) or rate(s.get("r_frame_rate")) or 30.0
    duration = float(s.get("duration") or data.get("format", {}).get("duration") or 0.0)
    return {
        "width": int(s["width"]), "height": int(s["height"]), "fps": fps,
        "duration": duration, "nb_frames": int(s.get("nb_frames") or 0),
        "start_time": float(s.get("start_time") or 0.0),
    }


def frame_times(path, start_time=0.0):
    """Presentation timestamps of every video frame, from packet pts (no decode needed)."""
    out = subprocess.run(
        [find_tool("ffprobe"), "-v", "error", "-select_streams", "v:0",
         "-show_entries", "packet=pts_time", "-of", "csv=p=0", path],
        capture_output=True, text=True, check=True).stdout
    times = []
    for line in out.split():
        line = line.strip().rstrip(",")
        try:
            times.append(float(line) - start_time)
        except ValueError:
            pass
    times.sort()
    return times


def iter_frames(path, w=ANALYSIS_W, h=ANALYSIS_H):
    """Yield tiny rgb24 frames (bytes) in presentation order."""
    cmd = [find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", path, "-an", "-sn",
           "-vf", f"scale={w}:{h}:flags=area,format=rgb24",
           "-fps_mode", "passthrough", "-f", "rawvideo", "-"]
    size = w * h * 3
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            yield buf
    finally:
        proc.stdout.close()
        err = proc.stderr.read().decode(errors="replace")
        proc.stderr.close()
        if proc.wait() != 0:
            raise RuntimeError(f"ffmpeg failed: {err.strip()}")


class _Frame:
    """Precomputed features of one analysis frame."""
    __slots__ = ("gray", "cols", "rows", "hist")

    def __init__(self, rgb, w=ANALYSIS_W, h=ANALYSIS_H):
        r, g, b = rgb[0::3], rgb[1::3], rgb[2::3]
        gray = [(299 * x + 587 * y + 114 * z) // 1000 for x, y, z in zip(r, g, b)]
        self.gray = gray
        self.rows = [sum(gray[y * w:(y + 1) * w]) / w for y in range(h)]
        self.cols = [sum(gray[x::w]) / h for x in range(w)]
        # GRID x GRID regional colour histograms, HIST_BINS per channel, normalised to sum 1
        shift = 8 - (HIST_BINS.bit_length() - 1)
        nb = HIST_BINS * 3
        hist = [0.0] * (GRID * GRID * nb)
        cell_of_x = [min(GRID - 1, x * GRID // w) for x in range(w)]
        cell_of_y = [min(GRID - 1, y * GRID // h) for y in range(h)]
        counts = [0] * (GRID * GRID)
        i = 0
        for y in range(h):
            cy = cell_of_y[y] * GRID
            for x in range(w):
                cell = cy + cell_of_x[x]
                base = cell * nb
                hist[base + (r[i] >> shift)] += 1
                hist[base + HIST_BINS + (g[i] >> shift)] += 1
                hist[base + 2 * HIST_BINS + (b[i] >> shift)] += 1
                counts[cell] += 1
                i += 1
        for cell, cnt in enumerate(counts):
            k = 1.0 / (3 * cnt * GRID * GRID)
            for j in range(cell * nb, (cell + 1) * nb):
                hist[j] *= k
        self.hist = hist


def _best_shift(a, b, p):
    """Shift d (|d|<=p) that best aligns 1-D profile b onto a."""
    n = len(a)
    best_d, best_e = 0, float("inf")
    for d in range(-p, p + 1):
        e = sum(abs(a[k] - b[k + d]) for k in range(p, n - p))
        if e < best_e:
            best_d, best_e = d, e
    return best_d


def _mc_mad(a, b, w=ANALYSIS_W, h=ANALYSIS_H, p=MAX_SHIFT):
    """Motion-compensated mean abs luma difference (0..1).

    The global shift is estimated from row/column projections (cheap), so a pan or
    tilt is compared against the shifted previous frame instead of looking like a cut.
    """
    plain = sum(abs(x - y) for x, y in zip(a.gray, b.gray)) / (w * h)
    dx = _best_shift(a.cols, b.cols, p)
    dy = _best_shift(a.rows, b.rows, p)
    if dx or dy:
        ga, gb = a.gray, b.gray
        tot = 0
        for y in range(p, h - p):
            ra, rb = y * w, (y + dy) * w + dx
            tot += sum(abs(ga[ra + x] - gb[rb + x]) for x in range(p, w - p))
        plain = min(plain, tot / ((w - 2 * p) * (h - 2 * p)))
    return plain / 255.0


def _diff(a, b):
    """0..1 dissimilarity: mean of motion-compensated MAD and regional-histogram L1/2."""
    hd = sum(abs(x - y) for x, y in zip(a.hist, b.hist)) / 2.0
    return (_mc_mad(a, b) + hd) / 2.0


def frame_scores(path):
    """Per-frame dissimilarity to the previous frame.

    Returns (scores, flash): scores[i] = d(frame i-1, frame i), scores[0] = 0;
    flash[i] = d(frame i-1, frame i+1), used to reject single-frame flashes.
    """
    scores, skip = [0.0], [0.0]
    prev2 = prev = None
    for raw in iter_frames(path):
        f = _Frame(raw)
        if prev is not None:
            scores.append(_diff(prev, f))
            skip.append(_diff(prev2, f) if prev2 is not None else 0.0)
        prev2, prev = prev, f
    flash = skip[1:] + [1.0]  # skip[i] = d(i-2, i)  ->  flash[i] = skip[i+1]
    return scores, flash


def _baseline(scores, i):
    """Local activity level around frame i: the calmer side's median.

    A cut separates two shots; using the calmer side keeps a cut detectable even
    when the shot on the other side is a fast pan. +-1 neighbours are skipped
    because a cut can smear into them.
    """
    n = len(scores)
    left = scores[max(1, i - WINDOW):max(1, i - 1)]
    right = scores[min(n, i + 2):min(n, i + WINDOW + 1)]
    sides = [median(s) for s in (left, right) if s]
    return min(sides) if sides else 0.0


def pick_cuts(scores, flash=None):
    """Adaptive-threshold peak picking. Returns frame indices where a new clip starts."""
    n = len(scores)
    cuts = []
    flash_back = -1  # frame where a rejected flash "returns" to the original shot
    for i in range(1, n):
        s = scores[i]
        if s < ABS_MIN or i == flash_back:
            continue
        if s < RATIO * (_baseline(scores, i) + BASE_PAD):
            continue
        # must be the local maximum
        lo, hi = max(1, i - MIN_GAP_FRAMES + 1), min(n, i + MIN_GAP_FRAMES)
        if any(scores[j] > s for j in range(lo, hi) if j != i):
            continue
        # single-frame flash: the frame after looks like the frame before again
        if flash is not None and flash[i] < FLASH_SIMILARITY * s:
            flash_back = i + 1
            continue
        if cuts and i - cuts[-1] < MIN_GAP_FRAMES:
            continue
        cuts.append(i)
    return cuts


def detect_cuts(path):
    """Detect hard cuts. Returns the Layer-1 'timing' section of the template JSON."""
    info = probe(path)
    scores, flash = frame_scores(path)
    n = len(scores)
    times = frame_times(path, info["start_time"])
    if len(times) != n:  # packet count mismatch (odd container) -> constant-rate fallback
        times = [i / info["fps"] for i in range(n)]
    duration = info["duration"] or (times[-1] + 1.0 / info["fps"] if times else 0.0)

    cut_frames = pick_cuts(scores, flash)
    bounds = [0] + cut_frames
    clips = []
    for k, start_f in enumerate(bounds):
        start = times[start_f]
        end = times[bounds[k + 1]] if k + 1 < len(bounds) else duration
        clips.append({
            "index": k + 1,
            "start": round(start, 2),
            "end": round(end, 2),
            "length": round(end - start, 2),
            "start_frame": start_f,
            "end_frame": (bounds[k + 1] if k + 1 < len(bounds) else n) - 1,
        })
    return {
        "video": os.path.basename(path),
        "fps": round(info["fps"], 3),
        "duration": round(duration, 2),
        "frames": n,
        "width": info["width"],
        "height": info["height"],
        "cuts": [{"frame": f, "time": round(times[f], 2), "score": round(scores[f], 3)}
                 for f in cut_frames],
        "clips": clips,
    }


def format_cut_list(result):
    lines = [f"{result['video']}: {result['duration']:.2f} s, {result['fps']:g} fps, "
             f"{result['frames']} frames, {len(result['cuts'])} cuts, {len(result['clips'])} clips",
             "", "Cuts (time of first frame of new clip):"]
    for i, c in enumerate(result["cuts"], 1):
        lines.append(f"  {i:2d}. {c['time']:6.2f} s  (frame {c['frame']})")
    lines += ["", "Clips:"]
    for c in result["clips"]:
        lines.append(f"  {c['index']:2d}. {c['start']:6.2f} - {c['end']:6.2f} s   length {c['length']:.2f} s")
    return "\n".join(lines)
