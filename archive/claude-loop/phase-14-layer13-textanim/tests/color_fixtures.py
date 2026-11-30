"""Synthetic reels with known colour grades and overlays (ground truth for the Layer 12 tests and demo).

Every shot is a moving colour texture (`texture`: bright top, darker bottom, soft colour). The *graded reel* gives each shot a
known look with ffmpeg filters the renderer never uses (`eq`, `colorchannelmixer`):

    1 neutral   2 warm   3 cool   4 dark + punchy   5 faded / matte + muted

The *overlay reel* has 4 neutral shots with a known vignette, grain and one light leak, all drawn with
`geq` expressions (the renderer uses ffmpeg's `vignette`, `noise` and a screen blend instead):

    vignette  picture x (1 - VIG_A * r^2), r = distance from the centre / distance to a corner
    grain     uniform luma noise with std GRAIN (8-bit levels)
    leak      a warm glow at (LEAK_X, LEAK_Y), fading in and out over LEAK_FRAMES of shot 3

The detector in layers/color.py only sees the frames.
"""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
from layers import media  # noqa: E402

FPS = 30
W, H = 360, 640
SHOT = 45                          # frames per shot (1.5 s)

LOOKS = [
    {"name": "neutral", "vf": "null"},
    {"name": "warm", "vf": "colorchannelmixer=rr=1.12:gg=1.0:bb=0.78"},
    {"name": "cool", "vf": "colorchannelmixer=rr=0.80:gg=0.98:bb=1.15"},
    {"name": "dark_punchy", "vf": "eq=brightness=-0.10:contrast=1.45"},
    {"name": "faded_muted", "vf": "eq=contrast=0.55:brightness=0.06:saturation=0.35"},
]
VIG_A = 0.45
GRAIN = 6.0
LEAK_SHOT = 3                      # 1-based
LEAK_FRAMES = (6, 38)             # frames inside that shot
LEAK_X, LEAK_Y = 0.82, 0.22


def _run(cmd):
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {' '.join(cmd)}\n{res.stderr[-2000:]}")


def _ff():
    return media.find_tool("ffmpeg")


def texture(path, k, w, h):
    """A scene-like still: bright top, darker bottom, soft colour and detail (a real luma range)."""
    lum = (f"(55+140*(1-Y/H)+32*sin(X/{37 + 3 * k}+{k})*cos(Y/{53 + 2 * k})+16*sin((X+Y)/{17 + k})"
           f"+10*sin(X/6.1+Y/7.3))")
    ex = {"r": f"clip({lum}+28*sin(X/{61 + 4 * k}+{k}),0,255)",
          "g": f"clip({lum}+16*cos(Y/{47 + k}),0,255)",
          "b": f"clip({lum}-24*sin(X/{61 + 4 * k}+{k})+26*(1-Y/H)-10,0,255)"}
    _run([_ff(), "-y", "-v", "error", "-nostdin", "-f", "lavfi", "-i", f"color=c=black:s={w}x{h}:d=1,format=rgb24",
          "-vf", f"geq=r='{ex['r']}':g='{ex['g']}':b='{ex['b']}'", "-frames:v", "1", path])
    return path


def make_clip(out, k, seconds=SHOT / FPS, speed=(30, 20), vf="null", w=W, h=H):
    """A moving texture clip with an optional look (a stand-in for footage)."""
    tex = texture(out + ".png", k, w + 200, h + 200)
    vx, vy = speed
    _run([_ff(), "-y", "-v", "error", "-nostdin", "-loop", "1", "-framerate", str(FPS), "-t", f"{seconds + 0.5}",
          "-i", tex, "-vf", f"crop={w}:{h}:x='min(iw-{w},10+{vx}*t)':y='min(ih-{h},10+{vy}*t)',setsar=1,"
                            f"format=rgb24,{vf},format=yuv420p",
          "-t", f"{seconds}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-pix_fmt", "yuv420p",
          "-r", str(FPS), out])
    os.remove(tex)
    return out


def _concat(parts, out, tmp):
    lst = os.path.join(tmp, "list.txt")
    with open(lst, "w") as f:
        for p in parts:
            f.write(f"file '{p}'\n")
    _run([_ff(), "-y", "-v", "error", "-nostdin", "-f", "concat", "-safe", "0", "-i", lst,
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-pix_fmt", "yuv420p", "-r", str(FPS), out])
    return out


def make_graded_reel(out, tmp):
    """5 shots, each with a known look (LOOKS)."""
    os.makedirs(tmp, exist_ok=True)
    parts = [make_clip(os.path.join(tmp, f"g{i}.mp4"), 3 + 2 * i, vf=lk["vf"], speed=(20 + 9 * i, 25 - 3 * i))
             for i, lk in enumerate(LOOKS)]
    return _concat(parts, out, tmp)


def make_overlay_reel(out, tmp):
    """4 neutral shots + vignette + grain + one light leak in shot LEAK_SHOT."""
    os.makedirs(tmp, exist_ok=True)
    parts = [make_clip(os.path.join(tmp, f"o{i}.mp4"), 4 + 3 * i, speed=(25 + 7 * i, 15 + 4 * i)) for i in range(4)]
    base = _concat(parts, os.path.join(tmp, "plain.mp4"), tmp)
    a = (LEAK_SHOT - 1) * SHOT + LEAK_FRAMES[0]
    b = (LEAK_SHOT - 1) * SHOT + LEAK_FRAMES[1]
    env = f"if(between(N\\,{a}\\,{b})\\,pow(sin(PI*(N-{a})/{b - a})\\,2)\\,0)"
    blob = f"exp(-(pow(X/W-{LEAK_X}\\,2)+pow((Y/H-{LEAK_Y})*1.3\\,2))/0.04)*{env}"
    vig = f"(1-{VIG_A}*(pow(X-W/2\\,2)+pow(Y-H/2\\,2))/(pow(W/2\\,2)+pow(H/2\\,2)))"
    vf = (f"format=rgb24,geq=r='clip(r(X\\,Y)*{vig}+190*{blob}\\,0\\,255)':g='clip(g(X\\,Y)*{vig}+105*{blob}\\,0\\,255)'"
          f":b='clip(b(X\\,Y)*{vig}+25*{blob}\\,0\\,255)',format=yuv444p,"
          f"geq=lum='clip(lum(X\\,Y)+{GRAIN * 12 ** 0.5:.4f}*(random(1)-0.5)\\,0\\,255)':cb='cb(X\\,Y)':cr='cr(X\\,Y)',"
          f"format=yuv420p")
    _run([_ff(), "-y", "-v", "error", "-nostdin", "-i", base, "-vf", vf, "-c:v", "libx264", "-preset", "veryfast",
          "-crf", "10", "-pix_fmt", "yuv420p", out])
    return out


def truth_vignette():
    """The fixture vignette's corner darkening, measured the way layers/color.py measures it (flat frame)."""
    from layers import color
    centre, outer = color._rings(color.SW, color.SH)
    w, h = color.SW, color.SH

    def f(i):
        x, y = i % w + 0.5, i // w + 0.5
        return 1 - VIG_A * ((x - w / 2) ** 2 + (y - h / 2) ** 2) / ((w / 2) ** 2 + (h / 2) ** 2)
    return 1 - (sum(map(f, outer)) / len(outer)) / (sum(map(f, centre)) / len(centre))


def leak_truth():
    a = (LEAK_SHOT - 1) * SHOT + LEAK_FRAMES[0]
    b = (LEAK_SHOT - 1) * SHOT + LEAK_FRAMES[1]
    return {"slot": LEAK_SHOT, "start_frame": a, "end_frame": b, "x": LEAK_X, "y": LEAK_Y, "side": "righttop"}


if __name__ == "__main__":
    d = sys.argv[1] if len(sys.argv) > 1 else "/tmp/colorfix"
    os.makedirs(d, exist_ok=True)
    print(make_graded_reel(os.path.join(d, "graded.mp4"), os.path.join(d, "tmp")))
    print(make_overlay_reel(os.path.join(d, "overlay.mp4"), os.path.join(d, "tmp")))
