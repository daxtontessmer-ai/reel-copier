"""Build an exact-remake spec from a finished reel: slots, transitions (with mattes), fades, text, audio."""
import json
import os

import numpy as np
from PIL import Image

from . import cuts as cutmod
from . import text as textmod
from .frames import load_all, probe

SMALL_W = 160
MATTE_W = 480


def analyze(video, outdir, do_text=True):
    os.makedirs(outdir, exist_ok=True)
    info = probe(video)
    W, H = info["w"], info["h"]
    sh = int(round(SMALL_W * H / W / 2)) * 2
    small = load_all(video, SMALL_W, sh)
    n = len(small)
    st = cutmod.detect(small, info["fps"])
    spec = {"version": 1, "reference": os.path.abspath(video), "w": W, "h": H,
            "fps_num": info["fps_num"], "fps_den": info["fps_den"], "n_frames": n}
    # slots: shot spans in output frames. A matte transition [s, e) sits between slot A (ends at s) and B
    # (starts at e).
    trans = {t["end"]: t for t in st["transitions"]}
    bounds = [0] + st["cuts"] + [n]
    slots = []
    for i, (a, b) in enumerate(zip(bounds[:-1], bounds[1:])):
        slots.append({"index": i, "start": a, "end": b})
    for i in range(1, len(slots)):
        t = trans.get(slots[i]["start"])
        if t:
            slots[i - 1]["end"] = t["start"]          # A's own frames stop where the matte starts
    spec["slots"] = slots
    # transitions with mattes at MATTE_W
    mh = int(round(MATTE_W * H / W / 2)) * 2
    tlist = []
    if st["transitions"]:
        mid = load_all(video, MATTE_W, mh)
        for t in st["transitions"]:
            k, e = t["start"], t["end"]
            to = next(i for i, s in enumerate(slots) if s["start"] == e)
            a_ref, b_ref = mid[k - 1], mid[min(n - 1, e + 1)]
            mats = [cutmod.matte_for(mid[f], a_ref, b_ref) for f in range(k, e)]
            mdir = os.path.join(outdir, f"matte_{k:05d}")
            os.makedirs(mdir, exist_ok=True)
            frames = []
            for f, m in zip(range(k, e), mats):
                shape, m = cutmod.fit_shape(m)
                if shape:
                    frames.append(dict(frame=f, **shape))
                else:
                    p = os.path.join(mdir, f"{f:05d}.png")
                    Image.fromarray((m * 255).astype(np.uint8)).save(p)
                    frames.append({"frame": f, "raster": os.path.relpath(p, outdir)})
            tlist.append({"type": "matte", "start": k, "end": e, "from_slot": to - 1, "to_slot": to,
                          "frames": frames})
        del mid
    spec["transitions"] = tlist
    spec["fades"] = st["fades"]
    spec["text"] = textmod.detect(video, st["cuts"], n) if do_text else []
    if do_text:
        from . import captions, stacked
        spec["text"] = stacked.merge(spec["text"], stacked.detect(video, st["cuts"], n))
        spec["text"] = captions.merge(spec["text"], captions.detect(video, n, hints=spec["text"]))
    for it in spec["text"]:
        it.setdefault("font", "InterDisplay-Black")
    spec["audio"] = {"source": os.path.abspath(video), "offset": 0.0, "gain_db": 0.0, "swap": None}
    spec["pip"] = []
    with open(os.path.join(outdir, "spec.json"), "w") as f:
        json.dump(spec, f, indent=1)
    return spec
