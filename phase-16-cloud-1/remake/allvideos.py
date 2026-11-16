"""ALL VIDEOS/: one flat, easy-to-click folder at the top of the repo with every original, remake and
side-by-side (Daxton's standing rule, ORGANIZE_OUTPUTS.md). Copies only; the originals stay where tools
expect them.

  ORIGINAL - <reelId>.mp4
  REMAKE - <reelId> - <label>.mp4          (newest per reel: "NEWEST - REMAKE - ...")
  SIDE BY SIDE - <reelId> - <label>.mp4    (newest per reel: "NEWEST - SIDE BY SIDE - ...")
  Carousel <reelId> slides/slide NN.jpg

Exact duplicates (same SHA-256) are not copied twice. README.txt has one line per file.
"""
import glob
import hashlib
import json
import os
import re
import shutil
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DIR = os.environ.get("RC_ALL_VIDEOS_DIR") or os.path.join(REPO, "ALL VIDEOS")   # the Mac's auto-synced clone files its renders outside git
INDEX = os.path.join(DIR, ".index.json")          # file -> {sha, kind, reel, label, desc, source}


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _load():
    try:
        return json.load(open(INDEX))
    except (OSError, ValueError):
        return {}


def _save(ix):
    os.makedirs(DIR, exist_ok=True)
    with open(INDEX, "w") as f:
        json.dump(ix, f, indent=1, sort_keys=True)
    lines = ["ALL VIDEOS: every original, remake and side-by-side (copies). NEWEST - = the latest version of that"
             " reel's remake / side-by-side. One line per file:", ""]
    for name in sorted(ix):
        lines.append(f"{name}: {ix[name]['desc']}")
    with open(os.path.join(DIR, "README.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")


def _clean(s):
    return re.sub(r"[\\/:*?\"<>|]+", "-", s).strip()


def publish(kind, reel, src, label="", desc="", newest=True):
    """kind: ORIGINAL | REMAKE | SIDE BY SIDE. Returns the file name in ALL VIDEOS (or the existing duplicate)."""
    os.makedirs(DIR, exist_ok=True)
    ix = _load()
    sha = _sha(src)
    ext = os.path.splitext(src)[1].lower() or ".mp4"
    if kind == "ORIGINAL":
        name = f"ORIGINAL - {reel}{ext}"
    else:
        name = f"{kind} - {reel} - {_clean(label)}{ext}"
    dup = next((n for n, v in ix.items() if v["sha"] == sha and v["kind"] == kind and v["reel"] == reel), None)
    if dup:
        target = dup
    else:
        target = name
        if os.path.exists(os.path.join(DIR, target)) or ("NEWEST - " + target) in ix:
            target = f"{os.path.splitext(name)[0]} ({time.strftime('%Y-%m-%d %H%M')}){ext}"
        shutil.copyfile(src, os.path.join(DIR, target))
        ix[target] = {"sha": sha, "kind": kind, "reel": reel, "label": label,
                      "desc": desc or f"{kind.lower()} of {reel}" + (f", {label}" if label else ""),
                      "source": os.path.relpath(src, REPO), "added": time.strftime("%Y-%m-%d %H:%M")}
    if newest and kind != "ORIGINAL":
        target = _make_newest(ix, kind, reel, target)
    _save(ix)
    return target


def _make_newest(ix, kind, reel, target):
    for n in list(ix):
        v = ix[n]
        if v["kind"] == kind and v["reel"] == reel and n.startswith("NEWEST - ") and n != target:
            plain = n[len("NEWEST - "):]
            os.replace(os.path.join(DIR, n), os.path.join(DIR, plain))
            ix[plain] = ix.pop(n)
    if not target.startswith("NEWEST - "):
        new = "NEWEST - " + target
        os.replace(os.path.join(DIR, target), os.path.join(DIR, new))
        ix[new] = ix.pop(target)
        target = new
    return target


def publish_slides(reel, paths, label=""):
    d = os.path.join(DIR, f"Carousel {reel} slides")
    os.makedirs(d, exist_ok=True)
    ix = _load()
    for i, p in enumerate(sorted(paths), 1):
        name = f"Carousel {reel} slides/slide {i:02d}.jpg"
        shutil.copyfile(p, os.path.join(DIR, name))
        ix[name] = {"sha": _sha(p), "kind": "SLIDE", "reel": reel, "label": label,
                    "desc": f"carousel {reel}, your slide {i} ({label})", "source": os.path.relpath(p, REPO),
                    "added": time.strftime("%Y-%m-%d %H:%M")}
    _save(ix)


def check(paths=None):
    """Every finished render, side-by-side and original target has an identical copy in ALL VIDEOS.
    Returns (ok, missing)."""
    ix = _load()
    have = {v["sha"] for v in ix.values()}
    if paths is None:
        paths = sorted(glob.glob(os.path.join(REPO, "targets", "*.mp4")) +
                       glob.glob(os.path.join(REPO, "auto-proof", "*", "reel.mp4")) +
                       glob.glob(os.path.join(REPO, "auto-proof", "*", "compare.mp4")))
    missing = [os.path.relpath(p, REPO) for p in paths if os.path.isfile(p) and _sha(p) not in have]
    return not missing, missing


def backfill():
    """Copy every existing original, auto-proof remake / side-by-side and own-clips test render in."""
    for p in sorted(glob.glob(os.path.join(REPO, "targets", "*.mp4"))):
        publish("ORIGINAL", os.path.splitext(os.path.basename(p))[0], p, desc="the original reel (target)")
    for d in sorted(glob.glob(os.path.join(REPO, "auto-proof", "*"))):
        if not os.path.isdir(d):
            continue
        base = os.path.basename(d)
        reel = base.split("_swapped")[0]
        label = "auto-proof, user_clips" + (", swapped song (beat-snapped)" if "swapped" in base else "")
        if os.path.isfile(os.path.join(d, "reel.mp4")):
            publish("REMAKE", reel, os.path.join(d, "reel.mp4"), label,
                    f"remake of {reel} with Daxton's user_clips ({label})", newest="swapped" not in base)
        if os.path.isfile(os.path.join(d, "compare.mp4")):
            publish("SIDE BY SIDE", reel, os.path.join(d, "compare.mp4"), label,
                    f"original | remake, {reel} ({label})", newest="swapped" not in base)
        slides = sorted(glob.glob(os.path.join(d, "slides", "*.jpg")))
        if slides:
            publish_slides(reel.replace("carousel_", ""), slides, "auto-proof, user_clips")
    for p in sorted(glob.glob(os.path.join(REPO, "phase-16-cloud-1", "renders", "ownclips_*.mp4"))):
        reel = os.path.splitext(os.path.basename(p))[0].replace("ownclips_", "")
        publish("REMAKE", reel, p, "own-clips test (synthetic colour clips)",
                f"test render of the {reel} template with synthetic barcode clips", newest=False)
