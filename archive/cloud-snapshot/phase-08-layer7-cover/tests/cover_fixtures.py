"""Synthetic reels with known good and bad cover frames (ground truth for the Layer 7 tests).

`make_cover_reel` builds a 1080x1920 30 fps reel of six 1.5 s shots, all made with ffmpeg:

  slot 1  dark        test pattern, underexposed                 -> "too dark"
  slot 2  soft        test pattern under a heavy blur            -> "soft / out of focus"
  slot 3  GOOD        sharp scene, well lit, a face in the middle -> the best cover
  slot 4  cut off     the same scene, the face half off the left edge
  slot 5  blown out   test pattern pushed to white                -> "too bright"
  slot 6  whip        the test pattern sliding fast, motion-blurred -> soft
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from layers import media  # noqa: E402

SHOT = 1.5
SHOTS = ["dark", "soft", "good", "cutoff", "blown", "whip"]
BEST_SLOT = 3
FACE_W, FACE_H = 360, 470


def _ff(*args):
    subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", *args], check=True)


def make_face(out):
    """A face-like PNG: a skin-tone oval with darker eyes and mouth, transparent around it."""
    w, h = FACE_W, FACE_H
    oval = f"lte(pow((X-{w / 2})/{w / 2},2)+pow((Y-{h / 2})/{h / 2},2),1)"
    eye = (f"(lte(pow((X-{w * 0.32})/{w * 0.07},2)+pow((Y-{h * 0.4})/{h * 0.035},2),1)"
           f"+lte(pow((X-{w * 0.68})/{w * 0.07},2)+pow((Y-{h * 0.4})/{h * 0.035},2),1)"
           f"+lte(pow((X-{w * 0.5})/{w * 0.16},2)+pow((Y-{h * 0.72})/{h * 0.03},2),1))")
    shade = f"(1-0.12*(Y/{h}))"
    _ff("-f", "lavfi", "-i", f"color=black:s={w}x{h}", "-frames:v", "1",
        "-vf", f"format=rgba,geq=r='if({eye},70,222*{shade})':g='if({eye},45,170*{shade})':"
               f"b='if({eye},40,138*{shade})':a='255*{oval}'", out)
    return out


def make_cover_reel(out, tmp):
    """The six-shot reel above. Returns (path, template) where the template has the slot timing."""
    os.makedirs(tmp, exist_ok=True)
    face = make_face(os.path.join(tmp, "face.png"))
    d = SHOT
    pat = f"testsrc2=s=1080x1920:r=30:d={d}"
    scene = (f"color=c=0x8cc4ef:s=1080x1920:r=30:d={d},drawbox=y=1150:w=1080:h=770:c=0x24401c:t=fill,"
             f"drawgrid=w=60:h=60:t=2:c=0xffffff@0.35")
    inputs = [pat, pat, scene, scene, pat, f"testsrc2=s=2160x1920:r=30:d={d}"]
    args = []
    for src in inputs:
        args += ["-f", "lavfi", "-i", src]
    args += ["-loop", "1", "-t", f"{d}", "-i", face]
    fc = [
        "[0:v]eq=brightness=-0.42:contrast=0.6,setsar=1[s1]",
        "[1:v]boxblur=24:3,setsar=1[s2]",
        f"[6:v]split[f1][f2]",
        f"[2:v][f1]overlay=x={(1080 - FACE_W) // 2}:y=640:shortest=1,setsar=1[s3]",
        f"[3:v][f2]overlay=x=-{FACE_W // 2}:y=640:shortest=1,setsar=1[s4]",
        "[4:v]eq=brightness=0.55:contrast=0.5,setsar=1[s5]",
        "[5:v]crop=1080:1920:x='min(1080,t*1400)':y=0,tmix=frames=7,setsar=1[s6]",   # 47 px/frame + motion blur
        "[s1][s2][s3][s4][s5][s6]concat=n=6:v=1:a=0,format=yuv420p[v]",
    ]
    _ff(*args, "-filter_complex", ";".join(fc), "-map", "[v]", "-r", "30",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", out)
    n = int(round(d * 30))
    slots = [{"index": i + 1, "start_frame": i * n, "frames": n, "start": i * d, "end": (i + 1) * d}
             for i in range(len(SHOTS))]
    template = {"template": {"fps": "30", "frames": n * len(SHOTS), "duration": d * len(SHOTS),
                             "width": 1080, "height": 1920, "slots": slots,
                             "end_card": {"enabled": False, "duration": 2.0}}}
    return out, template


if __name__ == "__main__":
    print(make_cover_reel(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "/tmp/coverfx")[0])
