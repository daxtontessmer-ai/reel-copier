#!/usr/bin/env python3
"""Layer 5 demo -> outputs/ (~1.5 min).

The reference reel (../test_reels/Story_RiversAndRoads.mp4) has no on-screen text, so the demo also
builds a text reel: its first 7 s with three known text items burned in (tests/fixtures.py).

  outputs/rivers_text.json             the real reel: no text found (no false items)
  outputs/demo_text_reel.mp4           the "original" with text (ground truth in demo_summary.json)
  outputs/text_template.json           Layer 4 template + the new `onscreen_text` section
  outputs/text_filled.json             with my wording typed in and text-free clips in the slots
  outputs/text_render.mp4 (+ _cover.jpg, _result.json)   my render, text burned in
  outputs/text_render_reanalysed.json  Layer 5 run on my render: same timing/place/style
  outputs/text_snapshot.html           the comparison page (static)
  outputs/page_screenshot.png          headless screenshot of it at 4.6 s (if Chrome is installed)
  outputs/demo_summary.json            truth vs detected vs re-detected
"""

import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "outputs")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
sys.dont_write_bytecode = True

import fixtures as fx  # noqa: E402
from layers import media  # noqa: E402

MINE = ["2 LAKES\\nNOBODY KNOWS", "ask the ranger", "worth every mile"]


def run(*args):
    shown = " ".join(os.path.relpath(a, ROOT) if os.path.isabs(a) else a for a in args)
    print(f"$ python3 reelcopier5.py {shown}", flush=True)
    res = subprocess.run([sys.executable, os.path.join(ROOT, "reelcopier5.py"), *args],
                         capture_output=True, text=True, cwd=ROOT)
    if res.returncode != 0:
        sys.exit(res.stderr)
    return res.stdout


def o(*names):
    return os.path.join(OUT, *names)


def brief(it):
    return {k: it[k] for k in ("id", "start", "end", "x", "y", "w", "font_size", "color", "box", "weight", "align",
                               "position") if k in it} | {"lines": len(it["lines"])}


def main():
    os.makedirs(o("demo_clips"), exist_ok=True)
    print(run("text", fx.REEL, "-o", o("rivers_text.json")))

    reel = fx.make_text_reel(o("demo_text_reel.mp4"), o("demo_clips", "fx"))
    tj, fj = o("text_template.json"), o("text_filled.json")
    print(run("template", reel, "-o", tj))
    shutil.copy(tj, fj)
    for k, text in enumerate(MINE, 1):
        run("text-set", fj, str(k), text)
    ff = media.find_tool("ffmpeg")
    for k, (a, b) in enumerate([(0.0, 2.5), (2.5, 4.5), (4.5, 7.0)], 1):   # text-free footage for my slots
        clip = o("demo_clips", f"plain{k}.mp4")
        subprocess.run([ff, "-y", "-v", "error", "-nostdin", "-ss", f"{a}", "-i", fx.REEL, "-t", f"{b - a}",
                        "-vf", "scale=1080:1920,setsar=1,fps=30", "-an", "-c:v", "libx264", "-crf", "18", clip],
                       check=True)
        run("fill", fj, str(k), clip, "--quick")
    print(run("show", fj))
    print(run("render", fj, "-o", o("text_render.mp4"), "--no-labels", "--end-text", "Rivers & Roads"))
    print(run("text", o("text_render.mp4"), "-o", o("text_render_reanalysed.json")))
    run("snapshot", fj, o("text_snapshot.html"))

    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    if chrome:
        with open(o("text_snapshot.html"), encoding="utf-8") as f:
            page = f.read().replace("</body>", "<script>setTimeout(() => seek(4.6), 800)</script></body>", 1)
        with open(o("_shot.html"), "w", encoding="utf-8") as f:
            f.write(page)
        subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                        "--window-size=1400,2300", "--virtual-time-budget=4000",
                        f"--screenshot={o('page_screenshot.png')}", "file://" + o("_shot.html")],
                       capture_output=True, timeout=120)
        os.remove(o("_shot.html"))

    with open(tj, encoding="utf-8") as f:
        detected = json.load(f)["onscreen_text"]["items"]
    with open(o("text_render_reanalysed.json"), encoding="utf-8") as f:
        again = json.load(f)["onscreen_text"]["items"]
    with open(o("text_render_result.json"), encoding="utf-8") as f:
        result = json.load(f)
    with open(o("rivers_text.json"), encoding="utf-8") as f:
        rivers = json.load(f)["onscreen_text"]
    summary = {"reference_reel": rivers["summary"],
               "truth": [{k: v for k, v in t.items()} for t in fx.TRUTH],
               "detected": [brief(i) for i in detected],
               "my_wording": MINE,
               "render": {"frames": result["frames"], "duration": result["duration"],
                          "text_items": result["text_items"], "text_warnings": result["text_warnings"]},
               "redetected_in_render": [brief(i) for i in again]}
    with open(o("demo_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
