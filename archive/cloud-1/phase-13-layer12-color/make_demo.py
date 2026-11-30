#!/usr/bin/env python3
"""Layer 12 demo -> outputs/ (~3 min).

1. The real reel, Story_RiversAndRoads.mp4: measure the look of every slot, build the template (Layers
   1b-12), fill every slot with a *different* shot of the same reel (slot k gets shot k+5: real footage
   with the wrong look, a stand-in for my clips), render without and with the colour layer, and measure
   both renders against the reference, slot by slot.
2. The synthetic reel with a known vignette, grain and light leak (tests/color_fixtures.py), because the
   real reel has none: detect, fill with plain clips, render, and detect again on the render.

  outputs/color_result.json          Layer 12 on the real reel (`reelcopier12.py color`)
  outputs/rivers_template.json       the real reel through Layers 1b-12, filled
  outputs/rivers_render.mp4          my render with the colour layer (+ _result.json, _cover.jpg)
  outputs/rivers_render_nocolor.mp4  the same render with --no-color (for comparison)
  outputs/rivers_contact.png         one frame per slot: original (top), my clips as they are (middle),
                                     my clips graded by Layer 12 (bottom)
  outputs/overlay_reel.mp4           the reel with a known vignette, grain and light leak
  outputs/overlay_template.json      its template, filled with plain clips
  outputs/overlay_render.mp4         my render: vignette, grain and the leak copied (+ _result.json)
  outputs/color_snapshot.html        the comparison page (static) for rivers_template.json
  outputs/page_screenshot.png        headless screenshot of it (if Chrome is installed)
  outputs/clips/                     the stand-in clips the templates are filled with (kept, so the
                                     templates and the snapshot page still work)
  outputs/demo_summary.json          the key numbers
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

import color_fixtures as cf  # noqa: E402
from layers import color  # noqa: E402
from layers import media  # noqa: E402


def run(*args):
    shown = " ".join(os.path.relpath(a, ROOT) if os.path.isabs(a) else a for a in args)
    print(f"$ python3 reelcopier12.py {shown}", flush=True)
    res = subprocess.run([sys.executable, os.path.join(ROOT, "reelcopier12.py"), *args],
                         capture_output=True, text=True, cwd=ROOT)
    if res.returncode != 0:
        sys.exit(res.stderr)
    return res.stdout


def o(*names):
    return os.path.join(OUT, *names)


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def rows_summary(rows):
    return [{"slot": r["slot"], "reference": r["reference"], "render": r["render"],
             "distance": round(color.look_distance(r["render"], r["reference"]), 2)} for r in rows]


def main():
    os.makedirs(OUT, exist_ok=True)
    tmp = o("tmp")
    os.makedirs(tmp, exist_ok=True)
    os.makedirs(o("clips"), exist_ok=True)
    ff = media.find_tool("ffmpeg")
    summary = {}

    # 1. the real reel
    run("color", REEL, "-o", o("color_result.json"))
    real = load(o("color_result.json"))["color"]
    print(color.summary_text(real))
    tj = o("rivers_template.json")
    run("template", REEL, "-o", tj)
    t = load(tj)
    slots = t["template"]["slots"]
    n = len(slots)
    shots = []
    for s in slots:     # every shot of the reel, cut out with ffmpeg
        part = o("clips", f"shot{s['index']}.mp4")
        subprocess.run([ff, "-y", "-v", "error", "-nostdin", "-ss", f"{s['start']:.3f}", "-i", REEL,
                        "-t", f"{s['end'] - s['start']:.3f}", "-an", "-c:v", "libx264", "-preset", "veryfast",
                        "-crf", "16", part], check=True)
        shots.append(part)
    used = {}
    for s in slots:     # slot k gets shot k+5: real footage with another slot's look
        k = s["index"]
        src = shots[(k - 1 + 5) % n]
        used[k] = (k - 1 + 5) % n + 1
        run("fill", tj, str(k), src)
    print(run("render", tj, "-o", o("rivers_render_nocolor.mp4"), "--no-color"))
    print(run("render", tj, "-o", o("rivers_render.mp4")))
    t = load(tj)
    plain = rows_summary(color.compare(t["color"], o("rivers_render_nocolor.mp4"), t))
    graded = rows_summary(color.compare(t["color"], o("rivers_render.mp4"), t))
    rinfo = load(o("rivers_render_result.json"))
    summary["real_reel"] = {
        "file": "Story_RiversAndRoads.mp4", "summary": real["summary"],
        "reel_look": real["reel"]["look"],
        "slots": [{"index": s["index"], "start": s["start"], "end": s["end"], "labels": s["look"]["labels"],
                   "average_color": s["look"]["average_color"], "brightness": s["look"]["brightness"],
                   "contrast": s["look"]["contrast"], "saturation": s["look"]["saturation"],
                   "warmth": s["look"]["warmth"], "grain": s["look"]["grain"]} for s in real["slots"]],
        "vignette": real["vignette"], "grain": {k: real["grain"][k] for k in ("detected", "sigma")},
        "light_leaks": real["light_leaks"]["events"],
        "filled_with_shot": used,
        "render": {"frames": rinfo["frames"], "duration": rinfo["duration"],
                   "slots_graded": len(rinfo["color_placed"])},
        "match": {"look_distance_without_color": round(sum(r["distance"] for r in plain), 1),
                  "look_distance_with_color": round(sum(r["distance"] for r in graded), 1),
                  "per_slot_without": [r["distance"] for r in plain],
                  "per_slot_with": [r["distance"] for r in graded],
                  "rows_with_color": graded}}

    # contact sheet: the middle frame of every slot, original / my clips as they are / graded
    sel = "+".join(f"eq(n\\,{s['start_frame'] + s['frames'] // 2})" for s in slots)
    vf = f"select='{sel}',scale=90:160,tile={n}x1"
    subprocess.run([ff, "-y", "-v", "error", "-nostdin", "-i", REEL, "-i", o("rivers_render_nocolor.mp4"),
                    "-i", o("rivers_render.mp4"), "-filter_complex",
                    f"[0:v]{vf}[a];[1:v]{vf}[b];[2:v]{vf}[c];[a][b][c]vstack=inputs=3", "-frames:v", "1",
                    o("rivers_contact.png")], check=True)

    # 2. the synthetic reel with known overlays
    reel = cf.make_overlay_reel(o("overlay_reel.mp4"), os.path.join(tmp, "ov"))
    lj = o("overlay_template.json")
    run("template", reel, "-o", lj)
    for name in ("transitions-off", "zoom-off", "layout-off"):
        run(name, lj)
    for s in load(lj)["template"]["slots"]:
        c = cf.make_clip(o("clips", f"mine{s['index']}.mp4"), 20 + s["index"], seconds=2.0,
                         speed=(12 + 5 * s["index"], 9 + 3 * s["index"]))
        run("fill", lj, str(s["index"]), c)
    print(run("render", lj, "-o", o("overlay_render.mp4")))
    lt = load(lj)
    ref = lt["color"]
    again = color.analyze(o("overlay_render.mp4"), lt)
    summary["synthetic_overlays"] = {
        "file": "overlay_reel.mp4",
        "truth": {"vignette": round(cf.truth_vignette(), 3), "grain_sigma": cf.GRAIN, "leak": cf.leak_truth()},
        "detected": {"vignette": ref["vignette"]["strength"], "grain_sigma": ref["grain"]["sigma"],
                     "leaks": [{k: e[k] for k in ("start", "end", "side", "slots", "overlaps_transitions")}
                               for e in ref["light_leaks"]["events"]]},
        "detected_on_my_render": {"vignette": again["vignette"]["strength"], "grain_sigma": again["grain"]["sigma"],
                                  "leaks": [{k: e[k] for k in ("start", "end", "side")}
                                            for e in again["light_leaks"]["events"]]}}

    run("snapshot", tj, o("color_snapshot.html"))
    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    if chrome:
        subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--window-size=1500,2600",
                        "--virtual-time-budget=5000", f"--screenshot={o('page_screenshot.png')}",
                        "file://" + o("color_snapshot.html")], capture_output=True, timeout=120)
    with open(o("demo_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    shutil.rmtree(tmp, ignore_errors=True)
    print(json.dumps({"real": real["summary"], "match": {k: v for k, v in summary["real_reel"]["match"].items()
                                                          if k.startswith("look")},
                      "synthetic": summary["synthetic_overlays"]["detected_on_my_render"]}, indent=2))


if __name__ == "__main__":
    main()
