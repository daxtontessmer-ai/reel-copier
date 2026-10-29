"""Layer 2 (hook pattern) tests. Run from the phase folder:

    python3 -m unittest discover -s tests -v

Synthetic fixtures are generated with ffmpeg into a temp folder (a blurred Mandelbrot still
is the "scene": smooth like real footage, with detail in both directions). Each fixture has a
known answer: text from frame 1 or from 1.5 s, a title card, a fast digital zoom, a slow
pull-out, a pure pan, a punch-in cut, a before-and-after cut, a jump cut and a 5-cut montage.
"""

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True

from layers import hook, hook_check, media  # noqa: E402

REEL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")
PHASE02 = os.path.join(os.path.dirname(ROOT), "phase-02-layer1b-template")
CLI = os.path.join(ROOT, "reelcopier2.py")
FFMPEG = media.find_tool("ffmpeg")
W, H = 540, 960
FPS = 30
PAN = f"crop=1080:1500:0:'n*6',scale={W}:{H}"


def ff(*args):
    subprocess.run([FFMPEG, "-y", "-v", "error", "-nostdin", *args], check=True, capture_output=True)


def enc(out, frames=90):
    return ["-frames:v", str(frames), "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(FPS), out]


def timing(frames, cuts=()):
    """A Layer-1-shaped timing section with known cuts (frame numbers)."""
    b = [0, *cuts, frames]
    return {"fps": float(FPS), "frames": frames,
            "clips": [{"index": i + 1, "start_frame": b[i]} for i in range(len(b) - 1)]}


class Fixtures:
    tmp = None
    files = {}

    @classmethod
    def get(cls):
        if cls.tmp:
            return cls.files
        cls.tmp = tempfile.mkdtemp(prefix="hooktest-")
        d = lambda n: os.path.join(cls.tmp, n)  # noqa: E731
        img = d("scene.png")
        ff("-f", "lavfi", "-i", "mandelbrot=s=1080x1920:end_pts=1:start_scale=1.5", "-frames:v", "1",
           "-vf", "gblur=sigma=3", img)
        loop = ["-loop", "1", "-framerate", str(FPS), "-i", img]
        f = cls.files
        font = media.find_font()
        fontopt = f"fontfile={font}:" if font else ""
        if media.has_filter("drawtext"):
            f["text_first"] = d("text_first.mp4")
            ff(*loop, "-vf", f"{PAN},drawtext={fontopt}text='Would you live here?':fontsize=40:"
               "fontcolor=white:borderw=3:bordercolor=black:x=(w-text_w)/2:y=h*0.18", *enc(f["text_first"]))
            f["text_late"] = d("text_late.mp4")
            ff(*loop, "-vf", f"{PAN},drawtext={fontopt}text='3 places nobody visits':fontsize=36:"
               "fontcolor=white:borderw=2:x=(w-text_w)/2:y=h*0.7:enable='gte(t,1.5)'", *enc(f["text_late"]))
            f["card"] = d("card.mp4")
            ff("-f", "lavfi", "-i", f"color=c=0x1e3a8a:s={W}x{H}:r={FPS}:d=3", "-vf",
               f"drawtext={fontopt}text='STOP scrolling':fontsize=56:fontcolor=white:"
               "x=(w-text_w)/2:y=(h-text_h)/2", *enc(f["card"]))
        f["busy"] = d("busy.mp4")
        ff("-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:r={FPS}:d=3", *enc(f["busy"]))
        f["cells"] = d("cells.mp4")     # busy, moving, high-contrast picture with no text
        ff("-f", "lavfi", "-i", f"cellauto=s={W // 4}x{H // 4}:rate={FPS}:rule=110:scroll=1",
           "-vf", f"scale={W}:{H}:flags=neighbor,format=yuv420p", *enc(f["cells"]))
        f["zoom"] = d("zoom.mp4")       # digital zoom-in, x e^(0.015 n): x2.4 over 2 s
        ff(*loop, "-vf", "scale=w='trunc(1080*exp(0.015*n)/2)*2':h='trunc(1920*exp(0.015*n)/2)*2':"
           f"eval=frame,crop=1080:1920,scale={W}:{H}", *enc(f["zoom"], 60))
        f["slow"] = d("slow.mp4")       # slow pull-out, x0.887 over 2 s
        ff(*loop, "-vf", "scale=w='trunc(1080*exp(0.15-0.002*n)/2)*2':h='trunc(1920*exp(0.15-0.002*n)/2)*2':"
           f"eval=frame,crop=1080:1920,scale={W}:{H}", *enc(f["slow"], 60))
        f["pan"] = d("pan.mp4")
        ff(*loop, "-vf", PAN, *enc(f["pan"], 60))
        f["punch"] = d("punch.mp4")     # cut at frame 45 to the centre third zoomed x1.5
        ff(*loop, "-filter_complex",
           f"[0]{PAN},split[a][b];[a]trim=end_frame=45[a1];"
           f"[b]trim=start_frame=45,setpts=PTS-STARTPTS,crop={W * 2 // 3}:{H * 2 // 3},scale={W}:{H}[b1];"
           "[a1][b1]concat=n=2:v=1[v]", "-map", "[v]", *enc(f["punch"]))
        f["before_after"] = d("before_after.mp4")   # same shot, graded black & white from 1.5 s
        ff(*loop, "-vf", f"{PAN},hue=s=0:enable='gte(t,1.5)',eq=brightness=0.12:contrast=1.3:"
           "enable='gte(t,1.5)'", *enc(f["before_after"]))
        f["jump"] = d("jump.mp4")       # locked-off shot, the "subject" jumps at 1.5 s
        ff(*loop, "-vf", f"scale={W}:{H},drawbox=x=60:y=400:w=110:h=220:color=white:t=fill:"
           "enable='lt(t,1.5)',drawbox=x=330:y=380:w=110:h=220:color=white:t=fill:enable='gte(t,1.5)'",
           *enc(f["jump"]))
        f["montage"] = d("montage.mp4")  # 5 hard cuts at 0.5 .. 2.5 s, then 1 s more
        parts, labels = [], []
        for k, (x, y, hue) in enumerate([(0, 0, 0), (300, 200, 90), (100, 500, 180), (500, 50, 270),
                                         (200, 350, 45), (0, 400, 135)]):
            n = 15 if k < 5 else 45
            parts.append(f"[{k}]crop=540:960:{x}:{y}+n*2,scale={W}:{H},hue=h={hue},trim=end_frame={n},"
                         f"setpts=PTS-STARTPTS[p{k}]")
            labels.append(f"[p{k}]")
        ff(*sum((loop for _ in range(6)), []), "-filter_complex",
           ";".join(parts) + ";" + "".join(labels) + "concat=n=6:v=1[v]", "-map", "[v]",
           *enc(f["montage"], 120))
        return f

    @classmethod
    def cleanup(cls):
        if cls.tmp:
            shutil.rmtree(cls.tmp, ignore_errors=True)
            cls.tmp, cls.files = None, {}


def tearDownModule():
    Fixtures.cleanup()


# ---------------------------------------------------------------- wording

class TestWording(unittest.TestCase):
    def test_classify(self):
        cases = {
            "Would you live here?": "question",
            "how we travel for $0": "question",
            "Ever wondered what's past the bridge": "question",
            "STOP scrolling": "bold statement",
            "3 places nobody visits": "bold statement",
            "The best sunset in Arkansas!": "bold statement",
            "Never book this hotel": "bold statement",
            "A day on the river": "statement",
        }
        for text, want in cases.items():
            self.assertEqual(hook.classify_wording(text)[0], want, text)
        self.assertEqual(hook.classify_wording("  "), (None, []))
        self.assertEqual(hook.classify_wording(None), (None, []))

    def test_rules_match_page(self):
        """The page gets the same word lists, and its JS port uses the same checks."""
        with open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn("function classifyWording(text, rules)", page)
        self.assertIn("rules.question_words", page)
        self.assertIn("rules.bold_words", page)
        r = hook.wording_rules()
        self.assertIn("why", r["question_words"])
        self.assertIn("never", r["bold_words"])

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_js_port_agrees(self):
        with open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8") as f:
            page = f.read()
        start = page.index("function classifyWording")
        end = page.index("\nfunction buildHook")
        texts = ["Would you live here?", "STOP scrolling", "3 places nobody visits", "A day on the river",
                 "never again", "", "why we left"]
        js = page[start:end] + f"\nconst R = {json.dumps(hook.wording_rules())};\n" + \
            f"console.log(JSON.stringify({json.dumps(texts)}.map(t => classifyWording(t, R)[0])));"
        out = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), [hook.classify_wording(t)[0] for t in texts])


# ---------------------------------------------------------------- synthetic fixtures

class TestText(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f = Fixtures.get()
        if "text_first" not in cls.f:
            raise unittest.SkipTest("ffmpeg has no drawtext filter")

    def test_text_first(self):
        h = hook.analyze(self.f["text_first"], timing(90))
        self.assertEqual(h["opening"], "text-first")
        self.assertEqual(h["text"]["first_seen"], 0.0)
        box = h["text"]["boxes"][0]
        self.assertEqual(box["position"], "top")
        self.assertAlmostEqual(box["y"], 0.18, delta=0.04)
        self.assertGreater(box["w"], 0.4)
        self.assertFalse(h["text"]["title_card"])
        self.assertIn("on-screen text (wording not read)", h["labels"])
        self.assertEqual(h["primary"], "text-first")
        hook.set_wording(h, "Would you live here?")
        self.assertEqual(h["primary"], "text-first question")
        self.assertIn("question", h["labels"])
        self.assertTrue(any("question" in t for t in h["tips"]))

    def test_text_joins_later(self):
        h = hook.analyze(self.f["text_late"], timing(90))
        self.assertEqual(h["opening"], "visual-first")
        self.assertAlmostEqual(h["text"]["first_seen"], 1.5, delta=0.11)
        self.assertEqual(h["text"]["boxes"][0]["position"], "bottom")
        self.assertTrue(any("Text joins at" in t for t in h["tips"]))

    def test_title_card(self):
        h = hook.analyze(self.f["card"], timing(90), wording="STOP scrolling")
        self.assertEqual(h["opening"], "text-first")
        self.assertTrue(h["text"]["title_card"])
        self.assertEqual(h["text"]["boxes"][0]["position"], "middle")
        self.assertEqual(h["primary"], "text-first bold statement")
        self.assertEqual(h["motion"]["label"], "still open")
        hook.set_wording(h, "")
        self.assertEqual(h["primary"], "text-first title card")

    def test_no_text_on_busy_picture(self):
        h = hook.analyze(Fixtures.get()["cells"], timing(90))
        self.assertFalse(h["text"]["detected"])
        self.assertEqual(h["opening"], "visual-first")
        for name in ("pan", "zoom"):
            h = hook.analyze(Fixtures.get()[name], timing(60), window=2.0)
            self.assertFalse(h["text"]["detected"], name)

    def test_small_timecode_overlay(self):
        """testsrc2 burns a small timecode into the top-left corner: that is overlay text."""
        h = hook.analyze(Fixtures.get()["busy"], timing(90))
        self.assertEqual(len(h["text"]["boxes"]), 1)
        box = h["text"]["boxes"][0]
        self.assertLess(box["x"] + box["w"], 0.3)
        self.assertLess(box["y"] + box["h"], 0.05)
        self.assertEqual(h["opening"], "text-first")


class TestZoom(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f = Fixtures.get()

    def test_fast_digital_zoom(self):
        h = hook.analyze(self.f["zoom"], timing(60), window=2.0)
        shot = h["zoom"]["shots"][0]
        self.assertTrue(h["zoom"]["fast"])
        self.assertEqual(h["primary"], "fast zoom")
        ev = shot["fast_zooms"][0]
        self.assertEqual(ev["type"], "fast zoom in")
        self.assertTrue(ev["effect"])
        self.assertLess(ev["start"], 0.2)
        self.assertGreater(ev["scale"], 1.4)   # true x2.35 over the clip

    def test_slow_pull_out(self):
        h = hook.analyze(self.f["slow"], timing(60), window=2.0)
        shot = h["zoom"]["shots"][0]
        self.assertFalse(h["zoom"]["fast"])
        self.assertEqual(shot["zoom"], "slow pull-out")
        self.assertAlmostEqual(shot["scale_change"], 0.887, delta=0.05)
        self.assertIn("slow pull-out", h["labels"])

    def test_pan_is_not_a_zoom(self):
        h = hook.analyze(self.f["pan"], timing(60), window=2.0)
        shot = h["zoom"]["shots"][0]
        self.assertEqual(shot["zoom"], "none")
        self.assertEqual(shot["fast_zooms"], [])
        self.assertEqual(shot["camera"], "moving camera")
        self.assertEqual(h["primary"], "visual-first single shot")

    def test_estimate_zoom_direct(self):
        frames2 = hook._decode(self.f["zoom"], hook.S_W, hook.S_H, "gray", 31)
        small = [hook._gray_of_rgb(x) for x in hook._decode(self.f["zoom"], hook.A_W, hook.A_H, "rgb24", 31)]
        z = hook.estimate_zoom(frames2[0], small[6])          # true x e^0.09 = 1.094
        self.assertAlmostEqual(z["scale"], 1.094, delta=0.03)
        z = hook.estimate_zoom(frames2[6], small[6])          # same frame
        self.assertEqual(z["scale"], 1.0)


class TestCutTypes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f = Fixtures.get()

    def test_punch_in(self):
        h = hook.analyze(self.f["punch"], timing(90, [45]))
        c = h["cuts"]["list"][0]
        self.assertEqual(c["type"], "punch-in")
        self.assertAlmostEqual(c["scale"], 1.5, delta=0.12)
        self.assertTrue(h["zoom"]["fast"])
        self.assertEqual(h["primary"], "punch-in")
        self.assertIn("punch-in", h["labels"])

    def test_before_after(self):
        h = hook.analyze(self.f["before_after"], timing(90, [45]))
        c = h["cuts"]["list"][0]
        self.assertEqual(c["type"], "before-after")
        self.assertTrue(h["before_after"]["detected"])
        self.assertEqual(h["before_after"]["at"], 1.5)
        self.assertEqual(h["primary"], "before-and-after")
        roles = {s["index"]: " ".join(s["tips"]) for s in h["slots"]}
        self.assertIn("'before'", roles[1])
        self.assertIn("'after'", roles[2])

    def test_jump_cut(self):
        h = hook.analyze(self.f["jump"], timing(90, [45]))
        self.assertEqual(h["cuts"]["list"][0]["type"], "jump cut")
        self.assertIn("jump cut", h["labels"])
        self.assertFalse(h["before_after"]["detected"])

    def test_real_cut_between_different_shots(self):
        h = hook.analyze(self.f["montage"], timing(120, [15, 30, 45, 60, 75]))
        self.assertTrue(all(c["type"] == "cut" for c in h["cuts"]["list"]), h["cuts"]["list"])

    def test_montage_through_layer1(self):
        """Full chain: Layer 1 (phase-01 CLI) finds the cuts, Layer 2 counts and labels them."""
        res = subprocess.run([sys.executable, CLI, "hook", self.f["montage"], "--json"],
                             capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(res.returncode, 0, res.stderr)
        h = json.loads(res.stdout)["hook"]
        self.assertEqual(h["cuts"]["count"], 5)
        for got, want in zip(h["cuts"]["times"], [0.5, 1.0, 1.5, 2.0, 2.5]):
            self.assertAlmostEqual(got, want, delta=1 / FPS + 1e-6)
        self.assertEqual(h["cuts"]["pace"], "rapid-fire montage")
        self.assertEqual(h["primary"], "visual-first rapid-fire montage")
        self.assertEqual([s["index"] for s in h["slots"]], [1, 2, 3, 4, 5, 6])
        self.assertTrue(h["slots"][-1]["role"].startswith("hook payoff"))
        self.assertAlmostEqual(h["slots"][-1]["in_window"], 0.5, delta=1e-6)

    def test_window(self):
        h = hook.analyze(self.f["montage"], timing(120, [15, 30, 45, 60, 75]), window=1.0)
        self.assertEqual(h["window"]["frames"], 30)
        self.assertEqual(h["cuts"]["count"], 1)       # only the 0.5 s cut is inside 1 s
        for bad in (0.5, 3.5):
            with self.assertRaises(hook.HookError):
                hook.analyze(self.f["montage"], timing(120), window=bad)


# ---------------------------------------------------------------- the reference reel

@unittest.skipUnless(os.path.isfile(REEL), "test reel missing")
class TestReferenceReel(unittest.TestCase):
    """Story_RiversAndRoads.mp4: a 2.50 s single moving shot of a face in profile (the camera
    drifts, tilts, then pulls back and orbits round the head), a hard cut to a passenger,
    no on-screen text (the only text is the Ray-Ban logo printed on the glasses)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="hookreel-")
        cls.tpl = os.path.join(cls.tmp, "tpl.json")
        res = subprocess.run([sys.executable, CLI, "template", REEL, "-o", cls.tpl], capture_output=True,
                             text=True, cwd=ROOT)
        assert res.returncode == 0, res.stderr
        with open(cls.tpl, encoding="utf-8") as f:
            cls.t = json.load(f)
        cls.h = cls.t["hook"]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_labels(self):
        h = self.h
        self.assertEqual(h["window"], {"start": 0.0, "end": 3.0, "frames": 90})
        self.assertEqual(h["cuts"]["count"], 1)
        self.assertEqual(h["cuts"]["times"], [2.5])
        self.assertEqual(h["cuts"]["list"][0]["type"], "cut")
        self.assertEqual(h["opening"], "visual-first")
        self.assertFalse(h["text"]["detected"], "the Ray-Ban logo is scene text, not an overlay")
        self.assertFalse(h["before_after"]["detected"])
        self.assertFalse(h["zoom"]["fast"], "no zoom effect: the scale change is a camera move")
        self.assertEqual(h["zoom"]["shots"][0]["camera"], "moving camera")
        self.assertEqual(h["primary"], "visual-first single shot")
        self.assertEqual([s["index"] for s in h["slots"]], [1, 2])
        self.assertEqual(h["slots"][0]["role"], "hook opener")

    def test_every_reel_cut_is_a_plain_cut(self):
        """All 10 cuts in the reel join different shots: none may be called punch-in,
        before-after or jump cut (false-positive check for the cut classifier)."""
        frames = [c["frame"] for c in self.t["timing"]["cuts"]]
        rgb = hook._decode(REEL, hook.A_W, hook.A_H, "rgb24", max(frames) + 1)
        g2 = hook._decode(REEL, hook.S_W, hook.S_H, "gray", max(frames) + 1)
        kinds = [hook.classify_cut(rgb[f - 1], rgb[f], g2[f - 1], g2[f])["type"] for f in frames]
        self.assertEqual(kinds, ["cut"] * 10)

    def test_template_sections_kept(self):
        self.assertIn("timing", self.t)
        self.assertEqual(len(self.t["template"]["slots"]), 11)
        self.assertEqual(self.t["template"]["frames"], 729)

    def test_wording_and_show_cli(self):
        res = subprocess.run([sys.executable, CLI, "wording", self.tpl, "Why does nobody drive this road?"],
                             capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(res.returncode, 0, res.stderr)
        with open(self.tpl, encoding="utf-8") as f:
            h = json.load(f)["hook"]
        self.assertEqual(h["text"]["wording_type"], "question")
        self.assertEqual(h["primary"], "visual-first single shot")  # no text on screen at the start
        res = subprocess.run([sys.executable, CLI, "show", self.tpl], capture_output=True, text=True, cwd=ROOT)
        self.assertIn("VISUAL-FIRST SINGLE SHOT", res.stdout)
        self.assertIn("-> question", res.stdout)

    def test_check_video(self):
        out = os.path.join(self.tmp, "check.mp4")
        hook_check.render(REEL, self.h, out)
        info = media.probe(out)
        self.assertEqual((info["width"], info["height"]), (1080, 960))
        self.assertEqual(len(list(media.decode_gray(out, 4, 4))), 90)

    def test_snapshot(self):
        out = os.path.join(self.tmp, "page.html")
        t = json.loads(json.dumps(self.t))
        hook.set_wording(t["hook"], "</script><script>alert(1)</script>")
        tpl_path = os.path.join(self.tmp, "evil.json")
        with open(tpl_path, "w", encoding="utf-8") as f:
            json.dump(t, f)
        res = subprocess.run([sys.executable, CLI, "snapshot", tpl_path, out], capture_output=True,
                             text=True, cwd=ROOT)
        self.assertEqual(res.returncode, 0, res.stderr)
        with open(out, encoding="utf-8") as f:
            page = f.read()
        self.assertIn('id="hookPanel"', page)
        self.assertIn('"primary": "visual-first single shot"', page)
        self.assertNotIn("</script><script>alert(1)", page)
        self.assertNotIn("http://", page.split("<body>")[1].replace("http://127.0.0.1", ""))


@unittest.skipUnless(os.path.isfile(REEL), "test reel missing")
class TestServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import reelcopier2
        cls.rc2 = reelcopier2
        cls.tmp = tempfile.mkdtemp(prefix="hooksrv-")
        rc = reelcopier2.rc
        cls.saved = (rc.CACHE, rc.TEMPLATES)
        rc.CACHE, rc.TEMPLATES = os.path.join(cls.tmp, "cache"), os.path.join(cls.tmp, "templates")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.port = s.getsockname()[1]
        cls.httpd = reelcopier2.make_server(cls.port)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.rc2.rc.CACHE, cls.rc2.rc.TEMPLATES = cls.saved
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def req(self, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data,
                                   headers={"Content-Type": "application/json"} if data else {})
        with urllib.request.urlopen(r, timeout=120) as res:
            return res.status, res.read()

    def test_page_template_wording_save(self):
        code, page = self.req("/")
        self.assertEqual(code, 200)
        self.assertIn(b"Layer 2 (hook)", page)
        ref = {"src": "test", "name": os.path.basename(REEL)}
        code, body = self.req(f"/api/template?src=test&name={ref['name']}")
        t = json.loads(body)
        self.assertEqual(t["hook"]["primary"], "visual-first single shot")
        self.assertEqual(len(t["template"]["slots"]), 11)
        code, body = self.req("/api/hook-wording", {"reference": ref, "wording": "Never skip this road!"})
        self.assertEqual(json.loads(body)["text"]["wording_type"], "bold statement")
        code, body = self.req("/api/save-template", {"name": "rivers hook", "reference": ref,
                                                     "hook_wording": "Would you drive this?"})
        with open(json.loads(body)["path"], encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["hook"]["text"]["wording_type"], "question")
        self.assertTrue(json.loads(body)["path"].startswith(self.tmp))


@unittest.skipUnless(os.path.isdir(PHASE02), "phase-02 folder missing")
class TestVendoredLayer1b(unittest.TestCase):
    def test_copies_are_verbatim(self):
        """Layer 1b is reused unchanged (spec: earlier layers aren't rewritten, only extended)."""
        for rel in ("reelcopier1b.py", "layers/media.py", "layers/template.py", "layers/beats.py",
                    "layers/render.py"):
            with open(os.path.join(ROOT, rel), "rb") as a, open(os.path.join(PHASE02, rel), "rb") as b:
                self.assertEqual(hashlib.sha1(a.read()).hexdigest(), hashlib.sha1(b.read()).hexdigest(), rel)


if __name__ == "__main__":
    unittest.main()
