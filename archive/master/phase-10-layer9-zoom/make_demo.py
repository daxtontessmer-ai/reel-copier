#!/usr/bin/env python3
"""Layer 9 demo -> outputs/ (~5 min).

1. The real reel, Story_RiversAndRoads.mp4: find the zooms and camera moves, build the template, fill
   every slot with the reel's own shot (a stand-in for my clips), render.
2. The synthetic zoom reel (tests/zoom_fixtures.py, upscaled to 1080x1920) with known moves: detect,
   fill every slot with a still photo from the real reel, render with the moves copied, and detect
   again on the render.

  outputs/zoom_result.json             Layer 9 on the real reel (every move, its origin, and the path per slot)
  outputs/rivers_template.json         the real reel through Layers 1b-9
  outputs/rivers_render.mp4            my render of it (+ _result.json, _cover.jpg)
  outputs/zoom_reel.mp4                the reel with known moves (ground truth in demo_summary.json)
  outputs/zoom_template.json           its template
  outputs/zoom_render.mp4              my render: photos with the moves copied (+ _result.json)
  outputs/zoom_snapshot.html           the comparison page (static) for zoom_template.json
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

import zoom_fixtures as zf  # noqa: E402
from layers import media  # noqa: E402
from layers import zoom  # noqa: E402


def run(*args):
    shown = " ".join(os.path.relpath(a, ROOT) if os.path.isabs(a) else a for a in args)
    print(f"$ python3 reelcopier9.py {shown}", flush=True)
    res = subprocess.run([sys.executable, os.path.join(ROOT, "reelcopier9.py"), *args],
                         capture_output=True, text=True, cwd=ROOT)
    if res.returncode != 0:
        sys.exit(res.stderr)
    return res.stdout


def o(*names):
    return os.path.join(OUT, *names)


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def brief(m):
    d = {k: m[k] for k in ("id", "slot", "type", "start", "end", "origin", "apply", "confidence", "label")}
    for k in ("scale", "dx", "dy", "amplitude", "easing", "at_cut"):
        if k in m:
            d[k] = m[k]
    return d


def main():
    os.makedirs(OUT, exist_ok=True)
    ff = media.find_tool("ffmpeg")
    # 1. the real reel
    print(run("zoom", REEL, "-o", o("zoom_result.json")))
    tj, fj = o("rivers_template.json"), o("rivers_filled.json")
    print(run("template", REEL, "-o", tj)[-400:])
    shutil.copy(tj, fj)
    for s in load(tj)["template"]["slots"]:
        run("fill", fj, str(s["index"]), REEL, "--in", f"{s['start']:.3f}")
    print(run("render", fj, "-o", o("rivers_render.mp4"), "--no-labels", "--no-cover-pick", "--end-text", "Rivers & Roads"))

    # 2. the reel with known moves, at 1080x1920
    tmp = o("_tmp")
    small = zf.make_zoom_reel(os.path.join(tmp, "small.mp4"), tmp)
    zreel = o("zoom_reel.mp4")
    subprocess.run([ff, "-y", "-v", "error", "-i", small, "-vf", "scale=1080:1920:flags=lanczos", "-c:v", "libx264",
                    "-crf", "16", "-preset", "veryfast", "-pix_fmt", "yuv420p", zreel], check=True)
    ztj, zfj = o("zoom_template.json"), o("zoom_filled.json")
    print(run("template", zreel, "-o", ztj)[-1200:])
    shutil.copy(ztj, zfj)
    # my "photos": stills from the real reel (mountains, boardwalk, the walk ...)
    stills = [1.0, 12.0, 14.0, 16.5, 19.5, 20.5, 22.0, 23.5]
    for s, at in zip(load(ztj)["template"]["slots"], stills):
        ph = os.path.join(tmp, f"photo{s['index']}.jpg")
        subprocess.run([ff, "-y", "-v", "error", "-ss", f"{at}", "-i", REEL, "-frames:v", "1", "-q:v", "2", ph], check=True)
        run("fill", zfj, str(s["index"]), ph)
    print(run("render", zfj, "-o", o("zoom_render.mp4"), "--no-labels", "--no-cover-pick"))
    run("snapshot", ztj, o("zoom_snapshot.html"))
    t = load(ztj)
    t.pop("zoom")
    again = zoom.analyze(o("zoom_render.mp4"), t)
    shutil.rmtree(tmp, ignore_errors=True)

    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    if chrome:
        subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                        "--window-size=1400,2600", "--virtual-time-budget=4000",
                        f"--screenshot={o('page_screenshot.png')}", "file://" + o("zoom_snapshot.html")],
                       capture_output=True, timeout=120)

    real = load(o("zoom_result.json"))["zoom"]
    zsec = load(ztj)["zoom"]
    rr, zr = load(o("rivers_render_result.json")), load(o("zoom_render_result.json"))
    info, zinfo = media.probe(o("rivers_render.mp4")), media.probe(o("zoom_render.mp4"))
    summary = {
        "real_reel": {"file": os.path.basename(REEL), "summary": real["summary"], "counts": real["counts"],
                      "editing_moves": [brief(m) for m in real["moves"] if m["origin"] == "edit"],
                      "camera_moves": len([m for m in real["moves"] if m["origin"] == "camera"]),
                      "copied": [m["id"] for m in real["moves"] if m["apply"]],
                      "per_slot": [{"slot": s["index"], "motion": s["motion"], "measured": s["measured"]}
                                   for s in real["slots"]]},
        "real_render": {"file": "rivers_render.mp4", "width": info["width"], "height": info["height"],
                        "duration": rr["duration"], "frames": rr["frames"], "zoom_slots": len(rr["zoom_placed"])},
        "zoom_reel": {"truth": zf.truth(), "detected": [brief(m) for m in zsec["moves"]], "summary": zsec["summary"]},
        "zoom_render": {"file": "zoom_render.mp4", "width": zinfo["width"], "height": zinfo["height"],
                        "duration": zr["duration"], "placed": zr["zoom_placed"],
                        "redetected": [brief(m) for m in again["moves"]]},
    }
    with open(o("demo_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(json.dumps({k: v for k, v in summary.items() if k != "zoom_reel"}, indent=2)[:6000])


if __name__ == "__main__":
    main()
