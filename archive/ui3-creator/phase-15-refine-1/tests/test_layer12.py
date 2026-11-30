"""Layer 12 tests: colour grade and overlays (brightness, contrast, colour tone, grain, light leaks, vignette).

    python3 -m unittest tests.test_layer12 -v        (from the phase-13 folder; ~3 min)

Ground truth: tests/color_fixtures.py makes a reel of 5 shots with known looks (neutral, warm, cool,
dark + punchy, faded + muted) and a reel with a known vignette, grain and light leak, using different
ffmpeg filters than the renderer. The detector only sees the frames.
"""

import json
import math
import os
import random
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

import color_fixtures as cf  # noqa: E402
from layers import color  # noqa: E402
from layers import media  # noqa: E402
from layers import template as tpl  # noqa: E402

REAL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")
TMP = tempfile.mkdtemp(prefix="reelcopier12-test-")
CLI = [sys.executable, os.path.join(ROOT, "reelcopier12.py")]
_cache = {}


def p(*names):
    return os.path.join(TMP, *names)


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


def run(*args, ok=True):
    res = subprocess.run(CLI + list(args), capture_output=True, text=True, cwd=ROOT)
    if ok and res.returncode != 0:
        raise AssertionError(f"{args} failed:\n{res.stdout}\n{res.stderr}")
    return res


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def graded():
    if "graded" not in _cache:
        _cache["graded"] = cf.make_graded_reel(p("graded.mp4"), p("tmp_g"))
    return _cache["graded"]


def overlay():
    if "overlay" not in _cache:
        _cache["overlay"] = cf.make_overlay_reel(p("overlay.mp4"), p("tmp_o"))
    return _cache["overlay"]


def known_template(video, n_shots):
    """Slots on the fixture's known cuts (so detection tests do not depend on Layers 1/11)."""
    cuts = [k * cf.SHOT for k in range(1, n_shots)]
    clips, lo = [], 0
    for c in cuts + [n_shots * cf.SHOT]:
        clips.append({"start_frame": lo, "end_frame": c - 1, "start": lo / cf.FPS, "end": c / cf.FPS,
                      "length": (c - lo) / cf.FPS, "frames": c - lo})
        lo = c
    timing = {"fps": 30.0, "frames": n_shots * cf.SHOT, "duration": n_shots * cf.SHOT / cf.FPS,
              "width": cf.W, "height": cf.H, "cuts": [{"frame": c, "time": c / cf.FPS} for c in cuts],
              "clips": clips}
    return tpl.build({"timing": timing}, fps="30/1")


def section(name):
    if name not in _cache:
        video, n = (graded(), 5) if name == "graded_sec" else (overlay(), 4)
        _cache[name] = color.analyze(video, known_template(video, n))
    return _cache[name]


def mine(k):
    key = f"mine{k}"
    if key not in _cache:
        _cache[key] = cf.make_clip(p(f"mine{k}.mp4"), 20 + k, seconds=2.0, speed=(12 + 5 * k, 9 + 3 * k))
    return _cache[key]


def filled(name):
    """The fixture's template through the CLI (Layers 1b-12), every slot filled with my plain clips."""
    key = "tpl_" + name
    if key not in _cache:
        tj = p(name + ".json")
        run("template", graded() if name == "graded" else overlay(), "-o", tj)
        run("transitions-off", tj)
        run("zoom-off", tj)
        run("layout-off", tj)
        for s in load(tj)["template"]["slots"]:
            run("fill", tj, str(s["index"]), mine(s["index"]))
        _cache[key] = tj
    return _cache[key]


def frames_of(video):
    out = subprocess.run([media.find_tool("ffprobe"), "-v", "error", "-count_frames", "-select_streams", "v:0",
                          "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", video],
                         capture_output=True, text=True, check=True).stdout
    return int(out.strip())


def flat_yuv(y, u=128, v=128, w=color.SW, h=color.SH):
    n = w * h
    return bytes([y]) * n + bytes([u]) * n + bytes([v]) * n


# ---------------------------------------------------------------- pure functions

class TestMath(unittest.TestCase):
    def test_flat_frame_stats(self):
        st = color.frame_stats(flat_yuv(120, 128, 128))
        self.assertAlmostEqual(st["y_mean"], 120)
        self.assertEqual(st["y_q"], [120.0] * 5)
        self.assertAlmostEqual(st["sat"], 0)
        self.assertAlmostEqual(st["vignette"], 0)
        self.assertEqual(st["leak"], 0)
        self.assertEqual(color.to_rgb_hex(126, 0, 0), "#808080")

    def test_noise_sigma(self):
        rnd = random.Random(3)
        n = color.GW * color.GW
        flat = bytes([128]) * n
        noisy = bytes(max(0, min(255, int(round(128 + rnd.gauss(0, 5))))) for _ in range(n))
        self.assertLess(color.noise_sigma(flat), 0.01)
        self.assertAlmostEqual(color.noise_sigma(noisy), 5.0, delta=0.9)

    def test_luma_points(self):
        q = [30.0, 70.0, 110.0, 150.0, 220.0]
        pts = color.luma_points(q, q, 1.0)
        for x in (0, 50, 128, 255):
            self.assertAlmostEqual(color.apply_points(pts, x), x, places=6)
        pts = color.luma_points(q, [40, 60, 90, 140, 235], 1.0)
        ys = [color.apply_points(pts, x) for x in range(256)]
        self.assertEqual(ys, sorted(ys))                         # monotonic
        for a, b in zip(q, [40, 60, 90, 140, 235]):
            self.assertAlmostEqual(color.apply_points(pts, a), b, delta=1e-6)
        steep = color.luma_points(q, [0, 1, 2, 250, 251], 1.0)   # slopes are clamped
        for (x0, y0), (x1, y1) in zip(steep, steep[1:]):
            self.assertLessEqual((y1 - y0) / (x1 - x0), color.SLOPE_MAX + 1e-9)
            self.assertGreaterEqual((y1 - y0) / (x1 - x0), color.SLOPE_MIN - 1e-9)

    def test_grade_params_strength(self):
        src = {"y_mean": 100, "y_std": 40, "y_q": [30, 70, 100, 140, 200], "u": 2, "v": -3, "sat": 10, "vignette": 0}
        dst = {"y_mean": 120, "y_std": 50, "y_q": [40, 80, 120, 160, 220], "u": -6, "v": 9, "sat": 15, "vignette": 0}
        full = color.predict(src, color.grade_params(src, dst, 1.0))
        for a, b in zip(full["y_q"], dst["y_q"]):
            self.assertAlmostEqual(a, b, delta=1e-6)
        self.assertAlmostEqual(full["sat"], 15)
        self.assertEqual((full["u"], full["v"]), (-6, 9))
        none = color.grade_params(src, dst, 0.0)
        self.assertEqual(none["sat_gain"], 1.0)
        self.assertEqual(color.predict(src, none)["y_q"], [float(x) for x in src["y_q"]])

    def test_labels(self):
        warm = {"y_mean": 60, "y_std": 50, "y_q": [17, 30, 55, 90, 230], "u": -12, "v": 14, "sat": 30, "vignette": 0}
        d = color.describe(warm)
        for lab in ("dark", "high contrast", "vivid colour", "warm"):
            self.assertIn(lab, d["labels"])
        matte = {"y_mean": 130, "y_std": 20, "y_q": [60, 110, 130, 150, 170], "u": 5, "v": -5, "sat": 3, "vignette": 0}
        d = color.describe(matte)
        for lab in ("low contrast", "matte (lifted blacks)", "muted colour", "cool"):
            self.assertIn(lab, d["labels"])

    def test_leak_must_fade_in_and_out(self):
        fps = 30.0
        bump = [(i, 0.15 * math.sin(math.pi * (i - 10) / 20) ** 2 if 10 <= i <= 30 else 0.0, (0.8, 0.2))
                for i in range(0, 46, 2)]
        ev = color._leak_events(bump, fps, 0, 45)
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["side"], "righttop")
        self.assertTrue(12 <= ev[0]["start_frame"] <= 16 and 24 <= ev[0]["end_frame"] <= 30, ev)
        subject = [(i, 0.3 if i < 14 else 0.0, (0.5, 0.5)) for i in range(0, 46, 2)]   # bright warm subject at the start
        tpl1 = {"template": {"slots": [{"index": 1, "start_frame": 0, "frames": 46}], "fps": "30/1"}}
        self.assertEqual(color._merge_events(color._leak_events(subject, fps, 0, 45), fps, tpl1), [])
        # a leak over a cut: fades in at the end of one shot and out at the start of the next
        a = [(i, 0.2 if i >= 36 else 0.0, (0.5, 0.2)) for i in range(0, 46, 2)]
        b = [(i, 0.2 if i <= 54 else 0.0, (0.5, 0.2)) for i in range(46, 90, 2)]
        tpl2 = {"template": {"slots": [{"index": 1, "start_frame": 0, "frames": 46},
                                       {"index": 2, "start_frame": 46, "frames": 44}], "fps": "30/1"}}
        ev = color._merge_events(color._leak_events(a, fps, 0, 45) + color._leak_events(b, fps, 46, 89), fps, tpl2)
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["slots"], [1, 2])

    def test_set_options_validation(self):
        sec = section("graded_sec")
        s = json.loads(json.dumps(sec))
        color.set_options(s, {"mode": "reel", "strength": 0.5, "vignette": {"apply": True, "amount": 0.3},
                              "slots": [{"index": 2, "apply": False}]})
        self.assertEqual((s["mode"], s["strength"], s["vignette"]["amount"]), ("reel", 0.5, 0.3))
        self.assertFalse(color.find_slot(s, 2)["apply"])
        for bad in ({"mode": "x"}, {"strength": 2}, {"vignette": {"amount": 5}}, {"grain": "x"},
                    {"slots": [{"index": 99}]}, {"light_leaks": {"events": [{"index": 9}]}}):
            with self.assertRaises(color.ColorError, msg=bad):
                color.set_options(json.loads(json.dumps(sec)), bad)


# ---------------------------------------------------------------- detection on the fixtures

class TestDetect(unittest.TestCase):
    def test_graded_looks(self):
        sl = {i + 1: s["look"] for i, s in enumerate(section("graded_sec")["slots"])}
        n = sl[1]
        self.assertGreater(sl[2]["warmth"], n["warmth"] + 15)
        self.assertIn("warm", sl[2]["labels"])
        self.assertLess(sl[3]["warmth"], n["warmth"] - 12)
        self.assertIn("cool", sl[3]["labels"])
        self.assertLess(sl[4]["brightness"], n["brightness"] - 8)
        self.assertGreater(sl[4]["contrast"], n["contrast"] + 15)
        self.assertLess(sl[5]["saturation"], 0.5 * n["saturation"])
        self.assertLess(sl[5]["contrast"], n["contrast"] - 12)
        self.assertGreater(sl[5]["black_point"], n["black_point"] + 10)
        self.assertIn("muted colour", sl[5]["labels"])

    def test_clean_reel_has_no_overlays(self):
        sec = section("graded_sec")
        self.assertFalse(sec["vignette"]["detected"])
        self.assertFalse(sec["grain"]["detected"])
        self.assertEqual(sec["light_leaks"]["events"], [])

    def test_overlays_found(self):
        sec = section("overlay_sec")
        self.assertTrue(sec["vignette"]["detected"])
        self.assertAlmostEqual(sec["vignette"]["strength"], cf.truth_vignette(), delta=0.06)
        self.assertTrue(sec["grain"]["detected"])
        self.assertAlmostEqual(sec["grain"]["sigma"], cf.GRAIN, delta=0.3 * cf.GRAIN)
        ev = sec["light_leaks"]["events"]
        self.assertEqual(len(ev), 1, ev)
        lt = cf.leak_truth()
        self.assertEqual(ev[0]["slots"], [lt["slot"]])
        self.assertEqual(ev[0]["side"], lt["side"])
        mid = (ev[0]["start_frame"] + ev[0]["end_frame"]) / 2
        self.assertLessEqual(abs(mid - (lt["start_frame"] + lt["end_frame"]) / 2), 4)
        self.assertGreaterEqual(ev[0]["start_frame"], lt["start_frame"] - 2)
        self.assertLessEqual(ev[0]["end_frame"], lt["end_frame"] + 2)

    def test_real_reel(self):
        if not os.path.isfile(REAL):
            self.skipTest("test_reels/Story_RiversAndRoads.mp4 not present")
        res = run("color", REAL, "-o", p("real.json"))
        sec = load(p("real.json"))["color"]
        self.assertEqual(len(sec["slots"]), 11)
        self.assertFalse(sec["vignette"]["detected"])
        self.assertFalse(sec["grain"]["detected"])
        self.assertEqual(sec["light_leaks"]["events"], [])        # the bright toast in slot 4 is not a leak
        self.assertIn("warm", sec["slots"][3]["look"]["labels"])   # toast
        self.assertIn("cool", sec["slots"][10]["look"]["labels"])  # blue mountains
        self.assertIn("slot 11", res.stdout)


class TestCalibration(unittest.TestCase):
    def test_vignette_table(self):
        tab = color.vignette_table()
        ds = [d for _, d in tab]
        self.assertEqual(ds, sorted(ds))
        for want in (0.1, 0.3, 0.5):
            a = color.vignette_angle(want)
            buf = subprocess.run([media.find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                                  "color=c=0xb4b4b4:s=270x480:d=0.1", "-vf",
                                  f"vignette=angle={a},scale={color.SW}:{color.SH}:flags=area,format=yuv444p",
                                  "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
            self.assertAlmostEqual(color.frame_stats(buf)["vignette"], want, delta=0.02)

    def test_lut_through_ffmpeg(self):
        """The lutyuv the render uses does what predict() says, measured on a real clip."""
        clip = mine(1)
        src = color.aggregate([color.frame_stats(f) for f in color.decode_stats_frames(clip, cf.W, cf.H)[:10]])
        dst = dict(src, y_q=[q * 0.8 + 10 for q in src["y_q"]], u=src["u"] + 8, v=src["v"] + 10, sat=src["sat"] * 1.4)
        g = color.grade_params(src, dst, 1.0)
        out = p("lut.mp4")
        subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-i", clip, "-vf",
                        "format=yuv420p," + color.lut_filter(g), "-frames:v", "10",
                        "-c:v", "libx264", "-crf", "12", out], check=True)
        got = color.aggregate([color.frame_stats(f) for f in color.decode_stats_frames(out, cf.W, cf.H)])
        want = color.predict(src, g)
        self.assertAlmostEqual(got["y_mean"], want["y_mean"], delta=3)
        self.assertAlmostEqual(got["u"], want["u"], delta=1.5)
        self.assertAlmostEqual(got["v"], want["v"], delta=1.5)
        self.assertAlmostEqual(got["sat"], want["sat"], delta=0.12 * want["sat"])


# ---------------------------------------------------------------- render through the CLI

class TestRender(unittest.TestCase):
    def dist(self, tj, video):
        sec = load(tj)["color"]
        rows = color.compare(sec, video, load(tj))
        return [color.look_distance(r["render"], r["reference"]) for r in rows]

    def test_grade_matches_reference(self):
        tj = filled("graded")
        t = load(tj)
        self.assertEqual(len(t["template"]["slots"]), 5)
        run("render", tj, "-o", p("g_plain.mp4"), "--no-color")
        res = run("render", tj, "-o", p("g_color.mp4"))
        self.assertIn("5 slot(s) graded", res.stdout)
        info = load(p("g_color_result.json"))
        self.assertEqual(frames_of(p("g_color.mp4")), tpl.total_frames(t))
        self.assertEqual(len(info["color_placed"]), 5)
        plain, graded_ = self.dist(tj, p("g_plain.mp4")), self.dist(tj, p("g_color.mp4"))
        self.assertLess(sum(graded_), 0.4 * sum(plain), (plain, graded_))
        for a, b in zip(plain, graded_):
            self.assertLessEqual(b, a + 1.0)
        # full strength gets closer still; a skipped slot keeps its own colour
        run("color-set", tj, "--strength", "1", "--skip-slot", "2")
        run("render", tj, "-o", p("g_full.mp4"))
        full = self.dist(tj, p("g_full.mp4"))
        self.assertLess(sum(full) - full[1], sum(graded_) - graded_[1])
        self.assertAlmostEqual(full[1], plain[1], delta=2.0)
        self.assertNotIn(2, [x["slot"] for x in load(p("g_full_result.json"))["color_placed"]])
        run("color-off", tj)
        run("render", tj, "-o", p("g_off.mp4"))
        self.assertEqual(load(p("g_off_result.json"))["color_placed"], [])
        run("color-on", tj)
        run("color-set", tj, "--strength", "0.8", "--copy-slot", "2")

    def test_overlays_rendered(self):
        tj = filled("overlay")
        run("render", tj, "-o", p("o_color.mp4"))
        again = color.analyze(p("o_color.mp4"), load(tj))
        ref = load(tj)["color"]
        self.assertTrue(again["vignette"]["detected"])
        self.assertAlmostEqual(again["vignette"]["strength"], ref["vignette"]["strength"], delta=0.06)
        self.assertTrue(again["grain"]["detected"])
        self.assertAlmostEqual(again["grain"]["sigma"], ref["grain"]["sigma"], delta=0.3 * ref["grain"]["sigma"])
        self.assertEqual(len(again["light_leaks"]["events"]), 1)
        e, r = again["light_leaks"]["events"][0], ref["light_leaks"]["events"][0]
        self.assertTrue(e["start_frame"] < r["end_frame"] and e["end_frame"] > r["start_frame"])
        self.assertEqual(e["side"], r["side"])
        # turning the overlays off leaves none in the render
        run("color-set", tj, "--no-vignette", "--no-grain", "--no-leaks", "--no-grade")
        run("render", tj, "-o", p("o_plain.mp4"))
        plain = color.analyze(p("o_plain.mp4"), load(tj))
        self.assertFalse(plain["vignette"]["detected"])
        self.assertFalse(plain["grain"]["detected"])
        self.assertEqual(plain["light_leaks"]["events"], [])

    def test_bad_edits(self):
        tj = filled("graded")
        for args in (["--strength", "3"], ["--vignette", "2"], ["--skip-slot", "42"]):
            res = run("color-set", tj, *args, ok=False)
            self.assertNotEqual(res.returncode, 0, args)
            self.assertIn("error", res.stderr)


# ---------------------------------------------------------------- the page

def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class TestServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import reelcopier1b as rc
        import reelcopier12 as l12
        cls.rc = rc
        cls.saved = (dict(rc.SOURCES), rc.CACHE, rc.RENDERS, rc.TEMPLATES)
        base = p("server")
        os.makedirs(os.path.join(base, "reels"), exist_ok=True)
        shutil.copy(graded(), os.path.join(base, "reels", "graded.mp4"))
        for k in (2, 3):
            shutil.copy(mine(k), os.path.join(base, "reels", f"mine{k}.mp4"))
        cls.httpd = l12.make_server(_free_port())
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
        for needle in ('id="colOn"', 'id="colPanel"', "function updateColor", "color: colBody()"):
            self.assertIn(needle, page)
        t = json.loads(self.get("/api/template?src=reel&name=graded.mp4"))
        self.assertIn("warm", t["color"]["slots"][1]["look"]["labels"])
        body = {"reference": {"src": "reel", "name": "graded.mp4"},
                "fills": {"2": {"name": "mine2.mp4", "in": 0}, "3": {"name": "mine3.mp4", "in": 0}},
                "end_card": {"enabled": False}, "zoom": {"enabled": False}, "layout": {"enabled": False},
                "transitions": {"enabled": False},
                "color": {"enabled": True, "strength": 1.0, "slots": [{"index": 3, "apply": False}]}}
        code, res = self.post("/api/render", body)
        self.assertEqual(code, 200, res)
        self.assertEqual([x["slot"] for x in res["color_placed"]], [2])
        saved = load(os.path.splitext(res["path"])[0] + ".template.json")
        self.assertEqual(saved["color"]["strength"], 1.0)
        code, res = self.post("/api/render", dict(body, color={"enabled": False}))
        self.assertEqual((code, res["color_placed"]), (200, []))
        for bad in ({"strength": 9}, {"mode": "x"}, "x"):
            self.assertEqual(self.post("/api/render", dict(body, color=bad))[0], 400, bad)


if __name__ == "__main__":
    unittest.main()
