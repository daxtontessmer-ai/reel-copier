"""Layer 11 tests: transitions (cut, crossfade, dip, flash, whip, zoom, glitch).

    python3 -m unittest tests.test_layer11 -v        (from the phase-12 folder; ~3 min)

Ground truth: tests/transition_fixtures.py joins 8 moving textured shots with 7 known transitions (a hard
cut, a crossfade, a whip, a zoom, a white flash, a glitch and a dip to black), made with different ffmpeg
filters than the renderer uses. The detector only sees the frames.
"""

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

import transition_fixtures as tf  # noqa: E402
from layers import media  # noqa: E402
from layers import template as tpl  # noqa: E402
from layers import transition as tr  # noqa: E402

REAL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")
TMP = tempfile.mkdtemp(prefix="reelcopier11-test-")
CLI = [sys.executable, os.path.join(ROOT, "reelcopier11.py")]
_cache = {}
FRAME_TOL = 2           # boundary within 2 frames (0.07 s) of the truth
DUR_TOL = 4             # transition length within 4 frames


def p(*names):
    return os.path.join(TMP, *names)


def reel():
    if "reel" not in _cache:
        _cache["reel"] = tf.make_transition_reel(p("transition_reel.mp4"), p("tmp_reel"))
    return _cache["reel"]


def scan():
    if "scan" not in _cache:
        _cache["scan"] = tr.scan(reel())
    return _cache["scan"]


def clip(k):
    key = f"clip{k}"
    if key not in _cache:
        _cache[key] = tf.make_clip(p(f"clip{k}.mp4"), 20 + k, 2.6, speed=(15 + 7 * k, 10 + 5 * k))
    return _cache[key]


def run(*args):
    res = subprocess.run(CLI + list(args), capture_output=True, text=True, cwd=ROOT)
    if res.returncode != 0:
        raise AssertionError(f"{args} failed:\n{res.stdout}\n{res.stderr}")
    return res.stdout


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def filled_template():
    """The fixture's template (Layers 1b-11), layouts and zoom off, every slot filled with my clips."""
    if "tpl" not in _cache:
        tj = p("tpl.json")
        run("template", reel(), "-o", tj)
        run("layout-off", tj)
        run("zoom-off", tj)
        for k in range(1, 9):
            run("fill", tj, str(k), clip(k), *(["--in", "0.4"] if k > 1 else []))
        _cache["tpl"] = tj
    return _cache["tpl"]


def frames_of(video):
    out = subprocess.run([media.find_tool("ffprobe"), "-v", "error", "-count_frames", "-select_streams", "v:0",
                          "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", video],
                         capture_output=True, text=True, check=True).stdout
    return int(out.strip())


class TestDetect(unittest.TestCase):
    def test_every_transition_found(self):
        groups = scan()["groups"]
        for t in tf.truth():
            g = min(groups, key=lambda g: abs(g["frame"] - t["frame"]))
            with self.subTest(t["type"]):
                self.assertLessEqual(abs(g["frame"] - t["frame"]), FRAME_TOL, (g, t))
                self.assertEqual(g["type"], t["type"], g)
                if t["type"] != "cut":
                    n = g["hi"] - g["lo"] + 1
                    self.assertLessEqual(abs(n - (t["pre"] + t["post"])), DUR_TOL, (g, t))
                if t.get("direction"):
                    self.assertEqual(g["direction"], t["direction"])
                if t.get("color"):
                    self.assertEqual(g["color"], t["color"])
        self.assertEqual(len(groups), len(tf.truth()), [(g["frame"], g["type"]) for g in groups])

    def test_layer1_cuts_fixed(self):
        sc = scan()
        fixed = [c["frame"] for c in tr.cuts_json(sc)["timing"]["cuts"]]
        self.assertEqual(len(fixed), len(tf.boundaries()))
        for f, t in zip(fixed, tf.boundaries()):
            self.assertLessEqual(abs(f - t), FRAME_TOL)
        # Layer 1 alone misses the crossfade and splits the flash and dip in two
        self.assertNotEqual(len(sc["layer1_cuts"]), len(tf.boundaries()))
        clips = tr.cuts_json(sc)["timing"]["clips"]
        self.assertEqual(clips[-1]["end_frame"], tf.total_frames() - 1)

    def test_camera_pan_is_not_a_transition(self):
        v = tf.make_clip(p("pan.mp4"), 5, 3.0, speed=(160, 40))
        sc = tr.scan(v)
        self.assertEqual([g for g in sc["groups"] if g["type"] != "cut"], [])

    def test_real_reel_all_hard_cuts(self):
        if not os.path.isfile(REAL):
            self.skipTest("test_reels/Story_RiversAndRoads.mp4 not present")
        sc = tr.scan(REAL)
        self.assertEqual([g["type"] for g in sc["groups"]], ["cut"] * 10)
        self.assertEqual([g["frame"] for g in sc["groups"]], sc["layer1_cuts"])   # Layer 1's slots unchanged


class TestEdits(unittest.TestCase):
    def sec(self):
        t = tpl.build(tr.cuts_json(scan()), fps="30/1")
        return tr.analyze(reel(), t, scan())

    def test_section(self):
        sec = self.sec()
        self.assertEqual([b["type"] for b in sec["boundaries"]], [t["type"] for t in tf.truth()])
        self.assertEqual(sec["counts"]["cut"], 1)
        self.assertEqual(sec["hidden"], [])
        self.assertTrue(sec["layer1"]["merged"])
        self.assertTrue(sec["layer1"]["added"])
        self.assertIn("crossfade", tr.summary_text(sec))

    def test_hidden_when_layer1_slots_kept(self):
        t = tpl.build(scan()["layer1"], fps="30/1")
        sec = tr.analyze(reel(), t, scan())
        self.assertEqual([h["type"] for h in sec["hidden"]], ["crossfade"])

    def test_set_and_validate(self):
        sec = self.sec()
        tr.set_boundaries(sec, [{"index": 1, "type": "whip", "direction": "up", "duration": 0.4}])
        b = tr.find(sec, 1)
        self.assertEqual((b["type"], b["direction"], b["pre"], b["post"], b["apply"], b["source"]),
                         ("whip", "up", 6, 6, True, "edited"))
        tr.set_boundaries(sec, [{"index": 1, "type": "flash"}])
        b = tr.find(sec, 1)
        self.assertEqual((b["color"], b["direction"], b["pre"] + b["post"]), ("#ffffff", None, 6))
        tr.set_boundaries(sec, [{"index": 2, "apply": False}])
        self.assertFalse(tr.find(sec, 2)["apply"])
        tr.set_boundaries(sec, [{"index": 3, "type": "cut"}])
        self.assertEqual(tr.find(sec, 3)["pre"] + tr.find(sec, 3)["post"], 0)
        for bad in ({"index": 99}, {"index": "x"}, {"index": 1, "type": "spin"}, {"index": 1, "duration": 0},
                    {"index": 1, "duration": 5}, {"index": 1, "type": "zoom", "direction": "left"},
                    {"index": 1, "type": "dip", "color": "black"}, "nope"):
            with self.subTest(bad=bad), self.assertRaises(tr.TransitionError):
                tr.set_boundaries(sec, [bad])

    def test_plan_clamps_long_transitions(self):
        t = tpl.build(tr.cuts_json(scan()), fps="30/1")
        sec = tr.analyze(reel(), t, scan())
        tr.set_boundaries(sec, [{"index": 1, "type": "crossfade", "duration": 2.0},
                                {"index": 2, "type": "crossfade", "duration": 2.0}])
        pl = tr.plan(t, sec)
        own = t["template"]["slots"][1]["frames"]
        self.assertLessEqual(pl[1]["post"] + pl[2]["pre"], own - 1)


class TestCLI(unittest.TestCase):
    def test_template_slots_follow_the_transitions(self):
        t = load(filled_template())
        starts = [s["start_frame"] for s in t["template"]["slots"][1:]]
        self.assertEqual(len(starts), len(tf.boundaries()))
        for a, b in zip(starts, tf.boundaries()):
            self.assertLessEqual(abs(a - b), FRAME_TOL)
        self.assertEqual([b["type"] for b in t["transitions"]["boundaries"]], [x["type"] for x in tf.truth()])
        # --layer1-slots keeps Layer 1's cuts
        out = run("transitions", reel(), "--layer1-slots", "--json")
        self.assertEqual(len(json.loads(out)["transitions"]["hidden"]), 1)

    def test_render_copies_the_transitions(self):
        tj = filled_template()
        out = p("render.mp4")
        run("render", tj, "-o", out)
        info = load(p("render_result.json"))
        self.assertEqual(sorted(x["type"] for x in info["transitions_placed"]),
                         sorted(x["type"] for x in tf.truth() if x["type"] != "cut"))
        t = load(tj)
        self.assertEqual(frames_of(out), t["template"]["frames"] + 60)       # no slot moved
        again = tr.scan(out)
        for b in t["transitions"]["boundaries"]:
            g = min(again["groups"], key=lambda g: abs(g["frame"] - b["frame"]))
            with self.subTest(b["type"]):
                self.assertLessEqual(abs(g["frame"] - b["frame"]), FRAME_TOL, (g, b))
                self.assertEqual(g["type"], b["type"])
                if b.get("direction"):
                    self.assertEqual(g["direction"], b["direction"])

    def test_edits_off_and_no_transitions(self):
        tj = p("tpl_edit.json")
        shutil.copy(filled_template(), tj)
        run("transition-set", tj, "1", "--type", "dip", "--duration", "0.4", "--color", "#ff0000")
        run("transition-set", tj, "2", "--skip")
        b = load(tj)["transitions"]["boundaries"]
        self.assertEqual((b[0]["type"], b[0]["color"], b[1]["apply"]), ("dip", "#ff0000", False))
        res = subprocess.run(CLI + ["transition-set", tj, "1", "--type", "whip", "--direction", "in"],
                             capture_output=True, text=True, cwd=ROOT)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("direction", res.stderr)
        run("render", tj, "-o", p("edit.mp4"))
        placed = load(p("edit_result.json"))["transitions_placed"]
        self.assertEqual(placed[0]["type"], "dip")
        self.assertNotIn(2, [x["index"] for x in placed])
        sc = tr.scan(p("edit.mp4"))
        g = min(sc["groups"], key=lambda g: abs(g["frame"] - tf.boundaries()[0]))
        self.assertEqual(g["type"], "dip")
        r, gr, b = (int(g["color"][i:i + 2], 16) for i in (1, 3, 5))
        self.assertTrue(r > 200 and gr < 60 and b < 60, g["color"])          # red, not black
        run("render", tj, "-o", p("cuts.mp4"), "--no-transitions")
        self.assertEqual(load(p("cuts_result.json"))["transitions_placed"], [])
        run("transitions-off", tj)
        self.assertIn("[layer off]", run("show", tj))
        run("render", tj, "-o", p("off.mp4"))
        self.assertEqual(load(p("off_result.json"))["transitions_placed"], [])

    def test_snapshot_and_pass_through(self):
        run("snapshot", filled_template(), p("page.html"))
        with open(p("page.html"), encoding="utf-8") as f:
            html = f.read()
        self.assertIn('"transitions"', html)
        self.assertIn('id="trOn"', html)
        self.assertIn("slots", run("show", filled_template()))
        self.assertIn("Layouts", run("layouts", reel()))       # Layer 10 command passes through


class TestPage(unittest.TestCase):
    def test_page_script_parses(self):
        with open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8") as f:
            html = f.read()
        for needle in ('id="trOn"', 'id="trPanel"', "Layer 11", "function updateTransition", "function trBody",
                       'id="layoutOn"', "function updateLayout"):
            self.assertIn(needle, html)
        self.assertEqual(html.count("transitions: trBody()"), 2)     # render + save template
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
        import reelcopier11 as l11
        cls.rc = rc
        cls.saved = (dict(rc.SOURCES), rc.CACHE, rc.RENDERS, rc.TEMPLATES)
        base = p("server")
        os.makedirs(os.path.join(base, "reels"), exist_ok=True)
        shutil.copy(reel(), os.path.join(base, "reels", "transitions.mp4"))
        for k in (2, 3):
            shutil.copy(clip(k), os.path.join(base, "reels", f"clip{k}.mp4"))
        cls.httpd = l11.make_server(_free_port())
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
        self.assertIn('id="trOn"', self.get("/").decode())
        t = json.loads(self.get("/api/template?src=reel&name=transitions.mp4"))
        self.assertEqual([b["type"] for b in t["transitions"]["boundaries"]], [x["type"] for x in tf.truth()])
        edits = [{"index": 2, "type": "crossfade", "duration": 0.3}, {"index": 3, "type": "whip", "apply": False}]
        body = {"reference": {"src": "reel", "name": "transitions.mp4"},
                "fills": {"2": {"name": "clip2.mp4", "in": 0}, "3": {"name": "clip3.mp4", "in": 0.5}},
                "end_card": {"enabled": False}, "zoom": {"enabled": False}, "layout": {"enabled": False},
                "transitions": {"enabled": True, "boundaries": edits}}
        code, res = self.post("/api/render", body)
        self.assertEqual(code, 200, res)
        placed = {x["index"]: x for x in res["transitions_placed"]}
        self.assertNotIn(3, placed)
        self.assertEqual((placed[2]["type"], placed[2]["pre"] + placed[2]["post"]), ("crossfade", 9))
        saved = load(os.path.splitext(res["path"])[0] + ".template.json")
        self.assertFalse(saved["transitions"]["boundaries"][2]["apply"])
        code, res = self.post("/api/render", dict(body, transitions={"enabled": False}))
        self.assertEqual((code, res["transitions_placed"]), (200, []))
        for bad in ([{"index": 2, "type": "spin"}], [{"index": 42}], "x"):
            self.assertEqual(self.post("/api/render", dict(body, transitions={"enabled": True, "boundaries": bad}))[0], 400)


if __name__ == "__main__":
    unittest.main()
