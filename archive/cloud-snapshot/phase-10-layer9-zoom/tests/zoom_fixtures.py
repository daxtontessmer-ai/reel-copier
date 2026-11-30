"""Synthetic reels with known zooms, pans and shake (ground truth for the Layer 9 tests and demo).

Every slot is cut out of a large textured still (made by ffmpeg's geq, a different texture and
colour per slot so Layer 1 sees each cut) with ffmpeg's own zoompan/crop expressions. The detector
in layers/zoom.py never sees these expressions: it only measures the frames.

Conventions (the same as the `zoom` section):
  scale   how much bigger the picture is at the end of the move than at its start (x1.20 = zoom in)
  dx, dy  how far the *camera* travels, as a fraction of the frame width / height
          (dx > 0 = pan right: the picture slides left; dy > 0 = tilt down)
  shake   amplitude = RMS offset of the frame, as a fraction of the frame width
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from layers import media  # noqa: E402

REEL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")
FPS = 30
W, H = 360, 640          # small, so the tests are quick (the detector works at 90x160 anyway)
SUPER = 3                # textures are SUPER x the frame size, so zoompan's whole-pixel crops are smooth

# slot plan: (seconds, motion). Times on whole frames at 30 fps.
SLOTS = [
    {"length": 2.0, "motion": None},
    {"length": 2.0, "motion": {"type": "zoom_in", "start": 0.0, "end": 2.0, "scale": 1.20, "easing": "linear"}},
    {"length": 2.0, "motion": {"type": "punch_in", "start": 0.6, "end": 0.8, "scale": 1.35, "easing": "ease_out"}},
    {"length": 2.0, "motion": {"type": "pan", "start": 0.0, "end": 2.0, "dx": 0.30, "dy": 0.0, "easing": "linear"}},
    {"length": 1.5, "motion": {"type": "shake", "start": 0.0, "end": 1.5, "amplitude": 0.025}},
    {"length": 2.0, "motion": {"type": "zoom_out", "start": 0.0, "end": 2.0, "scale": 1 / 1.25, "easing": "linear"}},
    {"length": 1.5, "motion": {"type": "pan", "start": 0.0, "end": 1.5, "dx": 0.0, "dy": -0.20, "easing": "ease_in_out"}},
]
# slot 8 is slot 7's last frame, punched in x1.40 at the cut (a "zoom cut"), held still
PUNCH_CUT = {"length": 1.0, "scale": 1.40}


def truth():
    """The known moves with absolute times (s) and their slot numbers."""
    out, t0 = [], 0.0
    for i, s in enumerate(SLOTS):
        m = s["motion"]
        if m:
            d = dict(m, slot=i + 1, start=round(t0 + m["start"], 4), end=round(t0 + m["end"], 4))
            out.append(d)
        t0 += s["length"]
    out.append({"type": "punch_in", "slot": len(SLOTS) + 1, "start": round(t0, 4), "end": round(t0, 4),
                "scale": PUNCH_CUT["scale"], "at_cut": True})
    return out


def cut_times():
    t, out = 0.0, []
    for s in SLOTS:
        t += s["length"]
        out.append(round(t, 4))
    return out


def _run(cmd):
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {' '.join(cmd)}\n{res.stderr[-2000:]}")


def texture(path, k, w=W * SUPER, h=H * SUPER):
    """A smooth multi-scale colour texture (no flat areas, no repeats over the frame)."""
    a, b, c = 23 + 7 * k, 41 + 5 * k, 67 + 11 * k
    lum = (f"128+46*sin(X/{a}+2*sin(Y/{b}))+38*cos(Y/{a + 8}-X/{c})"
           f"+26*sin((X*X+Y*Y*0.7)/{9000 + 1500 * k})+18*sin(X/9.5+Y/13.1)")
    exprs = {"r": f"clip({lum}+{(k * 37) % 60 - 30},0,255)",
             "g": f"clip(255-({lum})*0.8+{(k * 53) % 50},0,255)",
             "b": f"clip(({lum})*0.6+{(k * 71) % 90},0,255)"}
    _run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-f", "lavfi",
          "-i", f"color=c=black:s={w}x{h}:d=1,format=rgb24",
          "-vf", f"geq=r='{exprs['r']}':g='{exprs['g']}':b='{exprs['b']}'", "-frames:v", "1", path])
    return path


def _ease_expr(u, easing):
    if easing == "ease_out":
        return f"(1-pow(1-{u},2))"
    if easing == "ease_in_out":
        return f"({u}*{u}*(3-2*{u}))"
    return f"({u})"


def _progress(m, n_frames):
    """zoompan expression of eased progress 0..1 over the move (by output frame `on`)."""
    f0, f1 = int(round(m["start"] * FPS)), int(round(m["end"] * FPS))
    u = f"clip((on-{f0})/{max(1, f1 - f0)},0,1)"
    return _ease_expr(u, m.get("easing", "linear"))


def slot_clip(path, tex, frames, motion, base_zoom=1.6):
    """One slot: `frames` frames cut out of `tex` with the move applied (zoompan, centred)."""
    z, cx, cy = f"{base_zoom}", "0", "0"   # zoom; camera centre offset in frame widths / heights
    if motion and motion["type"] in ("zoom_in", "zoom_out", "punch_in", "punch_out"):
        z = f"{base_zoom}*pow({motion['scale']},{_progress(motion, frames)})"
    elif motion and motion["type"] == "pan":
        p = _progress(motion, frames)
        cx = f"({motion['dx']}*({p}-0.5))"
        cy = f"({motion['dy']}*({p}-0.5))"
    elif motion and motion["type"] == "shake":
        a = motion["amplitude"]
        # irregular jitter, RMS ~= a in each axis (sum of incommensurate sines, unit RMS)
        cx = f"({a}*(0.95*sin(on*2.37+0.4)+0.95*sin(on*1.13+2.1)+0.45*sin(on*4.4)))"
        cy = f"({a}*(0.95*sin(on*1.91+1.3)+0.95*sin(on*2.83+0.2)+0.45*sin(on*3.7+1)))"
    # the window centre in texture coordinates; offsets are in units of the *shown* frame
    x = f"iw/2-iw/zoom/2+({cx})*iw/zoom"
    y = f"ih/2-ih/zoom/2+({cy})*ih/zoom"
    _run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-loop", "1", "-framerate", str(FPS),
          "-i", tex, "-vf",
          f"zoompan=z='{z}':x='{x}':y='{y}':d=1:s={W}x{H}:fps={FPS},setsar=1,format=yuv420p",
          "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-r", str(FPS), path])
    return path


def make_zoom_reel(out, tmp, with_punch_cut=True):
    """The fixture reel: SLOTS (+ the punch-in cut slot). Returns out."""
    os.makedirs(tmp, exist_ok=True)
    parts = []
    for i, s in enumerate(SLOTS):
        tex = texture(os.path.join(tmp, f"tex{i + 1}.png"), i + 1)
        frames = int(round(s["length"] * FPS))
        parts.append(slot_clip(os.path.join(tmp, f"slot{i + 1}.mp4"), tex, frames, s["motion"]))
    if with_punch_cut:
        # slot 8 continues slot 7's last framing, zoomed x1.40 at once: same texture, same centre
        last = SLOTS[-1]["motion"]
        k = len(SLOTS)
        frames = int(round(PUNCH_CUT["length"] * FPS))
        tex = os.path.join(tmp, f"tex{k}.png")
        cy = last["dy"] * 0.5
        z = 1.6 * PUNCH_CUT["scale"]
        p = os.path.join(tmp, f"slot{k + 1}.mp4")
        _run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-loop", "1", "-framerate", str(FPS),
              "-i", tex, "-vf",
              f"zoompan=z='{z}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2+({cy})*ih/1.6':d=1:s={W}x{H}:fps={FPS},"
              f"setsar=1,format=yuv420p", "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast",
              "-crf", "12", "-r", str(FPS), p])
        parts.append(p)
    lst = os.path.join(tmp, "list.txt")
    with open(lst, "w") as f:
        for p in parts:
            f.write(f"file '{p}'\n")
    _run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-f", "concat", "-safe", "0", "-i", lst,
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p", "-r", str(FPS), out])
    return out


def make_still_clip(out, seconds=3.0, k=9, w=W, h=H):
    """A plain textured clip with no motion at all (a stand-in for my own footage)."""
    tex = texture(out + ".png", k, w * 2, h * 2)
    _run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-loop", "1", "-framerate", str(FPS),
          "-i", tex, "-vf", f"scale={w}:{h}:flags=lanczos,setsar=1,format=yuv420p", "-t", f"{seconds}",
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-r", str(FPS), out])
    os.remove(tex)
    return out
