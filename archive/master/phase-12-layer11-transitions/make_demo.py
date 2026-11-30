#!/usr/bin/env python3
"""Layer 11 demo -> outputs/ (~3 min).

1. The real reel, Story_RiversAndRoads.mp4: find the transition at every boundary, build the template
   (Layers 1b-11), fill every slot with the reel's own shot (a stand-in for my clips), render.
2. The synthetic reel with 7 known transitions (tests/transition_fixtures.py): detect, fill every slot
   with different moving clips, render with the transitions copied, and detect again on the render.

  outputs/transitions_result.json      Layer 11 on the real reel (every boundary + evidence)
  outputs/rivers_template.json         the real reel through Layers 1b-11
  outputs/rivers_render.mp4            my render of it (+ _result.json, _cover.jpg)
  outputs/transition_reel.mp4          the reel with known transitions (ground truth in demo_summary.json)
  outputs/transition_template.json     its template, filled
  outputs/transition_render.mp4        my render: my clips joined by the same transitions (+ _result.json)
  outputs/transition_contact.png       original (top) vs my render (bottom): the frames around each boundary
  outputs/transition_snapshot.html     the comparison page (static) for transition_template.json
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

import transition_fixtures as tf  # noqa: E402
from layers import media  # noqa: E402
from layers import transition as tr  # noqa: E402


def run(*args):
    shown = " ".join(os.path.relpath(a, ROOT) if os.path.isabs(a) else a for a in args)
    print(f"$ python3 reelcopier11.py {shown}", flush=True)
    res = subprocess.run([sys.executable, os.path.join(ROOT, "reelcopier11.py"), *args],
                         capture_output=True, text=True, cwd=ROOT)
    if res.returncode != 0:
        sys.exit(res.stderr)
    return res.stdout


def o(*names):
    return os.path.join(OUT, *names)


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def brief(b):
    return {k: b.get(k) for k in ("index", "time", "type", "label", "start", "end", "duration", "direction", "color",
                                  "confidence")}


def main():
    os.makedirs(OUT, exist_ok=True)
    tmp = o("tmp")
    os.makedirs(tmp, exist_ok=True)
    ff = media.find_tool("ffmpeg")
    summary = {}

    # 1. the real reel
    run("transitions", REEL, "-o", o("transitions_result.json"))
    real = load(o("transitions_result.json"))["transitions"]
    print(tr.summary_text(real))
    tj = o("rivers_template.json")
    run("template", REEL, "-o", tj)
    t = load(tj)
    for s in t["template"]["slots"]:     # each slot filled with the reel's own shot, cut out with ffmpeg
        part = os.path.join(tmp, f"rivers_slot{s['index']}.mp4")
        subprocess.run([ff, "-y", "-v", "error", "-nostdin", "-ss", f"{s['start']:.3f}", "-i", REEL,
                        "-t", f"{s['end'] - s['start'] + 0.2:.3f}", "-an", "-c:v", "libx264", "-preset", "veryfast",
                        "-crf", "16", part], check=True)
        run("fill", tj, str(s["index"]), part)
    print(run("render", tj, "-o", o("rivers_render.mp4")))
    rinfo = load(o("rivers_render_result.json"))
    summary["real_reel"] = {
        "file": "Story_RiversAndRoads.mp4", "summary": real["summary"], "counts": real["counts"],
        "boundaries": [{"time": b["time"], "type": b["type"]} for b in real["boundaries"]],
        "layer1_cuts": real["layer1"]["cuts"], "merged": real["layer1"]["merged"], "added": real["layer1"]["added"],
        "hidden": real["hidden"],
        "render": {"frames": rinfo["frames"], "duration": rinfo["duration"],
                   "transitions_rendered": len(rinfo["transitions_placed"])}}

    # 2. the synthetic reel with known transitions
    reel = tf.make_transition_reel(o("transition_reel.mp4"), os.path.join(tmp, "reel"))
    lj = o("transition_template.json")
    run("template", reel, "-o", lj)
    run("layout-off", lj)                # the fixture's textures are not the point here
    run("zoom-off", lj)
    for k in range(1, 9):
        c = tf.make_clip(os.path.join(tmp, f"mine{k}.mp4"), 20 + k, 2.6, speed=(15 + 7 * k, 10 + 5 * k))
        run("fill", lj, str(k), c, *(["--in", "0.4"] if k > 1 else []))
    print(run("render", lj, "-o", o("transition_render.mp4")))
    syn = load(lj)["transitions"]
    again = tr.scan(o("transition_render.mp4"))
    rows = []
    for truth in tf.truth():
        d = min(syn["boundaries"], key=lambda b: abs(b["frame"] - truth["frame"]))
        r = min(again["groups"], key=lambda g: abs(g["frame"] - d["frame"]))
        rows.append({"truth": {k: truth.get(k) for k in ("index", "time", "type", "duration", "direction", "color")},
                     "detected": brief(d),
                     "detected_on_my_render": {"time": round(r["frame"] / 30, 4), "type": r["type"],
                                               "frames": r["hi"] - r["lo"] + 1 if r["type"] != "cut" else 0,
                                               "direction": r.get("direction"), "color": r.get("color")}})
    rres = load(o("transition_render_result.json"))
    summary["synthetic_reel"] = {"file": "transition_reel.mp4", "summary": syn["summary"],
                                 "layer1_cuts": syn["layer1"]["cuts"], "merged": syn["layer1"]["merged"],
                                 "added": syn["layer1"]["added"], "boundaries": rows,
                                 "render": {"frames": rres["frames"], "duration": rres["duration"],
                                            "transitions_placed": rres["transitions_placed"]}}

    # contact sheet: 6 frames around each boundary, original (top) vs my render (bottom)
    sel = "+".join(f"between(n\\,{f - 3}\\,{f + 2})" for f in tf.boundaries())
    vf = f"select='{sel}',scale=90:160,tile={6 * len(tf.boundaries())}x1"
    subprocess.run([ff, "-y", "-v", "error", "-nostdin", "-i", reel, "-i", o("transition_render.mp4"),
                    "-filter_complex", f"[0:v]{vf}[a];[1:v]{vf}[b];[a][b]vstack", "-frames:v", "1",
                    o("transition_contact.png")], check=True)

    run("snapshot", lj, o("transition_snapshot.html"))
    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    if chrome:
        subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--window-size=1500,2400",
                        "--virtual-time-budget=4000", f"--screenshot={o('page_screenshot.png')}",
                        "file://" + o("transition_snapshot.html")], capture_output=True, timeout=120)
    with open(o("demo_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    shutil.rmtree(tmp, ignore_errors=True)
    print(json.dumps({"real": real["summary"], "synthetic": syn["summary"]}, indent=2))


if __name__ == "__main__":
    main()
