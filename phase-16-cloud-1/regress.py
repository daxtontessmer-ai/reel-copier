#!/usr/bin/env python3
"""Regression check on the shipped templates: render each with the reel's own clips (and the original words,
restored from `original_text`) and verify it against the original: cuts, SSIM, audio, OCR (text reels),
plus the layer report. The templates on disk are not changed (a copy is used).

  python3 regress.py [template ids; default: every template in templates/] [--work DIR] [--no-ocr]
"""
import argparse
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import envguard  # noqa: E402  (OpenCV 5 Pythons such as venv-rc16 segfault: re-run under setup_env.sh's)
if __name__ == "__main__":
    envguard.reexec_if_needed(__file__)
from reelcopier16 import TEMPLATES, use_originals  # noqa: E402
from remake import assets, render as rd, template as tp, verify as vf  # noqa: E402

# carousels (photo slides, no reference reel) have their own check: `reelcopier16.py carousel-regress`
ALL = sorted(d for d in os.listdir(TEMPLATES) if os.path.isfile(os.path.join(TEMPLATES, d, "template.json"))
             and "slides" not in json.load(open(os.path.join(TEMPLATES, d, "template.json"))))


def run(tid, work, ocr=True):
    src = os.path.join(TEMPLATES, tid)
    wd = os.path.join(work, tid)
    # plates cached from another version of the template (another branch / an older copy) render wrong pixels:
    # De_Aq FAILed (SSIM 0.925, cut 1143 missing) on plates left by another branch's build in the same worktree
    seen = os.path.join(wd, ".template_built.json")
    with open(os.path.join(src, "template.json"), "rb") as f:
        now = f.read()
    if os.path.isdir(wd) and not (os.path.isfile(seen) and open(seen, "rb").read() == now):
        shutil.rmtree(wd)
    if os.path.isdir(wd):
        # keep the plates built last time (slow), refresh everything else
        for n in os.listdir(src):
            s, d = os.path.join(src, n), os.path.join(wd, n)
            if os.path.isdir(s):
                shutil.copytree(s, d, dirs_exist_ok=True)
            else:
                shutil.copyfile(s, d)
    else:
        shutil.copytree(src, wd)
    tpl = tp.load(wd)
    assets.ensure(tpl, wd, plates=True)
    with open(seen, "wb") as f:
        f.write(now)
    use_originals(tpl)
    out = os.path.join(wd, "regress.mp4")
    rd.render(tpl, out, base=wd)
    has_text = bool(tpl.get("text"))
    res = vf.verify(assets.reference(tpl), out, ocr=ocr and has_text, soft_cuts=tpl.get("hidden_cuts", []),
                    box=(tpl.get("canvas") or {}).get("box"))
    res["layers"] = vf.layer_report(tpl, out, base=wd)
    res["panes"] = panes_check(tpl, out)
    from remake import structure
    res["structure"] = structure.check(tpl, assets.reference(tpl), wd, render=out)
    from remake import statictext
    res["font"] = statictext.font_check(tpl, assets.reference(tpl))
    res.pop("_ssim_all", None)
    with open(os.path.join(wd, "regress.json"), "w") as f:
        json.dump(res, f, indent=1)
    return res


def panes_check(tpl, out):
    """Every tilted-panel transition: the number of panes per frame in the render (measured the same way as
    in the original) must equal the original's, frame by frame, and the frame after must be full frame."""
    from remake import panes
    ref = assets.reference(tpl)
    rows = []
    for t in tpl.get("transitions", []):
        if t.get("type") != "panels":
            continue
        a = panes.count(ref, t["start"], t["end"])
        b = panes.count(out, t["start"], t["end"])
        rows.append({"id": t["id"], "frames": [t["start"], t["end"]], "original": [a[k] for k in sorted(a)],
                     "render": [b.get(k) for k in sorted(a)], "pass": all(a[k] == b.get(k) for k in a)})
    return {"transitions": rows, "pass": all(r["pass"] for r in rows)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="*", default=ALL)
    ap.add_argument("--work", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".regress"))
    ap.add_argument("--no-ocr", action="store_true")
    a = ap.parse_args()
    ok = True
    for tid in a.ids:
        res = run(tid, a.work, ocr=not a.no_ocr)
        L = res["layers"]
        # the old layer report (its own transition pairing) is information; structure.check is the gate
        allok = res['pass'] and res['panes']['pass'] and res['structure']['pass'] and res['font']['pass']
        print(f"== {tid}: {'PASS' if allok else 'FAIL'}")
        print(vf.summary(res))
        print(f"layer report (info): {'PASS' if L['pass'] else 'differs'}")
        for r in res["panes"]["transitions"]:
            print(f"panes #{r['id']} frames {r['frames']}: original {r['original']} render {r['render']} "
                  f"{'PASS' if r['pass'] else 'FAIL'}")
        from remake import structure
        print(structure.summary(res["structure"]))
        F = res["font"]
        print(f"font  {'PASS' if F['pass'] else 'FAIL'}" + (f"  stand-in {F['shipped']} {F['shipped_score']}, best "
              f"{F['best']} {F['best_score']} ({F['items']} words)" if F["items"] else "  (no static text)"))
        ok &= bool(allok)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
