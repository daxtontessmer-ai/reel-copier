#!/usr/bin/env python3
"""Layer 13 demo -> outputs/ (~12 min, mostly Layer 5 finding the text).

1. The real reel, Story_RiversAndRoads.mp4: `reelcopier13.py textanim` (Layer 5 finds the text, Layer 13
   how it moves).
2. The synthetic reel with 7 known text animations (tests/textanim_fixtures.py), because the real reel
   has no on-screen text: detect, then render your wording with the copied animations onto plain footage
   of the same reel (a stand-in for your clips), and detect the animations again on the render.

  outputs/textanim_result.json        Layer 5 + Layer 13 on the real reel
  outputs/anim_reel.mp4               the synthetic reel (truth in tests/textanim_fixtures.py)
  outputs/anim_textanim.json          Layer 5 + Layer 13 on it
  outputs/anim_render.mp4             my wording, animated like the original, over plain footage
  outputs/anim_render_textanim.json   Layer 13 run again on the render
  outputs/anim_contact.png            the same moments: original (top) and my render (bottom)
  outputs/demo_summary.json           the key numbers
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "outputs")
REEL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.dont_write_bytecode = True

import textanim_fixtures as fx  # noqa: E402
from layers import media  # noqa: E402
from layers import onscreen_text as ot  # noqa: E402
from layers import textanim as ta  # noqa: E402

MOMENTS = [0.55, 0.62, 2.95, 5.30, 8.20, 11.00, 14.00, 17.00]


def o(*names):
    return os.path.join(OUT, *names)


def short(a):
    return {"id": a["id"], "start": a["start"], "end": a["end"], "labels": a["labels"],
            "entrance": a["entrance"]["type"], "entrance_s": a["entrance"].get("duration"),
            "exit": a["exit"]["type"], "exit_s": a["exit"].get("duration"),
            "highlight": (a.get("highlight") or {}).get("style"), "outline": bool(a.get("outline")),
            "box": bool(a.get("box"))}


def main():
    os.makedirs(OUT, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="reelcopier13-demo-")
    summary = {}
    try:
        print("$ python3 reelcopier13.py textanim ../test_reels/Story_RiversAndRoads.mp4 -o outputs/textanim_result.json",
              flush=True)
        res = subprocess.run([sys.executable, os.path.join(ROOT, "reelcopier13.py"), "textanim", REEL,
                              "-o", o("textanim_result.json")], capture_output=True, text=True, cwd=ROOT)
        if res.returncode:
            sys.exit(res.stderr)
        print(res.stdout)
        real = json.load(open(o("textanim_result.json"), encoding="utf-8"))
        summary["real_reel"] = {"text_items": len(real["onscreen_text"]["items"]),
                                "summary": real["textanim"]["summary"],
                                "items": [short(a) for a in real["textanim"]["items"]]}

        print("synthetic reel ...", flush=True)
        fx.make_reel(o("anim_reel.mp4"), os.path.join(tmp, "fx"))
        text = ot.analyze(o("anim_reel.mp4"), None, ocr=False)
        anim = ta.analyze(o("anim_reel.mp4"), None, text)
        with open(o("anim_textanim.json"), "w", encoding="utf-8") as f:
            json.dump({"video": "anim_reel.mp4", "onscreen_text": text, "textanim": anim}, f, indent=2)
        print(ta.summary_text(anim))

        # my wording (the same words, so the re-detection can be compared), over plain footage
        for it, truth in zip(text["items"], fx.TRUTH):
            it["wording"] = truth["text"]
        plain = fx.make_plain(os.path.join(tmp, "plain.mp4"), 0, fx.DURATION)
        orig = ot.drawtext_filters
        ot.drawtext_filters = lambda s, d, placeholders=False: ta.drawtext_filters(s, anim, d, placeholders)
        try:
            ot.overlay(plain, o("anim_render.mp4"), text, preset="veryfast")
        finally:
            ot.drawtext_filters = orig
        again = ta.analyze(o("anim_render.mp4"), None, text)
        with open(o("anim_render_textanim.json"), "w", encoding="utf-8") as f:
            json.dump({"video": "anim_render.mp4", "textanim": again}, f, indent=2)
        print("on my render:\n" + ta.summary_text(again))

        ff = media.find_tool("ffmpeg")
        tiles = []
        for src in ("anim_reel.mp4", "anim_render.mp4"):
            for k, t in enumerate(MOMENTS):
                p = os.path.join(tmp, f"{src}_{k}.png")
                subprocess.run([ff, "-v", "error", "-y", "-ss", f"{t}", "-i", o(src), "-frames:v", "1",
                                "-vf", "scale=216:384", p], check=True)
                tiles.append(p)
        n = len(MOMENTS)
        subprocess.run([ff, "-v", "error", "-y", *sum((["-i", p] for p in tiles), []), "-filter_complex",
                        "".join(f"[{i}]" for i in range(n)) + f"hstack={n}[a];"
                        + "".join(f"[{i + n}]" for i in range(n)) + f"hstack={n}[b];[a][b]vstack",
                        o("anim_contact.png")], check=True)

        truth = [{"id": t["id"], "text": t["text"], "entrance": t["entrance"]["type"],
                  "entrance_s": t["entrance"].get("duration", 0.0), "exit": t["exit"]["type"],
                  "exit_s": t["exit"].get("duration", 0.0), "highlight": (t.get("highlight") or {}).get("style"),
                  "outline": bool(t.get("outline")), "box": bool(t.get("box"))} for t in fx.TRUTH]
        det = [short(a) for a in anim["items"]]
        red = [short(a) for a in again["items"]]
        keys = ("entrance", "exit", "highlight")
        summary["synthetic"] = {
            "truth": truth, "detected": det, "detected_on_render": red,
            "types_right": sum(all(d[k] == t[k] for k in keys) for d, t in zip(det, truth)),
            "types_right_on_render": sum(all(d[k] == t[k] for k in keys) for d, t in zip(red, truth)),
            "items": len(truth)}
        with open(o("demo_summary.json"), "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)
        print(f"types right: {summary['synthetic']['types_right']}/{len(truth)} detected, "
              f"{summary['synthetic']['types_right_on_render']}/{len(truth)} on my render")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
