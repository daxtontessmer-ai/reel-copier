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


def _subject_layers(T, mid, mats, video, outdir, mdir, bands=None):
    """A silhouette transition, split into its layers (`layers.py`): the subject (traced: a person by the
    person model, an object by its cleaned matte), the band it may break out of, the side it comes from, and
    its outline. Each frame keeps the combined matte as `raster` (what a render with the original footage
    draws) plus `subject` (PNG), `band` (rect fractions or None) and `subject_kind`."""
    from . import layers
    from .frames import read_frames
    k, e = T["start"], T["end"]
    n = len(mid)
    A, B = mid[k - 1], mid[min(n - 1, e + 1)]
    typ, ds = layers.split_transition([mid[f] for f in range(k, e)], mats, A, B, bands=bands)
    T["layer_type"] = typ
    T["side"] = "carry" if typ == "carry" else "next"
    for fr, d in zip(T["frames"], ds):
        f = fr["frame"]
        for key in ("rect", "polys"):
            fr.pop(key, None)
        p = os.path.join(mdir, f"{f:05d}.png")
        Image.fromarray(d["matte"].astype(np.uint8) * 255).save(p)
        sp = os.path.join(mdir, f"s{f:05d}.png")
        Image.fromarray(d["subject"].astype(np.uint8) * 255).save(sp)
        fr.update(raster=os.path.relpath(p, outdir), subject=os.path.relpath(sp, outdir), band=d["band"],
                  subject_kind=d["kind"], subject_box=layers.subject_box(d["subject"]))
        if d["band"] and d["subject"].any():
            pb = layers.person_box(mid[f], d["subject"])
            if pb:
                fr["person_box"] = pb
    # the outline, at full size on the middle frame
    want = {k - 1, (k + e) // 2, min(n - 1, e + 1)}
    full = {}
    for i, f in enumerate(read_frames(video)):
        if i in want:
            full[i] = f
        if i >= max(want):
            break
    mi = (k + e) // 2
    d = ds[mi - k]
    T["stroke"] = layers.stroke_of(full[mi], full[k - 1], full[min(n - 1, e + 1)], d["subject"],
                                   inside="A" if typ == "carry" else "B") if d["subject"].sum() else None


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
            # a full-frame dissolve (the next shot over a fading ghost of the last one) is a global blend,
            # not a mask: per pixel "closer to B" on a 50 % blend is a random half mask
            fits = [cutmod.dissolve_alpha(mid[f], a_ref, b_ref) for f in range(k, e)]
            dis = [a is not None and 0.08 <= a <= 0.92 and rd < 0.75 * rm for a, rd, rm in fits]
            if sum(dis) >= max(1, 0.7 * len(dis)):
                tlist.append({"type": "matte", "kind": "dissolve", "start": k, "end": e, "from_slot": to - 1,
                              "to_slot": to, "frames": [{"frame": f, "alpha": round(float(min(1, max(0, a or 0))), 3)}
                                                         for f, (a, _, _) in zip(range(k, e), fits)]})
                continue
            mats = [cutmod.matte_for(mid[f], a_ref, b_ref) for f in range(k, e)]
            mdir = os.path.join(outdir, f"matte_{k:05d}")
            os.makedirs(mdir, exist_ok=True)
            frames = []
            # a pane transition is panes on every frame: if most frames fit >= 2 panes, fit them all as panes
            first = [cutmod.fit_shape(m)[0] for m in mats]
            panes = sum(bool(x) and len(x.get("polys", [])) >= 2 for x in first) >= 0.5 * len(first)
            for f, m in zip(range(k, e), mats):
                shape, m = cutmod.fit_shape(m, prefer_polys=panes)
                if shape:
                    frames.append(dict(frame=f, **shape))
                else:
                    p = os.path.join(mdir, f"{f:05d}.png")
                    Image.fromarray((m * 255).astype(np.uint8)).save(p)
                    frames.append({"frame": f, "raster": os.path.relpath(p, outdir)})
            T = {"type": "matte", "start": k, "end": e, "from_slot": to - 1, "to_slot": to, "frames": frames}
            if not panes and sum("raster" in x for x in frames) >= 0.4 * len(frames):
                _subject_layers(T, mid, mats, video, outdir, mdir)
            elif not panes and all("rect" in x for x in frames):
                from . import layers
                cl = [cutmod.clean_matte(m) for m in mats]
                rects = [x["rect"] for x in frames]
                if layers.breaks_out(cl, rects):          # the box's subject breaks out of it: layered
                    _subject_layers(T, mid, mats, video, outdir, mdir, bands=rects)
            tlist.append(T)
        del mid
    spec["transitions"] = tlist
    spec["hidden_cuts"] = st.get("hidden_cuts", [])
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
