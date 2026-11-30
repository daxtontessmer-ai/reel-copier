"""Layer 3: side-by-side check video of the loop seam.

1080x960: the original on the left, my render on the right. Each side plays its last 1.5 s
and then its first 1.5 s, twice, which is what a viewer sees when Instagram loops it.
A "WRAP" tag flashes on the first frames after each wrap so you know where to look.
"""

import os
import subprocess

from . import media

SPAN = 1.5


def _frames(path):
    info = media.probe(path)
    n = info.get("nb_frames") or int(round(info["duration"] * float(info["fps"])))
    return n, info["fps"]


def render(reference, mine, out_path, span=SPAN, fps=None):
    out_path = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    font = media.find_font() if media.has_filter("drawtext") else None
    rate_f = fps or _frames(reference)[1]
    rate = f"{rate_f.numerator}/{rate_f.denominator}"
    k = int(round(span * float(rate_f)))
    graph = []
    for i, (path, label) in enumerate(((reference, "ORIGINAL"), (mine, "MY RENDER"))):
        n, _ = _frames(path)
        kk = min(k, n // 2)
        graph.append(f"[{i}:v]fps={rate},scale=540:960:force_original_aspect_ratio=increase,crop=540:960,"
                     f"setsar=1,format=yuv420p,split=2[t{i}][h{i}]")
        graph.append(f"[t{i}]trim=start_frame={n - kk},setpts=PTS-STARTPTS,split=2[ta{i}][tb{i}]")
        graph.append(f"[h{i}]trim=end_frame={kk},setpts=PTS-STARTPTS,split=2[ha{i}][hb{i}]")
        chain = f"[ta{i}][ha{i}][tb{i}][hb{i}]concat=n=4:v=1:a=0"
        if font:
            fo = f"fontfile='{font}':" if "'" not in font else ""
            w1, w2 = kk / float(rate_f), 3 * kk / float(rate_f)
            chain += (f",drawtext={fo}text='{label}':fontsize=34:fontcolor=white:box=1:boxcolor=black@0.5:"
                      f"boxborderw=8:x=(w-text_w)/2:y=24"
                      f",drawtext={fo}text='WRAP':fontsize=44:fontcolor=yellow:box=1:boxcolor=black@0.5:"
                      f"boxborderw=8:x=(w-text_w)/2:y=h-120:"
                      f"enable='between(t\\,{w1:.3f}\\,{w1 + 0.25:.3f})+between(t\\,{w2:.3f}\\,{w2 + 0.25:.3f})'")
        graph.append(chain + f"[s{i}]")
    graph.append("[s0][s1]hstack=inputs=2[v]")
    args = [media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", reference, "-i", mine,
            "-filter_complex", ";".join(graph), "-map", "[v]", "-an", "-c:v", "libx264", "-crf", "20",
            "-pix_fmt", "yuv420p", "-r", rate, "-movflags", "+faststart", out_path]
    res = subprocess.run(args, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg check video failed: {res.stderr.strip()[-1500:]}")
    return out_path
