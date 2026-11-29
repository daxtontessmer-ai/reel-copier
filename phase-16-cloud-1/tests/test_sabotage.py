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
22. hand picks reserved: a clip picked by hand for one shot is not replayed by the planner on other shots.
23. build-up text:         DfBga's 0-6 s quote filled with the user's words keeps each sentence in its block,
                           little words little, the block's left margin and one outline decision; calm original
                           shots ask for calm user footage (rank-only levels FAIL).
24. subject type/size:      an object reveal (DboT 17.77 s rock) on Daxton's C0128 takes the original's shape snapped
                           to his frame, not his traced head; a layered reveal's person 3x the original's subject,
                           a person matte on an object reveal and a shape matte off the silhouette each FAIL; the planner
                           asks for no person on object reveals (forcing "person" puts them back: FAIL).
25. inset breakout:        DboT 11.60 s (a PiP box with the next shot's person breaking out of it) is a layered
                           reveal; the old plain-inset template FAILS the measured type; DZ-In's split screen
                           stays an inset (a looser steadiness rule flips it: FAIL).
26. object reveal footage:  DboT's rock / tree / breakout shots get scenery photos on car-interior clips (rule off:
                           car close-ups FAIL); the render's gate runs when the person only shows on a later frame.
27. reframed subjects:     a photo's person is measured in the view the slot shows (DAX09268's man fills 70 % of the
                           landscape rock shot); 18.53 s matches the whole standing man, not the breakout sliver; the
                           tree silhouette keeps its shape on an unrelated photo; a head-only reframe is refused; the
                           dark car window loses the tree shot to a scenery photo. Each with a sabotaged variant FAILING.
33. phone orientation:    a portrait phone clip stored landscape with a display-rotation flag, and a photo with an EXIF
                           rotation, reach the render upright and match ffmpeg's / PIL's upright decode; with the
                           rotation ignored the clip decodes to scrambled rows and the photo lies sideways (FAIL).
34. pinned env:           a Python whose cv2 is OpenCV 5 (the pinned /workspace/venv-rc16 segfaulted in this test)
                           is refused by reelcopier16's env check, which re-runs under setup_env.sh's Python; the
                           same check without the version test accepts it (FAIL).
36. every entry point:    each test (and the CLI) that loads cv2 calls envguard.reexec_if_needed before that
                           import, so a venv-rc16 (OpenCV 5) run re-execs instead of segfaulting (test_simple_page
                           did, run 163); tests that never load cv2 keep the caller's Python; guard removed: FAIL.
35. reveal height + gate:  DboT 11.60 s: his hiker photo is zoomed so the person spans the original's height (ranked by
                           box IoU x height-span IoU; by box IoU alone the plain crop wins, head mid-band: FAIL); the
                           planner's band gate holds every reveal frame to the render check's limit (first frame only
                           accepts a crop 3.2 x on frame 284: FAIL).
7. reading order:         a row whose words' tops differ by 1 px reads left to right (the old top-pixel
                           sort scrambled the user's caption).
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import envguard  # noqa: E402  (OpenCV 5 Pythons such as venv-rc16 segfault: re-run under setup_env.sh's)
envguard.reexec_if_needed(__file__)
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
expect(f"DboT 246 band with its subject breaking out measures as layered ({_mtype('DboTvwWBLWT', 7)[0]})",
       _mtype("DboTvwWBLWT", 7)[0] == "layered")
_bd = stc._band
stc._band = lambda m, db, **k: False
expect(f"band test off: DZ-In falls back to cut-out ({_mtype('DZ-InDltsgq', 4)[0]})", _mtype("DZ-InDltsgq", 4)[0] == "cutout")
stc._band = _bd

# 14. card text that types on (DZ0du end card) vs card text that zooms in (DZ0du 11 s); the reel fades to black on
# its last frame, so reading the card's last frame (the old rule) finds no ink at all
from remake import statictext as stx  # noqa: E402
t14 = json.load(open(os.path.join(HERE, "templates", "DZ0du4_x9jX", "template.json")))
v14 = os.path.join(REPO, "targets", "DZ0du4_x9jX.mp4")
ct = stx.card_text(v14, t14)
typed = {it["card_slot"] for it in ct if (it.get("animation") or {}).get("type") == "type-on"}
end_words = [it["text"] for it in ct if it["card_slot"] == 23]
expect(f"end card read and typed on ({' '.join(end_words)})", 23 in typed and len(end_words) >= 4)
expect("zooming card (slot 12) is not called a typewriter", 12 not in typed)
last = next(read_frames(v14, start=1166 / 30, count=1))
expect(f"the end card's last frame is black ({int(last.max())}): a last-frame read finds nothing", last.max() < 60)

# 15. the stand-in font for the user's words: Ddtts shipped InterDisplay-Black (picked on one frame) for a
# SemiBold caption; regress's font check scores the shipped font against every installed one
t15 = json.load(open(os.path.join(HERE, "templates", "DdttsZCqYA5", "template.json")))
v15 = os.path.join(REPO, "targets", "DdttsZCqYA5.mp4")
f_ok = stx.font_check(t15, v15)
expect(f"Ddtts stand-in font passes ({f_ok.get('shipped')} {f_ok.get('shipped_score')} vs best "
       f"{f_ok.get('best')} {f_ok.get('best_score')})", f_ok["pass"] and f_ok["items"] > 0)
for it in t15["text"]:
    if it.get("font_fallback"):
        it["font_fallback"] = "InterDisplay-Black"
f_bad = stx.font_check(t15, v15)
expect(f"the old one-frame pick (Black, {f_bad.get('shipped_score')}) FAILS it", not f_bad["pass"])

# 16. layered reveals (DboT 10.27 s and 18.53 s: a band of the next shot with its subject breaking out of it): the
# template from before session 6 called them plain cut-outs, so on user clips the band was never drawn
t16_old = json.loads(subprocess.run(["git", "show", "a84a62e:phase-16-cloud-1/templates/DboTvwWBLWT/template.json"],
                                    cwd=REPO, capture_output=True, text=True, check=True).stdout)
r16_new = {r["id"]: r for r in stc.transition_check(good, VIDEO, TPL)["transitions"]}
r16_old = {r["id"]: r for r in stc.transition_check(t16_old, VIDEO, TPL)["transitions"]}
expect(f"layered reveals #7, #16 pass on the current template ({r16_new[7]['template_type']}, "
       f"{r16_new[16]['template_type']})", r16_new[7]["pass"] and r16_new[16]["pass"])
expect(f"the old template (cut-outs) FAILS the type check at #7 and #16 (measured {r16_old[7]['measured_type']})",
       not r16_old[7]["type_ok"] and not r16_old[16]["type_ok"])


# 17. a band has straight inner edges: a tree canopy (DboT 375) covers whole rows too, with a ragged edge
def _mt_cam(v, tid_):
    t = json.load(open(os.path.join(HERE, "templates", v, "template.json")))
    vid = os.path.join(REPO, "targets", v + ".mp4")
    T = [x for x in t["transitions"] if x["id"] == tid_][0]
    fr_ = stc._frames(vid, set(range(T["start"] - 3, T["end"] + 2)), 480, 270)
    a_, b_ = T["start"] - 1, T["end"]
    cam = stc._best_camera(fr_, T, a_, b_)
    return stc.measured_type([stc._measure(fr_, k, a_, b_, cam) for k in range(T["start"], T["end"])])


from remake import layers as lyr  # noqa: E402
expect(f"the tree cut-out (DboT 375) is a cut-out ({_mt_cam('DboTvwWBLWT', 13)})", _mt_cam("DboTvwWBLWT", 13) == "cutout")
_st = lyr._straight
lyr._straight = lambda *a, **k: True
expect(f"straight-edge test off: the tree is called a band ({_mt_cam('DboTvwWBLWT', 13)})",
       _mt_cam("DboTvwWBLWT", 13) == "layered")
lyr._straight = _st

# 18. subject transitions as rendered from the user's clips (autorun.subject_transitions): opaque hard edges,
# the band on every frame of a layered reveal, the subject held through the transition, no jump at the hand-off
from remake import autorun as aur  # noqa: E402


def _subj(h=270, w=480, x0=180, sh=0):
    m = np.zeros((h, w), np.float32)
    cv2.ellipse(m, (x0 + 60 + sh, 170), (45, 90), 0, 0, 360, 1.0, -1)
    return cv2.GaussianBlur(m, (0, 0), 0.8)


def _sj(kind, frames, video=None, end=6):
    T = {"id": 1, "type": kind, "start": 0, "end": end, "from_slot": 0, "to_slot": 1,
         "frames": [{"frame": k, "band": [0, 0.3, 1, 0.65] if kind == "layered" else None} for k in range(end)],
         "_drawn": {}}
    for k, m in frames.items():
        T["_drawn"][k] = {"subject": m > 0.5, "soft": m}
    return aur.subject_transitions({"transitions": [T]}, video)["rows"][0]


good_m = {k: _subj() for k in range(6)}
expect("a hard subject drawn on every frame passes", _sj("cutout", good_m)["pass"])
ghost = {k: 0.5 * _subj() + 0.0 for k in range(6)}
for k in ghost:
    ghost[k][ghost[k] > 0.3] = 0.55            # a see-through cut-out (the old soft person matte)
expect(f"a see-through subject FAILS ({_sj('cutout', ghost)['soft_share']})", not _sj("cutout", ghost)["pass"])
nob = {k: _subj() for k in range(6)}
expect(f"a layered reveal without its band FAILS (band cover {_sj('layered', nob)['band_cover']})",
       not _sj("layered", nob)["pass"])
withb = {}
for k in range(6):
    m = _subj()
    m[int(0.3 * 270):int(0.65 * 270)] = 1.0
    withb[k] = m
expect("a layered reveal with its band passes", _sj("layered", withb)["pass"])
flash = {k: (_subj() if k == 5 else np.zeros((270, 480), np.float32)) for k in range(6)}
expect("a subject flashed on the last frame only FAILS", not _sj("cutout", flash)["pass"])
# refine (LESSON 46): the user's subject is snapped to the frame's own edges; on Daxton's C0128 dark-cap frames the
# raw model mask is notched (see-through "crowns" at DboT 17.77 s) and the refined one is smoother on every frame
from remake import segment as _sg  # noqa: E402
from remake import persons as _ps0  # noqa: E402
_c128 = cv2.VideoCapture(os.path.join(REPO, "user_clips", "C0128.mp4"))
_rg = []
for _t in (16.95, 17.05, 17.1, 17.45):
    _c128.set(cv2.CAP_PROP_POS_MSEC, _t * 1000)
    _ok, _bgr = _c128.read()
    _fr = cv2.cvtColor(_bgr, cv2.COLOR_BGR2RGB)
    _sm = cv2.resize(_fr, (540, 2 * int(round(270 * _fr.shape[0] / _fr.shape[1]))))
    _rg.append((round(_sg.ragged(_ps0.person_mask(_sm, None)), 2), round(_sg.ragged(_sg.subject(_fr)), 2)))
expect(f"refined subjects are smoother than the raw model mask on C0128 17 s ({_rg})", all(b < a for a, b in _rg))
# hand-off: the drawn subject vs the person in the first frame after the transition (a synthetic clip whose frame
# 6 shows a person-shaped figure is not needed: the auto-proof reel's #4 hand-off at frame 183 has real people)
proof = os.path.join(REPO, "auto-proof", "DboTvwWBLWT", "reel.mp4")
f183 = aur.frame_at(proof, 183)
from remake import persons as _ps  # noqa: E402
pm183 = _ps.person_mask(cv2.resize(f183, (480, 270)))
if pm183 is not None:
    real = {k: (pm183 > 0.5).astype(np.float32) for k in range(6)}
    T_ok = _sj("cutout", {k: cv2.resize(v, (f183.shape[1], f183.shape[0])) for k, v in real.items()}, proof, end=183)
    shifted = {k: np.roll(v, v.shape[1] // 3, axis=1) for k, v in real.items()}
    T_bad = _sj("cutout", {k: cv2.resize(v, (f183.shape[1], f183.shape[0])) for k, v in shifted.items()}, proof, end=183)
    expect(f"the subject where it is in the next shot passes the hand-off ({T_ok.get('handoff_iou')})", T_ok["pass"])
    expect(f"a subject that jumps at the hand-off FAILS ({T_bad.get('handoff_iou')})", not T_bad["pass"])
else:
    expect("auto-proof reel frame 183 has a person for the hand-off test", False)

# 19. layouts (PRIORITIES_NOV5 #2): a layout's windows are drawn where the layout puts them. Two frames of the user's
# clips composed through the 3 tilted panes pass the edge check; the same clip in a plain box over the panes'
# bounding box (the shape ignored) FAILS it on the panes' slanted edges
from remake import layouts as lay  # noqa: E402
L19 = lay.get(os.path.join(HERE, "templates"), "panes-DboTv-300")
t19 = {"w": 1916, "h": 1078, "overlays": []}
o19 = lay.apply(t19, L19, 0, 10)[0]
# fixed clip files, not frames of the auto-proof reel: its frame 300 is itself a panes composite over whatever the
# planner put in slot 9, so a planner change moved this check (1.53 -> 1.12 when 11.60 s's photo was reframed, LESSON 62)
_c19 = cv2.VideoCapture(os.path.join(REPO, "user_clips", "C0133.mp4"))
_c19.set(cv2.CAP_PROP_POS_MSEC, 16100)
base19 = cv2.resize(_c19.read()[1], (1916, 1078))
_c19.release()
clip19 = cv2.imread(os.path.join(REPO, "user_clips", "DAX09418.jpg"))
k19 = o19["keys"][0]
x, y, w, h = k19["x"], k19["y"], k19["w"], k19["h"]
sub19 = cv2.resize(clip19, (w, h))


def _compose(mask):
    f = base19.copy().astype(np.float32)
    f[y:y + h, x:x + w] = f[y:y + h, x:x + w] * (1 - mask[..., None]) + sub19 * mask[..., None]
    return f.astype(np.uint8)


good19 = _compose(lay.shape_mask(o19, w, h))
box19 = _compose(np.ones((h, w), np.float32))
e_good = min(lay.edge_contrast(good19, q) for q in lay.windows_px(o19, 1916, 1078))
e_box = min(lay.edge_contrast(box19, q) for q in lay.windows_px(o19, 1916, 1078))
expect(f"3 tilted panes drawn as panes pass the layout edge check ({e_good:.2f})", e_good >= 1.5)
expect(f"the same clip as one plain box FAILS it ({e_box:.2f})", e_box < 1.5)
expect(f"the catalog holds the panes, the bottom-third band and the split screen "
       f"({len(lay.catalog(os.path.join(HERE, 'templates')))} layouts)",
       {"panes-DboTv-300", "band-DZ-In-115", "split-DZ-In-290"} <= {x_["id"] for x_ in lay.catalog(os.path.join(HERE, "templates"))})

# 20. the template's panes come in one at a time (DboT 296, 298, 300): the layout keeps that stagger. A render that
# shows them one at a time passes `layouts.check`; all three from the first frame FAILS it (`staggered`)
expect(f"the panes layout carries the template's stagger ({L19.get('reveal')})", L19.get("reveal") == [0, 2, 4])
import tempfile  # noqa: E402
o19["fill"] = {"path": "x"}
o19["layout"] = L19["id"]


def _vid20(stagger):
    p = os.path.join(tempfile.mkdtemp(), "v.mp4")
    wr = cv2.VideoWriter(p, cv2.VideoWriter_fourcc(*"mp4v"), 24, (1916, 1078))
    for t_ in range(10):
        wr.write(_compose(lay.shape_mask(o19, w, h, lay.visible(o19, t_) if stagger else None)))
    wr.release()
    return lay.check(t19, p)


r20g, r20b = _vid20(True), _vid20(False)
expect(f"panes shown one at a time pass the layout check ({r20g['rows']})", r20g["pass"])
expect(f"all panes at once FAIL it ({r20b['rows']})", not r20b["pass"])

# 21. layouts on a plain background (DeDAu letterbox, the carousel's framed collages): the catalog has them, and
# the check wants the plain colour around the windows: the letterbox drawn on black passes; the same window over
# the template's own footage (backdrop missing) FAILS
cat21 = {x_["id"]: x_ for x_ in lay.catalog(os.path.join(HERE, "templates"))}
expect("the catalog holds the letterbox and the 2 / 3 stacked framed collages",
       {"letterbox-DeDAu-0", "stack-carou-2", "stack-carou-7"} <= set(cat21))
t21 = {"w": 1916, "h": 1078, "overlays": []}
o21 = lay.apply(t21, cat21["letterbox-DeDAu-0"], 0, 10)[0]
o21["fill"] = {"path": "x"}
k21 = o21["keys"][0]


def _vid21(backdrop):
    p = os.path.join(tempfile.mkdtemp(), "v.mp4")
    wr = cv2.VideoWriter(p, cv2.VideoWriter_fourcc(*"mp4v"), 24, (1916, 1078))
    for _ in range(10):
        f = base19.copy()
        if backdrop:
            f[:] = 0
        f[k21["y"]:k21["y"] + k21["h"], k21["x"]:k21["x"] + k21["w"]] = cv2.resize(clip19, (k21["w"], k21["h"]))
        wr.write(f)
    wr.release()
    return lay.check(t21, p)


r21g, r21b = _vid21(True), _vid21(False)
expect(f"a letterbox on black passes ({r21g['rows']})", r21g["pass"])
expect(f"the letterbox without its black backdrop FAILS ({r21b['rows']})", not r21b["pass"])

# 22. a clip picked by hand is reserved: auto-filling the other shots must not replay that same moment (LESSONS 48)
from remake import media as md22  # noqa: E402
import tempfile  # noqa: E402
m22 = [x for x in md22.scan(os.path.join(REPO, "user_clips"), cache_dir=os.path.join(tempfile.gettempdir(), "rc_sab22"))
       if x["path"].endswith("C0128.mp4")]


def _reuse22(reserve):
    t = json.loads(json.dumps(good))
    for x in t["slots"] + t.get("overlays", []):
        x["fill"] = None
    s0 = t["slots"][0]
    auto.fit_one(t, "slot", s0["id"], m22[0]["path"])
    a = s0["fill"]["in"]
    b = a + s0.get("needs_seconds", s0["duration"])
    keep = auto.Planner.reserve
    if not reserve:
        auto.Planner.reserve = lambda *k, **kw: None
    try:
        auto.plan(t, m22)
    finally:
        auto.Planner.reserve = keep
    return [s["id"] for s in t["slots"][1:] if s.get("fill") and s["fill"]["path"] == m22[0]["path"]
            and s["fill"]["in"] < b and s["fill"]["in"] + s.get("needs_seconds", s["duration"]) > a]


r22g, r22b = _reuse22(True), _reuse22(False)
expect(f"a hand-picked moment is not replayed on other shots ({r22g})", not r22g)
expect(f"without reserving it, other shots replay it: FAILS ({r22b})", bool(r22b))

# 23. build-up text (DfBga 0-6 s) filled with the user's words keeps the template's typography (LESSONS 49):
# each block takes a whole sentence, little words stay little, the first line starts on the block's margin, and
# the whole block makes one outline decision; calm original shots don't ask for the user's busiest footage.
from remake import textroles as troles23, textrender as tr23  # noqa: E402
D23 = os.path.join(HERE, "templates", "DfBga-4xuEQ")
W23 = os.path.join(REPO, "auto-proof", "words_DfBga-4xuEQ.txt")
tr23.add_font_dir(os.path.join(D23, "fonts"))


def _intro23(blocks=True, tiers=True):
    t = json.load(open(os.path.join(D23, "template.json")))
    if any("role" not in it for it in t["text"]):
        troles23.classify(t)
    keep_b, keep_t = auto.buildup_blocks, auto._tier_sizes
    if not blocks:
        auto.buildup_blocks = lambda *k, **kw: []
    if not tiers:
        auto._tier_sizes = lambda *k, **kw: None
    try:
        ws, its = auto.read_words(W23)
        auto.apply_words(t, ws, its, base=D23)
    finally:
        auto.buildup_blocks, auto._tier_sizes = keep_b, keep_t
    shown = [it for it in t["text"] if it.get("text") and not it.get("hidden") and it["start"] < 148]
    top = [it for it in shown if it["box"][3] < 540]
    bottom = [it for it in shown if it["box"][1] >= 540]
    sentence_kept = top and bottom and top[-1]["text"].endswith("?") and \
        sorted(bottom, key=lambda i: i["start"])[0]["text"].lower() == "what"
    fn = [it["size"] for it in top if auto.is_function_word(it["text"])]
    ct = [it["size"] for it in top if not auto.is_function_word(it["text"])]
    small_ok = bool(fn and ct and max(fn) < np.median(ct))
    rows1 = sorted(top, key=lambda i: i["start"])[:3]
    margin_ok = min(i["box"][0] for i in rows1) < 0.06 * 1080
    one_look = len({(i.get("contrast_group") or {}).get("id") for i in top}) == 1 and top[0].get("contrast_group")
    return sentence_kept, small_ok, margin_ok, one_look


g23, nb23, nt23 = _intro23(), _intro23(blocks=False), _intro23(tiers=False)
expect(f"build-up blocks keep the user's sentence, little words little, margin, one look {g23}", all(g23))
expect("without build-up blocks the sentence spills into the next block: FAILS", not nb23[0])
expect("without word-based size tiers a function word takes a hero slot's size: FAILS", not nt23[1])

m23 = md22.scan(os.path.join(REPO, "user_clips"), cache_dir=os.path.join(tempfile.gettempdir(), "rc_sab22"))
t23 = json.load(open(os.path.join(D23, "template.json")))
lv_abs = auto._motion_levels(t23, auto.Planner(t23, m23))
lv_rank = auto._motion_levels(t23)
expect(f"calm original shots ask for calm user footage (max level {max(lv_abs.values()):.2f})",
       max(lv_abs.values()) <= 0.6)
expect(f"rank-only motion levels send the 'busiest' calm shot to the busiest footage: FAILS "
       f"({max(lv_rank.values()):.2f})", not max(lv_rank.values()) <= 0.6)

# 24. subject type and size (LESSON 50, ChatGPT DboT 2026-11-05): object reveals use the original's silhouette snapped
# to the user's frame, a traced person must be near the original's subject size, the planner wants no person there
from remake import layers as lyr24  # noqa: E402
T24 = next(t for t in good["transitions"] if t["start"] == 426)
expect(f"DboT 17.77 s is an object reveal ({lyr24.transition_kind(T24)})", lyr24.transition_kind(T24) == "object")
_c24 = cv2.VideoCapture(os.path.join(REPO, "user_clips", "C0128.mp4"))
_c24.set(cv2.CAP_PROP_POS_MSEC, 17050)
_bgr24 = _c24.read()[1]
fr24 = cv2.resize(cv2.cvtColor(_bgr24, cv2.COLOR_BGR2RGB), (960, 540))
tm24 = cv2.imread(os.path.join(TPL, T24["frames"][2]["subject"]), cv2.IMREAD_GRAYSCALE) > 127
um_obj = _sg.UserMatte(T24, 960, 540, 0.2, kind="object")
m_obj = um_obj.get(fr24, tm=tm24) > 0.5
t_big = cv2.resize(tm24.astype(np.uint8), (960, 540), interpolation=cv2.INTER_NEAREST) > 0
iou24 = float((m_obj & t_big).sum() / max(1, (m_obj | t_big).sum()))
expect(f"object reveal on C0128 17 s: the original's shape on his frame (mode {um_obj.mode}, IoU {iou24:.2f})",
       um_obj.mode == "shape" and iou24 >= 0.6)
um_old = _sg.UserMatte(T24, 960, 540, 0.2, kind="person")
m_old = um_old.get(fr24) > 0.5                   # the old way: trace whatever person is there (his head)
D24 = tempfile.mkdtemp(prefix="rc_sab24_")
cv2.imwrite(os.path.join(D24, "s.png"), (t_big * 255).astype(np.uint8))


def _sj24(mode, kind, masks, typ="cutout"):
    T = {"id": 1, "type": typ, "start": 0, "end": 6, "from_slot": 0, "to_slot": 1, "_base": D24,
         "_user_matte_mode": mode, "_subject_kind": kind,
         "frames": [{"frame": k, "band": [0, 0, 1, 0.05] if typ == "layered" else None, "subject": "s.png"}
                    for k in range(6)],
         "_drawn": {k: {"subject": masks, "soft": masks.astype(np.float32)} for k in range(6)}}
    return aur.subject_transitions({"transitions": [T]}, None)["rows"][0]


r_ok = _sj24("shape", "object", m_obj)
r_head = _sj24("segment", "object", m_old)
r_off = _sj24("shape", "object", np.roll(m_obj, 960 // 3, axis=1))
expect(f"the shape matte passes subject_layers ({r_ok.get('shape_iou')})", r_ok["pass"])
expect(f"his traced head on the object reveal FAILS (type_fit {r_head.get('type_fit')}, "
       f"area x{r_head.get('area_ratio')})", not r_head["pass"])
expect(f"a shape matte shifted off the silhouette FAILS ({r_off.get('shape_iou')})", not r_off["pass"])
big24 = np.zeros((540, 960), bool)
big24[60:, 150:800] = True                      # a car-interior close-up for a small hiker
big24[:28] = True                               # (the thin band itself)
r_big = _sj24("segment", "person", big24, typ="layered")
expect(f"a traced person far bigger than the original's subject in a layered reveal FAILS "
       f"(x{r_big.get('area_ratio')})", not r_big["pass"])
band24 = np.zeros_like(big24)
band24[:27] = True
ok24, why24 = _sg.shape_gate(big24, t_big, band24)
expect(f"the render's gate sends that close-up to the shape path in a layered reveal ({why24})", not ok24)
ok24c, _w = _sg.shape_gate(big24, t_big)
expect("a plain cut-out keeps the real (oversized) person", ok24c)
hand24 = np.zeros_like(big24)
hand24[300:540, 900:960] = True                 # a hand at the right edge
expect("a person whose box misses the original's subject goes to the shape path", not _sg.shape_gate(hand24, t_big)[0])
obj_slots = auto._object_targets(good)
cut_slots = auto._cutout_targets(good)
expect(f"object reveals ask for no person (slots {sorted(obj_slots)}), not in the person set",
       {13, 15} <= obj_slots and not (obj_slots & cut_slots))
_tk = lyr24.transition_kind
lyr24.transition_kind = lambda T: "person"
try:
    forced = auto._cutout_targets(good)
finally:
    lyr24.transition_kind = _tk
expect("forcing every reveal to 'person' puts the rock / tree slots back in the person set: FAILS",
       bool({13, 15} & forced))

# 25. an inset box whose next-shot subject breaks out of it (LESSON 51, ChatGPT DboT 2026-11-05 MED 11.60 s: the
# hooded man's legs below the box, his hair above it) is a layered reveal with the box as its band; the template
# before this fix called it a plain inset, and the independent measurement now FAILS that type. DZ-In's split
# screen (old shot's moving person flickering as slivers) stays an inset; a looser steadiness rule would flip it.
from remake import analyze as an25  # noqa: E402
T25 = next(t for t in good["transitions"] if t["start"] == 278)
expect(f"DboT 11.60 s is a layered reveal of a person ({T25['type']}, {lyr24.transition_kind(T25)})",
       T25["type"] == "layered" and lyr24.transition_kind(T25) == "person")
r25 = {r["id"]: r for r in stc.transition_check(good, VIDEO, TPL)["transitions"]}
expect(f"measured as layered, matching the template ({r25[8]['measured_type']})", r25[8]["pass"])
old25 = json.loads(subprocess.run(["git", "show", "82d3615:phase-16-cloud-1/templates/DboTvwWBLWT/template.json"],
                                  cwd=REPO, capture_output=True, text=True, check=True).stdout)
o25 = {r["id"]: r for r in stc.transition_check(old25, VIDEO, TPL)["transitions"]}
expect(f"the old template's plain inset at 11.60 s FAILS the type check ({o25[8]['template_type']} vs measured "
       f"{o25[8]['measured_type']})", not o25[8]["pass"])


def _bo25(v, start, **kw):
    t = json.load(open(os.path.join(HERE, "templates", v, "template.json")))
    vid = os.path.join(REPO, "targets", v + ".mp4")
    inf = _probe(vid)
    h_ = int(round(an25.MATTE_W * inf["h"] / inf["w"] / 2)) * 2
    T = next(x for x in (t["transitions"] if v != "DboTvwWBLWT" else old25["transitions"]) if x["start"] == start)
    k, e = T["start"], T["end"]
    fr_ = stc._frames(vid, set(range(k - 1, e + 2)), an25.MATTE_W, h_)
    raws = [cuts.clean_matte(cuts.matte_for(fr_[f["frame"]], fr_[k - 1], fr_[e + 1])) for f in T["frames"]]
    return lyr24.breaks_out(raws, [f["rect"] for f in T["frames"]], **kw)


expect("the analysis finds DboT 11.60 s's breakout on the inset", _bo25("DboTvwWBLWT", 278))
expect("DZ-In 4.3 s split screen (flickering slivers of the old shot) is not a breakout", not _bo25("DZ-InDltsgq", 104))
expect("with the steadiness rule loosened (40 % of frames) DZ-In would flip to a breakout: FAILS",
       _bo25("DZ-InDltsgq", 104, steady=0.4))


# 26. object reveals read as objects (LESSON 52, ChatGPT DboT 2026-11-06: a hand and ticket in the rock's shape at
# 17.77 s, a sleeve in the tree's at 15.63 s): on Daxton's clips (every video a car interior) the shots the rock /
# tree / band breakout reveal take scenery photos; with the rule off they get car close-ups. And the render's size
# / place gate also runs when the user's person only turns up on a later frame (18.53 s skipped it: box match 0.06)
m26 = md22.scan(os.path.join(REPO, "user_clips"), cache_dir=os.path.join(tempfile.gettempdir(), "rc_sab22"))


def _obj26():
    t = json.loads(json.dumps(good))
    for x in t["slots"] + t.get("overlays", []):
        x["fill"] = None
    auto.plan(t, [dict(x) for x in m26])
    out = {}
    for i in sorted(auto._object_targets(t) - auto._cutout_targets(t)):
        f = t["slots"][i]["fill"]
        m = next(x for x in m26 if x["path"] == f["path"])
        out[i] = round(auto.photo_person_area(dict(m)) if m["kind"] == "photo" else
                       auto.person_area(m, f["in"] - 0.5, f["in"] + 0.5), 2)
    return out


o26 = _obj26()
expect(f"object reveal shots get scenery (person share per shot {o26})",
       o26 and all(v <= auto.OBJECT_PERSON_MAX for v in o26.values()))
_opm = auto.OBJECT_PERSON_MAX
auto.OBJECT_PERSON_MAX = 2.0
try:
    o26b = _obj26()
finally:
    auto.OBJECT_PERSON_MAX = _opm
expect(f"with the scenery rule off they get car close-ups: FAILS ({o26b})",
       any(v > auto.OBJECT_PERSON_MAX for v in o26b.values()))
T26 = next(t for t in good["transitions"] if t["start"] == 444)
tm26 = cv2.imread(os.path.join(TPL, T26["frames"][2]["subject"]), cv2.IMREAD_GRAYSCALE) > 127
far26 = np.zeros((270, 480), bool)
far26[150:270, 0:60] = True                       # a hand at the left edge, nowhere near the hiker
_subj26, _fit26 = _sg.subject, _sg.fit_shape
calls26 = iter([None, far26, far26, far26, far26, far26])
_sg.subject = lambda fb, prev=None: next(calls26)
_sg.fit_shape = lambda small, t_s: t_s.astype(np.float32)
try:
    um26 = _sg.UserMatte(T26, 960, 540, 0.05, kind="person")
    fb26 = np.zeros((540, 960, 3), np.uint8)
    for _ in range(3):
        um26.get(fb26, tm=tm26)
finally:
    _sg.subject, _sg.fit_shape = _subj26, _fit26
expect(f"no person on the 1st frame, a far-off one later: the gate still sends it to the shape path ({um26.mode}, "
       f"{um26.why})", um26.mode == "shape")

# a one-person reveal keeps one person: a separate, smaller person in the back is dropped; a two-hiker reveal keeps both
two26 = np.zeros((270, 480), bool)
two26[60:270, 150:300] = True                     # the person in front
two26[40:110, 360:420] = True                     # a back-seat head, a third of the size
k1, k2 = _sg.keep_main(two26, 1), _sg.keep_main(two26, 2)
expect(f"one-piece original: the back-seat head is dropped ({int(k1[40:110, 360:420].sum())} px left)",
       not k1[40:110, 360:420].any() and k1[60:270, 150:300].all())
expect("two-piece original (DboT 7.37 s, two hikers): both kept", k2[40:110, 360:420].all())

# 27. reframed subjects (LESSON 54, ChatGPT DboT 2026-11-06 AM, 7.5/10): a photo's person is measured in the part the
# slot shows; a layered reveal matches the WHOLE person (its silhouette is only the breakout); the snapped silhouette
# keeps the template's shape on unrelated footage; a reframe nobody can be traced in is refused; an object reveal's
# window far darker than the original's shot takes a scenery photo
from PIL import Image as _Im27  # noqa: E402
from remake.render import cover as _cover27  # noqa: E402
ph27 = {os.path.basename(x["path"]): x for x in m26 if x["kind"] == "photo"}
asp27 = good["w"] / good["h"]
p268 = dict(ph27["DAX09268.jpg"])
vb27 = auto.view_box(auto.photo_person_box(p268), auto.crop_for(p268, 0, 0, asp27))
expect(f"portrait photo in the landscape rock slot: the man's height in view {vb27[3] - vb27[1]:.2f} is over "
       f"{auto.OBJECT_PERSON_H} (whole-photo share {auto.photo_person_area(p268):.2f} would let him in: FAILS)",
       vb27[3] - vb27[1] > auto.OBJECT_PERSON_H and auto.photo_person_area(p268) <= auto.OBJECT_PERSON_MAX)
T27 = next(t for t in good["transitions"] if t["start"] == 444)
fr27 = next(f for f in T27["frames"] if f["frame"] == 447)
expect(f"18.53 s whole person {fr27.get('person_box')} reaches into the band (breakout only: {fr27['subject_box']})",
       bool(fr27.get("person_box")) and fr27["person_box"][1] < 0.5 < fr27["subject_box"][1])
c_ok, iou_ok = auto.reframe(p268, asp27, auto.photo_person_box(p268), fr27["person_box"])
c_bad, iou_bad = auto.reframe(p268, asp27, auto.photo_person_box(p268), fr27["subject_box"])
pb27 = auto.photo_person_box(p268)
miss27 = auto.box_iou(auto.view_box(pb27, c_bad) or [0, 0, 0, 0], fr27["person_box"])
expect(f"DAX09268 reframed onto the whole person ({iou_ok}) is traceable; matched to the breakout sliver only, the "
       f"man lands off the original's figure (box IoU {miss27:.2f}: FAILS)",
       iou_ok >= 0.8 and auto.traceable(p268, c_ok, asp27) and miss27 < 0.5)
c309 = [0.0, 0.0545, 0.6154, 0.6696]          # the 9.50 s reframe before the in-view guard: the hiker's head at the edge
expect("a head-only reframe of DAX09309 has nobody to trace (refused)", not auto.traceable(dict(ph27["DAX09309.jpg"]), c309, asp27))
tree27 = cv2.imread(os.path.join(TPL, "matte_00375", "s00378.png"), cv2.IMREAD_GRAYSCALE) > 127
img27 = _cover27(np.asarray(_Im27.open(ph27["DAX09418.jpg"]["path"]).convert("RGB")), 540, 304)
t27 = cv2.resize(tree27.astype(np.uint8), (540, 304), interpolation=cv2.INTER_NEAREST) > 0


def _fit27():
    m = _sg.fit_shape(img27, t27) > 0.5
    return round(float((m & t27).sum() / max(1, (m | t27).sum())), 3)


i27 = _fit27()
_ski = _sg.SNAP_KEEP_IOU
_sg.SNAP_KEEP_IOU = 0.6
try:
    i27b = _fit27()
finally:
    _sg.SNAP_KEEP_IOU = _ski
expect(f"tree silhouette on the mountain photo keeps its shape (IoU {i27}); the old 0.6 tolerance redraws it "
       f"({i27b}: FAILS)", i27 >= 0.9 and i27b < 0.9)


def _plan27():
    t = json.loads(json.dumps(good))
    for x in t["slots"] + t.get("overlays", []):
        x["fill"] = None
    auto.plan(t, [dict(x) for x in m26], base=TPL)
    return t


t27p = _plan27()
s17 = t27p["slots"][16]["fill"]
expect(f"18.53 s shot: a reframed photo of one standing person ({os.path.basename(s17['path'])})",
       bool(s17.get("subject_photo")) and os.path.basename(s17["path"]) == "DAX09268.jpg")
used27 = [os.path.basename(s_["fill"]["path"]) for s_ in t27p["slots"] if (s_["fill"] or {}).get("subject_photo")]
expect(f"each reframed photo used once ({used27})", len(used27) == len(set(used27)))
tree_slot = next(t["to_slot"] for t in good["transitions"] if t["start"] == 375)
expect("15.63 s tree shot: a scenery photo, not the dark car window",
       bool(t27p["slots"][tree_slot]["fill"].get("object_photo")))
# (the person and colour rules of checks 26 / 28 catch some of the same windows; all three off together)
_olg, _ohg27, _opm27 = auto.OBJECT_LOOK_GAP, auto.OBJECT_HUE_GAP, auto.OBJECT_PERSON_MAX
auto.OBJECT_LOOK_GAP = auto.OBJECT_HUE_GAP = auto.OBJECT_PERSON_MAX = 999
try:
    t27q = _plan27()
finally:
    auto.OBJECT_LOOK_GAP, auto.OBJECT_HUE_GAP, auto.OBJECT_PERSON_MAX = _olg, _ohg27, _opm27
expect(f"with the object-footage rules off the tree shows a car window ({os.path.basename(t27q['slots'][tree_slot]['fill']['path'])}: "
       f"FAILS)", not t27q["slots"][tree_slot]["fill"].get("object_photo"))

# 28. object reveals match the original shot's colour, and a photo is not shown twice a few seconds apart (LESSON 55):
# DboT 10.27 s, a warm sunset band, showed a grey car window as bright as the sunset (brightness rule passed)
band_slot = next(t["to_slot"] for t in good["transitions"] if t["start"] == 246)
f28 = t27p["slots"][band_slot]["fill"]
expect(f"10.27 s sunset band: a scenery photo, not the grey car window ({os.path.basename(f28['path'])})",
       bool(f28.get("object_photo")))
fps28 = good.get("fps") or good["fps_num"] / good["fps_den"]
at28 = {}
for s_ in t27p["slots"]:
    if (s_["fill"] or {}).get("path") and os.path.splitext(s_["fill"]["path"])[1].lower() == ".jpg":
        at28.setdefault(os.path.basename(s_["fill"]["path"]), []).append(s_["t0"])
near28 = [(k, v) for k, v in at28.items() if any(0 < b - a < auto.NEAR_REUSE_S for a in v for b in v)]
expect(f"no photo shown twice within {auto.NEAR_REUSE_S} s ({near28 or 'none'})", not near28)
_ohg, _nrs = auto.OBJECT_HUE_GAP, auto.NEAR_REUSE_S
auto.OBJECT_HUE_GAP, auto.NEAR_REUSE_S = 999, 0.0
try:
    t28q = _plan27()
finally:
    auto.OBJECT_HUE_GAP, auto.NEAR_REUSE_S = _ohg, _nrs
f28q = t28q["slots"][band_slot]["fill"]
expect(f"with the colour rule off the band shows the car window ({os.path.basename(f28q['path'])}: FAILS)",
       not f28q.get("object_photo"))
auto.NEAR_REUSE_S = 0.0
try:
    t28r = _plan27()
finally:
    auto.NEAR_REUSE_S = _nrs
at28r = {}
for s_ in t28r["slots"]:
    if (s_["fill"] or {}).get("path") and os.path.splitext(s_["fill"]["path"])[1].lower() == ".jpg":
        at28r.setdefault(os.path.basename(s_["fill"]["path"]), []).append(s_["t0"])
near28r = [(k, v) for k, v in at28r.items() if any(0 < b - a < _nrs for a in v for b in v)]
expect(f"with the nearby-reuse cost off a photo repeats two shots apart ({near28r}: FAILS)", bool(near28r))

# 29. a cut-out shot's person must be about the original subject's SIZE, not only in its box; a person reveal whose
# window lost to another reveal gets the photo search again (LESSON 56). DboT 13.67 s on C0128 2.75 s: the person
# model flooded front passenger + back-seat passenger + seats (area 0.74 vs the original's 0.33, box match 0.55)
slot29 = next(t["to_slot"] for t in good["transitions"] if t["start"] == 328)
sl29 = good["slots"][slot29]
sb29, sat29 = auto._subject_target(good, sl29)
ar29 = auto.subject_area(good, sl29, TPL)
by29 = {x["path"]: x for x in m26}
f29 = t27p["slots"][slot29]["fill"]
am29 = auto.area_match(by29[f29["path"]], f29["in"] + sat29[0], ar29, sat29[1])
c128 = next(x for x in m26 if x["path"].endswith("C0128.mp4"))
am29b = auto.area_match(c128, 2.75 + sat29[0], ar29, sat29[1])
expect(f"13.67 s window's person area matches the original's {ar29:.2f} at {am29:.2f} (the flooded C0128 2.75 s: "
       f"{am29b:.2f})", am29 >= 0.75 and am29b < 0.7)
_aw = auto.AREA_W
auto.AREA_W = 0.0
try:
    t29q = _plan27()
finally:
    auto.AREA_W = _aw
f29q = t29q["slots"][slot29]["fill"]
expect(f"with the area term off 13.67 s takes the flooded window ({os.path.basename(f29q['path'])} {f29q['in']}: FAILS)",
       auto.area_match(by29[f29q["path"]], f29q["in"] + sat29[0], ar29, sat29[1]) < 0.7)
slot29b = next(t["to_slot"] for t in good["transitions"] if t["start"] == 228)
expect("9.50 s: a reframed photo after the re-plan (its best window went to an earlier reveal)",
       bool(t27p["slots"][slot29b]["fill"].get("subject_photo")))
t29r = json.loads(json.dumps(good))
for x in t29r["slots"] + t29r.get("overlays", []):
    x["fill"] = None
auto._plan(t29r, [dict(x) for x in m26], TPL, None)
f29r = t29r["slots"][slot29b]["fill"]
sb29b, sat29b = auto._subject_target(good, good["slots"][slot29b])
fit29r = auto.subject_fit(by29[f29r["path"]], f29r["in"] + sat29b[0], sb29b, sat29b[1]) if f29r["path"] in by29 else 1.0
expect(f"without the re-plan 9.50 s keeps a window missing the subject (box match {fit29r:.2f}: FAILS)",
       not f29r.get("subject_photo") and fit29r < auto.VIDEO_FIT_POOR)

# 30. a layered person reveal's window must pass the render's own band gate, not only match the subject's box
# (LESSON 57). DboT 11.60 s on C0129 1.5 s: an arm by the car door matched the purple hoodie's box (0.55) but covered
# 0.099 of the frame outside the band vs the original's 0.035; the render dropped it and cut the original's
# silhouette out of the car interior (a person-shaped hole of seats)
slot30 = next(t["to_slot"] for t in good["transitions"] if t["start"] == 278)
sl30 = good["slots"][slot30]
ok30b, why30b = auto.band_gate(good, sl30, {"path": c128["path"].replace("C0128", "C0129"), "in": 1.5}, TPL)
expect(f"the band gate replays the render's decision on C0129 1.5 s ({why30b}: rejected)", not ok30b)
f30 = t27p["slots"][slot30]["fill"]
ok30, why30 = auto.band_gate(good, sl30, f30, TPL)
expect(f"11.60 s: its window keeps its traced person ({os.path.basename(f30['path'])}: {why30})", ok30)
_bg30 = auto.band_gate
auto.band_gate = lambda *a, **k: (True, "off")
try:
    t30q = _plan27()
finally:
    auto.band_gate = _bg30
f30q = t30q["slots"][slot30]["fill"]
ok30q, why30q = auto.band_gate(good, sl30, f30q, TPL)
expect(f"with the band gate off 11.60 s takes a window the render rejects ({os.path.basename(f30q['path'])} "
       f"{f30q.get('in')}: {why30q}: FAILS)", not ok30q)

# 31. object reveals trace the user's OWN object; the original's object outline is the fallback, smoothed only when
# ragged (LESSON 58). DboT 17.77 s: the rock outline sliced his bison in half; 15.63 s: the tree crown's leaf fringe
# punched into his mountain photo read as a scatter of blobs
from remake import persons as _pr31  # noqa: E402
img31 = _cover27(np.asarray(_Im27.open(ph27["DAX09571.jpg"]["path"]).convert("RGB")), 540, 304)
rock31 = cv2.resize((cv2.imread(os.path.join(TPL, "matte_00426", "s00429.png"), cv2.IMREAD_GRAYSCALE) > 127)
                    .astype(np.uint8), (540, 304), interpolation=cv2.INTER_NEAREST) > 0
bison31 = _pr31.thing_mask(img31)


def _matte31(img, tm):
    um = _sg.UserMatte({}, 540, 304, 0.1, kind="object")
    return um.get(img, tm=tm) > 0.5, um.mode


m31, mode31 = _matte31(img31, rock31)
in31 = float((m31 & bison31).sum() / max(1, bison31.sum()))
_oo31 = _sg.own_object
_sg.own_object = lambda *a, **k: None
try:
    m31b, mode31b = _matte31(img31, rock31)
finally:
    _sg.own_object = _oo31
in31b = float((m31b & bison31).sum() / max(1, bison31.sum()))
expect(f"rock reveal on the bison photo traces the bison ({mode31}, {in31:.2f} of it inside); without own_object the "
       f"rock outline cuts it ({mode31b}, {in31b:.2f}: FAILS)", mode31 == "object" and in31 >= 0.9 and in31b < 0.8)
m31t, mode31t = _matte31(img27, t27)
rg31 = _sg.ragged(m31t)
iou31t = float((m31t & t27).sum() / max(1, (m31t | t27).sum()))
_rc31 = _sg.RAGGED_CLEAN
_sg.RAGGED_CLEAN = 99.0
try:
    rg31b = _sg.ragged(_matte31(img27, t27)[0])
finally:
    _sg.RAGGED_CLEAN = _rc31
expect(f"tree reveal on the mountain photo (no object of its own): smoothed outline {rg31:.2f}, still the tree "
       f"(IoU {iou31t:.2f}); unsmoothed {rg31b:.2f} (FAILS)",
       mode31t == "shape" and rg31 < _sg.RAGGED_CLEAN and iou31t >= 0.6 and rg31b >= _sg.RAGGED_CLEAN)
jump31 = cv2.resize((cv2.imread(os.path.join(TPL, "matte_00246", "s00249.png"), cv2.IMREAD_GRAYSCALE) > 127)
                    .astype(np.uint8), (540, 304), interpolation=cv2.INTER_NEAREST) > 0
cj31 = _sg.clean_shape(jump31) > 0.5
ij31 = float((cj31 & jump31).sum() / max(1, (cj31 | jump31).sum()))
expect(f"the 10.27 s jumper's thin legs are not smoothed away (IoU {ij31:.2f})", ij31 >= 0.9)

# 32. an object is a figure in the frame, not the surroundings the frame cuts (LESSON 59): on Daxton's car clips the
# model calls the cabin "aeroplane" (C0129 frame 118, cut by 3 frame edges) and his hands holding the lottery ticket
# "dining table" (C0131 frame 767, 2 edges); the bison touches no edge. And an object reveal's scenery photo prefers
# one whose own object the render will trace, never at the cost of a near repeat
def _frame32(name, k, w=720):
    cap = cv2.VideoCapture(os.path.join(REPO, "user_clips", name))
    cap.set(cv2.CAP_PROP_POS_FRAMES, k)
    ok, im = cap.read()
    cap.release()
    im = cv2.cvtColor(im, cv2.COLOR_BGR2RGB)
    return cv2.resize(im, (w, int(round(w * im.shape[0] / im.shape[1]))), interpolation=cv2.INTER_AREA)


def _area32(m):
    return None if m is None else round(float(m.mean()), 3)


fr32 = [_frame32("C0129.mp4", 118), _frame32("C0131.mp4", 767)]
tm32 = [_pr31.thing_mask(f) for f in fr32]
_fe32 = _pr31.frame_edges
_pr31.frame_edges = lambda *a: 0
try:
    tm32b = [_pr31.thing_mask(f) for f in fr32]
finally:
    _pr31.frame_edges = _fe32
expect(f"car cabin and hands+ticket are no objects ({[_area32(m) for m in tm32]}), the bison is "
       f"({_area32(bison31)}); without the edge rule they are ({[_area32(m) for m in tm32b]}: FAILS)",
       all(m is None for m in tm32) and bison31 is not None and all(m is not None for m in tm32b))
asp32 = good["w"] / good["h"]


def _pick32(s, own=None, used_at=None):
    P = auto.Planner(good, m26)
    if used_at is not None:
        P.use_photo(ph27["DAX09571.jpg"], used_at)
    return os.path.basename(P.scenery_photo(asp32, s.get("look"), s["start"] / good["fps"], own=own)[0]["path"])


sl32 = next(s for s in good["slots"] if s["index"] in auto._object_targets(good)
            and auto.object_gate(good, s, ph27["DAX09571.jpg"]["path"], None, TPL) == "object"
            and _pick32(s) != "DAX09571.jpg")
own32 = lambda pm, pc: auto.object_gate(good, sl32, pm["path"], pc, TPL)  # noqa: E731
plain32, pick32 = _pick32(sl32), _pick32(sl32, own32)
near32 = _pick32(sl32, own32, sl32["start"] / good["fps"] - 1.0)
expect(f"slot {sl32['index']} object reveal: with the own-object bonus the bison photo wins ({pick32}; without it "
       f"{plain32}: FAILS), but not when it was shown 1 s earlier ({near32})",
       pick32 == "DAX09571.jpg" and near32 != "DAX09571.jpg")


# 33. phone orientation: display-rotated clip + EXIF-rotated photo reach the render upright
import tempfile  # noqa: E402

from PIL import Image as _Im33  # noqa: E402

from remake import frames as _fr33, render as _rd33  # noqa: E402

_d33 = tempfile.mkdtemp(prefix="sab33_")
_land33, _clip33 = os.path.join(_d33, "land.mp4"), os.path.join(_d33, "phone.mp4")
subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30",
                "-t", "0.5", "-c:v", "libx264", "-pix_fmt", "yuv420p", _land33], check=True)
subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-display_rotation", "90", "-i", _land33, "-c", "copy",
                _clip33], check=True)
_ref33 = np.frombuffer(subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", _clip33, "-frames:v", "1",
                                       "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True,
                                      check=True).stdout, np.uint8).reshape(320, 180, 3).astype(np.float32)
_up33 = np.zeros((320, 180, 3), np.uint8)
_up33[:160] = (230, 40, 40)
_up33[160:] = (40, 40, 230)
_ph33 = os.path.join(_d33, "phone.jpg")
_ex33 = _Im33.Image().getexif()
_ex33[0x0112] = 6                                    # stored 90 degrees off, shown upright by the phone
_Im33.fromarray(np.ascontiguousarray(np.rot90(_up33, 1))).save(_ph33, exif=_ex33, quality=95)


def _err33(path, ref):
    f = _rd33.Source({"path": path}, 180, 320, 30, _d33, "x").get(0).astype(np.float32)
    return round(float(np.abs(f - ref).mean()), 1)


ok33 = (_err33(_clip33, _ref33), _err33(_ph33, _up33))
_rot33, _tr33 = _fr33.rotation, _rd33.ImageOps.exif_transpose
_fr33.rotation, _rd33.ImageOps.exif_transpose = (lambda v: 0), (lambda im: im)
try:
    bad33 = (_err33(_clip33, _ref33), _err33(_ph33, _up33))
except Exception as e:                               # a sideways photo/clip may not even fit the slot
    bad33 = (repr(e)[:40],)
finally:
    _fr33.rotation, _rd33.ImageOps.exif_transpose = _rot33, _tr33
expect(f"phone clip + EXIF photo upright in the render (mean error {ok33}); rotation ignored: {bad33} FAILS",
       max(ok33) < 6 and (len(bad33) == 1 or min(bad33) > 30))

# 34. the CLI refuses a Python whose OpenCV is 5 and re-runs under setup_env.sh's (LESSON 61): /workspace/venv-rc16
# carries opencv-python-headless 5.0 (pulled in by rapidocr); this test segfaulted there
import types as _ty34  # noqa: E402
import importlib.util as _iu34  # noqa: E402
_sp34 = _iu34.spec_from_file_location("rc16_cli34", os.path.join(HERE, "reelcopier16.py"))
_cli34 = _iu34.module_from_spec(_sp34)
_sp34.loader.exec_module(_cli34)
_real34 = sys.modules["cv2"]
_fake34 = _ty34.SimpleNamespace(__version__="5.0.0")        # OpenCV 5: no CascadeClassifier
ok34 = _cli34._usable_env()
sys.modules["cv2"] = _fake34
try:
    refused34 = not _cli34._usable_env()
    _src34 = _cli34._usable_env
    _cli34._usable_env = lambda: __import__("cv2") is not None   # sabotage: only check that cv2 imports
    bad34 = _cli34._usable_env()
    _cli34._usable_env = _src34
finally:
    sys.modules["cv2"] = _real34
expect(f"CLI env check: OpenCV 4 here accepted ({ok34}), OpenCV 5 refused ({refused34}); import-only check accepts it "
       f"({bad34}) FAILS", ok34 and refused34 and bad34)

# 35. a reframed person spans the original's height, and the planner's band gate replays the render check on every
# reveal frame (LESSON 62, ChatGPT DboT 2026-11-06 AM 11.60 s: "protrudes below rather than above")
import remake.segment as _seg35  # noqa: E402
sl35 = good["slots"][slot30]
tb35, _ = auto._subject_target(good, sl35)
p35 = dict(ph27["DAX09309.jpg"])
pb35 = auto.photo_person_box(p35)
o35 = auto.reframes(p35, asp27, pb35, tb35)
by_iou35 = max(o35, key=lambda o: o[2])[1]
top35 = lambda c: auto.view_box(pb35, c)[1]                                    # noqa: E731
expect(f"11.60 s: the top-ranked crop lifts his hiker's head to {top35(o35[0][1]):.2f} of the frame (original "
       f"{tb35[1]:.2f}); ranked by box IoU alone it stays at {top35(by_iou35):.2f} (FAILS)",
       top35(o35[0][1]) < top35(by_iou35) - 0.1 and top35(by_iou35) > 0.4)
f35 = next(c for _r, c, _i in o35 if auto.band_gate(good, sl35, {"path": p35["path"], "crop": c}, TPL)[0])
expect(f"11.60 s: the first crop the band gate accepts is still a zoom (head at {top35(f35):.2f}, plain crop "
       f"{top35(by_iou35):.2f})", top35(f35) < top35(by_iou35) - 0.05)
# the gate's per-frame rule, with a stand-in tracer (the real one varies a little between runs, and the crop the planner
# once took sat on the first-frame limit): a person ~2.75 x the original's breakout on the first frame (the render's
# own decision allows 2.5 x + 0.01 of the frame) grows past LAYERED_AREA_MAX on later frames as the band closes
from remake.layers import rect_mask as _rm35  # noqa: E402
T35 = next(t for t in good["transitions"] if t["start"] == 278)
fr35 = next(f for f in T35["frames"] if f.get("band") and f.get("subject"))
sw35 = _seg35.SW * 2
sh35 = int(round(sw35 * good["h"] / good["w"]))
t35 = cv2.resize((cv2.imread(os.path.join(TPL, fr35["subject"]), cv2.IMREAD_GRAYSCALE) > 127).astype(np.uint8),
                 (sw35, sh35), interpolation=cv2.INTER_NEAREST) > 0
b35 = cv2.resize(_rm35(fr35["band"], good["h"], good["w"]).astype(np.uint8), (sw35, sh35),
                 interpolation=cv2.INTER_NEAREST) > 0
ta35 = float((t35 & ~b35).mean())
# his hiker sat mostly BELOW the band (the original's silhouette plus a block under the band there): that part keeps its
# size while the original's breakout shrinks (0.035 -> 0.029 by frame 284)
yb35 = int(np.where(b35.any(axis=1))[0].max()) + 1
xs35 = np.where(t35[yb35:].any(axis=0))[0]
M35 = t35
for k_ in range(1, sw35):
    M35 = t35.copy()
    M35[yb35:, max(0, xs35.min() - k_):xs35.max() + 1 + k_] = True
    if float((M35 & ~b35).mean()) >= 2.72 * ta35:
        break
r35 = float((M35 & ~b35).mean()) / ta35
_subj35 = _seg35.subject
_seg35.subject = lambda v, prev=None: M35
try:
    ok35, why35 = auto.band_gate(good, sl35, {"path": p35["path"]}, TPL)
    _seg35.LAYERED_AREA_MAX = 99.0             # sabotage: the first frame only (the gate before LESSON 62)
    ok35q, why35q = auto.band_gate(good, sl35, {"path": p35["path"]}, TPL)
finally:
    _seg35.LAYERED_AREA_MAX = 3.0
    _seg35.subject = _subj35
expect(f"band gate replays every reveal frame: a person {r35:.2f} x the breakout on the first frame is rejected "
       f"({why35}); first frame only accepts it ({why35q}: FAILS)", 2.5 < r35 <= 2.78 and not ok35 and ok35q)


# 36. every test and the CLI that load cv2 call envguard before that import (LESSON 64): under
# the pinned venv-rc16 (OpenCV 5) test_simple_page segfaulted because only reelcopier16.py had the guard
import glob  # noqa: E402
import re as _re36  # noqa: E402
import subprocess as _sp36  # noqa: E402
_imp36 = _re36.compile(r"^(?:import (cv2)\b|from (remake(?:\.\w+)?|reelcopier16) import ([\w, ]+)|import (remake\.\w+))")


def _guarded36(src):
    """None when nothing the script imports loads cv2 (so any Python can run it: test_editing_skills needs
    venv-rc16's playwright), else True when reexec_if_needed comes before the first cv2-loading import."""
    lines = src.split("\n")
    for k, l in enumerate(lines):
        m = _imp36.match(l)
        if not m:
            continue
        if m.group(1):
            mods = ["cv2"]
        elif m.group(4):
            mods = [m.group(4)]
        elif m.group(2) == "reelcopier16":
            mods = ["reelcopier16"]
        elif m.group(2) == "remake":
            mods = ["remake." + n.strip() for n in m.group(3).split(",")]
        else:
            mods = [m.group(2)]
        chk = _sp36.run([sys.executable, "-c", "import sys, importlib; sys.path.insert(0, sys.argv[1]); "
                         "[importlib.import_module(m) for m in sys.argv[2:]]; print('cv2' in sys.modules)",
                         HERE] + mods, capture_output=True, text=True).stdout.strip()
        if chk == "True":
            return any("envguard.reexec_if_needed(" in x for x in lines[:k])
    return None


_entry36 = (sorted(glob.glob(os.path.join(HERE, "tests", "*.py")))
            + [os.path.join(HERE, f) for f in ("reelcopier16.py", "regress.py")])
_res36 = {os.path.basename(f): _guarded36(open(f).read()) for f in _entry36}
_unguarded36 = [n for n, g in _res36.items() if g is False]
_bad36 = _guarded36(open(os.path.join(HERE, "tests", "test_simple_page.py")).read()
                    .replace("envguard.reexec_if_needed(__file__)", "pass"))          # sabotage: guard removed
expect(f"every entry point re-execs off OpenCV 5 before importing cv2/remake "
       f"({sum(1 for g in _res36.values() if g)} guarded, unguarded {_unguarded36 or 'none'}; "
       f"guard removed from test_simple_page: {'caught' if _bad36 is False else 'missed'} FAILS)",
       not _unguarded36 and _res36.get("test_simple_page.py") and _bad36 is False)

bad_n = sum(1 for _, ok in results if not ok)
print(f"{len(results) - bad_n}/{len(results)} sabotage expectations hold")
sys.exit(1 if bad_n else 0)
