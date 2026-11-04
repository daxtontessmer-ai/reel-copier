"""Make a template renderable on any checkout: find its reference reel and rebuild the derived files.

template.json is committed, but the files made from the reel (the original audio, the slot plates, the overlay
plates, the graphic PNGs) are not always there: a fresh clone, or a template copied on another machine whose
`reference` path does not exist here. `ensure()` points the template at `targets/<id>.mp4` when its own path is
missing and rebuilds whatever derived file is missing. Nothing here needs OCR.
"""
import os
import subprocess

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def locate(path):
    """A path baked in on another computer, resolved to a file in this checkout.

    Templates store absolute paths from the machine that built them (`/workspace/...`,
    `/Users/...`, `/home/...`). When that file is not here, the same `targets/` tail
    (or the path relative to the repo) is used. A path that exists is left as it is,
    so a render on the original machine still reads the original file.
    """
    if not path or os.path.isfile(path):
        return path
    norm = path.replace("\\", "/")
    cands = []
    marker = "/targets/"
    if marker in norm:
        cands.append(os.path.join(REPO, "targets", norm.split(marker, 1)[1]))
    for root in ("/workspace/rc-loop/", "/workspace/", "/home/user/reel-copier/"):
        if norm.startswith(root):
            cands.append(os.path.join(REPO, norm[len(root):]))
    if norm.startswith(("/workspace/", "/Users/", "/home/")):
        cands.append(os.path.join(REPO, "targets", os.path.basename(norm)))
    root = os.path.realpath(REPO)
    for cand in cands:
        cand = os.path.realpath(cand)
        if (cand == root or cand.startswith(root + os.sep)) and os.path.isfile(cand):
            return cand
    return path


def reference(tpl):
    ref = locate(tpl.get("reference") or "")
    if ref and os.path.isfile(ref):
        return ref
    for name in (os.path.basename(tpl.get("reference") or ""), f"{tpl.get('id', '')}.mp4"):
        p = os.path.join(REPO, "targets", name)
        if name and os.path.isfile(p):
            return p
    raise FileNotFoundError(f"reference reel for {tpl.get('id')} ({ref})")


def _exists(wd, fill):
    return bool(fill and fill.get("path")) and os.path.isfile(
        fill["path"] if os.path.isabs(fill["path"]) else os.path.join(wd, fill["path"]))


def ensure(tpl, wd, plates=True):
    """Fix `reference` / audio source paths and rebuild missing derived files. Returns the list of rebuilt parts."""
    from . import overlays as ov
    from . import plates as pl
    ref = reference(tpl)
    done = []
    if tpl.get("reference") != ref:
        tpl["reference"] = ref
        done.append("reference")
    au = tpl.setdefault("audio", {})
    src = locate(au.get("source") or "")
    if src and os.path.isfile(src) and src != au.get("source"):
        au["source"] = src
        done.append("audio source")
    elif au.get("source") and not os.path.isfile(au["source"]):
        au["source"] = ref
        done.append("audio source")
    apath = os.path.join(wd, au.get("original") or "audio/original.m4a")
    if not os.path.isfile(apath):
        os.makedirs(os.path.dirname(apath), exist_ok=True)
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", ref, "-vn", "-c:a", "copy", apath], check=True)
        au["original"] = os.path.relpath(apath, wd)
        done.append("audio")
    ovs = tpl.get("overlays") or []
    gfx = [o for o in ovs if o.get("kind") == "graphic"]
    if any(not _exists(wd, o.get("original_fill")) for o in gfx):
        found = ov.graphics(ref, {k: v for k, v in tpl.items() if k != "overlays"} |
                            {"overlays": [o for o in ovs if o.get("kind") != "graphic"]}, wd)
        for o in gfx:
            if _exists(wd, o.get("original_fill")):
                continue
            k0 = o["keys"][0]
            best = max(found, default=None, key=lambda g: _iou(g["keys"][0], k0))
            if best is None or _iou(best["keys"][0], k0) < 0.5:
                raise RuntimeError(f"graphic layer {o['id']} not found again in {ref}")
            src = os.path.join(wd, best["original_fill"]["path"])
            dst = os.path.join(wd, o["original_fill"]["path"])
            if src != dst:
                os.replace(src, dst)
            o["keys"] = best["keys"]
            o["alpha_px"] = best["alpha_px"]
            o["label"] = best["label"].replace(f"Layer {best['id']}:", f"Layer {o['id']}:")
            if o.get("fill") and o["fill"].get("original"):
                o["fill"] = dict(o["original_fill"])
        for g in found:                        # PNGs of layers this template does not list
            p = os.path.join(wd, g["original_fill"]["path"])
            if os.path.isfile(p) and not any(o["original_fill"]["path"] == g["original_fill"]["path"] for o in gfx):
                os.remove(p)
        done.append("graphics")
    if plates:
        if any(not _exists(wd, o.get("original_fill")) for o in ovs if o.get("kind") != "graphic"):
            ov.make_originals(tpl, wd)
            done.append("overlay plates")
        if any(not _exists(wd, s.get("original_fill")) for s in tpl["slots"]):
            pl.make(tpl, wd, video=ref, key="original_fill")
            done.append("plates")
    return done


def _iou(a, b):
    ax1, ay1, bx1, by1 = a["x"] + a["w"], a["y"] + a["h"], b["x"] + b["w"], b["y"] + b["h"]
    iw = max(0.0, min(ax1, bx1) - max(a["x"], b["x"]))
    ih = max(0.0, min(ay1, by1) - max(a["y"], b["y"]))
    u = a["w"] * a["h"] + b["w"] * b["h"] - iw * ih
    return float(iw * ih / u) if u > 0 else 0.0


def clear_fills(tpl):
    """The template as shipped to the user: every slot and footage overlay empty (placeholder), graphics kept."""
    for s in tpl["slots"]:
        s["fill"] = None
    for o in tpl.get("overlays") or []:
        o["fill"] = dict(o["original_fill"]) if o.get("kind") == "graphic" and o.get("original_fill") else None
    au = tpl.get("audio") or {}
    au["swap"] = None
    return tpl


def is_original(wd, fill):
    """True if a fill plays footage cut from the reference (a plate), not a template graphic or user media."""
    if not fill or not fill.get("path"):
        return False
    p = fill["path"].replace("\\", "/")
    return p.startswith("plates/") or (p.startswith("overlay_plates/") and not p.endswith(".png")) \
        or os.path.abspath(os.path.join(wd, p)).startswith(os.path.join(REPO, "targets"))

