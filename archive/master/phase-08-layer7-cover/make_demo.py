#!/usr/bin/env python3
"""Layer 7 demo -> outputs/ (~2 min).

"My render" here is the reference reel's own template with every slot filled by the same shot from
the reference (a stand-in for my clips), so the cover pick runs on real footage: close-up faces,
handheld motion, fog, mountains.

  outputs/rivers_template.json        the real reel through Layers 1b-7 (`cover` settings added)
  outputs/rivers_filled.json          every slot filled
  outputs/rivers_render.mp4           my render (+ _result.json, with the `cover_layer` section)
  outputs/rivers_render_cover.jpg     the cover: the best frame
  outputs/rivers_render_cover_1..3.jpg + _cover.json   the top 3 suggestions and every score
  outputs/cover_top3.jpg              the 3 suggestions side by side, 3:4 profile-grid crop marked
  outputs/original_cover/             the same pick run on the original reel, for comparison
  outputs/cover_snapshot.html         the comparison page (static) with the cover panel
  outputs/page_screenshot.png         headless screenshot of it (if Chrome is installed)
  outputs/demo_summary.json           the key numbers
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
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
sys.dont_write_bytecode = True

from layers import media  # noqa: E402


def run(*args):
    shown = " ".join(os.path.relpath(a, ROOT) if os.path.isabs(a) else a for a in args)
    print(f"$ python3 reelcopier7.py {shown}", flush=True)
    res = subprocess.run([sys.executable, os.path.join(ROOT, "reelcopier7.py"), *args],
                         capture_output=True, text=True, cwd=ROOT)
    if res.returncode != 0:
        sys.exit(res.stderr)
    return res.stdout


def o(*names):
    return os.path.join(OUT, *names)


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def brief(c):
    return {k: c[k] for k in ("rank", "time", "frame", "slot", "score", "scores", "reasons", "problems")}


def main():
    os.makedirs(OUT, exist_ok=True)
    tj, fj = o("rivers_template.json"), o("rivers_filled.json")
    print(run("template", REEL, "-o", tj)[-400:])
    shutil.copy(tj, fj)
    for s in load(tj)["template"]["slots"]:
        run("fill", fj, str(s["index"]), REEL, "--in", f"{s['start']:.3f}")
    print(run("render", fj, "-o", o("rivers_render.mp4"), "--no-labels", "--end-text", "Rivers & Roads"))
    print(run("cover", REEL, "--dir", o("original_cover")))
    run("snapshot", fj, o("cover_snapshot.html"), "--render", o("rivers_render.mp4"))

    sec = load(o("rivers_render_cover.json"))
    lines = ",".join(f"drawbox=y={int(1920 * f)}:w=1080:h=6:c=yellow@0.9:t=fill" for f in (0.125, 0.875))
    ins = []
    for c in sec["top"]:
        ins += ["-i", c["image"]]
    graph = ";".join(f"[{i}:v]{lines},scale=360:640[v{i}]" for i in range(len(sec["top"])))
    graph += ";" + "".join(f"[v{i}]" for i in range(len(sec["top"]))) + f"hstack=inputs={len(sec['top'])}"
    subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", *ins, "-filter_complex", graph,
                    "-q:v", "3", o("cover_top3.jpg")], check=True)

    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    if chrome:
        with open(o("cover_snapshot.html"), encoding="utf-8") as f:
            page = f.read().replace("</body>", "<script>setTimeout(() => seek(16.5), 800)</script></body>", 1)
        with open(o("_shot.html"), "w", encoding="utf-8") as f:
            f.write(page)
        subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                        "--window-size=1400,3000", "--virtual-time-budget=4000",
                        f"--screenshot={o('page_screenshot.png')}", "file://" + o("_shot.html")],
                       capture_output=True, timeout=120)
        os.remove(o("_shot.html"))

    result = load(o("rivers_render_result.json"))
    orig = load(o("original_cover", "Story_RiversAndRoads_cover.json"))
    info = media.probe(o("rivers_render.mp4"))
    cover = media.probe(result["cover"])
    summary = {
        "render": {"file": "rivers_render.mp4", "width": info["width"], "height": info["height"],
                   "frames": result["frames"], "duration": result["duration"], "mode": result.get("mode"),
                   "end_card_starts": load(fj)["template"]["duration"]},
        "cover": {"file": os.path.basename(result["cover"]), "width": cover["width"], "height": cover["height"],
                  "chosen": sec["chosen"], "summary": sec["summary"],
                  "candidates_scored": sec["candidates_scored"], "frames_per_second_scored": round(sec["fps"] / sec["step"], 1),
                  "latest_candidate_time": max(sec["scores"]["times"])},
        "top3": [brief(c) for c in sec["top"]],
        "original_reel_top3": [brief(c) for c in orig["top"]],
        "weights": sec["weights"],
    }
    with open(o("demo_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
