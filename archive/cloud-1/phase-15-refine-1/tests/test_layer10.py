"""Layer 10 tests: layouts (split screens, picture-in-picture, a clip over a clip).

    python3 -m unittest tests.test_layer10 -v        (from the phase-11 folder; ~2 min)

Ground truth: tests/layout_fixtures.py composites 8 slots with ffmpeg from moving textures: full screen,
a stacked split, the same split where only the top panel cuts, a side-by-side split with a 12 px white
border, a picture-in-picture, a 16:9 clip over a blurred copy of itself, a 16:9 clip letterboxed on
black, and full screen again. The detector only sees the frames.
"""

import filecmp
import json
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

import layout_fixtures as lf  # noqa: E402
import zoom_fixtures as zf  # noqa: E402
from layers import layout  # noqa: E402
from layers import media  # noqa: E402
from layers import template as tpl  # noqa: E402

P10 = os.path.join(os.path.dirname(ROOT), "phase-10-layer9-zoom")
TMP = tempfile.mkdtemp(prefix="reelcopier10-test-")
CLI = [sys.executable, os.path.join(ROOT, "reelcopier10.py")]
_cache = {}


def p(*names):
    return os.path.join(TMP, *names)


def reel():
    if "reel" not in _cache:
        _cache["reel"] = lf.make_layout_reel(p("layout_reel.mp4"), p("tmp_reel"))
    return _cache["reel"]


def clip(k):
    key = f"clip{k}"
    if key not in _cache:
        # my main clips drift diagonally; my extra-panel clips (k >= 10) pan mostly sideways
        speed = (10 + (9 * k) % 50, 10 + (13 * k) % 45) if k < 10 else (60 - 3 * (k - 10), 6)
        _cache[key] = lf.make_clip(p(f"clip{k}.mp4"), 20 + k, 3.0, speed=speed)
    return _cache[key]


def base_template(video):
    return tpl.build(tpl.cuts_from_video(video), fps=str(media.probe(video)["fps"]))


def section():
    if "sec" not in _cache:
        _cache["sec"] = layout.analyze(reel(), base_template(reel()))
    return _cache["sec"]


def at(sec, t):
    """The detected slot layout at time t."""
    return next(s for s in sec["slots"] if s["start"] <= t < s["end"])


def run(*args):
    res = subprocess.run(CLI + list(args), capture_output=True, text=True, cwd=ROOT)
    if res.returncode != 0:
        raise AssertionError(f"{args} failed:\n{res.stdout}\n{res.stderr}")
    return res.stdout


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


from phase15_changed import CHANGED as P15_CHANGED  # noqa: E402


class Close:
    def rects_close(self, got, want, tol=0.012):
        self.assertEqual(len(got), len(want), (got, want))
        for g, w in zip(got, want):
            for a, b in zip(g, w):
                self.assertAlmostEqual(a, b, delta=tol, msg=f"{got} vs {want}")

    def matches_truth(self, sec, truth_slots, skip=()):
        for s in truth_slots:
            if s["slot"] in skip:
                continue
            got = at(sec, (s["start"] + s["end"]) / 2)
            with self.subTest(slot=s["slot"], type=s["type"]):
                self.assertEqual(got["type"], s["type"], got.get("evidence"))
                if s["type"] == "full":
                    continue
                self.rects_close([q["rect"] for q in got["panels"]], s["rects"])
                if s.get("orientation"):
                    self.assertEqual(got["orientation"], s["orientation"])
                if s.get("background"):
                    self.assertEqual(got["background"]["kind"], s["background"])


# ---------------------------------------------------------------- detection

class TestDetect(unittest.TestCase, Close):
    def test_every_layout_found_with_its_boxes(self):
        sec = section()
        self.matches_truth(sec, lf.truth())
        self.assertEqual(sec["counts"], {"full": 2, "split": 3, "pip": 1, "clip_over_clip": 2})

    def test_border_background_and_colour(self):
        sec = section()
        s4 = at(sec, 6.0)
        self.assertAlmostEqual(s4["border"]["size"], lf.BORDER / lf.W, delta=0.004)
        self.assertEqual(s4["border"]["px"], lf.BORDER)
        self.assertGreater(min(int(s4["border"]["color"][i:i + 2], 16) for i in (1, 3, 5)), 235)
        s7 = at(sec, 12.0)
        self.assertEqual(s7["background"]["kind"], "color")
        self.assertLess(max(int(s7["background"]["color"][i:i + 2], 16) for i in (1, 3, 5)), 20)
        pip = at(sec, 8.0)
        self.assertEqual([q["role"] for q in pip["panels"]], ["background", "overlay"])
        self.assertEqual(pip["panels"][1]["px"], [200, 40, 128, 228])
        self.assertEqual(pip["visible"], [7.0, 9.0])

    def test_only_the_top_panel_cuts(self):
        s3 = at(section(), 4.0)
        self.assertEqual(s3["changes_at_start"], [1])
        self.assertEqual(s3["continues_from_previous"], [2])

    def test_full_screen_slots_are_full(self):
        for t in (0.7, 13.0):
            s = at(section(), t)
            self.assertEqual(s["type"], "full")
            self.assertFalse(s["apply"])

    def test_one_camera_horizon_is_not_a_split(self):
        """A sharp, fixed horizontal edge in one picture that pans sideways (a flat horizon) is full screen."""
        a = zf.texture(p("hz_a.png"), 3, 1400, 400)
        b = zf.texture(p("hz_b.png"), 7, 1400, 400)
        out = p("horizon.mp4")
        subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-loop", "1", "-i", a, "-loop", "1",
                        "-i", b, "-filter_complex", "[0:v][1:v]vstack,crop=360:640:x='40+120*t':y=80,setsar=1,format=yuv420p",
                        "-t", "2", "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", out],
                       check=True, capture_output=True)
        sec = layout.analyze(out, base_template(out))
        self.assertEqual([s["type"] for s in sec["slots"]], ["full"])
        why = [r["why"] for r in sec["slots"][0]["evidence"].get("rejected", [])]
        self.assertTrue(any("together" in w for w in why), sec["slots"][0]["evidence"])

    def test_real_reel_has_no_layouts(self):
        reel_ = zf.REEL
        if not os.path.isfile(reel_):
            self.skipTest("test_reels/Story_RiversAndRoads.mp4 not present")
        sec = layout.analyze(reel_, base_template(reel_))
        self.assertEqual(sec["counts"]["full"], len(sec["slots"]), layout.summary_text(sec))

    def test_no_video_stream(self):
        wav = p("tone.wav")
        subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i", "sine=d=1", wav],
                       check=True, capture_output=True)
        with self.assertRaises(Exception):
            layout.analyze(wav, {"template": {"fps": "30", "slots": []}})


# ---------------------------------------------------------------- edits

class TestEdits(unittest.TestCase):
    def setUp(self):
        self.t = base_template(reel())

    def test_presets(self):
        s = layout.preset("split", panels=3, orientation="stacked", border=0.01, color="#ffffff")
        self.assertEqual(len(s["panels"]), 3)
        self.assertAlmostEqual(sum(q["rect"][3] for q in s["panels"]) + 2 * 0.01, 1.0, places=6)
        g = layout.preset("split", panels=4, orientation="grid")
        self.assertEqual([q["rect"][:2] for q in g["panels"]], [[0, 0], [0.5, 0], [0, 0.5], [0.5, 0.5]])
        self.assertEqual([q["role"] for q in layout.preset("pip")["panels"]], ["background", "overlay"])
        self.assertEqual(len(layout.preset("clip_over_clip", background="clip")["panels"]), 2)

    def test_validation(self):
        good = dict(layout.preset("pip"), slot=2)
        layout.clean_slot(good, self.t)
        bad = [dict(good, type="mosaic"), dict(good, slot=99), dict(good, panels=[]),
               dict(good, panels=[{"id": 1, "role": "panel", "rect": [0.5, 0.5, 0.8, 0.2]}]),
               dict(good, panels=[{"id": 1, "role": "hero", "rect": [0, 0, 1, 1]}]),
               dict(good, panels=[{"id": 1, "role": "background", "rect": [0, 0, 1, 1]}]),     # pip without overlay
               dict(good, background={"kind": "plaid"}), dict(good, border={"size": 0.5}),
               dict(layout.preset("split"), slot=2, orientation="diagonal"),
               dict(good, background={"kind": "color", "color": "red"})]
        for b in bad:
            with self.subTest(b=b):
                with self.assertRaises(ValueError):
                    layout.clean_slot(b, self.t)

    def test_set_slots_and_summary(self):
        sec = {"enabled": True, "slots": [dict(layout.preset("full"), slot=k, start=0, end=1, source="detected")
                                          for k in range(1, 9)]}
        layout.refresh(sec)
        self.assertIn("every slot is full screen", sec["summary"])
        layout.set_slots(sec, [dict(layout.preset("split", orientation="side_by_side"), slot=3)], self.t)
        self.assertEqual(sec["counts"]["split"], 1)
        self.assertEqual(layout.find_slot(sec, 3)["panels"][1]["px"], [180, 0, 180, 640])
        self.assertTrue(layout.find_slot(sec, 3)["apply"])


# ---------------------------------------------------------------- CLI + render

class TestCLI(unittest.TestCase, Close):
    @classmethod
    def setUpClass(cls):
        cls.tj = p("tpl.json")
        run("template", reel(), "-o", cls.tj)
        run("zoom-off", cls.tj)                 # the fixture's pans are not the point here
        for k in range(1, 9):
            run("fill", cls.tj, str(k), clip(k))
        for k in (2, 3, 4, 5):
            run("layout-fill", cls.tj, str(k), "2", clip(10 + k))

    def test_template_has_layout_section(self):
        t = load(self.tj)
        self.assertEqual(t["layout"]["counts"]["split"], 3)
        self.assertIn("zoom", t)        # earlier layers still there
        out = run("show", self.tj)
        self.assertIn("picture-in-picture", out)
        self.assertIn("only P1 cuts here", out)

    def test_render_copies_the_layouts(self):
        # phase 15: a single clip in a box (slot 6 over its blurred copy, slot 7 over a colour) is not copied
        # by default (your clip renders full frame); choosing it copies it like the other layouts
        tj = p("copy_all.json")
        shutil.copy(self.tj, tj)
        slots = {s["slot"]: s for s in load(tj)["layout"]["slots"]}
        self.assertEqual([k for k in (2, 3, 4, 5, 6, 7) if slots[k]["apply"]], [2, 3, 4, 5])
        run("layout-set", tj, "6", "--copy")
        run("layout-set", tj, "7", "--copy")
        out = p("render.mp4")
        log = run("render", tj, "-o", out)
        self.assertIn("composited 6 slot(s)", log)
        info = load(p("render_result.json"))
        self.assertEqual(sorted(x["slot"] for x in info["layout_placed"]), [2, 3, 4, 5, 6, 7])
        self.assertEqual(media.probe(out)["width"], 360)
        # detect again on my render: the same layouts in the same places (slot 6's blurred copy of a
        # different, slower clip may read as a plain colour, so only its box is checked)
        sec = layout.analyze(out, base_template(out))
        self.matches_truth(sec, lf.truth(), skip=(6,))
        s6 = at(sec, 10.0)
        self.assertEqual(s6["type"], "clip_over_clip")
        self.assertIn(round(lf.WIDE_Y / lf.H, 2), [round(y, 2) for y in s6["evidence"]["h_lines"]])

    def test_no_layout_and_layer_off(self):
        out = p("plain.mp4")
        log = run("render", self.tj, "-o", out, "--no-layout")
        self.assertIn("composited 0 slot(s)", log)
        sec = layout.analyze(out, base_template(out))
        self.assertEqual(sec["counts"]["full"], len(sec["slots"]))
        tj = p("off.json")
        shutil.copy(self.tj, tj)
        run("layout-off", tj)
        self.assertFalse(load(tj)["layout"]["enabled"])
        self.assertIn("composited 0 slot(s)", run("render", tj, "-o", p("off.mp4")))

    def test_edit_commands(self):
        tj = p("edit.json")
        shutil.copy(self.tj, tj)
        run("layout-set", tj, "5", "--skip")
        self.assertFalse(next(s for s in load(tj)["layout"]["slots"] if s["slot"] == 5)["apply"])
        run("layout-set", tj, "1", "--type", "split", "--panels", "3", "--orientation", "side_by_side",
            "--border", "0.02", "--color", "#ff8800")
        s1 = next(s for s in load(tj)["layout"]["slots"] if s["slot"] == 1)
        self.assertEqual((s1["type"], len(s1["panels"]), s1["border"]["color"]), ("split", 3, "#ff8800"))
        run("layout-set", tj, "8", "--type", "pip", "--rect", "0.05,0.7,0.3,0.25")
        s8 = next(s for s in load(tj)["layout"]["slots"] if s["slot"] == 8)
        self.assertEqual(s8["panels"][1]["px"], [18, 448, 108, 160])
        run("layout-clear", tj, "2", "2")
        self.assertIsNone(next(s for s in load(tj)["layout"]["slots"] if s["slot"] == 2)["panels"][1]["fill"])
        for bad in (["layout-fill", tj, "2", "1", clip(1)], ["layout-fill", tj, "2", "7", clip(1)],
                    ["layout-set", tj, "2", "--type", "pip", "--rect", "0.9,0.9,0.5,0.5"], ["layout-set", tj, "42", "--skip"]):
            res = subprocess.run(CLI + bad, capture_output=True, text=True, cwd=ROOT)
            self.assertNotEqual(res.returncode, 0, bad)

    def test_layouts_command_and_snapshot(self):
        out = run("layouts", reel(), "--json", "-o", p("layouts.json"))
        self.assertEqual(json.loads(out)["layout"]["counts"]["pip"], 1)
        html = p("snap.html")
        run("snapshot", self.tj, html)
        with open(html, encoding="utf-8") as f:
            page = f.read()
        self.assertIn('"layout"', page)
        self.assertIn("Layer 10", page)

    def test_pass_through(self):
        self.assertIn("zoom", run("zoom", self.tj))


# ---------------------------------------------------------------- page + server

class TestPage(unittest.TestCase):
    def test_page_script_parses(self):
        with open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8") as f:
            html = f.read()
        for needle in ('id="layoutOn"', 'id="layoutPanel"', "Layer 10", "layoutBody()", "function updateLayout",
                       'id="zoomOn"', "function zPath"):
            self.assertIn(needle, html)
        self.assertEqual(html.count("layout: layoutBody()"), 2)     # render + save template
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed (syntax check only)")
        js = p("page.js")
        with open(js, "w", encoding="utf-8") as f:
            f.write(max(re.findall(r"<script>(.*?)</script>", html, re.S), key=len))
        res = subprocess.run([node, "--check", js], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TestServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import reelcopier1b as rc
        import reelcopier10 as l10
        cls.rc = rc
        cls.saved = (dict(rc.SOURCES), rc.CACHE, rc.RENDERS, rc.TEMPLATES)
        base = p("server")
        os.makedirs(os.path.join(base, "reels"), exist_ok=True)
        shutil.copy(reel(), os.path.join(base, "reels", "layouts.mp4"))
        for k in (1, 12):
            shutil.copy(clip(k), os.path.join(base, "reels", f"clip{k}.mp4"))
        cls.httpd = l10.make_server(_free_port())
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
        self.assertIn('id="layoutOn"', self.get("/").decode())
        t = json.loads(self.get("/api/template?src=reel&name=layouts.mp4"))
        self.assertEqual(t["layout"]["counts"]["pip"], 1)
        slots = t["layout"]["slots"]
        for s in slots:
            if s["slot"] == 5:                       # the pip: my clip in P2
                s["panels"][1]["fill"] = {"name": "clip12.mp4", "in": 0.2}
            if s["slot"] == 4:                       # the side-by-side split: not copied
                s["apply"] = False
        body = {"reference": {"src": "reel", "name": "layouts.mp4"}, "fills": {"5": {"name": "clip1.mp4", "in": 0}},
                "end_card": {"enabled": False}, "zoom": {"enabled": False}, "layout": {"enabled": True, "slots": slots}}
        code, res = self.post("/api/render", body)
        self.assertEqual(code, 200, res)
        self.assertEqual([(x["slot"], x["filled"]) for x in res["layout_placed"]], [(5, [1, 2])])
        saved = load(os.path.splitext(res["path"])[0] + ".template.json")
        self.assertFalse(next(s for s in saved["layout"]["slots"] if s["slot"] == 4)["apply"])
        # layer off: nothing composited
        code, res = self.post("/api/render", dict(body, layout={"enabled": False}))
        self.assertEqual((code, res["layout_placed"]), (200, []))
        # bad edits: 400
        bad = json.loads(json.dumps(slots))
        bad[4]["panels"][1]["rect"] = [0.9, 0.9, 0.5, 0.5]
        self.assertEqual(self.post("/api/render", dict(body, layout={"enabled": True, "slots": bad}))[0], 400)
        bad = json.loads(json.dumps(slots))
        bad[4]["panels"][1]["fill"] = {"name": "missing.mp4"}
        self.assertEqual(self.post("/api/render", dict(body, layout={"enabled": True, "slots": bad}))[0], 400)


# ---------------------------------------------------------------- earlier layers untouched

class TestVendored(unittest.TestCase):
    def test_identical_to_phase_10(self):
        if not os.path.isdir(P10):
            self.skipTest("phase-10 folder not present")
        names = [f"reelcopier{n}.py" for n in ("1b", "2", "3", "4", "5", "6", "7", "8", "9")]
        names += [os.path.join("layers", f) for f in os.listdir(os.path.join(P10, "layers")) if f.endswith(".py")]
        names += [os.path.join("tests", f) for f in os.listdir(os.path.join(P10, "tests")) if f.endswith(".py")]
        names += [os.path.join("web", "carousel.html")]
        names += [os.path.join("sfx_library", f) for f in os.listdir(os.path.join(P10, "sfx_library"))]
        for n in [x for x in names if x not in P15_CHANGED]:   # (phase 15 changed these on purpose)
            self.assertTrue(filecmp.cmp(os.path.join(ROOT, n), os.path.join(P10, n), shallow=False), n)


if __name__ == "__main__":
    unittest.main()
