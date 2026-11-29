#!/usr/bin/env python3
"""The hook library (remake/hooks.py, hooks/ at the repo root): what must hold and what must FAIL.

  python3 tests/test_hooks.py          # exit 0 when every expectation holds (~1 min, no full reel render)

Library: add / dedupe / remove word hooks in a scratch library (RC_HOOKS_DIR), the shipped library loads and every
line has a known style. Analysis: each shipped template's opening gets the labels its measured cuts / text / groups
say (DZ-In rapid-fire montage, DfBga text-first, DboT visual-first single shot, De_Aq talking head) and its own
opening words in reading order. Placement: a hook keeps clear of the template's words (a caption in the top band
sends it to the middle). Timing: reading time 3.3 words/s, 1.5-4 s. Check: frames with the hook drawn PASS,
the same frames without it FAIL, a hook that stays after its end FAILS. Video hooks: extract keeps a consistent
template (slots end at the cut, nothing after it), join = hook + body in the body's size and frame rate.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import envguard  # noqa: E402  (OpenCV 5 Pythons such as venv-rc16 segfault: re-run under setup_env.sh's)
envguard.reexec_if_needed(__file__)
import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
SCRATCH = tempfile.mkdtemp(prefix="rc_hooks_")
os.environ["RC_HOOKS_DIR"] = os.path.join(SCRATCH, "lib")
from remake import hooks as H  # noqa: E402
from remake import textrender as tr  # noqa: E402
from remake.frames import Writer  # noqa: E402

TPL = os.path.join(HERE, "templates")
REPO_LIB = os.path.join(os.path.dirname(HERE), "hooks")
results = []


def expect(name, cond, detail=""):
    results.append(bool(cond))
    print(("ok   " if cond else "FAIL ") + name + (f"  ({detail})" if detail else ""))


def load(tid):
    with open(os.path.join(TPL, tid, "template.json")) as f:
        return json.load(f)


def fake_render(tpl, path, draw_hook=True, hook_extra=0, n=None):
    """Frames of busy noise footage (a moving gradient + noise) with the hook items drawn the way render.py does."""
    W, H_ = 540, int(round(540 * tpl["h"] / tpl["w"]))
    s = W / tpl["w"]
    n = n or min(tpl["n_frames"], 90)
    wr = Writer(path, W, H_, 30, 1)
    rng = np.random.default_rng(1)
    base = (rng.random((H_, W, 3)) * 160 + 40).astype(np.float32)
    items = [it for it in tpl["text"] if it.get("hook")]
    sprites = [tr.sprite(dict(it), base=None) for it in items]
    for f in range(n):
        fr = np.roll(base, f * 3, axis=1).copy()
        if draw_hook:
            for it, (spr, (x, y)) in zip(items, sprites):
                if it["start"] <= f < it["end"] + hook_extra:
                    small = cv_resize(spr, s)
                    xs, ys = int(x * s), int(y * s)
                    h, w = small.shape[:2]
                    reg = fr[ys:ys + h, xs:xs + w]
                    a = small[:reg.shape[0], :reg.shape[1], 3:4]
                    reg[:] = small[:reg.shape[0], :reg.shape[1], :3] * a + reg * (1 - a)
        wr.write(np.clip(fr, 0, 255).astype(np.uint8))
    wr.close()
    return path


def cv_resize(spr, s):
    import cv2
    return cv2.resize(spr, (max(1, int(spr.shape[1] * s)), max(1, int(spr.shape[0] * s))), interpolation=cv2.INTER_AREA)


def main():
    # ---------------- library
    e = H.add_words("Would you sleep here?", "question", "test")
    e2 = H.add_words("would you SLEEP here", "question")
    expect("add_words dedupes on the words (case / punctuation aside)", e["id"] == e2["id"] and len(H.load_words()["lines"]) == 1)
    try:
        H.add_words("x", "not-a-style")
        expect("an unknown style is refused", False)
    except ValueError:
        expect("an unknown style is refused", True)
    expect("find_words by id", H.find_words(e["id"])["text"] == "Would you sleep here?")
    expect("remove_words", H.remove_words(e["id"]) and not H.load_words()["lines"])
    with open(os.path.join(REPO_LIB, "words.json")) as f:
        lib = json.load(f)
    expect("shipped word library loads, every line has a known style", lib["lines"]
           and all(x["style"] in H.STYLES and x["text"].strip() for x in lib["lines"]), f"{len(lib['lines'])} lines")
    with open(os.path.join(REPO_LIB, "video", "index.json")) as f:
        vidx = json.load(f)
    expect("shipped video-hook index covers every video template", {h["template"] for h in vidx["hooks"]} ==
           {d for d in os.listdir(TPL) if os.path.exists(os.path.join(TPL, d, "template.json")) and load(d).get("slots")})

    # ---------------- analysis from the templates' own measurements
    lab = {t: H.analyze(load(t))["labels"] for t in ("DZ-InDltsgq", "DfBga-4xuEQ", "DboTvwWBLWT", "De_AqYOTedK")}
    expect("DZ-In opening: visual-first rapid-fire montage (3 cuts in 3 s)",
           "visual-first" in lab["DZ-InDltsgq"] and "rapid-fire montage" in lab["DZ-InDltsgq"], lab["DZ-InDltsgq"])
    expect("DfBga opening: text-first single shot", "text-first" in lab["DfBga-4xuEQ"] and "single shot" in lab["DfBga-4xuEQ"])
    expect("DboT opening: visual-first single shot", lab["DboTvwWBLWT"][:2] == ["visual-first", "single shot"])
    expect("De_Aq opening: talking head (A-roll group)", "talking head" in lab["De_AqYOTedK"])
    expect("DfBga opening words in reading order", H.opening_line(load("DfBga-4xuEQ")).startswith("if somebody else trained"))
    expect("DZ0du typed line read once (no repeated 'understand')",
           H.opening_line(load("DZ0du4_x9jX")).lower().count("understand") == 1, H.opening_line(load("DZ0du4_x9jX")))

    # ---------------- placement and timing
    t = load("DboTvwWBLWT")
    H.add_text_hook(t, "Would you sleep here?")
    expect("short hook: 1 line, top, held its reading time (1.5 s floor .. 4 s)",
           t["hook"]["rows"] == 1 and t["hook"]["place"] == "top" and 1.5 <= t["hook"]["seconds"] <= 4.0, t["hook"])
    H.add_text_hook(t, "I said yes to a stranger's invite and it turned into the best week of the whole year")
    expect("long hook wraps to <= 3 lines inside 86 % of the width",
           t["hook"]["rows"] <= 3 and all(it["box"][2] - it["box"][0] <= 0.86 * t["w"] + 2 for it in t["text"] if it.get("hook")))
    expect("long hook capped at 4 s", t["hook"]["seconds"] <= 4.0)
    expect("re-adding a hook replaces the old one", sum(1 for it in t["text"] if it.get("hook")) == t["hook"]["rows"])
    v = load("DdttsZCqYA5")                         # vertical; put a caption in the top band
    for it in v["text"]:
        it["text"] = it.get("original_text") or "x"
        it["hidden"] = False
    v["text"].append({"text": "CAPTION", "box": [100, int(0.12 * v["h"]), 980, int(0.12 * v["h"]) + 150], "start": 0,
                      "end": 200})
    H.add_text_hook(v, "Would you do this with people you just met?")
    expect("a caption in the top band sends the hook to the middle, clear of it",
           v["hook"]["place"] == "middle" and v["hook"]["clear_of_template_words"], v["hook"])
    bottom = max(it["box"][3] for it in v["text"] if it.get("hook"))
    expect("vertical hook stays above the app's caption/buttons area (bottom 22 %)", bottom <= 0.78 * v["h"])
    v2 = load("DdttsZCqYA5")
    H.add_text_hook(v2, "x", place="top")
    v2["text"].append({"text": "CAPTION", "box": [100, int(0.12 * v2["h"]), 980, int(0.12 * v2["h"]) + 150],
                       "start": 0, "end": 200})
    expect("SABOTAGE: busy-band measure sees a caption under a forced top hook",
           any(H._overlap(it["box"], b) for it in v2["text"] if it.get("hook") for b in H._busy(v2, 0, 50)))

    # ---------------- render check: drawn PASS, missing FAIL, stays too long FAIL
    t = load("DboTvwWBLWT")
    H.add_text_hook(t, "Would you sleep here?")
    good = fake_render(t, os.path.join(SCRATCH, "good.mp4"))
    ok, det = H.check_text_hook(t, good)
    expect("hook drawn on the frames: check PASS", ok, det)
    bad = fake_render(t, os.path.join(SCRATCH, "nohook.mp4"), draw_hook=False)
    ok2, det2 = H.check_text_hook(t, bad)
    expect("SABOTAGE: hook missing from the render: check FAILS", not ok2, det2)
    late = fake_render(t, os.path.join(SCRATCH, "late.mp4"), hook_extra=30)
    ok3, det3 = H.check_text_hook(t, late)
    expect("SABOTAGE: hook still on screen after its end: check FAILS", not ok3, det3)
    t["hook"]["text"] = "one two three four five six seven eight nine ten eleven twelve thirteen"
    ok4, det4 = H.check_text_hook(t, good)
    expect("SABOTAGE: 13 words in 1.7 s is not readable", not det4["readable"], det4)

    # ---------------- video hooks: extract + join
    hd = H.extract(os.path.join(TPL, "DZ-InDltsgq"), os.path.join(SCRATCH, "dzin_hook"))
    with open(os.path.join(hd, "template.json")) as f:
        ht = json.load(f)
    n = ht["n_frames"]
    expect("extract cuts at a real cut near 3 s (DZ-In: 2.77 s = frame 83)", n == H.hook_end(load("DZ-InDltsgq")) == 83, n)
    expect("extracted slots end exactly at the cut, nothing after it",
           ht["slots"][-1]["end"] == n and all(s["start"] < n for s in ht["slots"])
           and all(x["end"] <= n for x in ht.get("transitions", []))
           and all(x["start"] < n and x["end"] <= n for x in ht.get("text", []))
           and len(ht.get("motion", [])) <= n)
    expect("extracted hook template is self-contained (audio + thumbs copied)",
           os.path.exists(os.path.join(hd, ht["audio"]["original"])))
    dboh = H.extract(os.path.join(TPL, "DboTvwWBLWT"), os.path.join(SCRATCH, "dbo_hook"))
    with open(os.path.join(dboh, "template.json")) as f:
        dt = json.load(f)
    expect("a long opening shot is cut mid-shot at 3.0 s (DboT)", abs(dt["n_frames"] / dt["fps"] - 3.0) < 0.05
           and len(dt["slots"]) == 1, dt["n_frames"])
    a = os.path.join(SCRATCH, "a.mp4")
    b = os.path.join(SCRATCH, "b.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=640x360:r=30:d=2", "-f", "lavfi", "-i",
                    "sine=f=440:d=2", "-shortest", "-pix_fmt", "yuv420p", a], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=24:d=3", "-f", "lavfi",
                    "-i", "sine=f=660:d=3", "-shortest", "-pix_fmt", "yuv420p", b], check=True)
    j = H.join(a, b, os.path.join(SCRATCH, "j.mp4"))
    w, h, fps, ha = H._probe(j)
    d = H._dur(j)
    expect("join: body's size and frame rate, audio kept, duration = hook + body (crossfade aside)",
           (w, h) == (1080, 1920) and abs(fps - 24) < 0.01 and ha and abs(d - 5.0) < 0.3, (w, h, fps, ha, round(d, 2)))

    shutil.rmtree(SCRATCH, ignore_errors=True)
    print(f"{sum(results)}/{len(results)} ok")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
