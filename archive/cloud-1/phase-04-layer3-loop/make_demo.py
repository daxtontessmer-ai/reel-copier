#!/usr/bin/env python3
"""Layer 3 demo on ../test_reels/Story_RiversAndRoads.mp4 -> outputs/.

  outputs/loop_result.json            the loop-point analysis (`reelcopier3.py loop -o`)
  outputs/rivers_template.json        Layer 1b template + hook + the new `loop` section (blank slots)
  outputs/rivers_filled.json          the same, with demo clips in 8 slots + a photo in slot 11
  outputs/rivers_render.mp4           render in `auto` mode: the original doesn't loop -> plain end card
  outputs/rivers_render_bridge.mp4    forced loop, `bridge`: 2 s end card dissolves into slot 1
  outputs/rivers_render_overlay.mp4   forced loop, `overlay`: brand card over the last 2 s, no extra slot
  outputs/*_result.json               render info for each, including the measured loop seam
  outputs/loop_check.mp4              side by side: original's wrap | the overlay render's wrap
  outputs/seam_frames.jpg             last 6 frames | first 6 frames of the original
  outputs/rivers_loop_snapshot.html   the comparison page with the Loop panel (open in a browser)

Demo clips are *shifted* segments of the same reel, each from inside one original clip (the
same approach as the Layer 1b demo), plus a still photo, a logo and a chime from the Layer 1b
demo assets. Slot 1's clip starts 0.6 s early (in-point 0.6 s) so the dissolve has pre-roll.
"""

import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
REEL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")
P02_ASSETS = os.path.join(os.path.dirname(ROOT), "phase-02-layer1b-template", "outputs", "demo_assets")
OUT = os.path.join(ROOT, "outputs")
CLIPS = os.path.join(OUT, "demo_clips")
sys.path.insert(0, ROOT)
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
sys.dont_write_bytecode = True

from layers import media  # noqa: E402

# slot -> (kind, start in the reference, seconds to cut, in-point); missing slots stay empty
DEMO_FILLS = {
    1: ("video", 21.05, 3.25, 0.6),   # inside clip 11 (21.00-24.30); 0.6 s of pre-roll
    2: ("video", 0.30, 2.1, 0.0),     # clip 1
    4: ("video", 4.80, 2.1, 0.0),     # clip 3
    6: ("video", 7.20, 1.6, 0.0),     # clip 4
    8: ("video", 13.00, 2.5, 0.0),    # clip 7 (the whip pan)
    9: ("video", 19.50, 1.1, 0.0),    # clip 10
    10: ("video", 15.80, 2.1, 0.0),   # clip 8
    11: ("photo", 10.00, 0, 0.0),     # still from clip 5
}


def run(*args, script="reelcopier3.py"):
    shown = " ".join(os.path.relpath(a, ROOT) if os.path.isabs(a) else a for a in args)
    print(f"$ python3 {script} {shown}", flush=True)
    res = subprocess.run([sys.executable, os.path.join(ROOT, script), *args],
                         capture_output=True, text=True, cwd=ROOT)
    if res.returncode != 0:
        sys.exit(res.stderr)
    return res.stdout


def ff(*args):
    subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", *args], check=True)


def main():
    os.makedirs(CLIPS, exist_ok=True)
    o = lambda name: os.path.join(OUT, name)  # noqa: E731
    print(run("loop", REEL, "-o", o("loop_result.json")))
    run("template", REEL, "-o", o("rivers_template.json"), "--beats", "--end-text", "Rivers & Roads")

    shutil.copyfile(o("rivers_template.json"), o("rivers_filled.json"))
    for slot, (kind, start, dur, in_pt) in DEMO_FILLS.items():
        if kind == "video":
            path = os.path.join(CLIPS, f"slot{slot}.mp4")
            ff("-ss", f"{start}", "-i", REEL, "-t", f"{dur}", "-an", "-c:v", "libx264", "-crf", "14", path)
        else:
            path = os.path.join(CLIPS, f"slot{slot}.jpg")
            ff("-ss", f"{start}", "-i", REEL, "-frames:v", "1", "-q:v", "2", path)
        run("fill", o("rivers_filled.json"), str(slot), path, "--in", str(in_pt), script="reelcopier1b.py")

    brand = ["--end-logo", os.path.join(P02_ASSETS, "logo.png"), "--end-audio", os.path.join(P02_ASSETS, "chime.wav")]
    print(run("render", o("rivers_filled.json"), "-o", o("rivers_render.mp4"), "--result",
              o("rivers_render_result.json"), *brand))
    forced = o("rivers_filled_forced_loop.json")
    shutil.copyfile(o("rivers_filled.json"), forced)
    run("assume", forced, "loop")
    for mode in ("bridge", "overlay"):
        print(run("render", forced, "-o", o(f"rivers_render_{mode}.mp4"), "--mode", mode, "--result",
                  o(f"rivers_render_{mode}_result.json"), *brand))
    run("check", REEL, o("rivers_render_overlay.mp4"), "-o", o("loop_check.mp4"))
    run("snapshot", o("rivers_filled.json"), o("rivers_loop_snapshot.html"))
    ff("-sseof", "-0.25", "-i", REEL, "-vf", "scale=180:320,tile=6x1", "-frames:v", "1", "-q:v", "3",
       o("seam_end.jpg"))
    ff("-i", REEL, "-vf", "scale=180:320,tile=6x1", "-frames:v", "1", "-q:v", "3", o("seam_start.jpg"))
    ff("-i", o("seam_end.jpg"), "-i", o("seam_start.jpg"), "-filter_complex",
       "[0:v]pad=iw+12:ih:0:0:color=0x22d3ee[a];[a][1:v]hstack", "-q:v", "3", o("seam_frames.jpg"))
    for n in ("seam_end.jpg", "seam_start.jpg"):
        os.remove(o(n))

    loop = json.load(open(o("loop_result.json")))["loop"]
    summary = {"verdict": loop["verdict"], "types": loop["types"], "seam": loop["seam"],
               "renders": {}}
    for name in ("rivers_render", "rivers_render_bridge", "rivers_render_overlay"):
        r = json.load(open(o(name + "_result.json")))
        summary["renders"][name + ".mp4"] = {"mode": r["mode"], "frames": r["frames"], "duration": r["duration"],
                                             "seam_ratio": r["seam"]["ratio"], "smooth": r["seam"]["smooth"],
                                             "without_loop_pass": (r.get("seam_without_loop_pass") or {}).get("ratio")}
    with open(o("demo_summary.json"), "w") as f:
        json.dump(summary, f, indent=2)
    print(json.dumps(summary["renders"], indent=2))
    print("wrote:", *sorted(os.listdir(OUT)), sep="\n  ")


if __name__ == "__main__":
    main()
