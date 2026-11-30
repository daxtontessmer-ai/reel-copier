"""Re-measure a template's shape transitions (inset / panels) from its reference video with the current
cuts.fit_shape, without re-running the whole analysis. Raster (cut-out) frames are left alone.
Usage: python -m remake.refit templates/<id> [--write]"""
import json
import os
import sys

from . import analyze as an
from . import cuts as cm
from .frames import load_all


def refit(tdir, write=False):
    p = os.path.join(tdir, "template.json")
    t = json.load(open(p))
    from .assets import reference
    ref = reference(t)
    W = an.MATTE_W
    H = int(round(W * t["h"] / t["w"] / 2)) * 2
    mid = load_all(ref, W, H)
    n = len(mid)
    changed = []
    for T in t["transitions"]:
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
    if write and changed:
        json.dump(t, open(p, "w"), indent=1)
    return changed


if __name__ == "__main__":
    for row in refit(sys.argv[1], "--write" in sys.argv):
        print(row)
