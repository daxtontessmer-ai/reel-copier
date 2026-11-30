"""Layer 3: loop point. Does the end of a Reel flow back into its start?

Three kinds of loop from the spec, each measured with ffmpeg + the standard library only:

* **frame match**: the last frame looks like the frame just before the first frame. The seam
  (last -> first) is compared with a motion-compensated luma difference and measured against
  the reel's own ordinary frame-to-frame step and its real hard cuts (from Layer 1).
* **motion match**: the camera moves the same way (direction and speed) at the end as at the
  start, so the wrap reads as one continuous move even across different shots.
* **sentence wrap (audio)**: there is no speech recognition here, so this is a heuristic: the
  audio is still running at both ends (no fade-out, no silence), its sound matches across the
  seam, and it has a speech-like syllable rhythm. It can only ever give a *possible* loop.

Template JSON (adds a `loop` section, earlier sections untouched):

    "loop": {"version": 1, "verdict": "loops" | "possible loop" | "no loop", "loops": bool,
             "types": [...], "primary": "...", "seam": {...}, "motion": {...}, "audio": {...},
             "thumbs": {"last": "data:image/jpeg;base64,...", "first": "..."},
             "plan": {"mode": ..., "blend": ..., ...}, "summary": "...", "tips": [...]}
"""

import base64
import cmath
import math
import subprocess
from array import array
from collections import deque

from . import media

VERSION = 1
A_W, A_H = 72, 128        # analysis frame size (rgb24)
MARGIN = 9                # border left out of comparisons (>= max refine shift)
MAX_SHIFT = 8             # pan/tilt search per comparison (px at 72 wide, ~11 %)
ENDS = 30                 # frames kept at each end
STEP_PAIRS = 10           # ordinary steps measured at each end
STEP_FLOOR = 1.5          # a still frame steps 0; don't divide by ~0

# frame match: the seam is no bigger than a few ordinary steps and much smaller than a cut
FRAME_RATIO = 3.0
FRAME_CORR = 0.75
FRAME_VS_CUT = 0.5
# possible "match cut": same scene/framing/colours, but not frame-exact
MATCH_CORR = 0.5
MATCH_COLOUR = 0.80
MATCH_VS_CUT = 0.75
DEFAULT_CUT_LEVEL = 30.0  # MAD of a typical hard cut when the reel has none to measure
# motion match: frame-widths per second at each end
MOTION_MIN = 0.25
MOTION_COS = 0.80
MOTION_RATIO = 2.0
MOTION_PAIRS = 8
# rendered loop counts as smooth when its seam is like an ordinary step
SMOOTH_RATIO = 2.5

# audio
AUDIO_RATE = 16000
WIN = 320                 # 20 ms
BLOCK = 20                # windows per block (400 ms)
SILENT_DB = -50.0
ACTIVE_BELOW_MEDIAN = 15.0  # dB under the track's median loudness that still counts as sound
SPEECH_DEPTH = 0.35
SPEECH_BAND = 0.45

MODES = ("auto", "overlay", "bridge", "end", "off")
DEFAULT_BLEND = 0.5
MODE_TEXT = {
    "overlay": "brand card shown as an overlay over the last 2 s (no extra slot), fading out "
               "before the wrap so the loop seam stays clean",
    "bridge": "2 s end slot kept; it dissolves into slot 1's opening frames so the wrap is smooth",
    "end": "plain Layer 1b ending: 2 s end card after the format, hard cut back to the start",
    "off": "no end card; the last slot dissolves into slot 1's opening frames",
}


class LoopError(ValueError):
    pass


# ---------------------------------------------------------------- frames

def _gray(rgb):
    return bytes((77 * rgb[i] + 150 * rgb[i + 1] + 29 * rgb[i + 2]) >> 8 for i in range(0, len(rgb), 3))


def read_ends(path, keep=(), n=ENDS):
    """(frame count, first n rgb frames, last n rgb frames, {index: rgb} for `keep`)."""
    keep = set(keep)
    first, last, kept = [], deque(maxlen=n), {}
    count = 0
    for i, f in enumerate(media.decode_rgb(path, A_W, A_H)):
        if i < n:
            first.append(f)
        last.append(f)
        if i in keep:
            kept[i] = f
        count = i + 1
    if not count:
        raise LoopError(f"no video frames in {path}")
    return count, first, list(last), kept


def _profiles(g):
    cols = [sum(g[y * A_W + x] for y in range(A_H)) / A_H for x in range(A_W)]
    rows = [sum(g[y * A_W:(y + 1) * A_W]) / A_W for y in range(A_H)]
    return cols, rows


def _shift1d(pa, pb, p):
    """d minimising mean |pa[i] - pb[i + d]| (brightness-normalised)."""
    ma, mb = sum(pa) / len(pa), sum(pb) / len(pb)
    best, best_d = None, 0
    for d in range(-p, p + 1):
        lo, hi = max(0, -d), min(len(pa), len(pb) - d)
        if hi - lo < len(pa) // 2:
            continue
        e = sum(abs((pa[i] - ma) - (pb[i + d] - mb)) for i in range(lo, hi)) / (hi - lo)
        if best is None or e < best - 1e-9:
            best, best_d = e, d
    return best_d


def _mad(a, b, dx, dy):
    tot, n = 0, 0
    for y in range(MARGIN, A_H - MARGIN):
        ra, rb = y * A_W, (y + dy) * A_W + dx
        for x in range(MARGIN, A_W - MARGIN):
            tot += abs(a[ra + x] - b[rb + x])
        n += A_W - 2 * MARGIN
    return tot / n


def _corr(a, b, dx, dy):
    va, vb = [], []
    for y in range(MARGIN, A_H - MARGIN, 2):
        ra, rb = y * A_W, (y + dy) * A_W + dx
        for x in range(MARGIN, A_W - MARGIN, 2):
            va.append(a[ra + x])
            vb.append(b[rb + x])
    ma, mb = sum(va) / len(va), sum(vb) / len(vb)
    sab = sum((p - ma) * (q - mb) for p, q in zip(va, vb))
    saa = sum((p - ma) ** 2 for p in va)
    sbb = sum((q - mb) ** 2 for q in vb)
    if saa < 1e-6 or sbb < 1e-6:
        return 1.0 if abs(ma - mb) < 4 else 0.0  # two flat frames
    return sab / math.sqrt(saa * sbb)


def compare(rgb_a, rgb_b):
    """Motion-compensated difference of two analysis frames.

    The shift (dx, dy) is found from row/column profiles, refined on the pixels, and is
    limited so the compared region stays inside both frames. a[x, y] ~ b[x + dx, y + dy].
    """
    a, b = _gray(rgb_a), _gray(rgb_b)
    (ca, ra), (cb, rb) = _profiles(a), _profiles(b)
    dx0, dy0 = _shift1d(ca, cb, MAX_SHIFT), _shift1d(ra, rb, MAX_SHIFT)
    best = None
    for dy in (dy0 - 1, dy0, dy0 + 1):
        for dx in (dx0 - 1, dx0, dx0 + 1):
            dxc = max(-MARGIN, min(MARGIN, dx))
            dyc = max(-MARGIN, min(MARGIN, dy))
            m = _mad(a, b, dxc, dyc)
            if best is None or m < best[0]:
                best = (m, dxc, dyc)
    m, dx, dy = best
    return {"mad": round(m, 3), "dx": dx, "dy": dy, "corr": round(_corr(a, b, dx, dy), 4),
            "colour": round(colour_similarity(rgb_a, rgb_b), 4)}


def colour_similarity(rgb_a, rgb_b):
    """Histogram intersection of 4x4x4 RGB bins (1 = same colours)."""
    def hist(rgb):
        h = [0] * 64
        for i in range(0, len(rgb), 3):
            h[(rgb[i] >> 6) * 16 + (rgb[i + 1] >> 6) * 4 + (rgb[i + 2] >> 6)] += 1
        return h
    ha, hb = hist(rgb_a), hist(rgb_b)
    return sum(min(p, q) for p, q in zip(ha, hb)) / max(1, sum(ha))


def jpeg_data_uri(rgb, w=A_W, h=A_H):
    res = subprocess.run([media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-i", "-", "-frames:v", "1",
                          "-q:v", "4", "-f", "mjpeg", "-"], input=rgb, capture_output=True, check=True)
    return "data:image/jpeg;base64," + base64.b64encode(res.stdout).decode()


# ---------------------------------------------------------------- seam + motion

def _median(xs):
    xs = sorted(xs)
    if not xs:
        return None
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def _velocity(steps, fps):
    """Mean shift per pair -> (vx, vy) in frame-widths/heights per second."""
    if not steps:
        return 0.0, 0.0
    vx = sum(s["dx"] for s in steps) / len(steps) / A_W * fps
    vy = sum(s["dy"] for s in steps) / len(steps) / A_H * fps
    return vx, vy


def measure_seam(count, first, last, fps, cut_frames=(), cut_pairs=None):
    """Seam + motion numbers from the frames at both ends.

    `cut_frames` are frame indexes where a new clip starts (Layer 1); steps across them are
    not "ordinary". `cut_pairs` are compare() results at real cuts (the cut level).
    """
    cuts = set(cut_frames)
    head_end = min([c for c in cuts if c > 0] + [len(first)])        # first shot inside `first`
    tail_start = max([c for c in cuts if c < count] + [count - len(last)])
    off = count - len(last)
    head = [compare(first[i], first[i + 1]) for i in range(min(head_end, STEP_PAIRS + 1, len(first)) - 1)]
    lo = max(tail_start, count - STEP_PAIRS - 1)
    tail = [compare(last[i - off], last[i - off + 1]) for i in range(lo, count - 1)]
    seam = compare(last[-1], first[0])
    step = max(STEP_FLOOR, _median([s["mad"] for s in head + tail]) or STEP_FLOOR)
    cut_level = _median([p["mad"] for p in (cut_pairs or [])])
    vs, ve = _velocity(head[:MOTION_PAIRS], fps), _velocity(tail[-MOTION_PAIRS:], fps)
    sp_s, sp_e = math.hypot(*vs), math.hypot(*ve)
    cos = ((vs[0] * ve[0] + vs[1] * ve[1]) / (sp_s * sp_e)) if sp_s > 1e-9 and sp_e > 1e-9 else 0.0
    ratio_mag = max(sp_s, sp_e) / max(1e-9, min(sp_s, sp_e)) if min(sp_s, sp_e) > 1e-9 else float("inf")
    return {
        "seam": {"last_frame": count - 1, "first_frame": 0, "diff": seam["mad"], "shift": [seam["dx"], seam["dy"]],
                 "structure": seam["corr"], "colour": seam["colour"], "step": round(step, 3),
                 "ratio": round(seam["mad"] / step, 3),
                 "cut_level": round(cut_level, 3) if cut_level is not None else None,
                 "vs_cut": round(seam["mad"] / cut_level, 3) if cut_level else None},
        "motion": {"end": {"vx": round(ve[0], 4), "vy": round(ve[1], 4), "speed": round(sp_e, 4)},
                   "start": {"vx": round(vs[0], 4), "vy": round(vs[1], 4), "speed": round(sp_s, 4)},
                   "cos": round(cos, 3),
                   "speed_ratio": round(ratio_mag, 3) if ratio_mag != float("inf") else None},
    }


def frame_match(seam):
    cut = seam["cut_level"] or DEFAULT_CUT_LEVEL
    return (seam["ratio"] <= FRAME_RATIO and seam["structure"] >= FRAME_CORR
            and seam["diff"] <= FRAME_VS_CUT * cut)


def match_cut(seam):
    cut = seam["cut_level"] or DEFAULT_CUT_LEVEL
    return (seam["structure"] >= MATCH_CORR and seam["colour"] >= MATCH_COLOUR
            and seam["diff"] <= MATCH_VS_CUT * cut)


def motion_match(motion):
    s, e = motion["start"]["speed"], motion["end"]["speed"]
    return (s >= MOTION_MIN and e >= MOTION_MIN and motion["cos"] >= MOTION_COS
            and motion["speed_ratio"] is not None and motion["speed_ratio"] <= MOTION_RATIO)


# ---------------------------------------------------------------- audio

def _decode_audio(path):
    res = subprocess.run([media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", path, "-vn",
                          "-ac", "1", "-ar", str(AUDIO_RATE), "-f", "s16le", "-"],
                         capture_output=True, check=True)
    a = array("h")
    a.frombytes(res.stdout[: len(res.stdout) // 2 * 2])
    return a


def _windows(a):
    out = []
    for i in range(0, len(a) - WIN + 1, WIN):
        w = a[i:i + WIN]
        e = sum(v * v for v in w) / WIN
        d = sum((w[k] - w[k - 1]) ** 2 for k in range(1, WIN)) / (WIN - 1)
        zc = sum(1 for k in range(1, WIN) if (w[k] >= 0) != (w[k - 1] >= 0)) / (WIN - 1)
        out.append({"rms": math.sqrt(e), "db": 10 * math.log10(e / 32768.0 ** 2 + 1e-12),
                    "zcr": zc, "hf": math.sqrt(d / (4 * e)) if e > 0 else 0.0})
    return out


def _block(ws):
    return (sum(w["db"] for w in ws) / len(ws), sum(w["zcr"] for w in ws) / len(ws),
            sum(w["hf"] for w in ws) / len(ws))


def _dist(p, q):
    return abs(p[0] - q[0]) / 6.0 + abs(p[1] - q[1]) / 0.05 + abs(p[2] - q[2]) / 0.2


def _speech_like(ws):
    """Syllable-rate (2-8 Hz) modulation of the loudness envelope over a ~2 s stretch."""
    env = [w["rms"] for w in ws]
    if len(env) < 50:
        return 0.0, 0.0
    mean = sum(env) / len(env)
    if mean < 1e-6:
        return 0.0, 0.0
    dev = [v - mean for v in env]
    depth = math.sqrt(sum(d * d for d in dev) / len(dev)) / mean
    n, rate = len(dev), 1000.0 / (WIN * 1000.0 / AUDIO_RATE)  # 50 envelope samples per second
    total = band = 0.0
    for k in range(1, n // 2):
        f = k * rate / n
        p = abs(sum(dev[i] * cmath.exp(-2j * math.pi * k * i / n) for i in range(n))) ** 2
        total += p
        if 2.0 <= f <= 8.0:
            band += p
    return depth, (band / total if total else 0.0)


def analyze_audio(path):
    """Does the sound run straight through the seam (possible wrap-around sentence)?"""
    try:
        a = _decode_audio(path)
    except subprocess.CalledProcessError:
        a = array("h")
    ws = _windows(a)
    if len(ws) < 4 * BLOCK:
        return {"has_audio": False, "wrap": False, "speech_like": False}
    med = _median([w["db"] for w in ws])
    floor = max(SILENT_DB, med - ACTIVE_BELOW_MEDIAN)
    end_db = sum(w["db"] for w in ws[-8:]) / 8
    start_db = sum(w["db"] for w in ws[:8]) / 8
    end_active, start_active = end_db > floor, start_db > floor
    blocks = [_block(ws[i:i + BLOCK]) for i in range(0, len(ws) - BLOCK + 1, BLOCK)]
    adj = sorted(_dist(blocks[i], blocks[i + 1]) for i in range(len(blocks) - 1))
    p90 = adj[int(0.90 * (len(adj) - 1))] if adj else 0.0
    seam_d = _dist(_block(ws[-BLOCK:]), _block(ws[:BLOCK]))
    continuous = seam_d <= max(p90, 0.5)
    jump = abs(end_db - start_db)
    span = min(100, len(ws) // 2)
    d_end, b_end = _speech_like(ws[-span:])
    d_start, b_start = _speech_like(ws[:span])
    speech = (min(d_end, d_start) >= SPEECH_DEPTH and min(b_end, b_start) >= SPEECH_BAND)
    wrap = end_active and start_active and continuous and jump <= 8.0
    return {"has_audio": True, "median_db": round(med, 1), "end_db": round(end_db, 1),
            "start_db": round(start_db, 1), "end_active": end_active, "start_active": start_active,
            "level_jump_db": round(jump, 1), "seam_distance": round(seam_d, 3),
            "adjacent_p90": round(p90, 3), "continuous": continuous,
            "speech_depth": [round(d_end, 3), round(d_start, 3)],
            "speech_band": [round(b_end, 3), round(b_start, 3)],
            "speech_like": speech, "wrap": wrap,
            "ends": "fades out / silent" if not end_active else ("runs through the seam" if wrap else "cut at the seam")}


# ---------------------------------------------------------------- analysis

def _timing(template):
    t = template.get("timing", template)
    if "frames" not in t or "clips" not in t:
        raise LoopError("expected a Layer 1 cuts JSON or a template (no timing section)")
    return t


def analyze(video, template, assume=None):
    """The `loop` section for a reference video and its Layer 1 timing/template."""
    timing = _timing(template)
    fps = float(media.fps_fraction(template.get("template", {}).get("fps") or timing["fps"]))
    cuts = sorted(int(c["start_frame"]) for c in timing["clips"] if int(c["start_frame"]) > 0)
    keep = set()
    for c in cuts:
        keep.update((c - 1, c))
    count, first, last, kept = read_ends(video, keep)
    cut_pairs = [compare(kept[c - 1], kept[c]) for c in cuts if c - 1 in kept and c in kept]
    m = measure_seam(count, first, last, fps, cuts, cut_pairs)
    audio = analyze_audio(video)
    seam, motion = m["seam"], m["motion"]
    types = []
    if frame_match(seam):
        types.append("frame match")
    if motion_match(motion):
        types.append("motion match")
    possible = []
    if not types and match_cut(seam):
        possible.append("match cut (same scene)")
    if audio.get("wrap") and audio.get("speech_like"):
        possible.append("sentence wrap (audio)")
    verdict = "loops" if types else ("possible loop" if possible else "no loop")
    loop = {"version": VERSION, "verdict": verdict, "types": types + possible,
            "detected": {"verdict": verdict, "types": types + possible},
            "seam": dict(seam, time=round(count / fps, 4)), "motion": motion, "audio": audio,
            "frames": count, "fps": round(fps, 4),
            "thumbs": {"last": jpeg_data_uri(last[-1]), "first": jpeg_data_uri(first[0])},
            "override": None}
    if assume in ("loop", "no-loop"):
        set_override(loop, assume)
    else:
        _finish(loop)
    return loop


def set_override(loop, assume):
    """Daxton's call beats the heuristic: 'loop', 'no-loop' or None (back to detected)."""
    if assume not in (None, "loop", "no-loop"):
        raise LoopError("assume must be 'loop', 'no-loop' or none")
    loop["override"] = assume
    det = loop["detected"]
    if assume == "loop":
        loop["verdict"], loop["types"] = "loops", det["types"] or ["marked as looping"]
    elif assume == "no-loop":
        loop["verdict"], loop["types"] = "no loop", []
    else:
        loop["verdict"], loop["types"] = det["verdict"], list(det["types"])
    return _finish(loop)


def _finish(loop):
    loop["loops"] = loop["verdict"] == "loops"
    loop["primary"] = (f"{loop['verdict']}: {', '.join(loop['types'])}" if loop["types"]
                       else loop["verdict"])
    loop["plan"] = plan(loop)
    loop["summary"] = _summary(loop)
    loop["tips"] = _tips(loop)
    return loop


def resolve_mode(loop, mode="auto", card_enabled=True):
    if mode not in MODES:
        raise LoopError(f"mode must be one of {', '.join(MODES)}")
    if mode == "auto":
        mode = "overlay" if loop and loop.get("loops") else "end"
    if not card_enabled and mode in ("overlay", "bridge"):
        mode = "off"
    return mode


def plan(loop, mode="auto", blend=DEFAULT_BLEND, card_enabled=True):
    m = resolve_mode(loop, mode, card_enabled)
    return {"mode": m, "requested": mode, "blend": 0.0 if m == "end" else round(float(blend), 3),
            "loops": m != "end", "description": MODE_TEXT[m]}


def _summary(loop):
    s, mo = loop["seam"], loop["motion"]
    bits = [f"seam {s['time']:.2f} s -> 0.00 s: difference {s['diff']:.1f} = {s['ratio']:.1f}x an "
            f"ordinary frame step" + (f", {s['vs_cut']:.2f}x a hard cut" if s.get("vs_cut") else "")
            + f"; structure {s['structure']:.2f}, colours {s['colour']:.2f}"]
    bits.append(f"camera at the end {mo['end']['speed']:.2f}, at the start {mo['start']['speed']:.2f} "
                f"frames/s (direction match {mo['cos']:.2f})")
    a = loop["audio"]
    bits.append(f"audio {a['ends']}" + (", speech-like rhythm" if a.get("speech_like") else "")
                if a.get("has_audio") else "no audio")
    if loop.get("override"):
        bits.append(f"marked '{loop['override']}' by hand")
    return "; ".join(bits) + "."


def _tips(loop):
    tips, types, p = [], loop["types"], loop["plan"]
    if loop["loops"]:
        tips.append("You marked the original as looping, so your render is built to loop." if loop.get("override")
                    else "The original loops: viewers rewatch without noticing the restart. Copy that.")
    if "frame match" in types:
        tips.append("End your last clip on (almost) the same picture your first clip opens on: same subject, "
                    "framing and light. Easiest: film one continuous take and use its end for the last slot "
                    "and the moment right after for slot 1.")
    if "motion match" in types:
        mo = loop["motion"]["end"]
        horiz = "left-to-right" if mo["vx"] < 0 else "right-to-left"
        tips.append(f"Keep the camera moving the same way at the end and at the start "
                    f"(the original moves {horiz if abs(mo['vx']) >= abs(mo['vy']) else 'vertically'} at about "
                    f"{mo['speed']:.1f} frame widths per second).")
    if "match cut (same scene)" in types:
        tips.append("The last shot shares the first shot's scene and colours (a match cut back to the start). "
                    "If that's on purpose, mark it as looping with --assume loop.")
    if "sentence wrap (audio)" in types:
        tips.append("The sound runs straight through the seam with a speech-like rhythm: the voiceover may wrap "
                    "around (last sentence leads into the first). Write your last line so it flows into your "
                    "first line. The render is silent, so record that in Layer 6 / Instagram.")
    if p["mode"] in ("overlay", "bridge", "off"):
        if p["blend"] > 0:
            tips.append(f"Your render dissolves the last {p['blend']:.1f} s into slot 1's opening. For the "
                        f"smoothest wrap, drop a clip into slot 1 and set its in-point at least {p['blend']:.1f} s "
                        f"in, so the dissolve lands on the real footage just before it (its pre-roll).")
        tips.append("End card: " + p["description"] + ".")
    else:
        tips.append("The original doesn't loop: it ends and cuts hard back to the start, so your render keeps "
                    "the normal 2 s end card at the end. Use --mode bridge/overlay to make yours loop anyway.")
    return tips


# ---------------------------------------------------------------- render check

def seam_of_video(path, fps=None):
    """Loop seam of any MP4 (e.g. a render): is the wrap like an ordinary step?"""
    if fps is None:
        fps = float(media.probe(path)["fps"])
    count, first, last, _ = read_ends(path)
    m = measure_seam(count, first, last, fps)
    s = m["seam"]
    return {"frames": count, "diff": s["diff"], "step": s["step"], "ratio": s["ratio"],
            "structure": s["structure"], "smooth": s["ratio"] <= SMOOTH_RATIO,
            "motion": m["motion"], "last_thumb": jpeg_data_uri(last[-1]),
            "first_thumb": jpeg_data_uri(first[0])}


def summary_text(loop):
    lines = [f"Loop point: {loop['primary'].upper()}", "  " + loop["summary"]]
    p = loop["plan"]
    lines.append(f"  render plan: mode {p['mode']}" + (f", {p['blend']:.2f} s dissolve into slot 1" if p["blend"] else "")
                 + f" ({p['description']})")
    lines += ["  tip: " + t for t in loop["tips"]]
    return "\n".join(lines)
