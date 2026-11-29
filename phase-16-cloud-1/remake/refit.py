"""Re-measure a template's shape transitions (inset / panels) from its reference video with the current
cuts.fit_shape, without re-running the whole analysis. Raster (cut-out) frames are left alone.
Usage: python -m remake.refit templates/<id> [--write] [--layers]   (--layers: only turn insets whose subject
breaks out of the box into layered reveals, `relayer`)
       python -m remake.refit templates/<id> --person-boxes [--write]   (whole-person boxes of layered reveals)"""
import json
import os
import sys

from . import analyze as an
from . import cuts as cm
from .frames import load_all


def refit(tdir, write=False, only_layers=False):
    p = os.path.join(tdir, "template.json")
    t = json.load(open(p))
    from .assets import reference
    ref = reference(t)
    W = an.MATTE_W
    H = int(round(W * t["h"] / t["w"] / 2)) * 2
    mid = load_all(ref, W, H)
    n = len(mid)
    changed = []
    for T in ([] if only_layers else t["transitions"]):
        if T["type"] not in ("inset", "panels"):
            continue
        k, e = T["start"], T["end"]
        a_ref, b_ref = mid[k - 1], mid[min(n - 1, e + 1)]
        for fr in T["frames"]:
            if "raster" in fr:
                continue
            shape, _ = cm.fit_shape(cm.matte_for(mid[fr["frame"]], a_ref, b_ref))
            if not shape:
                continue
            shape = json.loads(json.dumps(shape, default=float))
            old = {k2: fr[k2] for k2 in ("rect", "polys") if k2 in fr}
            if list(old) != list(shape) or (len(old.get("polys", [])) != len(shape.get("polys", []))):
                changed.append((T["id"], fr["frame"], list(old), list(shape), len(shape.get("polys", []))))
                fr.pop("rect", None)
                fr.pop("polys", None)
                fr.update(shape)
        if any("polys" in f for f in T["frames"]) and not any("raster" in f for f in T["frames"]):
            T["type"] = "panels"
            T["label"] = "next clip in tilted panels over the previous one"
            T["panes"] = max(len(f.get("polys", [])) or 1 for f in T["frames"])
    changed += relayer(t, tdir, mid, write)
    if write and changed:
        json.dump(t, open(p, "w"), indent=1)
    return changed


def relayer(t, tdir, mid, write=False):
    """Inset transitions whose subject breaks out of the box (`layers.breaks_out`) become layered reveals with the
    box as their band, as a fresh analysis makes them (LESSON 51). With write, edits t in place and writes the
    subject PNGs; returns change rows."""
    from . import layers
    ref = __import__("remake.assets", fromlist=["reference"]).reference(t)
    n = len(mid)
    rows = []
    for T in t["transitions"]:
        if T["type"] != "inset" or not all("rect" in f for f in T["frames"]):
            continue
        k, e = T["start"], T["end"]
        mats = [cm.matte_for(mid[f["frame"]], mid[k - 1], mid[min(n - 1, e + 1)]) for f in T["frames"]]
        rects = [f["rect"] for f in T["frames"]]
        if not layers.breaks_out([cm.clean_matte(m) for m in mats], rects):
            continue
        if not write:
            rows.append((T["id"], k, "inset", "breaks out: would become a subject reveal"))
            continue
        mdir = os.path.join(tdir, f"matte_{k:05d}")
        os.makedirs(mdir, exist_ok=True)
        an._subject_layers(T, mid, mats, ref, tdir, mdir, bands=rects)
        T["type"] = T["layer_type"]
        T["layers"] = [int(bool(f.get("band"))) + int(bool(f.get("subject_box"))) for f in T["frames"]]
        T["label"] = "a band of the next clip with its subject breaking out of it, over the previous one" \
            if T["type"] == "layered" else "the next clip's subject cut out over the previous one"
        # the timeline keeps its own copy of every transition
        t["timeline"] = [T if (x.get("id") == T["id"] and x["start"] == k) else x for x in t.get("timeline", [])]
        rows.append((T["id"], k, "inset", T["type"], [f.get("subject_kind") for f in T["frames"]]))
    return rows


def person_boxes(tdir, write=False):
    """Adds `person_box` (the whole person a layered reveal's breakout belongs to, `layers.person_box`) to the
    layered frames of a template made before it was measured (LESSON 54). Returns change rows."""
    import numpy as np
    from PIL import Image
    from . import layers
    from .assets import reference
    p = os.path.join(tdir, "template.json")
    t = json.load(open(p))
    W = an.MATTE_W
    H = int(round(W * t["h"] / t["w"] / 2)) * 2
    todo = {fr["frame"] for T in t.get("transitions", []) for fr in T.get("frames", [])
            if fr.get("band") and fr.get("subject")}
    if not todo:
        return []
    from .frames import read_frames
    got = {}
    for i, f in enumerate(read_frames(reference(t), w=W, h=H)):
        if i in todo:
            got[i] = f
        if i >= max(todo):
            break
    rows = []
    for T in t["transitions"]:
        for fr in T.get("frames", []):
            if fr["frame"] not in got:
                continue
            s = np.asarray(Image.open(os.path.join(tdir, fr["subject"])).convert("L").resize((W, H), Image.NEAREST)) > 127
            pb = layers.person_box(got[fr["frame"]], s)
            if pb != fr.get("person_box"):
                rows.append((T["id"], fr["frame"], fr.get("subject_box"), pb))
                if pb:
                    fr["person_box"] = pb
                else:
                    fr.pop("person_box", None)
    for T in t["transitions"]:
        t["timeline"] = [T if (x.get("id") == T["id"] and x.get("start") == T["start"]) else x
                         for x in t.get("timeline", [])]
    if write and rows:
        json.dump(t, open(p, "w"), indent=1)
    return rows


if __name__ == "__main__":
    if "--person-boxes" in sys.argv:
        for row in person_boxes(sys.argv[1], "--write" in sys.argv):
            print(row)
        sys.exit(0)
    for row in refit(sys.argv[1], "--write" in sys.argv, "--layers" in sys.argv):
        print(row)
