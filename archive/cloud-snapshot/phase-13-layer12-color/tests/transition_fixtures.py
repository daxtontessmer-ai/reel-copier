"""Synthetic reels with known transitions (ground truth for the Layer 11 tests and demo).

8 moving textured shots (tests/zoom_fixtures.texture, each panning at its own speed) joined by ffmpeg
with 7 known transitions: a hard cut, a crossfade, a whip, a zoom, a white flash, a glitch and a dip to
black. The fixture is built with *different* ffmpeg filters than layers/transition.py renders with
(xfade slide + gblur for the whip, xfade zoomin for the zoom, xfade fadewhite/fadeblack for the flash
and the dip, rgbashift + noise + a torn band for the glitch), so the detector is not only tested on its
own renders. The detector in layers/transition.py only sees the frames.

Each transition is centred on its boundary: `pre` frames before it, `post` frames after it.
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
HANDLE = 12                       # extra frames rendered on both ends of every shot

# shot lengths in frames (the boundary is where the next shot "owns" the frame)
SHOTS = [45, 54, 48, 51, 45, 54, 48, 45]
SPEED = [(46, 23), (8, 50), (55, 12), (6, 60), (35, 30), (60, 6), (18, 45), (40, 10)]
# the transition into shot k+1 (index k): type, pre, post frames, extras
TRANSITIONS = [
    {"type": "cut", "pre": 0, "post": 0},
    {"type": "crossfade", "pre": 8, "post": 8},
    {"type": "whip", "pre": 4, "post": 4, "direction": "left"},
    {"type": "zoom", "pre": 5, "post": 5, "direction": "in"},
    {"type": "flash", "pre": 3, "post": 3, "color": "#ffffff"},
    {"type": "glitch", "pre": 3, "post": 3},
    {"type": "dip", "pre": 6, "post": 6, "color": "#000000"},
]


def _run(cmd):
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {' '.join(cmd)}\n{res.stderr[-2000:]}")


def boundaries():
    """Frame of each boundary (the first frame of the next shot)."""
    out, f = [], 0
    for n in SHOTS[:-1]:
        f += n
        out.append(f)
    return out


def truth():
    out = []
    for i, (f, tr) in enumerate(zip(boundaries(), TRANSITIONS)):
        out.append(dict(tr, index=i + 1, frame=f, time=round(f / FPS, 4),
                        start=round((f - tr["pre"]) / FPS, 4), end=round((f + tr["post"]) / FPS, 4),
                        duration=round((tr["pre"] + tr["post"]) / FPS, 4)))
    return out


def total_frames():
    return sum(SHOTS)


def texture(path, k, w=900, h=1300):
    """A detailed colour texture: soft blobs, sharp-edged tiles and stripes in both directions, its own
    colours per k (so two shots never look alike)."""
    a, b, c, d = 17 + 3 * k, 23 + 2 * k, 31 + 4 * k, 37 + k
    lum = (f"128+40*sin(X/{a}+{k})*cos(Y/{b})+34*(2*gt(sin(X/{c}+{k}*0.7)*sin(Y/{d}-{k}),0)-1)"
           f"+22*sin((X+2*Y)/{41 + 5 * k})")
    ph = [k * 1.3, k * 1.3 + 2.1, k * 1.3 + 4.2]
    exprs = {ch: f"clip(({lum})*(0.75+0.35*sin({p:.2f}))+70*sin({p:.2f}+Y/{400 + 40 * k}),0,255)"
             for ch, p in zip("rgb", ph)}
    _run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-f", "lavfi",
          "-i", f"color=c=black:s={w}x{h}:d=1,format=rgb24",
          "-vf", f"geq=r='{exprs['r']}':g='{exprs['g']}':b='{exprs['b']}'", "-frames:v", "1", path])
    return path


def _shot(path, k, tex, frames):
    vx, vy = SPEED[k]
    sec = frames / FPS
    _run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-loop", "1", "-framerate", str(FPS),
          "-t", f"{sec + 1:.3f}", "-i", tex, "-vf",
          f"crop={W}:{H}:x='min(iw-{W},20+{vx}*t)':y='min(ih-{H},20+{vy}*t)',setsar=1,format=yuv420p",
          "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-pix_fmt", "yuv420p",
          "-r", str(FPS), path])
    return path


XFADE = {"crossfade": "fade", "whip": "slideleft", "zoom": "zoomin", "flash": "fadewhite", "dip": "fadeblack"}


def make_transition_reel(out, tmp):
    """Write the reel (W x H, FPS) and return its path."""
    os.makedirs(tmp, exist_ok=True)
    bounds = [0] + boundaries() + [total_frames()]
    shots = []
    for k in range(len(SHOTS)):
        tex = texture(os.path.join(tmp, f"tex{k}.png"), k)
        shots.append(_shot(os.path.join(tmp, f"shot{k}.mp4"), k, tex, SHOTS[k] + 2 * HANDLE))
    args = [media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin"]
    for p in shots:
        args += ["-i", p]
    g = []
    # every input i has HANDLE frames before its own first frame: trim so that the stream starts at
    # (its first frame - pre of the transition into it) and ends at (its last frame + post of the next)
    for k in range(len(SHOTS)):
        pre = TRANSITIONS[k - 1]["pre"] if k > 0 and TRANSITIONS[k - 1]["type"] != "glitch" else 0
        post = (TRANSITIONS[k]["post"] if k < len(TRANSITIONS) and TRANSITIONS[k]["type"] != "glitch" else 0)
        a, b = HANDLE - pre, HANDLE + SHOTS[k] + post
        g.append(f"[{k}:v]trim=start_frame={a}:end_frame={b},setpts=PTS-STARTPTS,fps={FPS}[s{k}]")
    cur = "s0"
    for k, tr in enumerate(TRANSITIONS):
        nxt, out_l = f"s{k + 1}", f"j{k}"
        if tr["type"] in ("cut", "glitch"):
            g.append(f"[{cur}][{nxt}]concat=n=2:v=1:a=0,fps={FPS}[{out_l}]")
        else:
            d = (tr["pre"] + tr["post"]) / FPS
            off = (bounds[k + 1] - tr["pre"]) / FPS
            g.append(f"[{cur}][{nxt}]xfade=transition={XFADE[tr['type']]}:duration={d:.5f}:offset={off:.5f},"
                     f"fps={FPS}[{out_l}]")
        cur = out_l
    # effects on top of the joined stream
    post = []
    for k, tr in enumerate(TRANSITIONS):
        a, b = bounds[k + 1] - tr["pre"], bounds[k + 1] + tr["post"] - 1
        en = f"enable='between(n,{a},{b})'"
        if tr["type"] == "whip":
            post.append(f"gblur=sigma=14:sigmaV=0.01:{en}")
        elif tr["type"] == "glitch":
            post += [f"rgbashift=rh=-14:bh=14:gv=3:edge=wrap:{en}", f"noise=alls=40:allf=t:{en}"]
    g.append(f"[{cur}]fps={FPS},format=yuv420p" + "".join("," + p for p in post) + "[v]")
    args += ["-filter_complex", ";".join(g), "-map", "[v]", "-frames:v", str(total_frames()),
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p", "-r", str(FPS), out]
    _run(args)
    return out


def make_clip(out, k, seconds=2.5, speed=(40, 30), w=W, h=H):
    """A moving textured clip (a stand-in for my own footage)."""
    tex = texture(out + ".png", k)
    vx, vy = speed
    _run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-loop", "1", "-framerate", str(FPS),
          "-t", f"{seconds + 0.5}", "-i", tex, "-vf",
          f"crop={w}:{h}:x='min(iw-{w},20+{vx}*t)':y='min(ih-{h},20+{vy}*t)',setsar=1,format=yuv420p",
          "-t", f"{seconds}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p",
          "-r", str(FPS), out])
    os.remove(tex)
    return out


if __name__ == "__main__":
    import json
    out = sys.argv[1] if len(sys.argv) > 1 else "/tmp/transition_reel.mp4"
    make_transition_reel(out, os.path.join(os.path.dirname(os.path.abspath(out)), "trfix_tmp"))
    print(out)
    print(json.dumps(truth(), indent=1))
