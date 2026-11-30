"""Synthetic reels with known layouts (ground truth for the Layer 10 tests and demo).

Each slot is composited by ffmpeg from moving textures (tests/zoom_fixtures.texture, panned with a
time-based crop, a different texture per clip): full screen, a stacked split, a split where only the
top panel cuts, a side-by-side split with a white border, a picture-in-picture, a 16:9 clip over a
blurred copy of itself, and a 16:9 clip letterboxed on black. The detector in layers/layout.py only
sees the frames.

Rects are [x, y, w, h] as fractions of the frame.
"""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import zoom_fixtures as zf  # noqa: E402
from layers import media  # noqa: E402

FPS = 30
W, H = 360, 640
BORDER = 12                                  # px, the side-by-side split's white border
WIDE_H = 202                                 # a 16:9 clip across the full width
WIDE_Y = (H - WIDE_H) // 2 // 2 * 2          # 218
PIP = (200, 40, 128, 228)                    # x, y, w, h px

SLOTS = [
    {"length": 1.5, "type": "full", "clips": ["A"]},
    {"length": 2.0, "type": "split", "orientation": "stacked", "clips": ["B", "C"],
     "rects": [[0, 0, 1, 0.5], [0, 0.5, 1, 0.5]]},
    {"length": 1.5, "type": "split", "orientation": "stacked", "clips": ["D", "C"],   # only the top cuts
     "rects": [[0, 0, 1, 0.5], [0, 0.5, 1, 0.5]], "continues": [2]},
    {"length": 2.0, "type": "split", "orientation": "side_by_side", "clips": ["E", "F"],
     "rects": [[0, 0, (W - BORDER) / 2 / W, 1], [(W + BORDER) / 2 / W, 0, (W - BORDER) / 2 / W, 1]],
     "border": {"size": BORDER / W, "color": "#ffffff"}},
    {"length": 2.0, "type": "pip", "clips": ["G", "H"],
     "rects": [[0, 0, 1, 1], [PIP[0] / W, PIP[1] / H, PIP[2] / W, PIP[3] / H]]},
    {"length": 2.0, "type": "clip_over_clip", "background": "blur", "clips": ["I"],
     "rects": [[0, WIDE_Y / H, 1, WIDE_H / H]]},
    {"length": 1.5, "type": "clip_over_clip", "background": "color", "color": "#000000", "clips": ["J"],
     "rects": [[0, WIDE_Y / H, 1, WIDE_H / H]]},
    {"length": 1.0, "type": "full", "clips": ["K"]},
]
TEX = {c: i + 1 for i, c in enumerate("ABCDEFGHIJK")}
# each clip pans at its own speed (px/s, x and y): independent clips never move in lockstep
SPEED = {"A": (46, 23), "B": (60, 6), "C": (8, 50), "D": (35, 30), "E": (6, 60), "F": (55, 12),
         "G": (46, 23), "H": (18, 45), "I": (50, 20), "J": (30, 40), "K": (40, 10)}


def _run(cmd):
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {' '.join(cmd)}\n{res.stderr[-2000:]}")


def cut_times():
    t, out = 0.0, []
    for s in SLOTS[:-1]:
        t += s["length"]
        out.append(round(t, 4))
    return out


def truth():
    out, t0 = [], 0.0
    for i, s in enumerate(SLOTS):
        out.append(dict(s, slot=i + 1, start=round(t0, 4), end=round(t0 + s["length"], 4)))
        t0 += s["length"]
    return out


def moving(tex, w, h, t0, speed=(46, 23)):
    """A filter chain: the texture input panned diagonally, w x h, starting at time t0 of its pan."""
    vx, vy = speed
    return (f"crop={w}:{h}:x='min(iw-{w},{20}+{vx}*(t+{t0}))':y='min(ih-{h},{20}+{vy}*(t+{t0}))',"
            f"setsar=1,format=yuv420p")


def slot_clip(path, s, tex_paths, t_offset=0.0):
    n = int(round(s["length"] * FPS))
    args = [media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin"]
    for c in s["clips"]:
        args += ["-loop", "1", "-framerate", str(FPS), "-t", f"{s['length'] + 1:.3f}", "-i", tex_paths[c]]
    g = []
    t = s["type"]
    if t == "full":
        g.append(f"[0:v]{moving('', W, H, 0, SPEED[s['clips'][0]])}[v]")
    elif t == "split":
        g.append(f"color=c=white:s={W}x{H}:r={FPS}:d={s['length'] + 1}[bg]")
        cur = "bg"
        for i, r in enumerate(s["rects"]):
            x, y, w, h = round(r[0] * W), round(r[1] * H), round(r[2] * W), round(r[3] * H)
            # the bottom panel of slot 3 continues slot 2's bottom clip: same texture, later in its pan
            off = t_offset if (s.get("continues") and i + 1 in s["continues"]) else 0
            g.append(f"[{i}:v]{moving('', w, h, off, SPEED[s['clips'][i]])}[p{i}]")
            g.append(f"[{cur}][p{i}]overlay={x}:{y}[c{i}]")
            cur = f"c{i}"
        g.append(f"[{cur}]null[v]")
    elif t == "pip":
        x, y, w, h = PIP
        g.append(f"[0:v]{moving('', W, H, 0, SPEED[s['clips'][0]])}[bg]")
        g.append(f"[1:v]{moving('', w, h, 0, SPEED[s['clips'][1]])}[p]")
        g.append(f"[bg][p]overlay={x}:{y}[v]")
    else:
        g.append(f"[0:v]{moving('', W, WIDE_H, 0, SPEED[s['clips'][0]])},split[a][b]")
        if s["background"] == "blur":
            g.append(f"[b]scale=-2:{H},crop={W}:{H},boxblur=luma_radius=20:luma_power=3:chroma_radius=10:chroma_power=3[bg]")
        else:
            g.append(f"[b]nullsink")
            g.append(f"color=c=black:s={W}x{H}:r={FPS}:d={s['length'] + 1}[bg]")
        g.append(f"[bg][a]overlay=0:{WIDE_Y}[v]")
    args += ["-filter_complex", ";".join(g), "-map", "[v]", "-frames:v", str(n), "-c:v", "libx264",
             "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p", "-r", str(FPS), path]
    _run(args)
    return path


def make_layout_reel(out, tmp):
    os.makedirs(tmp, exist_ok=True)
    tex = {c: zf.texture(os.path.join(tmp, f"tex_{c}.png"), k + 2, 900, 1300) for c, k in TEX.items()}
    parts = []
    for i, s in enumerate(SLOTS):
        off = SLOTS[1]["length"] if s.get("continues") else 0.0
        parts.append(slot_clip(os.path.join(tmp, f"slot{i + 1}.mp4"), s, tex, off))
    lst = os.path.join(tmp, "list.txt")
    with open(lst, "w") as f:
        for p in parts:
            f.write(f"file '{p}'\n")
    _run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-f", "concat", "-safe", "0", "-i", lst,
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p", "-r", str(FPS), out])
    return out


def make_clip(out, k, seconds=2.5, w=W, h=H, speed=(40, 30)):
    """A moving textured clip (a stand-in for my own footage)."""
    tex = zf.texture(out + ".png", k, 900, 1300)
    _run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-loop", "1", "-framerate", str(FPS),
          "-t", f"{seconds + 0.5}", "-i", tex, "-vf", moving("", w, h, 0, speed), "-t", f"{seconds}",
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p", "-r", str(FPS), out])
    os.remove(tex)
    return out


def make_color_clip(out, color, seconds=2.5, w=W, h=H):
    """A plain colour clip (easy to find again in a render)."""
    _run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-f", "lavfi",
          "-i", f"color=c={color}:s={w}x{h}:r={FPS}:d={seconds}", "-c:v", "libx264", "-preset", "veryfast",
          "-crf", "14", "-pix_fmt", "yuv420p", out])
    return out
