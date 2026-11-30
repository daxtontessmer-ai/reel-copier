#!/usr/bin/env python3
"""Layer 8 demo -> outputs/ (~2 min).

1. The real reel, Story_RiversAndRoads.mp4: detect sound effects, build the template, fill every slot
   with the reel's own shot (a stand-in for my clips), render.
2. The same reel's footage and song with five known effects laid on it (tests/sfx_fixtures.py,
   +6 dB, on the cuts): detect, fill from the library, render, and detect again on the render.

  outputs/sfx_result.json              Layer 8 on the real reel (hits, every rejected sound and why)
  outputs/rivers_template.json         the real reel through Layers 1b-8
  outputs/rivers_render.mp4            my render of it (+ _result.json)
  outputs/fx_reel.mp4                  the reel with five known effects (ground truth in demo_summary.json)
  outputs/fx_template.json             its template; each effect filled from the CC0 library
  outputs/fx_render.mp4                my render with the library sounds mixed in (+ _result.json)
  outputs/sfx_snapshot.html            the comparison page (static) for fx_template.json
  outputs/page_screenshot.png          headless screenshot of it (if Chrome is installed)
  outputs/demo_summary.json            the key numbers
"""

import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "outputs")
REEL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.dont_write_bytecode = True

import sfx_fixtures as fx  # noqa: E402
from layers import media  # noqa: E402
from layers import sfx  # noqa: E402


def run(*args):
    shown = " ".join(os.path.relpath(a, ROOT) if os.path.isabs(a) else a for a in args)
    print(f"$ python3 reelcopier8.py {shown}", flush=True)
    res = subprocess.run([sys.executable, os.path.join(ROOT, "reelcopier8.py"), *args],
                         capture_output=True, text=True, cwd=ROOT)
    if res.returncode != 0:
        sys.exit(res.stderr)
    return res.stdout


def o(*names):
    return os.path.join(OUT, *names)


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def fill_all(tj, fj, video):
    shutil.copy(tj, fj)
    for s in load(tj)["template"]["slots"]:
        run("fill", fj, str(s["index"]), video, "--in", f"{s['start']:.3f}")


def brief(h):
    return {"id": h["id"], "type": h["type"], "hits_at": sfx.anchor_time(h), "start": h["start"], "end": h["end"],
            "slot": h.get("slot"), "on_cut": h.get("on_cut"), "confidence": h.get("confidence"),
            "sound": (h.get("sound") or {}).get("id")}


def match(t, hits):
    """The detected hit of the same type nearest a true effect (within 0.3 s), or a miss."""
    near = [h for h in hits if h["type"] == t["type"] and abs(sfx.anchor_time(h) - t["at"]) <= 0.3]
    if not near:
        return {"type": t["type"], "at": t["at"], "found": False}
    h = min(near, key=lambda h: abs(sfx.anchor_time(h) - t["at"]))
    return {"type": t["type"], "at": t["at"], "found": True, "detected_at": sfx.anchor_time(h),
            "error_s": round(sfx.anchor_time(h) - t["at"], 3), "sound": h["sound"]["id"]}


def main():
    os.makedirs(OUT, exist_ok=True)
    # 1. the real reel
    print(run("sfx", REEL, "--json", "-o", o("sfx_result.json"))[:0] + run("sfx", REEL, "--rejected"))
    tj, fj = o("rivers_template.json"), o("rivers_filled.json")
    print(run("template", REEL, "-o", tj)[-300:])
    fill_all(tj, fj, REEL)
    print(run("render", fj, "-o", o("rivers_render.mp4"), "--no-labels", "--no-cover-pick", "--end-text", "Rivers & Roads"))

    # 2. the reel with known effects
    fx_reel = fx.make_sfx_reel(o("fx_reel.mp4"), o("_fx_tmp"), music="song", sfx_gain_db=6)
    shutil.rmtree(o("_fx_tmp"), ignore_errors=True)
    ftj, ffj = o("fx_template.json"), o("fx_filled.json")
    print(run("template", fx_reel, "-o", ftj)[-900:])
    fill_all(ftj, ffj, fx_reel)
    print(run("render", ffj, "-o", o("fx_render.mp4"), "--no-labels", "--no-cover-pick"))
    run("snapshot", ffj, o("sfx_snapshot.html"))
    again = sfx.analyze(o("fx_render.mp4"))

    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    if chrome:
        subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                        "--window-size=1400,2600", "--virtual-time-budget=4000",
                        f"--screenshot={o('page_screenshot.png')}", "file://" + o("sfx_snapshot.html")],
                       capture_output=True, timeout=120)

    real = load(o("sfx_result.json"))["sfx"]
    ft = load(ftj)["sfx"]
    rr, fr = load(o("rivers_render_result.json")), load(o("fx_render_result.json"))
    info = media.probe(o("rivers_render.mp4"))
    finfo = media.probe(o("fx_render.mp4"))
    summary = {
        "real_reel": {"file": os.path.basename(REEL), "summary": real["summary"], "hits": len(real["hits"]),
                      "candidates_checked": real["candidates"],
                      "rejected_reasons": sorted({r["reason"].split(" (")[0].split(":")[0] for r in real["rejected"]})},
        "real_render": {"file": "rivers_render.mp4", "width": info["width"], "height": info["height"],
                        "duration": rr["duration"], "frames": rr["frames"], "sfx_mixed_in": len(rr["sfx_placed"])},
        "fx_reel": {"truth": fx.TRUTH, "detected": [brief(h) for h in ft["hits"]], "summary": ft["summary"],
                    "per_truth": [match(t, ft["hits"]) for t in fx.TRUTH],
                    "false_hits": [brief(h) for h in ft["hits"]
                                   if not any(h["type"] == t["type"] and abs(sfx.anchor_time(h) - t["at"]) <= 0.3
                                              for t in fx.TRUTH)]},
        "fx_render": {"file": "fx_render.mp4", "width": finfo["width"], "height": finfo["height"],
                      "duration": fr["duration"], "sfx_mixed_in": len(fr["sfx_placed"]), "placed": fr["sfx_placed"],
                      "redetected": [{"type": h["type"], "hits_at": sfx.anchor_time(h)} for h in again["hits"]]},
    }
    for p in summary["fx_render"]["placed"]:
        p["path"] = os.path.relpath(p["path"], ROOT)
    with open(o("demo_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(json.dumps({k: v for k, v in summary.items() if k != "fx_render"}, indent=2))
    print("fx_render redetected:", summary["fx_render"]["redetected"])


if __name__ == "__main__":
    main()
