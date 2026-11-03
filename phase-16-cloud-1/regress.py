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

from reelcopier16 import TEMPLATES, use_originals  # noqa: E402
from remake import assets, render as rd, template as tp, verify as vf  # noqa: E402

ALL = sorted(d for d in os.listdir(TEMPLATES) if os.path.isfile(os.path.join(TEMPLATES, d, "template.json")))


def run(tid, work, ocr=True):
    src = os.path.join(TEMPLATES, tid)
    wd = os.path.join(work, tid)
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
    use_originals(tpl)
    out = os.path.join(wd, "regress.mp4")
    rd.render(tpl, out, base=wd)
    has_text = bool(tpl.get("text"))
    res = vf.verify(assets.reference(tpl), out, ocr=ocr and has_text)
    res["layers"] = vf.layer_report(tpl, out, base=wd)
    res.pop("_ssim_all", None)
    with open(os.path.join(wd, "regress.json"), "w") as f:
        json.dump(res, f, indent=1)
    return res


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
        print(f"== {tid}: {'PASS' if res['pass'] and L['pass'] else 'FAIL'}")
        print(vf.summary(res))
        print(f"layers: {'PASS' if L['pass'] else 'FAIL'}")
        ok &= bool(res["pass"] and L["pass"])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
