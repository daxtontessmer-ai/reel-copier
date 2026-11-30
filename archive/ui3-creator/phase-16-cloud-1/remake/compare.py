"""After a render: a cover JPG, the original and the new reel side by side, and a contact sheet."""
import os
import subprocess

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import media as md
from . import textrender as tr
from .frames import probe


def _grab(path, t, w):
    out = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0, t):.3f}", "-i", path,
                          "-frames:v", "1", "-vf", f"scale={w}:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
                         capture_output=True).stdout
    from io import BytesIO
    return Image.open(BytesIO(out)).convert("RGB") if out else None


def cover(video, out_jpg):
    """The best-looking frame of the reel's first 60 % (sharp, bright, a face if there is one)."""
    d = probe(video)["duration"]
    best = None
    for t in np.linspace(0.3, max(0.4, 0.6 * d), 14):
        im = _grab(video, t, 320)
        if im is None:
            continue
        _, st = md._frame_stats(np.asarray(im))
        st["motion"] = 0.03
        sc = md.score(st)
        if best is None or sc > best[0]:
            best = (sc, t)
    t = best[1] if best else 0.5
    _grab(video, t, probe(video)["w"]).save(out_jpg, quality=90)
    return {"path": out_jpg, "t": round(float(t), 2)}


def side_by_side(ref, video, out, h=960):
    """original | remake, each `h` tall, the remake's audio. Written to a side file, then renamed."""
    final, out = out, out[:-4] + ".part.mp4"
    _sbs(ref, video, out, h)
    os.replace(out, final)
    return final


def _sbs(ref, video, out, h):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", ref, "-i", video, "-filter_complex",
                    f"[0:v]scale=-2:{h},setsar=1,fps=30[a];[1:v]scale=-2:{h},setsar=1,fps=30[b];[a][b]hstack=2[v]",
                    "-map", "[v]", "-map", "1:a?", "-c:v", "libx264", "-crf", "28", "-preset", "medium",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-shortest", out], check=True)
    return out


def contact_sheet(ref, video, out_jpg, tpl=None, n=12, tw=180):
    """Two rows per strip: the original's frame over the remake's at the same moments (slot middles when
    the template is given)."""
    d = probe(video)["duration"]
    if tpl:
        ts = [(s["t0"] + s["t1"]) / 2 for s in tpl["slots"]]
        if len(ts) > n:
            ts = [ts[int(round(i))] for i in np.linspace(0, len(ts) - 1, n)]
        if len(ts) < 6:
            ts = list(np.linspace(0.2, d - 0.2, n))
    else:
        ts = list(np.linspace(0.2, d - 0.2, n))
    rows = [("original", ref), ("yours", video)] if ref else [("yours", video)]
    pr = probe(video)
    th = int(round(tw * pr["h"] / pr["w"]))
    lab = 22
    sheet = Image.new("RGB", (len(ts) * tw, len(rows) * (th + lab)), (18, 18, 22))
    dr = ImageDraw.Draw(sheet)
    try:
        f = ImageFont.truetype(tr.font_path("Inter-Medium") if _has("Inter-Medium") else tr.font_path(), 14)
    except Exception:
        f = ImageFont.load_default()
    for r, (name, p) in enumerate(rows):
        for i, t in enumerate(ts):
            im = _grab(p, t, tw)
            if im is None:
                continue
            im = im.resize((tw, th))
            y = r * (th + lab)
            sheet.paste(im, (i * tw, y + lab))
            dr.text((i * tw + 4, y + 3), f"{name} {t:.1f}s", font=f, fill=(220, 220, 230))
    sheet.save(out_jpg, quality=88)
    return out_jpg


def _has(name):
    try:
        tr.font_path(name)
        return True
    except FileNotFoundError:
        return False
