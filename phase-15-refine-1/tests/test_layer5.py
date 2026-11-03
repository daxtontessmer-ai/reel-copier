"""Layer 5 tests: on-screen text found, measured, edited, rendered and found again.

    python3 -m unittest discover -s tests -v       (from the phase-06 folder; ~2 min)
"""

import filecmp
import json
import os
import shutil
import socket
import stat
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

import fixtures as fx  # noqa: E402
from layers import carousel as car  # noqa: E402
from layers import media  # noqa: E402
from layers import onscreen_text as ot  # noqa: E402

P05 = os.path.join(os.path.dirname(ROOT), "phase-05-layer4-photo-video-carousel")
FRAME = 1 / 30 + 0.002
TMP = tempfile.mkdtemp(prefix="reelcopier5-test-")
_cache = {}


def p(*names):
    return os.path.join(TMP, *names)


def text_reel():
    """The fixture reel (reference footage + the 3 known text items), built once."""
    if "reel" not in _cache:
        os.makedirs(p("reel"), exist_ok=True)
        _cache["reel"] = fx.make_text_reel(p("reel", "text.mp4"), p("fx"))
    return _cache["reel"]


def analysis():
    if "sec" not in _cache:
        _cache["sec"] = ot.analyze(text_reel(), ocr=False)
    return _cache["sec"]


def plain_clips():
    """Text-free clips cut from the reference reel at the fixture's cuts (2.50 and 4.50 s)."""
    if "clips" not in _cache:
        os.makedirs(p("clips"), exist_ok=True)
        out = []
        for k, (a, b) in enumerate([(0.0, 2.5), (2.5, 4.5), (4.5, 7.0)], 1):
            f = p("clips", f"plain{k}.mp4")
            subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-ss", f"{a}", "-i", fx.REEL,
                            "-t", f"{b - a}", "-vf", "scale=1080:1920,setsar=1,fps=30", "-an", "-c:v", "libx264",
                            "-preset", "veryfast", "-crf", "18", f], check=True)
            out.append(f)
        _cache["clips"] = out
    return _cache["clips"]


def cli(*args, check=True):
    res = subprocess.run([sys.executable, os.path.join(ROOT, "reelcopier5.py"), *args], capture_output=True,
                         text=True, cwd=ROOT, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    if check and res.returncode != 0:
        raise AssertionError(f"reelcopier5 {' '.join(args)} failed:\n{res.stdout}\n{res.stderr}")
    return res


def rgb_dist(a, b):
    a, b = car._rgb_of_hex(a), car._rgb_of_hex(b)
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def assert_matches_truth(tc, items, truth=fx.TRUTH, check_style=True):
    tc.assertEqual(len(items), len(truth), [i["style"] for i in items])
    for it, tr in zip(sorted(items, key=lambda i: i["start"]), truth):
        with tc.subTest(text=tr["text"]):
            tc.assertAlmostEqual(it["start"], tr["start"], delta=FRAME)
            tc.assertAlmostEqual(it["end"], tr["end"], delta=FRAME)
            tc.assertEqual(len(it["lines"]), len(tr["text"].split("\n")))
            # the detector's box is the ink: its top sits a little below drawtext's y
            tc.assertAlmostEqual(it["y"], tr["top"] / 1920, delta=0.02)
            if tr["align"] == "left":
                tc.assertAlmostEqual(it["x"], tr["left"] / 1080, delta=0.02)
            else:
                tc.assertAlmostEqual(it["x"] + it["w"] / 2, 0.5, delta=0.02)
            tc.assertAlmostEqual(it["font_size"], tr["size"], delta=0.1 * tr["size"])
            if check_style:
                tc.assertEqual(it["align"], tr["align"])
                tc.assertEqual(it["weight"], tr["weight"])
                tc.assertLess(rgb_dist(it["color"], tr["color"]), 60, it["color"])
                tc.assertEqual(bool(it["box"]), bool(tr["box"]))
                if tr["box"]:
                    tc.assertLess(rgb_dist(it["box"], tr["box"]), 30)


from phase15_changed import CHANGED as P15_CHANGED  # noqa: E402


class TestDetection(unittest.TestCase):
    def test_fixture_items_match_truth(self):
        sec = analysis()
        assert_matches_truth(self, sec["items"])
        self.assertEqual([i["id"] for i in sec["items"]], [1, 2, 3])
        for it in sec["items"]:
            self.assertIsNone(it["wording"])
            self.assertTrue(it["placeholder"].startswith("line 1: ~"))
            self.assertEqual(it["confidence"], "high")
        self.assertEqual(sec["items"][0]["position"], "top")
        self.assertEqual(sec["items"][1]["position"], "bottom")
        self.assertEqual(sec["items"][2]["position"], "middle")

    def test_frame_exact_timing(self):
        frames = [(i["start_frame"], i["end_frame"]) for i in analysis()["items"]]
        self.assertEqual(frames, [(15, 84), (90, 150), (126, 192)])

    def test_reference_reel_has_no_text(self):
        """The real reel has no on-screen text (Layer 2 agrees): no false items on real footage."""
        sec = ot.analyze(fx.REEL, ocr=False)
        self.assertEqual(sec["items"], [], ot.summary_text(sec))
        self.assertEqual(sec["summary"], "no on-screen text found")

    def test_wording_change_in_same_place_splits(self):
        """Two captions back to back in the same spot are two items, split at the change."""
        items = [dict(fx.TRUTH[0], text="FIRST LINE", start=0.5, end=2.0),
                 dict(fx.TRUTH[0], text="OTHER WORDS", start=2.0, end=3.5)]
        reel = fx.make_text_reel(p("swap.mp4"), p("fx_swap"), items=items, duration=4.0)
        sec = ot.analyze(reel, ocr=False)
        self.assertEqual(len(sec["items"]), 2, ot.summary_text(sec))
        a, b = sec["items"]
        self.assertAlmostEqual(a["start"], 0.5, delta=FRAME)
        self.assertAlmostEqual(a["end"], 2.0, delta=FRAME)
        self.assertAlmostEqual(b["start"], 2.0, delta=FRAME)
        self.assertAlmostEqual(b["end"], 3.5, delta=FRAME)

    def test_sidecar_wording(self):
        d = p("side")
        os.makedirs(d, exist_ok=True)
        reel = os.path.join(d, "text.mp4")
        shutil.copy(text_reel(), reel)
        with open(os.path.join(d, "text.text.txt"), "w", encoding="utf-8") as f:
            f.write("3 PLACES\nYOU MISSED\n\nask a local\n\nworth the drive\n")
        sec = ot.analyze(reel, ocr=False)
        self.assertEqual([i["wording"] for i in sec["items"]], ["3 PLACES\nYOU MISSED", "ask a local", "worth the drive"])
        self.assertEqual({i["wording_source"] for i in sec["items"]}, {"sidecar"})
        self.assertEqual(sec["sidecar"], "text.text.txt")

    def test_optional_tesseract_is_called_locally(self):
        """No tesseract here, so a stand-in script checks the plumbing (crop -> tesseract -> wording)."""
        d = p("fakebin")
        os.makedirs(d, exist_ok=True)
        fake = os.path.join(d, "tesseract")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\n[ -s \"$1\" ] || exit 1\nprintf '3 PLACES\\n YOU MISSED \\n\\n'\n")
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
        it = analysis()["items"][0]
        self.assertEqual(ot.ocr_item(text_reel(), it, fake), "3 PLACES\nYOU MISSED")
        old = os.environ["PATH"]
        try:
            os.environ["PATH"] = d + os.pathsep + old
            self.assertEqual(ot.tesseract_path(), fake)
        finally:
            os.environ["PATH"] = old


class TestEditing(unittest.TestCase):
    def sec(self):
        return json.loads(json.dumps(analysis()))

    def test_edit_fields_and_validation(self):
        s = self.sec()
        it = ot.edit(s, 1, wording="2 LAKES\\nNOBODY KNOWS", x=0.2, font_size=120, color="FF0000", box="#000000",
                     weight="regular", align="left", start=0.4, end=2.0)
        self.assertEqual(it["wording"], "2 LAKES\nNOBODY KNOWS")
        self.assertEqual((it["x"], it["font_size"], it["color"], it["box"], it["weight"], it["align"]),
                         (0.2, 120, "#ff0000", "#000000", "regular", "left"))
        self.assertEqual((it["start"], it["end"], it["duration"]), (0.4, 2.0, 1.6))
        self.assertIn("on a #000000 label box", it["style"])
        ot.edit(s, 1, box="none")
        self.assertIsNone(it["box"])
        for bad in ({"x": 1.5}, {"color": "red"}, {"end": 0.1}, {"weight": "heavy"}, {"font_size": 2},
                    {"align": "justify"}):
            with self.subTest(bad=bad), self.assertRaises(ot.TextLayerError):
                ot.edit(s, 1, **bad)
        with self.assertRaises(ot.TextLayerError):
            ot.edit(s, 1, start=9.0, end=9.5, duration=7.0)
        with self.assertRaises(ot.TextLayerError):
            ot.edit(s, 99, wording="x")
        self.assertEqual(it["start"], 0.4)   # a refused edit changes nothing

    def test_add_remove_and_page_edits(self):
        s = self.sec()
        new = ot.add_item(s, "extra line", 5.0, 6.0, x=0.1, y=0.6, size=60, color="#00ff00")
        self.assertEqual((new["id"], new["position"], new["confidence"]), (4, "middle", "manual"))
        ot.remove_item(s, 2)
        self.assertEqual([i["id"] for i in s["items"]], [1, 3, 4])
        ot.apply_page_items(s, [{"id": 1, "wording": "hi", "box": ""}, {"id": 3, "removed": True},
                                {"new": True, "wording": "page add", "start": 1, "end": 2, "font_size": 50}])
        self.assertEqual([i["id"] for i in s["items"]], [1, 4, 5])
        self.assertEqual(s["items"][0]["wording"], "hi")
        self.assertEqual(s["items"][2]["font_size"], 50)
        with self.assertRaises(ot.TextLayerError):
            ot.apply_page_items(s, [{"id": 42, "wording": "nope"}])

    def test_check(self):
        s = self.sec()
        codes = [w["code"] for w in ot.check(s)]
        self.assertEqual(codes, ["no_wording"] * 3)
        ot.set_wording(s, 1, "3 PLACES\nYOU MISSED")
        ot.set_wording(s, 2, "ask a local who has lived here for forty years about the best coffee in town")
        ot.set_wording(s, 3, "Supercalifragilisticexpialidocious")
        ws = ot.check(s)
        self.assertEqual([(w["item"], w["code"]) for w in ws], [(2, "more_lines"), (3, "shrunk")])

    def test_js_layout_matches_python(self):
        """The page's preview uses the same fit (wrap, shrink, safe area) as the render (node).

        phase 15: the render lays text out with layers/captionfit.py, which measures real glyph widths;
        here both sides get the same synthetic per-character widths, so the layouts must be identical."""
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        from layers import captionfit as cf
        with open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8") as f:
            page = f.read()
        js = page[page.index("const LINE_EM = 0.75"):page.index("// Same rules as layers/onscreen_text.py check.")]
        widths = {ch: 0.45 + (ord(ch) % 7) * 0.05 for ch in map(chr, range(32, 127))}   # per char, at size 1

        def w(s, size):
            return sum(widths.get(ch, 0.6) for ch in s) * size

        class Ruler(cf._Ruler):
            def measure(self, words):
                for x in list(words) + ["x x", "xx"]:
                    self.cache.setdefault(x, w(x, cf.REF_SIZE))
                if self.space is None:
                    self.space = self.cache["x x"] - self.cache["xx"]

            def exact(self, lines, size):
                return {l: w(l, size) for l in lines}
        s = self.sec()
        cases = [(it, t) for it in s["items"] for t in (
            "short", "a much longer line of wording than before", "two\nlines",
            "POV: the whole crew finally made it to the coast after six hours in the car and more",
            "Supercalifragilisticexpialidociousandthensomemorewordsandmore")]
        c = {"width": 1080, "height": 1920}
        script = js + f"\nconst WD = {json.dumps(widths)};\n" \
            "const mw = (s, size) => [...s].reduce((a, ch) => a + (WD[ch] ?? 0.6), 0) * size;\n" \
            f"const cases = {json.dumps([[it, t] for it, t in cases])};\n" \
            "console.log(JSON.stringify(cases.map(([b, t]) => layout({width:1080,height:1920}, b, t, mw))));"
        out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
        old = cf._Ruler
        cf._Ruler = Ruler
        try:
            for (it, t), got in zip(cases, out):
                with self.subTest(item=it["id"], text=t):
                    want = cf.fit(c, it, t, font="unused")
                    self.assertEqual(got["lines"], want["lines"])
                    self.assertEqual(got["size"], want["size"])
                    self.assertAlmostEqual(got["top"], want["top"], places=6)
                    self.assertAlmostEqual(got["anchor"], want["anchor"], places=6)
        finally:
            cf._Ruler = old


class TestCLIAndRender(unittest.TestCase):
    def test_template_edit_render_round_trip(self):
        """Template -> type wording -> fill with text-free clips -> render: the render's text measures
        like the original's (timing to the frame, place, size, style)."""
        d = p("cli")
        os.makedirs(d, exist_ok=True)
        reel = os.path.join(d, "text.mp4")
        shutil.copy(text_reel(), reel)
        tj = os.path.join(d, "tpl.json")
        out = cli("template", reel, "-o", tj, "--no-ocr").stdout
        self.assertIn("3 on-screen text items", out)
        with open(tj, encoding="utf-8") as f:
            t = json.load(f)
        self.assertEqual([s["start"] for s in t["template"]["slots"]], [0.0, 2.5, 4.5])
        self.assertEqual([i["slot"] for i in t["onscreen_text"]["items"]], [1, 2, 2])
        self.assertIn("media_type", t)
        for k, tr in enumerate(fx.TRUTH, 1):
            cli("text-set", tj, str(k), tr["text"].replace("\n", "\\n"))
        for k, clip in enumerate(plain_clips(), 1):
            cli("fill", tj, str(k), clip, "--quick")   # Layer 4 command, delegated unchanged
        self.assertIn("text ok", cli("text-check", tj).stdout)
        bad = cli("text-edit", tj, "1", "--x", "3", check=False)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("between 0 and 1", bad.stderr)
        mp4 = os.path.join(d, "out.mp4")
        res = cli("render", tj, "-o", mp4, "--no-labels", "--no-end-card", "--preset", "veryfast")
        self.assertIn("on-screen text: 3 item(s) drawn", res.stdout)
        with open(os.path.join(d, "out_result.json"), encoding="utf-8") as f:
            info = json.load(f)
        self.assertEqual(info["text_items"], 3)
        self.assertTrue(os.path.isfile(os.path.join(d, "out_cover.jpg")))
        probe = media.probe(mp4)
        self.assertEqual((probe["width"], probe["height"]), (1080, 1920))
        again = ot.analyze(mp4, ocr=False)
        assert_matches_truth(self, again["items"], check_style=True)
        # the text pass can be switched off
        plain = os.path.join(d, "plain.mp4")
        cli("render", tj, "-o", plain, "--no-labels", "--no-end-card", "--no-text", "--preset", "ultrafast")
        self.assertEqual(ot.analyze(plain, ocr=False)["items"], [])

    def test_layer4_commands_still_work(self):
        res = cli("types", text_reel())
        self.assertIn("VIDEO", res.stdout)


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
        import reelcopier4 as l4
        import reelcopier5 as l5
        cls.rc, cls.l4, cls.l5 = rc, l4, l5
        cls.saved = (dict(rc.SOURCES), rc.CACHE, rc.RENDERS, rc.TEMPLATES)
        base = p("server")
        for n in ("reels", "clips"):
            os.makedirs(os.path.join(base, n), exist_ok=True)
        shutil.copy(text_reel(), os.path.join(base, "reels", "text.mp4"))
        for c in plain_clips():
            shutil.copy(c, os.path.join(base, "clips", os.path.basename(c)))
        cls.httpd = l5.make_server(_free_port())
        rc.SOURCES.update(test=os.path.join(base, "none"), reel=os.path.join(base, "reels"),
                          clip=os.path.join(base, "clips"), brand=os.path.join(base, "brand"),
                          render=os.path.join(base, "renders"))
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
        with urllib.request.urlopen(self.url + path, timeout=180) as r:
            return r.read()

    def post(self, path, body):
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_page_template_render_save(self):
        page = self.get("/").decode()
        self.assertIn('id="textOn"', page)
        self.assertIn("Layer 6", page)   # phase-07: the page now carries Layer 6 too
        t = json.loads(self.get("/api/template?src=reel&name=text.mp4"))
        self.assertEqual(len(t["onscreen_text"]["items"]), 3)
        self.assertIn("media_type", t)
        ref = {"src": "reel", "name": "text.mp4"}
        fills = {str(k): {"name": os.path.basename(c), "in": 0} for k, c in enumerate(plain_clips(), 1)}
        code, res = self.post("/api/render", {"reference": ref, "fills": fills,
                                              "onscreen_text": {"enabled": True, "items": [{"id": 9, "wording": "x"}]}})
        self.assertEqual(code, 400)
        self.assertIn("no text item 9", res["error"])
        edits = [{"id": 1, "wording": "MY TITLE"}, {"id": 2, "removed": True},
                 {"new": True, "wording": "added", "start": 5.0, "end": 6.0, "x": 0.1, "y": 0.6}]
        code, res = self.post("/api/render", {"reference": ref, "fills": fills, "end_card": {"enabled": False},
                                              "onscreen_text": {"enabled": True, "items": edits}})
        self.assertEqual(code, 200, res)
        self.assertEqual(res["text_items"], 2)
        self.assertEqual([w["item"] for w in res["text_warnings"]], [3])   # T3 has no wording yet
        with open(os.path.splitext(res["path"])[0] + ".template.json", encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual([i["id"] for i in saved["onscreen_text"]["items"]], [1, 3, 4])
        found = ot.analyze(res["path"], ocr=False)["items"]
        starts = sorted(round(i["start"], 2) for i in found)
        self.assertIn(0.5, starts)
        self.assertIn(5.0, starts)
        self.assertNotIn(3.0, starts)      # removed item stays out
        code, res = self.post("/api/save-template", {"name": "text test", "reference": ref,
                                                     "onscreen_text": {"enabled": True, "items": edits}})
        self.assertEqual(code, 200, res)
        with open(res["path"], encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["onscreen_text"]["items"][0]["wording"], "MY TITLE")
        self.assertEqual(len(saved["onscreen_text"]["items"]), 3)

    def test_snapshot_escapes_wording(self):
        t = json.loads(self.get("/api/template?src=reel&name=text.mp4"))
        ot.set_wording(t["onscreen_text"], 1, "</script><script>alert(1)</script>")
        out = p("snap.html")
        self.rc.snapshot(t, out)
        with open(out, encoding="utf-8") as f:
            html = f.read()
        self.assertNotIn("</script><script>alert(1)", html)
        self.assertIn('id="textPanel"', html)


class TestVendored(unittest.TestCase):
    def test_earlier_layers_byte_identical_to_phase05(self):
        names = ["reelcopier1b.py", "reelcopier2.py", "reelcopier3.py", "reelcopier4.py", "web/carousel.html"]
        names += [f"layers/{f}" for f in os.listdir(os.path.join(P05, "layers")) if f.endswith(".py")]
        for n in names:
            if n in P15_CHANGED:   # changed on purpose in phase 15
                continue
            with self.subTest(file=n):
                self.assertTrue(filecmp.cmp(os.path.join(ROOT, n), os.path.join(P05, n), shallow=False))


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
