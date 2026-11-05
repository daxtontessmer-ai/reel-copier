#!/usr/bin/env python3
"""Sabotage tests: every permanent check must FAIL on a known-bad input (and pass on the good one).

  python3 tests/test_sabotage.py            # exit 0 when every check behaves

1. structure cut recall:   the DboT template from 305159f (before the fixes) misses the hidden cut and reveals.
2. pane layer count:       the same old template has 1 pane where the original shows 3.
3. pane corner geometry:   the current template's panes refitted as rotated rectangles (the round-2 bug).
4. cut-out traces person:  a cut-out matte replaced by an oval of the same area, vs the person in the frame.
5. dissolve vs matte:      a synthetic 50 % blend is classified `dissolve`, a synthetic subject paste is not.
6. canvas box (DeDAu):     the cut check without the box calls the real cut at 229 extra; grouping without
                           the box makes a false A-roll of unrelated shots; both pass with the box.
8. hidden cuts:            someone passing the lens (DdttsZCqYA5) is not a cut hidden in motion; with the
                           same-scene test disabled the false cuts come back; real ones (DboT 154, De_Aq 439
                           under a phone UI) are still found.
7. reading order:          a row whose words' tops differ by 1 px reads left to right (the old top-pixel
                           sort scrambled the user's caption).
"""
import json
import os
import subprocess
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
REPO = os.path.dirname(HERE)

from remake import structure as st  # noqa: E402
from remake import cuts  # noqa: E402

VIDEO = os.path.join(REPO, "targets", "DboTvwWBLWT.mp4")
TPL = os.path.join(HERE, "templates", "DboTvwWBLWT")
results = []


def expect(name, cond):
    results.append((name, bool(cond)))
    print(f"{'ok  ' if cond else 'FAIL'} {name}")


good = json.load(open(os.path.join(TPL, "template.json")))
old = json.loads(subprocess.run(["git", "show", "305159f:phase-16-cloud-1/templates/DboTvwWBLWT/template.json"],
                                cwd=REPO, capture_output=True, text=True, check=True).stdout)
ref = st.reference_events(VIDEO)

c_good, c_old = st.cut_check(good, VIDEO, ref), st.cut_check(old, VIDEO, ref)
expect("cut recall passes on the current template", c_good["pass"])
expect(f"cut recall FAILS on the old template (missed {c_old['missed']})", not c_old["pass"])

t_old = st.transition_check(old, VIDEO, TPL)
panes_old = [r for r in t_old["transitions"] if r["frames"] == [296, 308]][0]
expect("pane layer count FAILS on the old template", not panes_old["layers_ok"])

bad = json.loads(json.dumps(good))
for T in bad["transitions"]:
    if T["type"] == "panels":
        for f in T["frames"]:
            if "polys" in f:
                WH = np.array([bad["w"], bad["h"]], np.float32)
                f["polys"] = [[[float(x), float(y)] for x, y in cv2.boxPoints(cv2.minAreaRect(
                    (np.array(p, np.float32) * WH).astype(np.float32))) / WH] for p in f["polys"]]
t_good = st.transition_check(good, VIDEO, TPL)
t_bad = st.transition_check(bad, VIDEO, TPL)
g = [r for r in t_good["transitions"] if r["template_type"] == "panels"][0]
b = [r for r in t_bad["transitions"] if r["template_type"] == "panels"][0]
expect(f"pane corners pass on the current template ({g['pane_corner_error']})", g["pass"])
expect(f"pane corners FAIL on rotated rectangles ({b['pane_corner_error']})", not b["pass"])

# 4. a person traced vs an oval of the same area
from remake import persons  # noqa: E402
from remake.frames import read_frames  # noqa: E402
f = next(read_frames(os.path.join(REPO, "user_clips", "C0133.mp4"), start=15.0, count=1))
f = cv2.resize(f, (240, 135))
pm = persons.person_mask(f)
oval = np.zeros(f.shape[:2], np.float32)
area = float((pm > 0.5).mean()) * oval.size
a = np.sqrt(area / np.pi / 1.6)
cv2.ellipse(oval, (120, 75), (int(a), int(1.6 * a)), 0, 0, 360, 1.0, -1)
iou = lambda x, y: float(((x > 0.5) & (y > 0.5)).sum() / max(1, ((x > 0.5) | (y > 0.5)).sum()))  # noqa: E731
expect("a traced person passes the trace check (IoU >= 0.6)", iou(pm, pm) >= 0.6)
expect(f"an oval FAILS the trace check (IoU {iou(oval, pm):.2f})", iou(oval, pm) < 0.6)

# 5. dissolve vs subject paste (synthetic)
rng = np.random.default_rng(0)
A = (rng.random((90, 160, 3)) * 255).astype(np.uint8)
B = (rng.random((90, 160, 3)) * 255).astype(np.uint8)
A = (cv2.GaussianBlur(A, (0, 0), 3).astype(np.float32) * 0.5).astype(np.uint8)            # two different shots
B = (128 + cv2.GaussianBlur(B, (0, 0), 3).astype(np.float32) * 0.5).astype(np.uint8)
blend = (0.5 * A + 0.5 * B).astype(np.uint8)
paste = A.copy()
paste[20:80, 50:100] = B[20:80, 50:100]
ad, rd, rm = cuts.dissolve_alpha(blend, A, B)
expect(f"a 50 % blend is a dissolve (alpha {ad:.2f}, residual {rd:.1f} < matte {rm:.1f})", rd < 0.75 * rm)
ad, rd, rm = cuts.dissolve_alpha(paste, A, B)
expect(f"a subject paste is NOT a dissolve (residual {rd:.1f} vs matte {rm:.1f})", not rd < 0.75 * rm)

# 6. canvas box
from remake import overlays as ov, analyze as an, auto  # noqa: E402
from remake.frames import load_all  # noqa: E402
DV = os.path.join(REPO, "targets", "DeDAuufgn2C.mp4")
dt = json.load(open(os.path.join(HERE, "templates", "DeDAuufgn2C", "template.json")))
nobox = dict(dt, canvas=None)
r_box, r_nobox = st.cut_check(dt, DV), st.cut_check(nobox, DV)
expect(f"DeDAu cut check passes inside the box ({r_box['precision']})", r_box["pass"])
expect(f"DeDAu cut check FAILS on the whole frame (extra {r_nobox['extra']})", not r_nobox["pass"])
small = load_all(DV, an.SMALL_W, int(round(an.SMALL_W * dt["h"] / dt["w"] / 2)) * 2)
expect("DeDAu: no A-roll inside the box", not ov.base_groups(small, dt["slots"], canvas=dt["canvas"]))
expect("DeDAu: whole-frame grouping makes the false A-roll", bool(ov.base_groups(small, dt["slots"])))

# 7. reading order
row = [{"start": 0, "box": [600, 292, 704, 331]}, {"start": 0, "box": [721, 292, 798, 331]},
       {"start": 0, "box": [281, 293, 583, 344]}, {"start": 0, "box": [237, 358, 381, 398]}]
expect("reading order: Loremaxxing, with, bro, before", auto.reading_order(row) == [2, 0, 1, 3])
oldo = sorted(range(4), key=lambda i: (row[i]["start"], row[i]["box"][1], row[i]["box"][0]))
expect("the old top-pixel sort scrambles it", oldo != [2, 0, 1, 3])

# 6. person model runtime
ok_l, d_l = persons.self_test()
expect(f"person model (LiteRT) finds the three hikers {d_l['person share per hiker column']}", ok_l)
_lt = persons._litert
persons._litert = lambda: None
ok_c, d_c = persons.self_test()
persons._litert = _lt
expect(f"OpenCV-DNN run of the model FAILS the same test {d_c['person share per hiker column']}", not ok_c)

# 7. pearl sprites
from remake import game  # noqa: E402
DD = os.path.join(REPO, "targets", "DdTe6VgI2Zh.mp4")
fr = next(read_frames(DD, start=1180 / 60, count=1, w=540, h=960))


def _old_pearls(f):
    a = f.astype(np.int16)
    r, g_, b = a[..., 0], a[..., 1], a[..., 2]
    m = (r < 45) & (g_ > 75) & (np.abs(g_ - b) < 55) & (g_ > r + 60)
    m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    n, lab, st_, cen = cv2.connectedComponentsWithStats(m)
    return [i for i in range(1, n) if st_[i, 4] >= 6]


expect(f"pearl reader sees the 3 landing pearls at 1180 ({len(game._pearls(fr))})", len(game._pearls(fr)) == 3)
expect(f"the old blob reader FAILS it ({len(_old_pearls(fr))} pieces)", len(_old_pearls(fr)) != 3)

# 8. text roles
from remake import auto, textroles  # noqa: E402
DE = os.path.join(HERE, "templates", "De_AqYOTedK", "template.json")
t8 = json.load(open(DE))
words = ("one two three four five six seven eight nine ten " * 10).split()


def _ui_got_caption(t):
    auto.apply_words(t, list(words), {})
    return any(it.get("text") in words and (it.get("original_text") or "") == "11.7M views" for it in t["text"])


expect("footage text (11.7M views) gets no caption word", not _ui_got_caption(json.loads(json.dumps(t8))))
t8b = json.loads(json.dumps(t8))
for it in t8b["text"]:
    it.pop("role", None)
    it["track"] = "caption" if it.get("track") is None else it["track"]
expect("without roles it FAILS (a caption word lands on the view count)", _ui_got_caption(t8b))

# 9. layer types
from remake import cards  # noqa: E402
card = [o for o in t8["overlays"] if o.get("kind") == "card"][0]
base = cv2.imread(os.path.join(HERE, "templates", "De_AqYOTedK", card["card"]["base"]))
photo = cv2.imread(os.path.join(REPO, "user_clips", "DAX09042.jpg"))
photo = cv2.resize(photo, (base.shape[1], base.shape[0]))
expect(f"a rebuilt card passes the card test ({cards.flat_share(base):.2f})", cards.is_card(base))
expect(f"a photo in the card's place FAILS it ({cards.flat_share(photo):.2f})", not cards.is_card(photo))

# 10. arrival duotone on a person
eff = {"hurt": [{"start": 0, "end": 5, "strength": [1.0] * 5, "rgb": [130, 23, 77],
                 "duotone": {"dark": [16, 30, 81], "light": [200, 30, 110]}}]}
pf = next(read_frames(DD, start=700 / 60, count=1, w=540, h=960)).copy()
plain = pf.copy()
game.draw(pf, 0, eff, {}, 60)
expect(f"arrival recolour drawn on the people ({game._duotone_px(pf).mean():.3f} of the frame)",
       game._duotone_px(pf).mean() > 0.03)
expect(f"no recolour FAILS it ({game._duotone_px(plain).mean():.3f})", game._duotone_px(plain).mean() <= 0.03)

# 11-12. an occluder crossing the lens is not a cut: two independent guards (cloud-2's steady-share rule,
# cloud-1's same-scene test); each one alone keeps the false cuts out, both off brings them back
from remake.frames import load_all  # noqa: E402
small = load_all(os.path.join(REPO, "targets", "DdttsZCqYA5.mp4"), 160, 284)
raw = [c for c in cuts.detect(small, 60)["cuts"] if c not in (354, 367)]
h_ok = cuts.motion_cuts(small, cuts.detect(small, 60)["cuts"])
expect(f"no hidden cut where a runner crosses the lens ({h_ok})", not any(340 <= c <= 380 for c in h_ok))
old_max, _keep = cuts.MOTION_STEADY_MAX, cuts._continues
cuts.MOTION_STEADY_MAX = 1.0
h_s = cuts.motion_cuts(small, raw)
expect(f"steady-share rule off, same-scene test alone still keeps them out ({h_s})",
       not any(340 <= c <= 380 for c in h_s))
cuts.MOTION_STEADY_MAX = old_max
cuts._continues = lambda a, b, live=None: 0.0
h_c = cuts.motion_cuts(small, raw)
expect(f"same-scene test off, steady-share rule alone still keeps them out ({h_c})",
       not any(340 <= c <= 380 for c in h_c))
cuts.MOTION_STEADY_MAX = 1.0
h_bad = cuts.motion_cuts(small, raw)
cuts.MOTION_STEADY_MAX, cuts._continues = old_max, _keep
expect(f"both guards off: the false cuts come back ({h_bad})", any(340 <= c <= 380 for c in h_bad))


def _hidden(v):
    t = json.load(open(os.path.join(HERE, "templates", v, "template.json")))
    sm = load_all(os.path.join(REPO, "targets", v + ".mp4"), an.SMALL_W, int(round(an.SMALL_W * t["h"] / t["w"] / 2)) * 2)
    cs = [x["start"] for x in t["slots"][1:] if x["start"] not in set(t.get("hidden_cuts", []))]
    busy = [f for T in t.get("transitions", []) for f in range(T["start"], T["end"] + 1)]
    return cuts.motion_cuts(sm, cs, busy)


expect("DdttsZCqYA5 template cuts: no hidden cuts (runners passing the lens)", _hidden("DdttsZCqYA5") == [])
expect("DboT hidden cut 154 still found", 154 in _hidden("DboTvwWBLWT"))
expect("De_Aq hidden cut 439 (under the phone UI) still found", 439 in _hidden("De_AqYOTedK"))

# 13. a band inset beside an old shot that keeps moving (DZ-In 3.47 s) measures as an inset; a subject stepping
# out of a band (DboT 246) stays a cut-out; without the band test DZ-In falls back to "cut-out"
from remake import structure as stc  # noqa: E402
from remake.frames import probe as _probe  # noqa: E402


def _mtype(v, tid_):
    t = json.load(open(os.path.join(HERE, "templates", v, "template.json")))
    vid = os.path.join(REPO, "targets", v + ".mp4")
    inf = _probe(vid)
    w_ = 480
    h_ = int(round(w_ * inf["h"] / inf["w"] / 2)) * 2
    T = [x for x in t["transitions"] if x["id"] == tid_][0]
    fr_ = stc._frames(vid, set(range(T["start"] - 1, T["end"] + 2)), w_, h_)
    ms = [stc._measure(fr_, k, T["start"] - 1, T["end"]) for k in range(T["start"], T["end"])]
    return stc.measured_type(ms), [m["layers"] for m in ms]


mt_dz, lay_dz = _mtype("DZ-InDltsgq", 4)
expect(f"DZ-In 3.47 s band measures as an inset, one layer ({mt_dz}, {lay_dz})", mt_dz == "inset" and set(lay_dz) == {1})
expect(f"DboT 246 subject out of the band stays a cut-out ({_mtype('DboTvwWBLWT', 7)[0]})",
       _mtype("DboTvwWBLWT", 7)[0] == "cutout")
_bd = stc._band
stc._band = lambda m, db, **k: False
expect(f"band test off: DZ-In falls back to cut-out ({_mtype('DZ-InDltsgq', 4)[0]})", _mtype("DZ-InDltsgq", 4)[0] == "cutout")
stc._band = _bd

# 14. band captions: overlapping OCR pieces lose the doubled letters on the fragment's side; a shorter caption
# after a longer one is a new caption (only growing text is typing); old symmetric prefix rule merges them
from remake import statictext as stx  # noqa: E402
expect("pieces: 'like when I t' + 'travel to airports'",
       stx._join_pieces("like when I t", "travel to airports", True) == "like when I travel to airports")
expect("pieces: 'experiences' + 's you have'", stx._join_pieces("experiences", "s you have", True) == "experiences you have")
expect("pieces: no overlap -> plain join", stx._join_pieces("your mind", "starts", False) == "your mind starts")
expect("typing grows: 'to make mou' -> 'to make mountains' is one caption",
       stx._same_caption("to make mou", "to make mountains"))
expect("'what if we miss the flight?' -> 'what if.' is a new caption",
       not stx._same_caption("what if we miss the flight?", "what if."))

# 15. captions_filled: a words file that runs out leaves caption runs empty -> FAIL (ChatGPT DZ0du round 1)
import copy as _copy  # noqa: E402
from remake import autorun as _ar, auto as _au  # noqa: E402
_tz = json.load(open(os.path.join(HERE, "templates", "DZ0du4_x9jX", "template.json")))
_w, _it = _au.read_words(os.path.join(REPO, "auto-proof", "words_DZ0du4_x9jX.txt"))   # one line per caption row
_lines = _it["_lines"]
_full, _half = _copy.deepcopy(_tz), _copy.deepcopy(_tz)
_au.apply_words(_full, _w, {"_lines": _lines})
_hl = _lines[:len(_lines) // 2]
_au.apply_words(_half, " ".join(_hl).split(), {"_lines": _hl})
_cf, _ch = _ar.captions_filled(_full), _ar.captions_filled(_half)
expect(f"captions_filled: one line per caption row PASS ({_cf['share']})", _cf["pass"])
expect(f"captions_filled: half the lines FAIL ({_ch['share']})", not _ch["pass"])

bad_n = sum(1 for _, ok in results if not ok)
print(f"{len(results) - bad_n}/{len(results)} sabotage expectations hold")
sys.exit(1 if bad_n else 0)
