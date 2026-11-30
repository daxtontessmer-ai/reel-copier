"""Layer 9 tests: zoom and motion (punch-ins, slow zooms, pans, shake).

    python3 -m unittest tests.test_layer9 -v        (from the phase-10 folder; ~2 min)

Ground truth: tests/zoom_fixtures.py cuts 8 slots out of large ffmpeg-made textures with ffmpeg's own
zoompan expressions: still, slow zoom in x1.20, punch-in x1.35 (0.2 s, ease out), pan right 30 %,
shake 2.5 %, slow zoom out x0.80, tilt up 20 % (ease in-out), and a x1.40 punch-in at the last cut.
The detector only sees the frames.
"""

import filecmp
import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True

import zoom_fixtures as zf  # noqa: E402
from layers import media  # noqa: E402
from layers import template as tpl  # noqa: E402
from layers import zoom  # noqa: E402

P09 = os.path.join(os.path.dirname(ROOT), "phase-09-layer8-sfx")
TMP = tempfile.mkdtemp(prefix="reelcopier9-test-")
CLI = [sys.executable, os.path.join(ROOT, "reelcopier9.py")]
_cache = {}


def p(*names):
    return os.path.join(TMP, *names)


def reel():
    if "reel" not in _cache:
        _cache["reel"] = zf.make_zoom_reel(p("zoom_reel.mp4"), p("tmp_reel"))
    return _cache["reel"]


def still():
    if "still" not in _cache:
        _cache["still"] = zf.make_still_clip(p("still.mp4"), 3.0)
    return _cache["still"]


def base_template(video):
    return tpl.build(tpl.cuts_from_video(video), fps=str(media.probe(video)["fps"]))


def section():
    if "sec" not in _cache:
        _cache["sec"] = zoom.analyze(reel(), base_template(reel()))
    return _cache["sec"]


def run(*args):
    res = subprocess.run(CLI + list(args), capture_output=True, text=True, cwd=ROOT)
    if res.returncode != 0:
        raise AssertionError(f"{args} failed:\n{res.stdout}\n{res.stderr}")
    return res.stdout


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def match(moves, truth):
    """The detected move matching a true one (same slot, compatible type), or None."""
    want = {"zoom_in": ("zoom_in",), "zoom_out": ("zoom_out",), "punch_in": ("punch_in",), "pan": ("pan",),
            "shake": ("shake",)}[truth["type"]]
    c = [m for m in moves if m["slot"] == truth["slot"] and m["type"] in want
         and bool(m.get("at_cut")) == bool(truth.get("at_cut"))]
    return c[0] if c else None


def check_against_truth(tc, moves, *, time_tol=0.15, pan_tol=0.03, scale_tol=0.04):
    for tr in zf.truth():
        m = match(moves, tr)
        tc.assertIsNotNone(m, f"missed {tr}: got {[(x['slot'], x['type']) for x in moves]}")
        if tr["type"] in ("zoom_in", "zoom_out", "punch_in"):
            tc.assertAlmostEqual(m["scale"], tr["scale"], delta=scale_tol * tr["scale"], msg=(tr, m))
        if tr["type"] == "pan":
            tc.assertAlmostEqual(m["dx"], tr["dx"], delta=pan_tol, msg=(tr, m))
            tc.assertAlmostEqual(m["dy"], tr["dy"], delta=pan_tol, msg=(tr, m))
        if tr["type"] == "shake":
            tc.assertAlmostEqual(m["amplitude"], tr["amplitude"], delta=0.3 * tr["amplitude"], msg=(tr, m))
        if not tr.get("at_cut") and tr["type"] != "shake":
            tc.assertAlmostEqual(m["start"], tr["start"], delta=time_tol, msg=(tr, m))
            tc.assertAlmostEqual(m["end"], tr["end"], delta=time_tol, msg=(tr, m))


# ---------------------------------------------------------------- detection

from phase15_changed import CHANGED as P15_CHANGED  # noqa: E402


class TestDetect(unittest.TestCase):
    def test_every_move_found_with_amount_and_timing(self):
        check_against_truth(self, section()["moves"])

    def test_no_false_moves_and_still_slot(self):
        sec = section()
        self.assertEqual(len(sec["moves"]), len(zf.truth()), zoom.summary_text(sec))
        self.assertEqual(sec["slots"][0]["motion"], "still")
        self.assertEqual(len(sec["slots"]), 8)

    def test_easing_and_origin(self):
        ms = section()["moves"]
        punch = match(ms, {"type": "punch_in", "slot": 3})
        self.assertEqual(punch["easing"], "ease_out")
        self.assertEqual(match(ms, {"type": "zoom_in", "slot": 2})["easing"], "linear")
        for m in ms:   # all digital: copied by default
            self.assertEqual(m["origin"], "edit", m)
            self.assertTrue(m["apply"], m)
            self.assertGreaterEqual(m["confidence"], 0.9)
        self.assertTrue(match(ms, {"type": "punch_in", "slot": 8, "at_cut": True})["at_cut"])

    def test_estimator_pair(self):
        """One frame pair: the texture zoomed x1.08 and shifted 3 px, recovered by the fit."""
        g = zoom.decode_gray(reel())
        a = zoom.Frame(g[0])
        self.assertTrue(a.textured)
        same = zoom.estimate(a, zoom.Frame(g[1]))
        self.assertTrue(same["ok"])
        self.assertAlmostEqual(same["s"], 1.0, delta=0.003)
        # synthesise b(s*x + t) = a(x) from a's own pixels (bilinear)
        lv, s, tx, ty = a.fine, 1.08, 3.0, -2.0
        b = []
        for y in range(zoom.A_H):
            for x in range(zoom.A_W):
                X, Y = (x - lv.cx - tx) / s + lv.cx, (y - lv.cy - ty) / s + lv.cy
                v = zoom._sample(lv, min(max(X, 0), lv.w - 1.01), min(max(Y, 0), lv.h - 1.01))
                b.append(int(round(v)))
        est = zoom.estimate(a, zoom.Frame(bytes(b)))
        self.assertTrue(est["ok"], est)
        self.assertAlmostEqual(est["s"], s, delta=0.005)
        self.assertAlmostEqual(est["tx"], tx, delta=0.3)
        self.assertAlmostEqual(est["ty"], ty, delta=0.3)

    def test_handheld_footage_is_camera_not_copied(self):
        """The real reel's first shot is a handheld selfie: moves are found but marked 'camera'."""
        if not os.path.isfile(zf.REEL):
            self.skipTest("test reel not present")
        clip = p("real_head.mp4")
        subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-i", zf.REEL, "-t", "2.5", "-an",
                        "-c:v", "libx264", "-crf", "16", "-preset", "veryfast", clip], check=True)
        t = base_template(clip)
        sec = zoom.analyze(clip, t)
        self.assertTrue(sec["moves"], "the handheld shot moves")
        for m in sec["moves"]:
            self.assertEqual(m["origin"], "camera", m)
            self.assertFalse(m["apply"], m)
            self.assertTrue(m["label"].startswith("camera: "))

    def test_no_video_stream(self):
        wav = p("tone.wav")
        subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i", "sine=d=1", wav], check=True)
        with self.assertRaises(zoom.ZoomError):
            zoom.analyze(wav, {"template": {"fps": "30/1", "slots": []}})


# ---------------------------------------------------------------- path maths and edits

def _slot(n=60, start=0.0, index=1):
    return {"index": index, "start": start, "end": start + n / 30, "frames": n, "start_frame": int(start * 30)}


class TestPath(unittest.TestCase):
    def sec(self, *moves):
        return {"moves": [dict(m, apply=True) for m in moves]}

    def test_view_stays_inside_the_clip(self):
        s = _slot()
        cases = [{"type": "zoom_in", "slot": 1, "start": 0, "end": 2, "scale": 1.3, "easing": "linear"},
                 {"type": "zoom_out", "slot": 1, "start": 0, "end": 2, "scale": 0.7, "easing": "ease_in"},
                 {"type": "pan", "slot": 1, "start": 0, "end": 2, "dx": -0.4, "dy": 0.2, "easing": "ease_in_out"},
                 {"type": "shake", "slot": 1, "start": 0.5, "end": 1.5, "amplitude": 0.04}]
        for c in cases + [None]:
            ms = [c] if c else cases   # each alone, then all together
            pth = zoom.render_path(self.sec(*ms), s, 30)
            for k in range(s["frames"]):
                z = pth["zoom"][k]
                self.assertGreaterEqual(z, 1.0 - 1e-9)
                for c_ in (pth["cx"][k], pth["cy"][k]):
                    self.assertLessEqual(abs(c_), (1 - 1 / z) / 2 + 1e-9, (c, k))

    def test_zoom_ratio_and_pan_travel_kept(self):
        s = _slot()
        pth = zoom.render_path(self.sec({"type": "zoom_in", "slot": 1, "start": 0, "end": 2, "scale": 1.25}), s, 30)
        self.assertAlmostEqual(pth["zoom"][-1] / pth["zoom"][0], 1.25, places=3)
        pth = zoom.render_path(self.sec({"type": "pan", "slot": 1, "start": 0, "end": 2, "dx": 0.3, "dy": 0}), s, 30)
        # travel in units of the shown frame = (cx_end - cx_start) * zoom
        self.assertAlmostEqual((pth["cx"][-1] - pth["cx"][0]) * pth["zoom"][0], 0.3, places=3)

    def test_punch_at_cut_is_a_fixed_zoom(self):
        pth = zoom.render_path(self.sec({"type": "punch_in", "slot": 1, "start": 0, "end": 0, "scale": 1.4, "at_cut": True}),
                               _slot(), 30)
        self.assertTrue(all(abs(z - 1.4) < 1e-9 for z in pth["zoom"]))

    def test_still_slot_untouched(self):
        self.assertIsNone(zoom.render_path({"moves": []}, _slot(), 30))
        skipped = {"moves": [{"type": "zoom_in", "slot": 1, "start": 0, "end": 1, "scale": 1.2, "apply": False}]}
        self.assertIsNone(zoom.render_path(skipped, _slot(), 30))

    def test_easing(self):
        self.assertEqual(zoom._easing_of([zoom.ease(i / 20, "ease_out") for i in range(21)])[0], "ease_out")
        self.assertEqual(zoom._easing_of([i / 20 for i in range(21)])[0], "linear")
        self.assertEqual(zoom._easing_of([zoom.ease(i / 20, "ease_in_out") for i in range(21)])[0], "ease_in_out")

    def test_edits_validated(self):
        t = {"template": {"fps": "30/1", "slots": [_slot(), _slot(30, 2.0, 2)]}}
        sec = {"slots": [{"index": 1}, {"index": 2}], "moves": []}
        zoom.set_moves(sec, [{"type": "pan", "slot": 2, "dx": 0.1}, {"id": 7, "type": "zoom_in", "slot": 1, "scale": 1.1}], t)
        self.assertEqual([m["id"] for m in sec["moves"]], [7, 8])
        self.assertEqual(sec["moves"][1]["start"], 2.0)
        self.assertIn("pan right", sec["moves"][1]["label"])
        for bad in ({"type": "spin", "slot": 1}, {"type": "pan", "slot": 9}, {"type": "zoom_in", "slot": 1, "scale": 0.5},
                    {"type": "pan", "slot": 1, "dx": "x"}, {"type": "shake", "slot": 1, "amplitude": 2},
                    {"type": "zoom_in", "slot": 1, "start": 1.5, "end": 0.5}, {"type": "pan", "slot": 1, "start": 3.0},
                    {"type": "pan", "slot": 1, "easing": "bounce"}, "nope"):
            with self.assertRaises(ValueError, msg=bad):
                zoom.set_moves(sec, [bad], t)


# ---------------------------------------------------------------- CLI and render

class TestCLI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tj, cls.fj = p("tpl.json"), p("filled.json")
        run("template", reel(), "-o", cls.tj)
        shutil.copy(cls.tj, cls.fj)
        for s in load(cls.tj)["template"]["slots"]:
            run("fill", cls.fj, str(s["index"]), still())
        cls.out = p("render.mp4")
        cls.stdout = run("render", cls.fj, "-o", cls.out, "--no-labels", "--no-cover-pick")

    def test_template_has_zoom_section(self):
        t = load(self.tj)
        self.assertEqual(len(t["zoom"]["moves"]), len(zf.truth()))
        for key in ("template", "hook", "loop", "sfx", "zoom"):
            self.assertIn(key, t)

    def test_render_copies_the_moves(self):
        info = load(p("render_result.json"))
        self.assertEqual({x["slot"] for x in info["zoom_placed"]}, {2, 3, 4, 5, 6, 7, 8})
        self.assertEqual(media.probe(self.out)["width"], zf.W)
        # detect again on my render (cuts from the template): the same moves, same amounts and times
        t = load(self.tj)
        t.pop("zoom")
        again = zoom.analyze(self.out, t)
        inside = [m for m in again["moves"] if not m.get("at_cut")]
        truth = [tr for tr in zf.truth() if not tr.get("at_cut")]
        self.assertEqual(len(inside), len(truth), zoom.summary_text(again))
        for tr in truth:
            m = match(inside, tr)
            self.assertIsNotNone(m, tr)
            if "scale" in tr:
                self.assertAlmostEqual(m["scale"], tr["scale"], delta=0.04 * tr["scale"])
            if tr["type"] == "pan":
                self.assertAlmostEqual(m["dx"], tr["dx"], delta=0.04)
                self.assertAlmostEqual(m["dy"], tr["dy"], delta=0.04)
            if tr["type"] == "shake":
                self.assertAlmostEqual(m["amplitude"], tr["amplitude"], delta=0.4 * tr["amplitude"])
        # slot 8 (punch-in at the cut) is my clip x1.40 throughout
        g = zoom.decode_gray(self.out)
        clip = zoom.decode_gray(still())
        est = zoom.estimate(zoom.Frame(clip[0]), zoom.Frame(g[13 * 30 + 5]), (1.4, 0, 0))
        self.assertTrue(est["ok"], est)
        self.assertAlmostEqual(est["s"], 1.40, delta=0.03)
        # slot 1 is untouched
        est = zoom.estimate(zoom.Frame(clip[0]), zoom.Frame(g[10]))
        self.assertAlmostEqual(est["s"], 1.0, delta=0.01)

    def test_no_zoom_and_layer_off(self):
        run("render", self.fj, "-o", p("plain.mp4"), "--no-labels", "--no-cover-pick", "--no-zoom")
        self.assertEqual(load(p("plain_result.json"))["zoom_placed"], [])
        off = p("off.json")
        shutil.copy(self.fj, off)
        run("zoom-off", off)
        run("render", off, "-o", p("off.mp4"), "--no-labels", "--no-cover-pick")
        self.assertEqual(load(p("off_result.json"))["zoom_placed"], [])
        t = load(self.tj)
        t.pop("zoom")
        again = zoom.analyze(p("off.mp4"), t)
        self.assertEqual(again["moves"], [], zoom.summary_text(again))

    def test_edit_commands(self):
        e = p("edit.json")
        shutil.copy(self.fj, e)
        run("zoom-set", e, "1", "--scale", "1.5", "--easing", "ease_in")
        run("zoom-set", e, "3", "--skip")
        run("zoom-remove", e, "4")
        out = run("zoom-add", e, "--slot", "1", "--type", "punch_in", "--start", "0.5", "--end", "0.7", "--scale", "1.3")
        self.assertIn("added M", out)
        sec = load(e)["zoom"]
        m1 = zoom.find_move(sec, 1)
        self.assertEqual((m1["scale"], m1["easing"], m1["source"]), (1.5, "ease_in", "edited"))
        self.assertFalse(zoom.find_move(sec, 3)["apply"])
        with self.assertRaises(ValueError):
            zoom.find_move(sec, 4)
        self.assertTrue(any(m["slot"] == 1 and m["type"] == "punch_in" for m in sec["moves"]))
        res = subprocess.run(CLI + ["zoom-set", e, "1", "--scale", "0.5"], capture_output=True, text=True, cwd=ROOT)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("out of range", res.stderr)
        self.assertIn("M1", run("show", e))

    def test_zoom_command_and_snapshot(self):
        js = p("zoom.json")
        out = run("zoom", reel(), "-o", js)
        self.assertIn("punch-in x1.4", out)
        self.assertEqual(len(load(js)["zoom"]["moves"]), len(zf.truth()))
        snap = p("snap.html")
        run("snapshot", self.tj, snap)
        with open(snap, encoding="utf-8") as f:
            html = f.read()
        self.assertIn('id="zoomPanel"', html)
        self.assertIn('"zoom": {', html.replace('"zoom":{', '"zoom": {'))

    def test_pass_through(self):
        self.assertIn("sounds in", run("sfx-library"))


# ---------------------------------------------------------------- page + server

def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TestPage(unittest.TestCase):
    def test_page_script_parses(self):
        with open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8") as f:
            html = f.read()
        for needle in ('id="zoomOn"', 'id="zoomPanel"', "Layer 9", "zoomBody()", "function zPath"):
            self.assertIn(needle, html)
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed (syntax check only)")
        scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
        js = p("page.js")
        with open(js, "w", encoding="utf-8") as f:
            f.write(max(scripts, key=len))
        res = subprocess.run([node, "--check", js], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_page_path_matches_python(self):
        """The page's live preview (zPath in JS) gives the same path as layers/zoom.py render_path."""
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        with open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8") as f:
            html = f.read()
        a = html.index("function zEase")
        b = html.index("function zLabel")
        moves = [{"id": 1, "type": "zoom_in", "slot": 1, "start": 0.2, "end": 1.5, "scale": 1.3, "easing": "ease_out", "apply": True},
                 {"id": 2, "type": "pan", "slot": 1, "start": 0.0, "end": 2.0, "dx": -0.2, "dy": 0.1, "easing": "linear", "apply": True},
                 {"id": 3, "type": "shake", "slot": 1, "start": 0.5, "end": 1.0, "amplitude": 0.03, "apply": True}]
        s = _slot()
        js = (f"const fpsNum = () => 30; let ZM = {json.dumps(moves)};\n" + html[a:b] +
              f"\nconsole.log(JSON.stringify(zPath({json.dumps(s)})));")
        path = p("zpath.js")
        with open(path, "w") as f:
            f.write(js)
        res = subprocess.run([node, path], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        got = json.loads(res.stdout)
        want = zoom.render_path({"moves": moves}, s, 30)
        for key in ("zoom", "cx", "cy"):
            for x, y in zip(got[key], want[key]):
                self.assertAlmostEqual(x, y, places=6)


class TestServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import reelcopier1b as rc
        import reelcopier9 as l9
        cls.rc = rc
        cls.saved = (dict(rc.SOURCES), rc.CACHE, rc.RENDERS, rc.TEMPLATES)
        base = p("server")
        os.makedirs(os.path.join(base, "reels"), exist_ok=True)
        shutil.copy(reel(), os.path.join(base, "reels", "zoom.mp4"))
        shutil.copy(still(), os.path.join(base, "reels", "still.mp4"))
        cls.httpd = l9.make_server(_free_port())
        rc.SOURCES.update(test=os.path.join(base, "none"), reel=os.path.join(base, "reels"),
                          clip=os.path.join(base, "reels"), brand=os.path.join(base, "brand"),
                          render=os.path.join(base, "renders"), voice=os.path.join(base, "voice"),
                          sfx=os.path.join(base, "sfx"))
        rc.CACHE, rc.RENDERS, rc.TEMPLATES = (os.path.join(base, n) for n in ("cache", "renders", "templates"))
        cls.url = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.rc.SOURCES.clear()
        cls.rc.SOURCES.update(cls.saved[0])
        cls.rc.CACHE, cls.rc.RENDERS, cls.rc.TEMPLATES = cls.saved[1:]

    def get(self, path):
        with urllib.request.urlopen(self.url + path, timeout=300) as r:
            return r.read()

    def post(self, path, body):
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_page_template_render(self):
        page = self.get("/").decode()
        self.assertIn('id="zoomOn"', page)
        t = json.loads(self.get("/api/template?src=reel&name=zoom.mp4"))
        self.assertEqual(len(t["zoom"]["moves"]), len(zf.truth()))
        ref = {"src": "reel", "name": "zoom.mp4"}
        fills = {"2": {"name": "still.mp4", "in": 0}, "4": {"name": "still.mp4", "in": 0}}
        moves = [m for m in t["zoom"]["moves"] if m["slot"] != 4]          # remove the pan
        for m in moves:
            if m["slot"] == 2:
                m["scale"] = 1.5                                          # and make the zoom bigger
        st, out = self.post("/api/render", {"reference": ref, "fills": fills, "loop": {"mode": "end"},
                                            "cover": {"enabled": False}, "zoom": {"enabled": True, "moves": moves}})
        self.assertEqual(st, 200, out)
        self.assertEqual([x["slot"] for x in out["zoom_placed"]], [2])
        self.assertAlmostEqual(out["zoom_placed"][0]["max_zoom"], 1.5, delta=0.01)
        saved = load(os.path.splitext(out["path"])[0] + ".template.json")
        self.assertEqual(zoom.find_move(saved["zoom"], 1)["scale"], 1.5)
        # layer off: nothing applied
        st, out = self.post("/api/render", {"reference": ref, "fills": fills, "loop": {"mode": "end"},
                                            "cover": {"enabled": False}, "zoom": {"enabled": False}})
        self.assertEqual(st, 200, out)
        self.assertEqual(out["zoom_placed"], [])
        # bad edits are 400s
        for bad in ([{"type": "spin", "slot": 1}], [{"type": "pan", "slot": 99}], "nope",
                    [{"type": "zoom_in", "slot": 2, "scale": 9}]):
            st, out = self.post("/api/render", {"reference": ref, "fills": fills, "zoom": {"moves": bad}})
            self.assertEqual(st, 400, (bad, out))


# ---------------------------------------------------------------- earlier layers untouched

class TestVendored(unittest.TestCase):
    def test_identical_to_phase_09(self):
        if not os.path.isdir(P09):
            self.skipTest("phase-09 folder not present")
        names = [f"reelcopier{n}.py" for n in ("1b", "2", "3", "4", "5", "6", "7", "8")]
        names += [os.path.join("layers", f) for f in os.listdir(os.path.join(P09, "layers")) if f.endswith(".py")]
        names += [os.path.join("tests", f) for f in os.listdir(os.path.join(P09, "tests")) if f.endswith(".py")]
        names += [os.path.join("web", "carousel.html")]
        names += [os.path.join("sfx_library", f) for f in os.listdir(os.path.join(P09, "sfx_library"))]
        for n in [x for x in names if x not in P15_CHANGED]:   # (phase 15 changed these on purpose)
            self.assertTrue(filecmp.cmp(os.path.join(ROOT, n), os.path.join(P09, n), shallow=False), n)


if __name__ == "__main__":
    unittest.main()
