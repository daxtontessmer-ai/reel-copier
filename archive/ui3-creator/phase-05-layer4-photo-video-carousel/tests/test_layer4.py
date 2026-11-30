"""Layer 4 (photo or video + carousel add-on) tests. Run from the phase folder:

    python3 -m unittest discover -s tests -v

Synthetic fixtures are generated with ffmpeg into a temp folder, each with a known answer:
  reel slots   a still photo, a Ken Burns zoom-in, a photo panning right, a parallax "video"
               (two layers moving at different speeds + grain), a still with a subject moving
  carousels    white title on a solid colour (4:5), black text in a white label box on a
               fractal "photo", a left-aligned regular-weight paragraph plus a right-aligned
               bold title (1:1), a no-text photo slide, and a phone screenshot of slide 1
"""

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

from layers import carousel as car  # noqa: E402
from layers import media  # noqa: E402
from layers import media_type as mt  # noqa: E402
from layers import template as tpl  # noqa: E402

REEL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")
PHASE04 = os.path.join(os.path.dirname(ROOT), "phase-04-layer3-loop")
CLI = os.path.join(ROOT, "reelcopier4.py")
FFMPEG = media.find_tool("ffmpeg")
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
REGULAR = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
W, H, FPS = 540, 960, 30
TMP = None
F = {}


def ff(*args):
    subprocess.run([FFMPEG, "-y", "-v", "error", "-nostdin", *args], check=True, capture_output=True)


def enc(out, frames):
    return ["-frames:v", str(frames), "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS), out]


def cli(*args, check=True):
    res = subprocess.run([sys.executable, CLI, *args], capture_output=True, text=True, cwd=ROOT)
    if check and res.returncode != 0:
        raise AssertionError(f"CLI {args} failed:\n{res.stderr}")
    return res


def p(name):
    return os.path.join(TMP, name)


def setUpModule():
    global TMP
    TMP = tempfile.mkdtemp(prefix="l4test_")
    # a detailed still: blurred fractal, and a hue-shifted flipped copy as a second layer
    ff("-f", "lavfi", "-i", "mandelbrot=s=1600x2400:start_scale=0.6", "-vf", "gblur=sigma=2", "-frames:v", "1", p("scene.png"))
    ff("-i", p("scene.png"), "-vf", "hflip,hue=h=150,scale=500:700", "-frames:v", "1", p("layer.png"))
    # --- reel slot fixtures (540x960 @ 30 fps)
    ff("-loop", "1", "-i", p("scene.png"), "-vf", f"scale={W}:{H}", *enc(p("photo_still.mp4"), 45))
    ff("-loop", "1", "-i", p("scene.png"), "-vf",
       f"scale=1080:1920,zoompan=z='1+0.003*on':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={FPS}",
       *enc(p("photo_zoom.mp4"), 45))
    ff("-loop", "1", "-i", p("scene.png"), "-vf", f"scale=800:1200,crop={W}:{H}:x='20+t*60':y=100", *enc(p("photo_pan.mp4"), 45))
    ff("-loop", "1", "-i", p("scene.png"), "-loop", "1", "-i", p("layer.png"), "-filter_complex",
       f"[0:v]scale=800:1200,crop={W}:{H}:x='20+t*40':y=100[bg];[bg][1:v]overlay=x='-200+t*400':y='250+20*sin(t*7)',"
       "noise=alls=8:allf=t", *enc(p("video_parallax.mp4"), 45))
    ff("-loop", "1", "-i", p("scene.png"), "-f", "lavfi", "-i", "color=c=red:s=120x200", "-filter_complex",
       f"[0:v]scale={W}:{H}[b];[b][1:v]overlay=x='60+t*240':y=500", *enc(p("video_subject.mp4"), 45))
    # a 3-slot "reel": zoom photo | parallax video | still photo (45 + 45 + 30 frames)
    with open(p("list.txt"), "w") as f:
        for n in ("photo_zoom.mp4", "video_parallax.mp4", "photo_still.mp4"):
            f.write(f"file '{p(n)}'\n")
    ff("-f", "concat", "-safe", "0", "-i", p("list.txt"), "-vf", "trim=end_frame=120", *enc(p("reel3.mp4"), 120))
    # fill material
    ff("-i", p("video_parallax.mp4"), "-t", "0.8", "-c:v", "libx264", "-pix_fmt", "yuv420p", p("short.mp4"))
    ff("-i", p("scene.png"), "-vf", "scale=1080:1350", "-frames:v", "1", p("my_photo.jpg"))
    # --- carousel fixtures
    ff("-f", "lavfi", "-i", "color=c=0x1e3a5f:s=1080x1350", "-vf",
       f"drawtext=fontfile={BOLD}:text='5 PLACES YOU':fontsize=96:fontcolor=white:x=(w-text_w)/2:y=200,"
       f"drawtext=fontfile={BOLD}:text='MUST SEE':fontsize=96:fontcolor=white:x=(w-text_w)/2:y=315",
       "-frames:v", "1", p("c1.png"))
    ff("-i", p("scene.png"), "-vf", "scale=1080:1350,drawbox=x=60:y=1100:w=620:h=130:color=white@1:t=fill,"
       f"drawtext=fontfile={BOLD}:text='Day 1 in Paris':fontsize=72:fontcolor=black:x=90:y=1130",
       "-frames:v", "1", "-q:v", "2", p("c2.jpg"))
    ff("-i", p("scene.png"), "-vf", "scale=1080:1350", "-frames:v", "1", "-q:v", "2", p("c3.jpg"))
    ff("-f", "lavfi", "-i", "color=c=0xf5f0e6:s=1080x1080", "-vf",
       f"drawtext=fontfile={REGULAR}:text='Pack light and':fontsize=60:fontcolor=0x222222:x=100:y=500,"
       f"drawtext=fontfile={REGULAR}:text='leave room for':fontsize=60:fontcolor=0x222222:x=100:y=575,"
       f"drawtext=fontfile={REGULAR}:text='surprises':fontsize=60:fontcolor=0x222222:x=100:y=650,"
       f"drawtext=fontfile={BOLD}:text='TIP 3':fontsize=110:fontcolor=0xd94f2b:x=w-text_w-100:y=150",
       "-frames:v", "1", p("sq.png"))
    ff("-i", p("c1.png"), "-vf", "scale=1170:1462,pad=1170:2532:0:300:white,"
       f"drawtext=fontfile={BOLD}:text='travelwithdax':fontsize=40:fontcolor=black:x=120:y=220,"
       f"drawtext=fontfile={BOLD}:text='1,234 likes':fontsize=36:fontcolor=black:x=40:y=1880",
       "-frames:v", "1", p("shot1.png"))
    F["section"] = None


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


def reel3_template():
    timing = {"fps": float(FPS), "frames": 120, "width": W, "height": H,
              "clips": [{"index": 1, "start_frame": 0}, {"index": 2, "start_frame": 45},
                        {"index": 3, "start_frame": 90}]}
    t = tpl.build(timing, fps="30/1")
    t["reference"] = p("reel3.mp4")
    return t


def classify(name):
    w, h = mt.analysis_size(W, H)
    frames = mt.decode(p(name), w, h)
    m = mt.measure(frames, mt.pair_indices(0, len(frames)), w, h, FPS)
    return mt.decide(m), mt.motion_label(mt.decide(m)[0], m), m


# ====================================================================== photo or video

class TestClassifier(unittest.TestCase):
    def test_still_photo(self):
        (kind, conf), motion, m = classify("photo_still.mp4")
        self.assertEqual((kind, conf, motion), ("photo", "high", "still"))
        self.assertGreaterEqual(m["still"], 0.8)

    def test_ken_burns_zoom_is_photo_zooming_in(self):
        (kind, conf), motion, m = classify("photo_zoom.mp4")
        self.assertEqual(kind, "photo")
        self.assertIn("zoom in", motion)
        self.assertLess(m["residual"], mt.PHOTO_MAX)
        self.assertGreater(m["difference"], 0.3)       # it does move ...
        self.assertGreater(m["zoom_rate"], 0.05)       # ... about 9 %/s

    def test_panning_photo(self):
        (kind, _), motion, m = classify("photo_pan.mp4")
        self.assertEqual(kind, "photo")
        self.assertEqual(motion, "pan right")
        self.assertAlmostEqual(m["pan"][0], 60 / W, delta=0.04)   # 60 px/s of 540

    def test_parallax_video(self):
        (kind, conf), _, m = classify("video_parallax.mp4")
        self.assertEqual((kind, conf), ("video", "high"))
        self.assertGreater(m["residual"], mt.SURE_VIDEO)

    def test_subject_moving_in_still_frame_is_video(self):
        (kind, conf), _, m = classify("video_subject.mp4")
        self.assertEqual(kind, "video")
        self.assertGreaterEqual(m["local"], mt.LOCAL_MIN)

    def test_fit_recovers_known_zoom_and_shift(self):
        w, h = mt.analysis_size(W, H)
        a = mt.decode(p("photo_still.mp4"), w, h)[0]
        xs = [x for y in range(h) for x in range(w)]
        ys = [y for y in range(h) for x in range(w)]
        b = [int(round(v)) for v in mt._warp(a, w, h, 0.97, 1.3, -0.8, xs, ys)]
        r, s, tx, ty, _ = mt.fit(a, b, w, h)
        self.assertAlmostEqual(s, 0.97, delta=0.004)
        self.assertAlmostEqual(tx, 1.3, delta=0.15)
        self.assertAlmostEqual(ty, -0.8, delta=0.15)
        self.assertLess(r, 0.6)

    def test_pair_indices(self):
        self.assertEqual(mt.pair_indices(0, 1), [])
        self.assertEqual(mt.pair_indices(10, 2), [10])
        ks = mt.pair_indices(100, 75)
        self.assertEqual(len(ks), mt.PAIRS)
        self.assertTrue(all(100 < k and k + mt.STRIDE < 175 for k in ks))
        self.assertIsNone(mt.measure([], [], 4, 4, 30))
        self.assertEqual(mt.decide(None), ("video", "none"))


class TestTemplate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = reel3_template()
        cls.t["media_type"] = mt.analyze(p("reel3.mp4"), cls.t)

    def test_slots_labelled(self):
        sec = self.t["media_type"]
        self.assertEqual([e["type"] for e in sec["slots"]], ["photo", "video", "photo"])
        self.assertEqual(sec["counts"], {"photo": 2, "video": 1})
        self.assertIn("zoom in", sec["slots"][0]["motion"])
        self.assertEqual(sec["slots"][2]["motion"], "still")
        self.assertEqual(sec["slots"][1]["min_clip"], 1.5)
        self.assertIn("1 video slot, 2 photo slots", sec["summary"])

    def test_override(self):
        sec = json.loads(json.dumps(self.t["media_type"]))
        e = mt.set_override(sec, 2, "photo")
        self.assertEqual((e["type"], e["detected"], e["override"]), ("photo", "video", "photo"))
        self.assertEqual(sec["counts"]["photo"], 3)
        mt.set_override(sec, 2, None)
        self.assertEqual(sec["slots"][1]["type"], "video")
        with self.assertRaises(mt.MediaTypeError):
            mt.set_override(sec, 9, "photo")
        with self.assertRaises(mt.MediaTypeError):
            mt.set_override(sec, 1, "gif")

    def test_fill_checks(self):
        t = json.loads(json.dumps(self.t))
        tpl.fill(t, 1, p("photo_still.mp4"))          # video into a PHOTO slot
        tpl.fill(t, 2, p("my_photo.jpg"))             # photo into a VIDEO slot
        tpl.fill(t, 3, p("my_photo.jpg"))             # photo into a PHOTO slot: fine
        codes = {(w["slot"], w["code"]) for w in mt.check_template(t, deep=False)}
        self.assertEqual(codes, {(1, "wrong_type"), (2, "wrong_type")})
        tpl.fill(t, 2, p("short.mp4"))                # 0.8 s clip, slot needs 1.5 s
        ws = [w for w in mt.check_template(t) if w["slot"] == 2]
        self.assertEqual([w["code"] for w in ws], ["too_short"])
        self.assertAlmostEqual(ws[0]["short_by"], 0.7, delta=0.05)
        self.assertIn("1.50 s", ws[0]["message"])
        tpl.fill(t, 2, p("video_parallax.mp4"), in_point=5.0)  # in-point past the end
        self.assertEqual([w["code"] for w in mt.check_template(t) if w["slot"] == 2], ["bad_in"])
        tpl.fill(t, 2, p("photo_still.mp4"))          # a "video" that is really a still
        self.assertEqual([w["code"] for w in mt.check_template(t) if w["slot"] == 2], ["looks_still"])
        tpl.fill(t, 2, p("video_parallax.mp4"))       # the right thing
        self.assertEqual([w for w in mt.check_template(t) if w["slot"] == 2], [])


class TestReferenceReel(unittest.TestCase):
    @unittest.skipUnless(os.path.isfile(REEL), "reference reel missing")
    def test_every_slot_of_the_reference_is_video(self):
        t = tpl.load(os.path.join(PHASE04, "outputs", "rivers_template.json"))
        sec = mt.analyze(REEL, t)
        self.assertEqual(len(sec["slots"]), 11)
        self.assertEqual(sec["counts"], {"photo": 0, "video": 11})
        self.assertTrue(all(e["confidence"] == "high" for e in sec["slots"]))
        self.assertGreater(min(e["residual"] for e in sec["slots"]), mt.SURE_VIDEO)


# ====================================================================== carousel

class TestCarousel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(p("c1.txt"), "w") as f:
            f.write("5 PLACES YOU\nMUST SEE\n")
        cls.c = car.build([p("c1.png"), p("c2.jpg"), p("c3.jpg")], name="test")
        os.remove(p("c1.txt"))

    def test_count_and_aspect(self):
        c = self.c["carousel"]
        self.assertEqual((c["count"], c["aspect"], c["width"], c["height"]), (3, "4:5", 1080, 1350))

    def test_title_on_solid_colour(self):
        s = self.c["carousel"]["slides"][0]
        self.assertTrue(s["solid_background"])
        self.assertEqual(len(s["text"]), 1)
        b = s["text"][0]
        self.assertEqual((len(b["lines"]), b["align"], b["weight"], b["position"]), (2, "center", "bold", "top"))
        self.assertAlmostEqual(b["y"], 200 / 1350, delta=0.02)
        self.assertAlmostEqual(b["x"] + b["w"] / 2, 0.5, delta=0.02)
        self.assertAlmostEqual(b["font_size"], 96, delta=8)
        self.assertAlmostEqual(b["line_pitch"], 115, delta=8)
        self.assertGreater(min(car._rgb_of_hex(b["color"])), 235)
        self.assertEqual(b["wording"], "5 PLACES YOU\nMUST SEE")     # from c1.txt
        self.assertEqual([l["words"] for l in b["lines"]], [3, 2])

    def test_boxed_label_on_photo(self):
        s = self.c["carousel"]["slides"][1]
        self.assertFalse(s["solid_background"])
        self.assertEqual(len(s["text"]), 1)
        b = s["text"][0]
        self.assertEqual((len(b["lines"]), b["align"], b["position"]), (1, "left", "bottom"))
        self.assertIsNotNone(b["box"])
        self.assertGreater(min(car._rgb_of_hex(b["box"])), 220)
        self.assertLess(max(car._rgb_of_hex(b["color"])), 40)
        self.assertAlmostEqual(b["x"], 90 / 1080, delta=0.02)
        self.assertAlmostEqual(b["font_size"], 72, delta=7)

    def test_no_false_text_on_photo(self):
        self.assertEqual(self.c["carousel"]["slides"][2]["text"], [])

    def test_square_paragraph_and_right_title(self):
        c = car.build([p("sq.png"), p("sq.png")])["carousel"]
        self.assertEqual(c["aspect"], "1:1")
        title, para = c["slides"][0]["text"]
        self.assertEqual((title["align"], title["weight"], len(title["lines"])), ("right", "bold", 1))
        self.assertAlmostEqual(title["font_size"], 110, delta=10)
        self.assertEqual((para["align"], para["weight"], len(para["lines"])), ("left", "regular", 3))
        self.assertAlmostEqual(para["font_size"], 60, delta=6)
        self.assertAlmostEqual(para["line_pitch"], 75, delta=6)
        self.assertAlmostEqual(para["x"], 100 / 1080, delta=0.02)

    def test_screenshot_crop(self):
        crop, shot, aspect, warnings = car.find_post(p("shot1.png"))
        self.assertTrue(shot)
        self.assertEqual(aspect, "4:5")
        self.assertEqual((crop[0], crop[2]), (0, 1170))
        self.assertAlmostEqual(crop[1], 300, delta=8)
        self.assertAlmostEqual(crop[3], 1462, delta=4)
        s = car.analyze_slide(p("shot1.png"), 1)
        self.assertEqual(len(s["text"]), 1)          # the app's username/likes are not post text
        self.assertEqual(len(s["text"][0]["lines"]), 2)
        self.assertAlmostEqual(s["text"][0]["y"], 200 / 1350, delta=0.02)
        self.assertEqual(car.parse_crop("0,10,100,200"), (0, 10, 100, 200))
        with self.assertRaises(car.CarouselError):
            car.parse_crop("1,2,3")

    def test_wrap(self):
        self.assertEqual(car.wrap("a b\nc", 1), ["a b", "c"])
        self.assertEqual(car.wrap("three lakes you cannot miss", 2), ["three lakes you", "cannot miss"])
        self.assertEqual(car.wrap("one", 3), ["one"])
        self.assertEqual(len(car.wrap("word " * 40, 1, max_chars=20)), 10)

    def test_edit_and_errors(self):
        c = json.loads(json.dumps(self.c))["carousel"]
        car.set_text(c, 2, 1, "Day 2\\nin Wyoming")
        self.assertEqual(c["slides"][1]["text"][0]["wording"], "Day 2\nin Wyoming")
        car.add_text(c, 3, "swipe →", x=0.7, y=0.9, size=40)
        self.assertEqual(c["slides"][2]["text"][0]["wording"], "swipe →")
        with self.assertRaises(car.CarouselError):
            car.set_text(c, 3, 5, "x")
        with self.assertRaises(car.CarouselError):
            car.fill(c, 1, p("short.mp4"))          # a video isn't a carousel photo
        with self.assertRaises(car.CarouselError):
            car.get_slide(c, 4)
        with self.assertRaises(car.CarouselError):
            car.build([p("c1.png")] * 21)

    def test_export_round_trip(self):
        t = json.loads(json.dumps(self.c))
        c = t["carousel"]
        car.set_text(c, 1, 1, "3 LAKES YOU CANNOT MISS")
        car.set_text(c, 2, 1, "Day 2 in Wyoming")
        car.fill(c, 2, p("my_photo.jpg"))
        out = p("export")
        res = car.export(t, out)
        self.assertTrue(res["ready"], res)
        self.assertEqual([os.path.basename(f) for f in res["files"]], ["01.jpg", "02.jpg", "03.jpg"])
        self.assertTrue(all(car.image_size(f) == (1080, 1350) for f in res["files"]))
        self.assertTrue(any("slide 3" in w for w in res["warnings"]))     # no photo in the photo slide
        back = car.build(res["files"])["carousel"]
        for k in (0, 1):
            a, b = c["slides"][k]["text"][0], back["slides"][k]["text"][0]
            self.assertEqual(len(a["lines"]), len(b["lines"]))
            self.assertEqual((a["align"], a["weight"], a["position"]), (b["align"], b["weight"], b["position"]))
            self.assertAlmostEqual(a["y"], b["y"], delta=0.02)
            self.assertAlmostEqual(a["font_size"], b["font_size"], delta=7)
        self.assertIsNotNone(back["slides"][1]["text"][0]["box"])
        sheet = car.compare_sheet(t, res["files"], p("sheet.jpg"))
        self.assertEqual(car.image_size(sheet)[0], 3 * 278)
        png = car.export(t, p("export_png"), fmt="png", placeholders=True)
        self.assertTrue(png["files"][0].endswith("01.png"))
        self.assertFalse(any("no wording" in w for w in png["warnings"]))


# ====================================================================== CLI, server, page

class TestCLI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        t = reel3_template()
        tpl.save(t, p("cli_tpl.json"))

    def test_types_add_assume_fill_check_render(self):
        tp = p("cli_tpl.json")
        res = cli("types", tp, "--json", "-o", p("types.json"))
        sec = json.loads(res.stdout)["media_type"]
        self.assertEqual([e["type"] for e in sec["slots"]], ["photo", "video", "photo"])
        self.assertTrue(os.path.isfile(p("types.json")))
        cli("add", tp)
        self.assertIn("1 video slot", cli("show", tp).stdout)
        out = cli("fill", tp, "2", p("my_photo.jpg")).stdout
        self.assertIn("wrong type", out.lower())
        self.assertIn("VIDEO here", out)
        cli("fill", tp, "1", p("short.mp4"), "--quick")
        chk = json.loads(cli("check", tp, "--json", "--quick").stdout)
        self.assertEqual(chk["filled"], 2)
        self.assertEqual({(w["slot"], w["code"]) for w in chk["warnings"]},
                         {(1, "wrong_type"), (1, "too_short"), (2, "wrong_type")})
        bad = cli("render", tp, "-o", p("strict.mp4"), "--strict", "--no-end-card", check=False)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("--strict", bad.stderr)
        self.assertFalse(os.path.exists(p("strict.mp4")))
        cli("assume", tp, "2", "photo")
        cli("assume", tp, "1", "video")
        chk = json.loads(cli("check", tp, "--json", "--quick").stdout)
        self.assertEqual([w["code"] for w in chk["warnings"]], ["too_short"])
        cli("render", tp, "-o", p("out.mp4"), "--no-end-card", "--result", p("out.json"), "--preset", "ultrafast")
        with open(p("out.json")) as f:
            info = json.load(f)
        self.assertEqual(info["frames"], 120)
        self.assertEqual([w["code"] for w in info["media_warnings"]], ["too_short"])
        self.assertEqual(media.probe(p("out.mp4"))["nb_frames"], 120)
        self.assertNotEqual(cli("assume", tp, "9", "photo", check=False).returncode, 0)

    def test_template_from_video_runs_all_layers(self):
        cli("template", p("reel3.mp4"), "-o", p("full.json"))
        with open(p("full.json")) as f:
            t = json.load(f)
        for key in ("timing", "template", "hook", "loop", "media_type"):
            self.assertIn(key, t)
        self.assertEqual([s["start_frame"] for s in t["template"]["slots"]], [0, 45, 90])  # Layer 1 found both cuts
        self.assertEqual([e["type"] for e in t["media_type"]["slots"]], ["photo", "video", "photo"])

    def test_carousel_cli(self):
        cj = p("c.json")
        out = cli("carousel", "make", p("c1.png"), p("c2.jpg"), p("c3.jpg"), "-o", cj, "--name", "t").stdout
        self.assertIn("3 slides, 4:5", out)
        cli("carousel", "text", cj, "1", "1", "HELLO\\nWORLD")
        cli("carousel", "fill", cj, "3", p("my_photo.jpg"))
        res = cli("carousel", "export", cj, "-o", p("cx"), "--sheet", p("cx.jpg"), "--result", p("cx.json")).stdout
        self.assertIn("READY", res)
        self.assertEqual(sorted(os.listdir(p("cx"))), ["01.jpg", "02.jpg", "03.jpg"])
        with open(p("cx.json")) as f:
            self.assertTrue(json.load(f)["ready"])
        cli("carousel", "snapshot", cj, p("c.html"))
        with open(p("c.html")) as f:
            page = f.read()
        self.assertIn("window.CAROUSEL_SNAPSHOT", page)
        self.assertNotEqual(cli("carousel", "fill", cj, "1", p("short.mp4"), check=False).returncode, 0)
        self.assertNotEqual(cli("carousel", "make", p("nope.png"), "-o", cj, check=False).returncode, 0)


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
        cls.rc, cls.l4 = rc, l4
        cls.saved = (dict(rc.SOURCES), rc.CACHE, rc.RENDERS, rc.TEMPLATES, l4.SLIDE_UPLOADS, l4.CAROUSELS)
        base = p("server")
        os.makedirs(os.path.join(base, "reels"))
        shutil.copy(p("reel3.mp4"), os.path.join(base, "reels", "reel3.mp4"))
        cls.httpd = l4.make_server(_free_port())
        rc.SOURCES.update(test=os.path.join(base, "none"), reel=os.path.join(base, "reels"),
                          clip=os.path.join(base, "clips"), brand=os.path.join(base, "brand"),
                          render=os.path.join(base, "renders"), slide=os.path.join(base, "slides"),
                          carousel=os.path.join(base, "carousels"))
        rc.CACHE, rc.RENDERS, rc.TEMPLATES = (os.path.join(base, n) for n in ("cache", "renders", "templates"))
        l4.CAROUSELS = rc.SOURCES["carousel"]
        l4.SLIDE_UPLOADS = rc.SOURCES["slide"]
        cls.url = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        rc = cls.rc
        rc.SOURCES.clear()
        rc.SOURCES.update(cls.saved[0])
        rc.CACHE, rc.RENDERS, rc.TEMPLATES, cls.l4.SLIDE_UPLOADS, cls.l4.CAROUSELS = cls.saved[1:]

    def get(self, path):
        with urllib.request.urlopen(self.url + path, timeout=120) as r:
            return r.read()

    def post(self, path, body, headers=None):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, method="POST",
                                     headers=headers or {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def upload(self, path, kind):
        with open(path, "rb") as f:
            return self.post(f"/api/upload?kind={kind}", f.read(), {"X-Filename": os.path.basename(path)})

    def test_reel_page_and_media_api(self):
        self.assertIn(b"Photo/video layer", self.get("/"))
        t = json.loads(self.get("/api/template?src=reel&name=reel3.mp4"))
        self.assertEqual([e["type"] for e in t["media_type"]["slots"]], ["photo", "video", "photo"])
        ref = {"src": "reel", "name": "reel3.mp4"}
        code, sec = self.post("/api/media-assume", {"reference": ref, "media_assume": {"2": "photo"}})
        self.assertEqual((code, sec["slots"][1]["type"], sec["slots"][1]["override"]), (200, "photo", "photo"))
        self.assertEqual(self.upload(p("photo_still.mp4"), "clip")[0], 200)
        code, res = self.post("/api/media-check", {"reference": ref, "fills": {"2": {"name": "photo_still.mp4"}}})
        self.assertEqual([w["code"] for w in res["warnings"]], ["looks_still"])
        code, res = self.post("/api/render", {"reference": ref, "fills": {"1": {"name": "photo_still.mp4", "in": 0}},
                                              "end_card": {"enabled": False}, "loop": {"mode": "end"}})
        self.assertEqual(code, 200, res)
        self.assertEqual(res["frames"], 120)
        self.assertEqual([w["code"] for w in res["media_warnings"]], ["wrong_type"])
        code, res = self.post("/api/media-check", {"reference": {"src": "reel", "name": "nope.mp4"}})
        self.assertEqual(code, 400)

    def test_carousel_page_and_api(self):
        self.assertIn(b"Carousel copier", self.get("/carousel"))
        for f in ("c1.png", "c2.jpg"):
            self.assertEqual(self.upload(p(f), "slide")[0], 200)
        self.assertEqual([s["name"] for s in json.loads(self.get("/api/slides"))], ["c1.png", "c2.jpg"])
        code, c = self.post("/api/carousel/analyze", {"slides": ["c1.png", "c2.jpg"], "name": "web"})
        self.assertEqual(code, 200, c)
        self.assertEqual(c["carousel"]["count"], 2)
        self.assertTrue(c["carousel"]["slides"][0]["url"].startswith("/media/slide/"))
        self.upload(p("my_photo.jpg"), "clip")
        c["carousel"]["slides"][1]["fill"] = {"name": "my_photo.jpg", "kind": "photo"}
        c["carousel"]["slides"][0]["text"][0]["wording"] = "HELLO"
        code, res = self.post("/api/carousel/export", {"carousel": c})
        self.assertEqual(code, 200, res)
        self.assertTrue(res["ready"])
        self.assertEqual(len(res["urls"]), 2)
        self.assertTrue(self.get(res["urls"][0]).startswith(b"\xff\xd8"))   # a JPEG
        code, res = self.post("/api/carousel/save", {"name": "my list", "carousel": c})
        self.assertEqual(code, 200)
        self.assertTrue(res["path"].endswith("my list.carousel.json"))
        code, res = self.post("/api/carousel/analyze", {"slides": ["../../etc/passwd"]})
        self.assertEqual(code, 400)


class TestPage(unittest.TestCase):
    def test_snapshot_has_layer4_and_is_injection_safe(self):
        import reelcopier1b as rc
        t = reel3_template()
        t["media_type"] = mt.analyze(p("reel3.mp4"), t)
        t["source"] = "</script><script>alert(1)</script>"
        rc.snapshot(t, p("snap.html"))
        with open(p("snap.html")) as f:
            page = f.read()
        self.assertIn("mediaSlotInfo", page)
        self.assertNotIn("</script><script>alert(1)", page.split("window.REEL_SNAPSHOT", 1)[1].split("</script>", 1)[0])

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_js_layout_matches_python(self):
        """The carousel page's wrap/layout must place text like the export does."""
        with open(os.path.join(ROOT, "web", "carousel.html")) as f:
            src = f.read()
        js = src[src.index("function wrap("):src.index("// ------------------------------------------------------------ render the two strips")]
        c = {"width": 1080, "height": 1350}
        cases = []
        for align in ("left", "center", "right"):
            for pos in ("top", "middle", "bottom"):
                for text in ("short", "a much longer piece of wording for this block", "two\nlines"):
                    b = {"x": 0.3, "y": 0.4, "w": 0.4, "h": 0.1, "font_size": 80, "line_em": 0.75, "line_pitch": 96,
                         "align": align, "position": pos, "lines": [{}, {}]}
                    cases.append((b, text))
        prog = ("const LINE_EM = 0.75, CHAR_W = 0.60;\n" + js +
                f"\nconst cases = {json.dumps(cases)};\n"
                f"console.log(JSON.stringify(cases.map(([b, t]) => layout({json.dumps(c)}, b, t))));")
        res = subprocess.run(["node", "-e", prog], capture_output=True, text=True, check=True)
        got = json.loads(res.stdout)
        for (b, text), js_lay in zip(cases, got):
            py = car.layout(c, b, text)
            self.assertEqual(py["lines"], js_lay["lines"])
            self.assertEqual(py["size"], js_lay["size"])
            for k in ("top", "anchor", "pitch"):
                self.assertAlmostEqual(py[k], js_lay[k], places=6)


class TestVendored(unittest.TestCase):
    def test_earlier_layers_are_verbatim_copies(self):
        files = ["reelcopier1b.py", "reelcopier2.py", "reelcopier3.py"] + [
            os.path.join("layers", n) for n in ("media.py", "template.py", "beats.py", "render.py", "hook.py",
                                                "hook_check.py", "loop.py", "loop_render.py", "loop_check.py")]
        for f in files:
            with open(os.path.join(ROOT, f), "rb") as a, open(os.path.join(PHASE04, f), "rb") as b:
                self.assertEqual(a.read(), b.read(), f)


if __name__ == "__main__":
    unittest.main()
