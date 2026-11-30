#!/usr/bin/env python3
"""Layer 4 demo on ../test_reels/Story_RiversAndRoads.mp4 -> outputs/.

Reel (photo or video):
  outputs/media_type_result.json     PHOTO/VIDEO per slot (`reelcopier4.py types -o`)
  outputs/rivers_template.json       1b template + beats + hook + loop + the new `media_type` section
  outputs/rivers_filled.json         the same with demo fills, two of them deliberately wrong:
                                     slot 3 gets a 1.0 s clip (needs 2.5 s), slot 11 a photo (original: video)
  outputs/check_result.json          the fill check (`reelcopier4.py check --json`)
  outputs/rivers_render.mp4 (+ _cover.jpg, _result.json)   render, with the check in the result
  outputs/rivers_layer4_snapshot.html  the comparison page with PHOTO/VIDEO badges and warnings

Carousel add-on (there is no real carousel in test_reels, so the demo builds one from frames of
the reel with ffmpeg: a title slide, a photo with a label, a plain photo, and a phone screenshot
of the title slide):
  outputs/carousel_demo/slides/      the "original" slides
  outputs/carousel_demo/carousel.json        the copied template (from the screenshot + slides 2, 3)
  outputs/carousel_demo/export/01.jpg ...    my version, exported
  outputs/carousel_demo/compare.jpg          originals (top) vs mine (bottom)
  outputs/carousel_demo/carousel_snapshot.html
  outputs/demo_summary.json          the key numbers
"""

import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
REEL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")
P04 = os.path.join(os.path.dirname(ROOT), "phase-04-layer3-loop", "outputs")
P02_ASSETS = os.path.join(os.path.dirname(ROOT), "phase-02-layer1b-template", "outputs", "demo_assets")
OUT = os.path.join(ROOT, "outputs")
CDIR = os.path.join(OUT, "carousel_demo")
sys.path.insert(0, ROOT)
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
sys.dont_write_bytecode = True

from layers import media  # noqa: E402

# Layer 3's demo clips (read-only), plus two deliberate mistakes
FILLS = {1: ("slot1.mp4", 0.6), 2: ("slot2.mp4", 0.0), 4: ("slot4.mp4", 0.0), 6: ("slot6.mp4", 0.0),
         8: ("slot8.mp4", 0.0), 9: ("slot9.mp4", 0.0), 10: ("slot10.mp4", 0.0), 11: ("slot11.jpg", 0.0)}


def run(*args):
    shown = " ".join(os.path.relpath(a, ROOT) if os.path.isabs(a) else a for a in args)
    print(f"$ python3 reelcopier4.py {shown}", flush=True)
    res = subprocess.run([sys.executable, os.path.join(ROOT, "reelcopier4.py"), *args],
                         capture_output=True, text=True, cwd=ROOT)
    if res.returncode != 0:
        sys.exit(res.stderr)
    return res.stdout


def ff(*args):
    subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", *args], check=True)


def reel_demo():
    o = lambda name: os.path.join(OUT, name)  # noqa: E731
    print(run("types", REEL, "-o", o("media_type_result.json")))
    run("template", REEL, "-o", o("rivers_template.json"), "--beats", "--end-text", "Rivers & Roads")
    shutil.copyfile(o("rivers_template.json"), o("rivers_filled.json"))
    clips = os.path.join(OUT, "demo_clips")
    os.makedirs(clips, exist_ok=True)
    ff("-ss", "5.0", "-i", REEL, "-t", "1.0", "-an", "-c:v", "libx264", "-crf", "14", os.path.join(clips, "slot3_short.mp4"))
    fills = dict(FILLS)
    for slot, (name, in_pt) in sorted(fills.items()):
        print(run("fill", o("rivers_filled.json"), str(slot), os.path.join(P04, "demo_clips", name), "--in", str(in_pt)))
    print(run("fill", o("rivers_filled.json"), "3", os.path.join(clips, "slot3_short.mp4")))
    check = json.loads(run("check", o("rivers_filled.json"), "--json"))
    with open(o("check_result.json"), "w") as f:
        json.dump(check, f, indent=2)
    print(run("render", o("rivers_filled.json"), "-o", o("rivers_render.mp4"), "--result", o("rivers_render_result.json"),
              "--end-logo", os.path.join(P02_ASSETS, "logo.png"), "--end-audio", os.path.join(P02_ASSETS, "chime.wav")))
    run("snapshot", o("rivers_filled.json"), o("rivers_layer4_snapshot.html"))
    return check


def carousel_demo():
    if os.path.isdir(CDIR):
        shutil.rmtree(CDIR)
    sd = os.path.join(CDIR, "slides")
    os.makedirs(sd)
    font = media.find_font()
    # the "original" carousel (4:5): a title slide, a photo with a label box, a plain photo
    ff("-f", "lavfi", "-i", "color=c=0x14532d:s=1080x1350", "-vf",
       f"drawtext=fontfile={font}:text='3 STOPS ON':fontsize=100:fontcolor=0xfef3c7:x=(w-text_w)/2:y=420,"
       f"drawtext=fontfile={font}:text='THE ROAD NORTH':fontsize=100:fontcolor=0xfef3c7:x=(w-text_w)/2:y=545",
       "-frames:v", "1", os.path.join(sd, "orig_1.png"))
    ff("-ss", "20.0", "-i", REEL, "-vf", "crop=1080:1350:0:300,drawbox=x=70:y=1110:w=700:h=120:color=white@1:t=fill,"
       f"drawtext=fontfile={font}:text='Stop 1 the canyon':fontsize=64:fontcolor=black:x=100:y=1135",
       "-frames:v", "1", "-q:v", "2", os.path.join(sd, "orig_2.jpg"))
    ff("-ss", "22.5", "-i", REEL, "-vf", "crop=1080:1350:0:200", "-frames:v", "1", "-q:v", "2", os.path.join(sd, "orig_3.jpg"))
    # a phone screenshot of slide 1 (white app chrome, username and likes rows)
    ff("-i", os.path.join(sd, "orig_1.png"), "-vf", "scale=1170:1462,pad=1170:2532:0:330:white,"
       f"drawtext=fontfile={font}:text='riversandroads':fontsize=40:fontcolor=black:x=120:y=250,"
       f"drawtext=fontfile={font}:text='2,048 likes':fontsize=36:fontcolor=black:x=40:y=1900",
       "-frames:v", "1", os.path.join(sd, "screenshot_1.png"))
    cj = os.path.join(CDIR, "carousel.json")
    make = run("carousel", "make", os.path.join(sd, "screenshot_1.png"), os.path.join(sd, "orig_2.jpg"),
               os.path.join(sd, "orig_3.jpg"), "-o", cj, "--name", "road north")
    print(make)
    # my version: my wording and my photos (frames from other parts of the reel)
    mine = os.path.join(CDIR, "my_photos")
    os.makedirs(mine)
    ff("-ss", "17.0", "-i", REEL, "-frames:v", "1", "-q:v", "2", os.path.join(mine, "lake.jpg"))
    ff("-ss", "15.8", "-i", REEL, "-frames:v", "1", "-q:v", "2", os.path.join(mine, "ridge.jpg"))
    run("carousel", "text", cj, "1", "1", "3 LAKES WORTH\\nTHE DETOUR")
    run("carousel", "text", cj, "2", "1", "Lake 1 the quiet one")
    run("carousel", "fill", cj, "2", os.path.join(mine, "lake.jpg"))
    run("carousel", "fill", cj, "3", os.path.join(mine, "ridge.jpg"))
    print(run("carousel", "export", cj, "-o", os.path.join(CDIR, "export"), "--sheet", os.path.join(CDIR, "compare.jpg"),
              "--result", os.path.join(CDIR, "export_result.json")))
    run("carousel", "snapshot", cj, os.path.join(CDIR, "carousel_snapshot.html"))
    # re-read my exported slides with the same detector: the copy should measure like the original
    back = run("carousel", "make", *sorted(os.path.join(CDIR, "export", n) for n in os.listdir(os.path.join(CDIR, "export"))),
               "-o", os.path.join(CDIR, "export_reanalysed.json"))
    print(back)
    with open(cj) as f:
        c = json.load(f)["carousel"]
    with open(os.path.join(CDIR, "export_reanalysed.json")) as f:
        r = json.load(f)["carousel"]
    with open(os.path.join(CDIR, "export_result.json")) as f:
        ex = json.load(f)
    pick = lambda b: {k: b[k] for k in ("x", "y", "w", "h", "font_size", "weight", "align", "color", "box")} | {"lines": len(b["lines"])}  # noqa: E731
    return {"count": c["count"], "aspect": c["aspect"], "size": [c["width"], c["height"]],
            "screenshot_crop": c["slides"][0]["crop"],
            "original_text": [[pick(b) for b in s["text"]] for s in c["slides"]],
            "export_text_reanalysed": [[pick(b) for b in s["text"]] for s in r["slides"]],
            "export": {k: ex[k] for k in ("count", "size", "format", "ready", "check", "warnings")}}


def main():
    os.makedirs(OUT, exist_ok=True)
    check = reel_demo()
    with open(os.path.join(OUT, "media_type_result.json")) as f:
        sec = json.load(f)["media_type"]
    with open(os.path.join(OUT, "rivers_render_result.json")) as f:
        rr = json.load(f)
    summary = {
        "reel": {"slots": len(sec["slots"]), "counts": sec["counts"],
                 "labels": [{"slot": e["index"], "type": e["type"], "confidence": e["confidence"],
                             "residual": e["residual"], "min_clip": e["min_clip"]} for e in sec["slots"]],
                 "fill_check": [{"slot": w["slot"], "code": w["code"]} for w in check["warnings"]],
                 "render": {"frames": rr["frames"], "duration": rr["duration"], "mode": rr["mode"]}},
        "carousel": carousel_demo(),
    }
    with open(os.path.join(OUT, "demo_summary.json"), "w") as f:
        json.dump(summary, f, indent=2)
    print(json.dumps({k: summary["reel"][k] for k in ("counts", "fill_check", "render")}, indent=2))


if __name__ == "__main__":
    main()
