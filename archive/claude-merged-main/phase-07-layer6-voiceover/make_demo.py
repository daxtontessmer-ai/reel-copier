#!/usr/bin/env python3
"""Layer 6 demo -> outputs/ (~3 min).

The reference reel (../test_reels/Story_RiversAndRoads.mp4) is a song with sung vocals and no one
talking, so the demo also builds a voiceover reel: its first 16 s (footage + song) with two
stretches of synthetic talking mixed 8 dB over the song (tests/fixtures.py; truth in demo_summary.json).

  outputs/rivers_template.json         the real reel through Layers 1b-6: no voiceover sections
  outputs/demo_vo_reel.mp4             the "original" with talking over the song
  outputs/vo_template.json             Layer 5 template + the new `voiceover` section
  outputs/vo_filled.json               with my two takes (synthetic, with silence before I talk)
  outputs/vo_render.mp4 (+ _cover.jpg, _result.json)   my render, takes mixed in
  outputs/vo_render_reanalysed.json    Layer 6 run on my render: talking where my takes went
  outputs/vo_snapshot.html             the comparison page (static)
  outputs/page_screenshot.png          headless screenshot of it at 2.5 s (if Chrome is installed)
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


def run(*args):
    shown = " ".join(os.path.relpath(a, ROOT) if os.path.isabs(a) else a for a in args)
    print(f"$ python3 reelcopier6.py {shown}", flush=True)
    res = subprocess.run([sys.executable, os.path.join(ROOT, "reelcopier6.py"), *args],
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
    return {k: s[k] for k in ("id", "start", "end", "length", "slots", "confidence", "score", "words_estimate",
                              "pace", "over_music") if k in s}


def main():
    os.makedirs(o("demo_clips"), exist_ok=True)
    out = run("template", fx.REEL, "-o", o("rivers_template.json"))
    print(out[out.rindex("\n", 0, out.rindex("\n", 0, len(out) - 1) - 1):])

    reel, truth = fx.make_vo_reel(o("demo_vo_reel.mp4"), o("demo_clips", "fx"))
    tj, fj = o("vo_template.json"), o("vo_filled.json")
    print(run("template", reel, "-o", tj))
    shutil.copy(tj, fj)
    t1, s1, _ = fx.make_take(o("demo_clips", "my_take_1.wav"), seconds=3.5, lead_silence=0.8, seed=21)
    t2, s2, _ = fx.make_take(o("demo_clips", "my_take_2.wav"), seconds=4.0, lead_silence=0.4, seed=22,
                             voice="female")
    print(run("vo-take", fj, "1", t1))
    print(run("vo-take", fj, "2", t2))
    print(run("show", fj))
    print(run("render", fj, "-o", o("vo_render.mp4"), "--no-labels", "--end-text", "Rivers & Roads"))
    print(run("voice", o("vo_render.mp4"), "-o", o("vo_render_reanalysed.json")))
    run("snapshot", fj, o("vo_snapshot.html"))

    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    if chrome:
        with open(o("vo_snapshot.html"), encoding="utf-8") as f:
            page = f.read().replace("</body>", "<script>setTimeout(() => seek(2.5), 800)</script></body>", 1)
        with open(o("_shot.html"), "w", encoding="utf-8") as f:
            f.write(page)
        subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                        "--window-size=1400,2600", "--virtual-time-budget=4000",
                        f"--screenshot={o('page_screenshot.png')}", "file://" + o("_shot.html")],
                       capture_output=True, timeout=120)
        os.remove(o("_shot.html"))

    rivers = load(o("rivers_template.json"))
    detected = load(tj)["voiceover"]
    filled = load(fj)["voiceover"]
    again = load(o("vo_render_reanalysed.json"))["voiceover"]
    result = load(o("vo_render_result.json"))
    summary = {
        "reference_reel": {"voiceover": rivers["voiceover"]["summary"], "stereo": rivers["voiceover"]["stereo"],
                           "highest_window_score": max(rivers["voiceover"]["scores"]["values"]),
                           "section_needs_mean_score": 1.2},
        "truth": [{"start": a, "end": b} for a, b in truth],
        "detected": [brief(s) for s in detected["sections"]],
        "slot_marks": [{k: m[k] for k in ("slot", "seconds", "label")} for m in detected["slot_marks"]],
        "my_takes": [{"section": s["id"], "file": os.path.basename(s["take"]["path"]),
                      "talking_starts_in_file": s["take"]["speech_start"], "placed_at": s["start"] + s["take"]["offset"]}
                     for s in filled["sections"]],
        "render": {"frames": result["frames"], "duration": result["duration"],
                   "voiceover_takes": result["voiceover_takes"],
                   "voiceover_warnings": [w["message"] for w in result["voiceover_warnings"]]},
        "redetected_in_render": [brief(s) for s in again["sections"]],
    }
    with open(o("demo_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
