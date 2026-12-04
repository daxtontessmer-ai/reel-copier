"""Look at a folder of the user's clips and photos: what is in each, and which parts are good.

Per video, frames sampled at SAMPLE_FPS (320 px wide) give, per sample:
  bright   mean luma (0-255)        sharp   log Laplacian variance (focus / motion blur)
  motion   mean abs change to the previous sample (0-1)
  face     largest frontal/profile face: [area fraction, cx, cy] or None (OpenCV Haar cascades)
  cx       where the subject is across the frame (face centre, else where the picture changes), 0-1
A sample's `score` (0-1) is high when the frame is not dark, is sharp, has some (not wild) motion and shows a
subject. A clip's `talking` score is how much of it is one face, front-on, from a steady camera: the A-roll.
Photos get the same numbers from one frame. All local OpenCV, nothing downloaded.
"""
import json
import os
import copy
import re
import subprocess
import threading

import cv2
import numpy as np
from PIL import Image, ImageOps

from .frames import probe

VIDEO_EXT = (".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".mts")
PHOTO_EXT = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".heic", ".tif", ".tiff")
AUDIO_EXT = (".m4a", ".mp3", ".wav", ".aac", ".flac", ".ogg")
SAMPLE_FPS = 4.0
AW = 320
VERSION = 10  # 10: 3x3 grid of brightness (light layout, Dec 4 iteration 014); 9: person mask area (parea: a flooded trace is no match for the original's subject); 8: mean Lab colour (object reveals match the original shot's colour); 7: brightness of the top / middle / bottom thirds (text contrast); 4: person counts from the fixed person model (LiteRT), pan per sample; 5: person box (pbox); 6: on every sample


_CASCADES = {}


HAAR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "haar")   # shipped copies (OpenCV 5 has none)


def _cascade(name):
    """OpenCV's Haar face cascade, or None when this cv2 has no CascadeClassifier (OpenCV 5 without contrib):
    then clips are still scored on brightness/sharpness/motion, just without faces. `requirements.txt` pins
    OpenCV 4 so faces are found."""
    if name not in _CASCADES:
        c = None
        if hasattr(cv2, "CascadeClassifier"):
            for d in (getattr(getattr(cv2, "data", None), "haarcascades", ""), HAAR):
                p = os.path.join(d, name)
                if os.path.isfile(p):
                    c = cv2.CascadeClassifier(p)
                    if not c.empty():
                        break
                    c = None
        if c is None:
            import sys
            print(f"note: no face detector in this OpenCV ({cv2.__version__}); install requirements.txt for faces",
                  file=sys.stderr)
        _CASCADES[name] = c
    return _CASCADES[name]


def faces(gray):
    """Faces in a grayscale frame: [(x, y, w, h, frontal)] in its pixels, largest first."""
    g = cv2.equalizeHist(gray)
    h, w = g.shape
    mn = max(16, int(0.06 * min(w, h)))
    front, prof = _cascade("haarcascade_frontalface_default.xml"), _cascade("haarcascade_profileface.xml")
    if front is None or prof is None:
        return []
    out = [(*map(int, r), True) for r in front.detectMultiScale(g, 1.12, 6, minSize=(mn, mn))]
    if not out:
        for flip in (False, True):
            gg = cv2.flip(g, 1) if flip else g
            for x, y, fw, fh in prof.detectMultiScale(gg, 1.12, 6, minSize=(mn, mn)):
                out.append((int(w - x - fw) if flip else int(x), int(y), int(fw), int(fh), False))
    return sorted(out, key=lambda r: -r[2] * r[3])


def _frame_stats(rgb, prev_gray=None):
    g = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    h, w = g.shape
    bright = float(g.mean())
    sharp = float(np.log1p(cv2.Laplacian(g, cv2.CV_64F).var()))
    fc = faces(g)
    face = None
    if fc:
        x, y, fw, fh, fr = fc[0]
        face = [round(fw * fh / (w * h), 4), round((x + fw / 2) / w, 3), round((y + fh / 2) / h, 3), int(fr)]
    motion, cx, pan = 0.0, 0.5, [0.0, 0.0]
    if prev_gray is not None:
        # the camera's own move between samples (phase correlation of the whole frame), in frame widths
        (px_, py_), resp = cv2.phaseCorrelate(prev_gray.astype(np.float32), g.astype(np.float32))
        if resp > 0.05:
            pan = [round(float(px_) / w, 4), round(float(py_) / w, 4)]
        d = cv2.absdiff(g, prev_gray).astype(np.float32)
        motion = float(d.mean() / 255)
        col = d.mean(axis=0)
        if col.sum() > 1e-3:
            cx = float((col * np.arange(w)).sum() / col.sum() / w)
    if face:
        cx = face[1]
    bands = [round(float(g[k * h // 3:(k + 1) * h // 3].mean()), 1) for k in range(3)]
    grid = [round(float(g[r * h // 3:(r + 1) * h // 3, c * w // 3:(c + 1) * w // 3].mean()), 1)
            for r in range(3) for c in range(3)]
    lab = cv2.cvtColor(rgb[::4, ::4], cv2.COLOR_RGB2LAB).reshape(-1, 3).mean(0)     # same scale as a slot's `look`
    return g, {"bright": round(bright, 1), "sharp": round(sharp, 3), "motion": round(motion, 4),
               "face": face, "cx": round(cx, 3), "pan": pan, "bands": bands, "grid": grid, "lab": [round(float(v), 1) for v in lab]}


def _people(f, box=False):
    """How many whole-ish people are in view (person-model components with the head inside the frame); with
    box=True also the box (fractions [x0, y0, x1, y1]) around every confident person pixel, or None: the size and
    place of the subject a cut-out transition would trace in this frame, and that person's area (share of the frame)."""
    try:
        from . import persons
        p = persons.person_prob(f)
    except Exception:
        return (0, None, 0.0) if box else 0
    m = (p > 0.5).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    c = 0
    keep = np.zeros(m.shape, bool)
    for i in range(1, n):
        a = st[i, cv2.CC_STAT_AREA] / m.size
        if 0.01 <= a <= 0.45 and st[i, cv2.CC_STAT_TOP] > 0.04 * m.shape[0]:
            c += 1
        if a >= 0.01 and float(p[lab == i].mean()) >= 0.75:
            keep |= lab == i
    if not box:
        return c
    ys, xs = np.nonzero(keep)
    h, w = m.shape
    pb = [round(xs.min() / w, 3), round(ys.min() / h, 3), round((xs.max() + 1) / w, 3), round((ys.max() + 1) / h, 3)] \
        if len(xs) else None
    return c, pb, round(float(keep.mean()), 4)


def score(s):
    """0-1: not dark (or blown out), sharp, some motion, a subject in view."""
    b = s["bright"]
    lum = float(np.clip((b - 28) / 45, 0, 1) * np.clip((248 - b) / 25, 0, 1))
    sh = float(np.clip((s["sharp"] - 3.0) / 3.0, 0, 1))
    m = s["motion"]
    mo = float(np.clip(m / 0.025, 0, 1) - 0.8 * np.clip((m - 0.10) / 0.10, 0, 1))
    subj = 1.0 if s["face"] else 0.35
    return round(lum * (0.15 + 0.45 * sh + 0.15 * max(0.0, mo) + 0.25 * subj), 4)


def _sample_video(path):
    info = probe(path)
    w, h = info["w"], info["h"]          # probe reports the upright (display-rotated) size
    aw = AW if w >= h else int(AW * w / h) // 2 * 2
    ah = int(round(aw * h / w / 2)) * 2
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-an", "-vf",
           f"fps={SAMPLE_FPS},scale={aw}:{ah}:flags=area", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    n = len(raw) // (aw * ah * 3)
    arr = np.frombuffer(raw[:n * aw * ah * 3], np.uint8).reshape(n, ah, aw, 3)
    samples, prev = [], None
    for i, f in enumerate(arr):
        prev, st = _frame_stats(f, prev)
        # every sample: a person walking in shows up 0.25 s later, and cut-outs need the exact moment
        st["people"], st["pbox"], st["parea"] = _people(f, box=True)
        st["t"] = round(i / SAMPLE_FPS, 3)
        st["score"] = score(st)
        samples.append(st)
    return {"w": w, "h": h, "fps": info["fps"], "duration": info["duration"], "samples": samples}


def _photo(path):
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    w, h = im.size
    sm = im.resize((AW, max(2, int(AW * h / w))) if w >= h else (max(2, int(AW * w / h)), AW))
    _, st = _frame_stats(np.asarray(sm))
    st["motion"] = 0.02          # a still: neutral
    st["t"] = 0.0
    st["score"] = score(st)
    return {"w": w, "h": h, "samples": [st]}


def talking(m):
    """How much a clip looks like a talking head: one face, front-on, big enough, steady camera."""
    s = m.get("samples") or []
    if not s:
        return 0.0
    f = [x for x in s if x["face"] and x["face"][3] and x["face"][0] >= 0.01 and x["bright"] > 30]
    steady = np.mean([x["motion"] < 0.06 for x in s])
    return round(len(f) / len(s) * (0.5 + 0.5 * steady), 3)


_CACHE_LOCK = threading.Lock()      # the upload pre-scan (server thread) and scan() share media_cache.json


def _key(p):
    st = os.stat(p)
    return f"{p}|{st.st_size}|{int(st.st_mtime)}|{VERSION}"


def _read_cache(cpath):
    try:
        with open(cpath) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _write_cache(cpath, entries):
    """Merge entries into the cache file (another thread may have added clips since we read it)."""
    with _CACHE_LOCK:
        cache = _read_cache(cpath)
        cache.update(entries)
        tmp = f"{cpath}.{threading.get_ident()}.tmp"
        with open(tmp, "w") as f:
            json.dump(cache, f)
        os.replace(tmp, cpath)


def _record(p, kind):
    m = _sample_video(p) if kind == "video" else _photo(p)
    m.update(path=p, kind=kind)
    m["talking"] = talking(m)
    m["quality"] = round(float(np.mean([x["score"] for x in m["samples"]])), 4)
    return m


def prescan(path, cache_dir):
    """Scan one uploaded clip now (the server calls this in the background right after an upload), so a drop
    on a shot (`scan_file`) and Auto-assign (`scan`) find it in the cache instead of sampling it again."""
    p = os.path.abspath(path)
    ext = os.path.splitext(p)[1].lower()
    kind = "video" if ext in VIDEO_EXT else "photo" if ext in PHOTO_EXT else None
    if not kind or not os.path.isfile(p):
        return
    os.makedirs(cache_dir, exist_ok=True)
    cpath = os.path.join(cache_dir, "media_cache.json")
    key = _key(p)
    if key in _read_cache(cpath):
        return
    _write_cache(cpath, {key: _record(p, kind)})


def scan(folder, cache_dir=None):
    """All usable media in `folder` -> [{path, kind: video|photo, w, h, duration?, samples, talking}].
    Results are cached per file (size + mtime) in cache_dir/media_cache.json."""
    cache, cpath = {}, None
    if cache_dir:
        os.makedirs(cache_dir, exist_ok=True)
        cpath = os.path.join(cache_dir, "media_cache.json")
        cache = _read_cache(cpath)
    out, seen, new = [], set(), {}
    for name in sorted(os.listdir(folder)):
        p = os.path.abspath(os.path.join(folder, name))
        ext = os.path.splitext(name)[1].lower()
        if name.startswith(".") or not os.path.isfile(p):
            continue
        kind = "video" if ext in VIDEO_EXT else "photo" if ext in PHOTO_EXT else "audio" if ext in AUDIO_EXT else None
        if not kind:
            continue
        st = os.stat(p)
        same = (re.sub(r"^\d{10,}_", "", name).lower(), st.st_size)     # the same file uploaded twice
        if same in seen:
            continue
        seen.add(same)
        key = _key(p)
        if key in cache:
            out.append(cache[key])
            continue
        if kind == "audio":
            m = {"path": p, "kind": "audio"}
        else:
            try:
                m = _sample_video(p) if kind == "video" else _photo(p)
            except Exception as e:          # unreadable file: skip it, say so
                print(f"skipping {name}: {e}")
                continue
            m.update(path=p, kind=kind)
            m["talking"] = talking(m)
            m["quality"] = round(float(np.mean([x["score"] for x in m["samples"]])), 4)
        cache[key] = new[key] = m
        out.append(m)
    rescore(out)
    if cpath and new:
        _write_cache(cpath, new)
    return out


def rescore(ms):
    """Scores relative to this folder's footage: handheld phone video always moves a lot between samples, so
    'too much motion' and 'blurry' are judged against the folder's own typical motion and each clip's own
    sharpest frames (noise inflates absolute sharpness)."""
    vids = [m for m in ms if m["kind"] == "video" and m.get("samples")]
    mot = np.array([x["motion"] for m in vids for x in m["samples"][1:]] or [0.05])
    p50, p85 = float(np.percentile(mot, 50)), float(np.percentile(mot, 85))
    for m in vids:
        sh = np.array([x["sharp"] for x in m["samples"]])
        top = float(np.percentile(sh, 90))
        for x in m["samples"]:
            b = x["bright"]
            lum = float(np.clip((b - 28) / 45, 0, 1) * np.clip((248 - b) / 25, 0, 1))
            shr = float(np.clip(1 - (top - x["sharp"]) / 1.5, 0, 1))
            mm = x["motion"]
            mo = float(np.clip(mm / max(1e-4, 0.4 * p50), 0, 1)) - 1.6 * float(np.clip((mm - p85) / max(1e-4, p85), 0, 1))
            subj = 1.0 if x["face"] else 0.35
            x["score"] = round(lum * max(0.0, 0.2 + 0.4 * shr + 0.2 * mo + 0.25 * subj), 4)
            # as a still photo: sharp, steady, lit, ideally a face (motion is bad here)
            steady = float(np.clip(1 - (mm - 0.5 * p50) / max(1e-4, p85), 0, 1))
            x["still"] = round(lum * shr * (0.55 + 0.25 * steady + 0.2 * (1.0 if x["face"] else 0.0)), 4)
        m["quality"] = round(float(np.mean([x["score"] for x in m["samples"]])), 4)


def scan_file(path, cache_dir=None):
    """One file (a drop in the UI) -> the same record scan() makes. With cache_dir, a clip already scanned
    (by the upload pre-scan or Auto-assign) is read from media_cache.json instead of sampled again."""
    if cache_dir:
        p = os.path.abspath(path)
        hit = _read_cache(os.path.join(cache_dir, "media_cache.json")).get(_key(p)) if os.path.isfile(p) else None
        if hit:
            m = copy.deepcopy(hit)
            rescore([m])
            return m
    ext = os.path.splitext(path)[1].lower()
    m = _sample_video(path) if ext in VIDEO_EXT else _photo(path)
    m.update(path=os.path.abspath(path), kind="video" if ext in VIDEO_EXT else "photo")
    m["talking"] = talking(m)
    rescore([m])
    m["quality"] = round(float(np.mean([x["score"] for x in m["samples"]])), 4)
    return m
