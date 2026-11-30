#!/usr/bin/env python3
"""Layer 10 demo -> outputs/ (~4 min).

1. The real reel, Story_RiversAndRoads.mp4: find the layout of every slot, build the template (Layers
   1b-10), fill every slot with the reel's own shot (a stand-in for my clips), render.
2. The synthetic layout reel (tests/layout_fixtures.py) with known layouts: detect, fill every slot and
   every extra panel with moving textured clips, render with the layouts copied, and detect again on
   the render.

  outputs/layout_result.json           Layer 10 on the real reel (the layout of every slot + evidence)
  outputs/rivers_template.json         the real reel through Layers 1b-10
  outputs/rivers_render.mp4            my render of it (+ _result.json, _cover.jpg)
  outputs/layout_reel.mp4              the reel with known layouts (ground truth in demo_summary.json)
  outputs/layout_template.json         its template, filled
  outputs/layout_render.mp4            my render: my clips in the same layouts (+ _result.json)
  outputs/layout_contact.png           original vs my render, one frame per slot
  outputs/layout_snapshot.html         the comparison page (static) for layout_template.json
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

import layout_fixtures as lf  # noqa: E402
from layers import layout  # noqa: E402
from layers import media  # noqa: E402
from layers import template as tpl  # noqa: E402


def run(*args):
    shown = " ".join(os.path.relpath(a, ROOT) if os.path.isabs(a) else a for a in args)
    print(f"$ python3 reelcopier10.py {shown}", flush=True)
    res = subprocess.run([sys.executable, os.path.join(ROOT, "reelcopier10.py"), *args],
                         capture_output=True, text=True, cwd=ROOT)
    if res.returncode != 0:
        sys.exit(res.stderr)
    return res.stdout


def o(*names):
    return os.path.join(OUT, *names)


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def brief(s):
    d = {k: s.get(k) for k in ("slot", "start", "end", "type", "label", "confidence", "apply")}
    d["panels"] = [{"id": p["id"], "role": p["role"], "rect": p["rect"], "px": p["px"]} for p in s["panels"]]
    for k in ("orientation", "background", "border", "visible", "changes_at_start", "continues_from_previous"):
        if s.get(k) is not None:
            d[k] = s[k]
    return d


def main():
    os.makedirs(OUT, exist_ok=True)
    tmp = o("tmp")
    os.makedirs(tmp, exist_ok=True)
    summary = {}

    # 1. the real reel
    run("layouts", REEL, "-o", o("layout_result.json"))
    real = load(o("layout_result.json"))["layout"]
    print(layout.summary_text(real))
    tj = o("rivers_template.json")
    run("template", REEL, "-o", tj)
    t = load(tj)
    for s in t["template"]["slots"]:     # each slot filled with the reel's own shot, cut out with ffmpeg
        part = os.path.join(tmp, f"rivers_slot{s['index']}.mp4")
        subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-ss", f"{s['start']:.3f}", "-i", REEL,
                        "-t", f"{s['end'] - s['start'] + 0.2:.3f}", "-an", "-c:v", "libx264", "-preset", "veryfast",
                        "-crf", "16", part], check=True)
        run("fill", tj, str(s["index"]), part)
    print(run("render", tj, "-o", o("rivers_render.mp4")))
    rinfo = load(o("rivers_render_result.json"))
    summary["real_reel"] = {"file": "Story_RiversAndRoads.mp4", "slots": len(real["slots"]), "counts": real["counts"],
                            "summary": real["summary"],
                            "rejected_lines": {s["slot"]: s["evidence"]["rejected"] for s in real["slots"]
                                               if s.get("evidence", {}).get("rejected")},
                            "render": {"frames": rinfo["frames"], "duration": rinfo["duration"],
                                       "layout_slots_composited": len(rinfo["layout_placed"])}}

    # 2. the synthetic reel with known layouts
    reel = lf.make_layout_reel(o("layout_reel.mp4"), os.path.join(tmp, "reel"))
    lj = o("layout_template.json")
    run("template", reel, "-o", lj)
    run("zoom-off", lj)                  # the fixture's texture pans are not the point here
    for k in range(1, 9):
        run("fill", lj, str(k), lf.make_clip(os.path.join(tmp, f"mine{k}.mp4"), 20 + k, 3.0, speed=(10 + (9 * k) % 50, 10 + (13 * k) % 45)))
    for k in (2, 3, 4, 5):
        run("layout-fill", lj, str(k), "2", lf.make_clip(os.path.join(tmp, f"panel{k}.mp4"), 30 + k, 3.0,
                                                          speed=(60 - 3 * k, 6)))
    print(run("render", lj, "-o", o("layout_render.mp4")))
    syn = load(lj)["layout"]
    again = layout.analyze(o("layout_render.mp4"), tpl.build(tpl.cuts_from_video(o("layout_render.mp4")),
                                                             fps=str(media.probe(o("layout_render.mp4"))["fps"])))
    rows = []
    for tr in lf.truth():
        mid = (tr["start"] + tr["end"]) / 2
        d = next(s for s in syn["slots"] if s["start"] <= mid < s["end"])
        r = next(s for s in again["slots"] if s["start"] <= mid < s["end"])
        rows.append({"truth": {k: tr.get(k) for k in ("slot", "start", "end", "type", "orientation", "background", "rects", "border")},
                     "detected": brief(d), "detected_on_my_render": {"type": r["type"], "rects": [p["rect"] for p in r["panels"]]}})
    summary["synthetic_reel"] = {"file": "layout_reel.mp4", "counts": syn["counts"], "slots": rows,
                                 "render": {k: load(o("layout_render_result.json"))[k] for k in ("frames", "duration")},
                                 "layout_placed": load(o("layout_render_result.json"))["layout_placed"]}

    # contact sheet: original (top) vs my render (bottom), one frame per slot
    sel = "+".join(f"eq(n\\,{int(round((tr['start'] + tr['end']) / 2 * 30))})" for tr in lf.truth())
    vf = f"select='{sel}',scale=180:320,tile={len(lf.SLOTS)}x1"
    subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", reel, "-i", o("layout_render.mp4"),
                    "-filter_complex", f"[0:v]{vf}[a];[1:v]{vf}[b];[a][b]vstack", "-frames:v", "1", o("layout_contact.png")],
                   check=True)

    run("snapshot", lj, o("layout_snapshot.html"))
    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    if chrome:
        subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--window-size=1500,2400",
                        "--virtual-time-budget=4000", f"--screenshot={o('page_screenshot.png')}",
                        "file://" + o("layout_snapshot.html")], capture_output=True, timeout=120)
    with open(o("demo_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    shutil.rmtree(tmp, ignore_errors=True)
    print(json.dumps({"real": summary["real_reel"]["summary"], "synthetic": syn["summary"]}, indent=2))


if __name__ == "__main__":
    main()
