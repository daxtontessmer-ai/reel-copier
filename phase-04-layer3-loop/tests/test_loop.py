"""Layer 3 (loop point) tests. Run from the phase folder:

    python3 -m unittest discover -s tests -v

Synthetic fixtures are generated with ffmpeg into a temp folder. The "scene" is a blurred
Mandelbrot still (and a flipped, hue-shifted copy as a second, different scene). Each fixture
has a known answer: a seamless circular camera move (frame match), a hard-cut reel that
doesn't loop, two different shots with the same / opposite pan (motion match or not), a photo
slideshow that ends on its first photo, and three soundtracks (speech-like rhythm running
through the seam, the same faded out, a steady tone).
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
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")

from layers import loop, loop_check, loop_render, media  # noqa: E402
from layers import template as tpl  # noqa: E402

REEL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")
PHASE03 = os.path.join(os.path.dirname(ROOT), "phase-03-layer2-hook")
CLI = os.path.join(ROOT, "reelcopier3.py")
FFMPEG = media.find_tool("ffmpeg")
W, H, FPS = 540, 960, 30


def ff(*args):
    subprocess.run([FFMPEG, "-y", "-v", "error", "-nostdin", *args], check=True, capture_output=True)


def enc(out, frames=90):
    return ["-frames:v", str(frames), "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p",
            "-r", str(FPS), out]


def timing(frames, cuts=()):
    b = [0, *cuts, frames]
    return {"fps": float(FPS), "frames": frames, "width": W, "height": H,
            "clips": [{"index": i + 1, "start_frame": b[i]} for i in range(len(b) - 1)]}


def cli(*args, check=True):
    res = subprocess.run([sys.executable, CLI, *args], capture_output=True, text=True, cwd=ROOT)
    if check and res.returncode != 0:
        raise AssertionError(f"CLI {args} failed:\n{res.stderr}")
    return res


class Fixtures:
    tmp = None
    files = {}

    @classmethod
    def get(cls):
        if cls.tmp:
            return cls.files
        cls.tmp = tempfile.mkdtemp(prefix="loop-tests-")
        p = lambda name: os.path.join(cls.tmp, name)  # noqa: E731
        f = cls.files
        ff("-f", "lavfi", "-i", "mandelbrot=s=1080x960:maxiter=200", "-frames:v", "1",
           "-vf", "scale=2160:1920,gblur=sigma=3", p("scene_a.png"))
        ff("-i", p("scene_a.png"), "-vf", "hflip,vflip,hue=h=140:s=1.4,eq=brightness=0.06", p("scene_b.png"))
        a, b = p("scene_a.png"), p("scene_b.png")

        # seamless circle: frame 90 would equal frame 0
        f["circle"] = p("circle.mp4")
        ff("-framerate", str(FPS), "-loop", "1", "-i", a, "-vf",
           f"crop={W}:{H}:'500+240*sin(2*PI*n/90)':'400+240*cos(2*PI*n/90)'", *enc(f["circle"]))

        # pan right on A for 45 frames, hard cut to B panning the other way: no loop
        f["noloop"] = p("noloop.mp4")
        ff("-framerate", str(FPS), "-loop", "1", "-i", a, "-framerate", str(FPS), "-loop", "1", "-i", b, "-filter_complex",
           f"[0:v]crop={W}:{H}:'200+n*6':300,trim=end_frame=45,setpts=PTS-STARTPTS[x];"
           f"[1:v]crop={W}:{H}:'900-n*6':500,trim=end_frame=45,setpts=PTS-STARTPTS[y];"
           f"[x][y]concat=n=2:v=1:a=0,fps={FPS}[v]", "-map", "[v]", *enc(f["noloop"]))

        # different shots, same fast pan at both ends: motion match (and the opposite pan: none)
        for name, sign in (("motion", 1), ("antimotion", -1)):
            f[name] = p(name + ".mp4")
            bx = "300+n*14" if sign > 0 else "1200-n*14"
            ff("-framerate", str(FPS), "-loop", "1", "-i", a, "-framerate", str(FPS), "-loop", "1", "-i", b, "-filter_complex",
               f"[0:v]crop={W}:{H}:'300+n*14':300,trim=end_frame=45,setpts=PTS-STARTPTS[x];"
               f"[1:v]crop={W}:{H}:'{bx}':700,trim=end_frame=45,setpts=PTS-STARTPTS[y];"
               f"[x][y]concat=n=2:v=1:a=0,fps={FPS}[v]", "-map", "[v]", *enc(f[name]))

        # photo slideshow A, B, A (ends on the photo it opens with)
        f["slideshow"] = p("slideshow.mp4")
        ff("-framerate", str(FPS), "-loop", "1", "-i", a, "-framerate", str(FPS), "-loop", "1", "-i", b, "-filter_complex",
           f"[0:v]crop={W}:{H}:400:300,split=2[p1][p3];[1:v]crop={W}:{H}:400:300[p2];"
           f"[p1]trim=end_frame=30,setpts=PTS-STARTPTS[s1];[p2]trim=end_frame=30,setpts=PTS-STARTPTS[s2];"
           f"[p3]trim=end_frame=30,setpts=PTS-STARTPTS[s3];[s1][s2][s3]concat=n=3:v=1:a=0,fps={FPS}[v]",
           "-map", "[v]", *enc(f["slideshow"]))

        # soundtracks on the no-loop picture (3 s)
        speech = "anoisesrc=d=3:c=pink:r=48000:a=0.6:seed=7,volume='0.08+0.92*pow(sin(2*PI*2*t),2)':eval=frame"
        switch = ("sine=f=440:d=1.5:r=48000,volume=0.3[s0];anoisesrc=d=1.5:c=pink:r=48000:a=0.6:seed=3,"
                  "volume='0.08+0.92*pow(sin(2*PI*2*t),2)':eval=frame[s1];[s0][s1]concat=n=2:v=0:a=1")
        for name, af in (("speech", speech), ("speechfade", speech + ",afade=t=out:st=2.4:d=0.6"),
                         ("tone", "sine=f=440:d=3:r=48000,volume=0.5"), ("switch", switch)):
            f[name] = p(name + ".mp4")
            ff("-i", f["noloop"], "-f", "lavfi", "-i", af, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
               "-c:a", "aac", "-b:a", "128k", "-shortest", f[name])

        # "my clips" for render tests: a 4 s pan (slot 1, with pre-roll) and testsrc2
        f["clip_pan"] = p("clip_pan.mp4")
        ff("-framerate", str(FPS), "-loop", "1", "-i", a, "-vf", f"crop={W}:{H}:'100+n*5':200", *enc(f["clip_pan"], 120))
        f["clip_test"] = p("clip_test.mp4")
        ff("-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:r={FPS}", *enc(f["clip_test"], 120))
        f["logo"] = p("logo.png")
        ff("-f", "lavfi", "-i", "color=c=white:s=200x200", "-frames:v", "1", f["logo"])
        f["chime"] = p("chime.wav")
        ff("-f", "lavfi", "-i", "sine=f=880:d=3:r=48000", f["chime"])
        return f


def analyze(name, cuts=(), frames=90):
    return loop.analyze(Fixtures.get()[name], {"timing": timing(frames, cuts)})


def filled_template(cuts=(45,), slot1=("clip_pan", 1.0), slot2=("clip_test", 0.0), card=True):
    f = Fixtures.get()
    t = tpl.build({"timing": timing(90, cuts)}, end_text="Brand", fps="30/1")
    t["template"]["end_card"]["enabled"] = card
    if slot1:
        tpl.fill(t, 1, f[slot1[0]], slot1[1])
    if slot2 and len(t["template"]["slots"]) > 1:
        tpl.fill(t, 2, f[slot2[0]], slot2[1])
    return t


def first_last(path):
    count, first, last, _ = loop.read_ends(path, n=2)
    return count, first[0], last[-1]


class TestDetection(unittest.TestCase):
    def test_seamless_circle_is_frame_match(self):
        L = analyze("circle")
        self.assertEqual(L["verdict"], "loops")
        self.assertIn("frame match", L["types"])
        self.assertLess(L["seam"]["ratio"], 2.0)
        self.assertTrue(L["loops"])
        self.assertEqual(L["plan"]["mode"], "overlay")

    def test_hard_cut_reel_does_not_loop(self):
        L = analyze("noloop", cuts=(45,))
        self.assertEqual(L["verdict"], "no loop")
        self.assertEqual(L["types"], [])
        self.assertGreater(L["seam"]["ratio"], 5)
        self.assertIsNotNone(L["seam"]["cut_level"])
        self.assertEqual(L["plan"]["mode"], "end")
        self.assertFalse(L["audio"]["has_audio"])

    def test_same_pan_both_ends_is_motion_match(self):
        L = analyze("motion", cuts=(45,))
        self.assertIn("motion match", L["types"])
        self.assertNotIn("frame match", L["types"])
        self.assertEqual(L["verdict"], "loops")
        self.assertGreater(L["motion"]["cos"], 0.9)
        self.assertGreater(L["motion"]["end"]["speed"], loop.MOTION_MIN)

    def test_opposite_pan_is_not_a_loop(self):
        L = analyze("antimotion", cuts=(45,))
        self.assertEqual(L["verdict"], "no loop")
        self.assertLess(L["motion"]["cos"], -0.9)

    def test_slideshow_ending_on_first_photo(self):
        L = analyze("slideshow", cuts=(30, 60))
        self.assertIn("frame match", L["types"])
        self.assertLess(L["seam"]["diff"], 2.0)

    def test_speech_like_audio_through_the_seam(self):
        L = analyze("speech", cuts=(45,))
        a = L["audio"]
        self.assertTrue(a["end_active"] and a["start_active"], a)
        self.assertTrue(a["speech_like"], a)
        self.assertTrue(a["wrap"], a)
        self.assertEqual(L["verdict"], "possible loop")   # audio alone never says "loops"
        self.assertIn("sentence wrap (audio)", L["types"])
        self.assertEqual(L["plan"]["mode"], "end")

    def test_faded_out_audio_does_not_wrap(self):
        a = analyze("speechfade", cuts=(45,))["audio"]
        self.assertFalse(a["end_active"])
        self.assertFalse(a["wrap"])

    def test_sound_that_changes_at_the_seam_does_not_wrap(self):
        a = analyze("switch", cuts=(45,))["audio"]   # tone at the start, speech-like noise at the end
        self.assertTrue(a["end_active"] and a["start_active"])
        self.assertFalse(a["continuous"], a)
        self.assertFalse(a["wrap"])

    def test_steady_tone_is_not_speech(self):
        L = analyze("tone", cuts=(45,))
        self.assertFalse(L["audio"]["speech_like"])
        self.assertEqual(L["verdict"], "no loop")

    def test_override_and_back(self):
        L = analyze("noloop", cuts=(45,))
        loop.set_override(L, "loop")
        self.assertTrue(L["loops"])
        self.assertEqual(L["types"], ["marked as looping"])
        self.assertEqual(L["plan"]["mode"], "overlay")
        loop.set_override(L, None)
        self.assertEqual(L["verdict"], "no loop")
        with self.assertRaises(loop.LoopError):
            loop.set_override(L, "maybe")

    def test_resolve_mode(self):
        yes, no = {"loops": True}, {"loops": False}
        self.assertEqual(loop.resolve_mode(yes, "auto"), "overlay")
        self.assertEqual(loop.resolve_mode(no, "auto"), "end")
        self.assertEqual(loop.resolve_mode(yes, "bridge", card_enabled=False), "off")
        self.assertEqual(loop.resolve_mode(None, "auto"), "end")
        with self.assertRaises(loop.LoopError):
            loop.resolve_mode(yes, "sideways")

    def test_thumbs_are_jpeg_data_uris(self):
        L = analyze("circle")
        for k in ("last", "first"):
            self.assertTrue(L["thumbs"][k].startswith("data:image/jpeg;base64,/9j/"))


@unittest.skipUnless(os.path.isfile(REEL), "reference reel missing")
class TestReferenceReel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = tpl.cuts_from_video(REEL)
        cls.L = loop.analyze(REEL, cls.t)

    def test_rivers_does_not_loop(self):
        L = self.L
        self.assertEqual(L["verdict"], "no loop")    # ends on mountains, opens on a face close-up
        self.assertEqual(L["frames"], 729)
        self.assertGreater(L["seam"]["ratio"], 10)
        self.assertGreater(L["seam"]["vs_cut"], 0.8)  # the wrap is as big as the reel's real cuts
        self.assertLess(L["seam"]["colour"], 0.5)
        self.assertFalse(L["audio"]["end_active"])   # the soundtrack has ended by the last frame
        self.assertEqual(L["plan"]["mode"], "end")

    def test_every_real_cut_is_bigger_than_ordinary_steps(self):
        self.assertGreater(self.L["seam"]["cut_level"], 8 * self.L["seam"]["step"])


class TestRender(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="loop-render-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def out(self, name):
        return os.path.join(self.tmp, name)

    def test_end_mode_is_plain_1b_and_not_smooth(self):
        t = filled_template()
        t["loop"] = analyze("noloop", cuts=(45,))
        info = loop_render.render(t, self.out("end.mp4"), mode="auto", preset="ultrafast")
        self.assertEqual(info["mode"], "end")
        self.assertEqual(info["frames"], 150)
        self.assertFalse(info["seam"]["smooth"])
        self.assertEqual(first_last(info["path"])[0], 150)

    def test_bridge_dissolves_card_into_slot1_preroll(self):
        t = filled_template()
        info = loop_render.render(t, self.out("bridge.mp4"), mode="bridge", blend=0.5, preset="ultrafast")
        self.assertEqual(info["frames"], 150)                 # 90 + 2 s end card
        self.assertEqual(info["blend_frames"], 15)
        self.assertIn("pre-roll", info["lead_in"])
        self.assertTrue(info["seam"]["smooth"], info["seam"])
        self.assertFalse(info["seam_without_loop_pass"]["smooth"])
        n, first, last = first_last(info["path"])
        self.assertEqual(n, 150)
        # last frame = the clip frame just before the in-point (1.0 s -> frame 29)
        clip = list(media.decode_rgb(Fixtures.get()["clip_pan"], loop.A_W, loop.A_H))
        self.assertLess(loop.compare(last, clip[29])["mad"], 3.0)
        self.assertLess(loop.compare(first, clip[30])["mad"], 3.0)

    def test_overlay_keeps_length_shows_card_and_sound(self):
        f = Fixtures.get()
        t = filled_template()
        card = t["template"]["end_card"]
        card.update(background="#ff0000", logo=f["logo"], audio=f["chime"])
        t["loop"] = analyze("circle")
        info = loop_render.render(t, self.out("overlay.mp4"), mode="auto", preset="ultrafast")
        self.assertEqual(info["mode"], "overlay")
        self.assertEqual(info["frames"], 90)                  # no extra slot
        self.assertAlmostEqual(info["overlay"]["start"], 1.0)
        self.assertTrue(info["seam"]["smooth"], info["seam"])
        frames = list(media.decode_rgb(info["path"], 54, 96))
        self.assertEqual(len(frames), 90)

        def px(fr, x, y):
            i = (y * 54 + x) * 3
            return fr[i:i + 3]
        r, g, b = px(frames[60], 8, 36)                       # panel edge, mid-card
        self.assertGreater(r, 180)
        self.assertLess(max(g, b), 90)
        self.assertNotEqual(px(frames[15], 8, 36), px(frames[60], 8, 36))
        r, g, b = px(frames[89], 8, 36)                       # faded out by the wrap
        self.assertLess(r - max(g, b), 60)
        # sound only under the card
        pcm = subprocess.run([FFMPEG, "-v", "error", "-i", info["path"], "-ac", "1", "-ar", "8000",
                              "-f", "s16le", "-"], capture_output=True, check=True).stdout
        from array import array
        a = array("h"); a.frombytes(pcm)
        early, late = a[:int(0.9 * 8000)], a[int(1.2 * 8000):int(2.5 * 8000)]
        self.assertLess(max(abs(v) for v in early), 50)
        self.assertGreater(max(abs(v) for v in late), 1500)

    def test_off_mode_with_empty_slot1_holds_first_frame(self):
        t = filled_template(slot1=None, card=False)
        t["loop"] = analyze("circle")
        info = loop_render.render(t, self.out("off.mp4"), mode="auto", preset="ultrafast")
        self.assertEqual(info["mode"], "off")
        self.assertEqual(info["frames"], 90)
        self.assertIn("hold of the first frame", info["lead_in"])
        n, first, last = first_last(info["path"])
        self.assertLess(loop.compare(last, first)["mad"], 2.0)
        self.assertTrue(info["seam"]["smooth"])

    def test_short_preroll_warns_and_holds(self):
        t = filled_template(slot1=("clip_pan", 0.2))
        info = loop_render.render(t, self.out("short.mp4"), mode="overlay", blend=0.5, preset="ultrafast")
        self.assertTrue(any("in-point" in w for w in info["warnings"]))
        self.assertTrue(info["seam"]["smooth"])

    def test_blend_is_clamped_to_last_slot(self):
        t = filled_template(cuts=(80,))                       # last slot is 10 frames
        info = loop_render.render(t, self.out("clamp.mp4"), mode="off", blend=1.0, preset="ultrafast",
                                  cover=False)
        self.assertEqual(info["blend_frames"], 9)
        self.assertTrue(any("shortened" in w for w in info["warnings"]))

    def test_check_video(self):
        f = Fixtures.get()
        out = loop_check.render(f["circle"], f["noloop"], self.out("check.mp4"))
        info = media.probe(out)
        self.assertEqual((info["width"], info["height"]), (1080, 960))
        self.assertEqual(len(list(media.decode_gray(out, 8, 8))), 180)


class TestCLIAndPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="loop-cli-")
        cls.f = Fixtures.get()
        cls.tplp = os.path.join(cls.tmp, "tpl.json")
        cli("template", cls.f["noloop"], "-o", cls.tplp, "--end-text", "</script><b>x")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_template_has_all_layers(self):
        t = tpl.load(self.tplp)
        self.assertEqual([s["frames"] for s in t["template"]["slots"]], [45, 45])  # Layer 1 found the cut
        self.assertIn("hook", t)
        self.assertEqual(t["loop"]["verdict"], "no loop")

    def test_loop_json_and_out(self):
        out = os.path.join(self.tmp, "loop.json")
        res = cli("loop", self.f["circle"], "--json", "-o", out)
        data = json.loads(res.stdout)
        self.assertEqual(data["loop"]["verdict"], "loops")
        self.assertEqual(tpl.load(out)["loop"]["verdict"], "loops")
        res = cli("loop", self.tplp)
        self.assertIn("NO LOOP", res.stdout)

    def test_assume_show_render_seam(self):
        p = os.path.join(self.tmp, "tpl2.json")
        shutil.copyfile(self.tplp, p)
        self.assertIn("LOOPS", cli("assume", p, "loop").stdout)
        self.assertEqual(tpl.load(p)["loop"]["override"], "loop")
        self.assertIn("Loop point", cli("show", p).stdout)
        subprocess.run([sys.executable, os.path.join(ROOT, "reelcopier1b.py"), "fill", p, "1",
                        self.f["clip_pan"], "--in", "1.0"], check=True, capture_output=True, cwd=ROOT)
        mp4, res_json = os.path.join(self.tmp, "r.mp4"), os.path.join(self.tmp, "r.json")
        res = cli("render", p, "-o", mp4, "--preset", "ultrafast", "--result", res_json)
        self.assertIn("mode overlay", res.stdout)
        self.assertIn("SMOOTH", res.stdout)
        info = tpl.load(res_json)
        self.assertEqual(info["frames"], 90)
        self.assertTrue(os.path.isfile(info["cover"]))
        self.assertIn("SMOOTH", cli("seam", mp4).stdout)
        self.assertIn("NOT smooth", cli("seam", self.f["noloop"]).stdout)
        cli("assume", p, "auto")
        self.assertIsNone(tpl.load(p)["loop"]["override"])

    def test_errors(self):
        res = cli("loop", "/no/such.mp4", check=False)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("no such file", res.stderr)
        res = cli("render", self.tplp, "-o", "/tmp/x.mp4", "--mode", "sideways", check=False)
        self.assertNotEqual(res.returncode, 0)

    def test_snapshot_page(self):
        out = os.path.join(self.tmp, "snap.html")
        cli("snapshot", self.tplp, out)
        page = open(out, encoding="utf-8").read()
        self.assertIn('id="loopPanel"', page)
        self.assertIn("Layer 3 (loop)", page)
        self.assertNotIn("</script><b>x", page)              # end text can't close the script
        self.assertIn('"verdict": "no loop"', page)


class TestServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import reelcopier1b as rc
        import reelcopier3 as app
        cls.rc = rc
        cls.tmp = tempfile.mkdtemp(prefix="loop-server-")
        f = Fixtures.get()
        reels = os.path.join(cls.tmp, "reels")
        os.makedirs(reels)
        shutil.copyfile(f["circle"], os.path.join(reels, "circle.mp4"))
        cls.saved = (dict(rc.SOURCES), rc.CACHE, rc.RENDERS, rc.TEMPLATES)
        rc.SOURCES["test"] = reels
        rc.CACHE = os.path.join(cls.tmp, "cache")
        rc.RENDERS = rc.SOURCES["render"] = os.path.join(cls.tmp, "renders")
        rc.TEMPLATES = os.path.join(cls.tmp, "templates")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.port = s.getsockname()[1]
        cls.httpd = app.make_server(cls.port)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        rc = cls.rc
        rc.SOURCES.clear(); rc.SOURCES.update(cls.saved[0])
        rc.CACHE, rc.RENDERS, rc.TEMPLATES = cls.saved[1:]
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def get(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=120) as r:
            return r.read()

    def post(self, path, body):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read())

    def test_page_template_assume_render_save(self):
        self.assertIn(b'id="loopPanel"', self.get("/"))
        t = json.loads(self.get("/api/template?src=test&name=circle.mp4"))
        self.assertEqual(t["loop"]["verdict"], "loops")
        self.assertIn("hook", t)
        ref = {"src": "test", "name": "circle.mp4"}
        L = self.post("/api/loop-assume", {"reference": ref, "loop_assume": "no-loop"})
        self.assertEqual(L["verdict"], "no loop")
        L = self.post("/api/loop-assume", {"reference": ref, "loop_assume": "auto"})
        self.assertEqual(L["verdict"], "loops")
        r = self.post("/api/render", {"reference": ref, "fills": {}, "end_card": {"enabled": True, "text": "B"},
                                      "loop": {"enabled": True, "mode": "bridge", "blend": 0.4}})
        self.assertEqual((r["mode"], r["frames"]), ("bridge", 150))
        self.assertTrue(r["seam"]["smooth"])
        self.assertTrue(self.get(r["url"])[:12].find(b"ftyp") >= 0)
        r = self.post("/api/render", {"reference": ref, "fills": {}, "end_card": {"enabled": True},
                                      "loop": {"enabled": False, "mode": "overlay"}})
        self.assertEqual((r["mode"], r["frames"]), ("end", 150))    # Loop layer off -> plain 1b
        s = self.post("/api/save-template", {"name": "circle loop", "reference": ref,
                                             "loop": {"mode": "bridge", "blend": 0.3}, "loop_assume": "loop"})
        saved = tpl.load(s["path"])
        self.assertEqual(saved["loop"]["plan"]["mode"], "bridge")
        self.assertEqual(saved["loop"]["override"], "loop")


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestPageRules(unittest.TestCase):
    def test_js_mode_rules_match_python(self):
        import re
        page = open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8").read()
        fn = re.search(r"function loopMode\(\) \{.*?\n\}", page, re.S).group(0)
        cases = [(loops, mode, on, card) for loops in (True, False) for mode in loop.MODES
                 for on in (True, False) for card in (True, False)]
        js = ("const T = {loop: {}}; let card = {}; let _on = true, _mode = 'auto';\n"
              "const $ = id => ({checked: _on, value: _mode}); const loopOn = () => _on;\n" + fn + "\n"
              f"const cases = {json.dumps(cases)};\n"
              "console.log(JSON.stringify(cases.map(([l, m, on, c]) => { T.loop.loops = l; _mode = m; _on = on;"
              " card.enabled = c; return loopMode(); })));")
        got = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        want = [loop.resolve_mode({"loops": l}, m, c) if on else "end" for l, m, on, c in cases]
        self.assertEqual(got, want)


class TestVendoredCopies(unittest.TestCase):
    def test_earlier_layers_are_verbatim(self):
        for rel in ("reelcopier1b.py", "reelcopier2.py", "layers/media.py", "layers/template.py",
                    "layers/beats.py", "layers/render.py", "layers/hook.py", "layers/hook_check.py"):
            with open(os.path.join(ROOT, rel), "rb") as a, open(os.path.join(PHASE03, rel), "rb") as b:
                self.assertEqual(hashlib.sha1(a.read()).hexdigest(), hashlib.sha1(b.read()).hexdigest(), rel)


def tearDownModule():
    if Fixtures.tmp:
        shutil.rmtree(Fixtures.tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
