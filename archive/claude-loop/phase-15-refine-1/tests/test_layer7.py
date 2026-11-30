"""Layer 7 tests: the best cover frame of a render, the top 3, choosing one, CLI, page and server.

    python3 -m unittest tests.test_layer7 -v        (from the phase-08 folder; ~2 min)

Ground truth: tests/cover_fixtures.py builds a reel of six shots with ffmpeg where exactly one shot
(slot 3) is sharp, well lit and has a face fully in frame; the others are dark, blurred, blown out,
motion-blurred, or have the face cut off by the frame edge.
"""

import filecmp
import json
import os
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

import cover_fixtures as cf  # noqa: E402
from layers import cover as cv  # noqa: E402
from layers import media  # noqa: E402

P07 = os.path.join(os.path.dirname(ROOT), "phase-07-layer6-voiceover")
TMP = tempfile.mkdtemp(prefix="reelcopier7-test-")
CLI = [sys.executable, os.path.join(ROOT, "reelcopier7.py")]
_cache = {}


def p(*names):
    return os.path.join(TMP, *names)


def reel():
    if "reel" not in _cache:
        _cache["reel"] = cf.make_cover_reel(p("cover_reel.mp4"), p("fx"))
    return _cache["reel"]


def all_candidates(video, template, **kw):
    """analyze() plus every scored candidate (not just the top 3)."""
    seen = {}
    orig = cv.pick_top

    def spy(cands, k=3, **kw2):
        seen["c"] = cands
        return orig(cands, k, **kw2)
    cv.pick_top = spy
    try:
        sec = cv.analyze(video, template, **kw)
    finally:
        cv.pick_top = orig
    return sec, seen["c"]


def analysis():
    if "sec" not in _cache:
        _cache["sec"] = all_candidates(*reel())
    return _cache["sec"]


def best_per_slot(cands):
    best = {}
    for c in cands:
        if c["slot"] not in best or c["score"] > best[c["slot"]]["score"]:
            best[c["slot"]] = c
    return best


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def run(*args, check=True):
    res = subprocess.run(CLI + list(args), capture_output=True, text=True, cwd=ROOT)
    if check and res.returncode != 0:
        raise AssertionError(f"{args} failed:\n{res.stdout}\n{res.stderr}")
    return res


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


from phase15_changed import CHANGED as P15_CHANGED  # noqa: E402


class TestRanking(unittest.TestCase):
    def test_best_cover_is_the_good_shot(self):
        sec, _ = analysis()
        best = sec["top"][0]
        self.assertEqual(best["slot"], cf.BEST_SLOT, cv.summary_text(sec))
        self.assertEqual(best["problems"], [])
        self.assertIn("face in frame", best["reasons"])
        self.assertIn("sharp", best["reasons"])
        self.assertGreaterEqual(best["score"], 0.85)
        self.assertEqual(sec["chosen"], 1)

    def test_top3_are_three_different_shots(self):
        sec, _ = analysis()
        self.assertEqual(len(sec["top"]), 3)
        self.assertEqual(len({c["slot"] for c in sec["top"]}), 3)
        self.assertEqual([c["rank"] for c in sec["top"]], [1, 2, 3])
        scores = [c["score"] for c in sec["top"]]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_each_bad_shot_is_flagged_for_its_flaw(self):
        _, cands = analysis()
        best = best_per_slot(cands)
        good = best[cf.BEST_SLOT]
        self.assertIn("too dark", best[1]["problems"])
        self.assertIn("soft / out of focus", best[2]["problems"])
        self.assertIn("face/skin cut off at the left edge", best[4]["problems"])
        self.assertIn("too bright / washed out", best[5]["problems"])
        self.assertLess(best[6]["scores"]["sharp"], 0.4)           # motion-blurred whip
        self.assertLess(best[1]["scores"]["light"], good["scores"]["light"] - 0.3)
        self.assertLess(best[5]["scores"]["light"], good["scores"]["light"] - 0.3)
        self.assertLess(best[2]["scores"]["sharp"], 0.1)
        self.assertLess(best[4]["scores"]["framing"], good["scores"]["framing"] - 0.3)
        for k in (1, 2, 4, 5, 6):
            self.assertLess(best[k]["score"], good["score"] - 0.1, k)

    def test_face_box_matches_where_it_was_drawn(self):
        face = analysis()[0]["top"][0]["face"]
        self.assertIsNotNone(face)
        x0, y0, x1, y1 = face["box"]
        self.assertAlmostEqual(x0, (1080 - cf.FACE_W) / 2 / 1080, delta=0.03)
        self.assertAlmostEqual(y0, 640 / 1920, delta=0.03)
        self.assertAlmostEqual(x1 - x0, cf.FACE_W / 1080, delta=0.04)
        self.assertEqual(face["edges"], [])

    def test_no_candidate_next_to_a_cut(self):
        _, cands = analysis()
        cuts = [s["start_frame"] for s in reel()[1]["template"]["slots"][1:]]
        for c in cands:
            self.assertTrue(all(abs(c["frame"] - k) >= cv.CUT_GUARD for k in cuts), c["frame"])
        self.assertEqual(analysis()[0]["scores"]["times"], [c["time"] for c in cands])

    def test_end_card_is_never_the_cover(self):
        video, t = reel()
        t = json.loads(json.dumps(t))
        t["template"]["slots"] = t["template"]["slots"][:4]     # format = slots 1-4, then a 2 s card
        t["template"]["frames"] = 180
        t["template"]["end_card"]["enabled"] = True
        sec, cands = all_candidates(video, t)
        self.assertTrue(all(c["frame"] < 180 for c in cands))
        sec, cands = all_candidates(video, t, mode="overlay")   # card over the last 2 s of the format
        self.assertTrue(all(c["frame"] < 120 for c in cands))
        self.assertEqual(sec["top"][0]["slot"], cf.BEST_SLOT)

    def test_without_template_layer1_finds_the_shots(self):
        sec, cands = all_candidates(reel()[0], None)
        self.assertTrue(3.0 <= sec["top"][0]["time"] < 4.5, cv.summary_text(sec))
        self.assertGreaterEqual(len({c["slot"] for c in cands}), 5)

    def test_one_shot_video_gives_three_spread_suggestions(self):
        out = p("one_shot.mp4")
        subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", reel()[0], "-ss", "3.0",
                        "-t", "1.4", "-c:v", "libx264", "-preset", "veryfast", out], check=True)
        sec = cv.analyze(out, cuts=[])
        self.assertEqual(len(sec["top"]), 3)
        times = sorted(c["time"] for c in sec["top"])
        self.assertTrue(all(b - a > 0.15 for a, b in zip(times, times[1:])), times)

    def test_not_a_video(self):
        bad = p("not_video.mp4")
        with open(bad, "wb") as f:
            f.write(b"nope")
        with self.assertRaises(Exception):
            cv.analyze(bad, cuts=[])


class TestText(unittest.TestCase):
    """Readable text, scored on hand-made frames (A_W x A_H rgb)."""

    @staticmethod
    def frame(rgb):
        return bytes(rgb) * (cv.A_W * cv.A_H)

    def item(self, **kw):
        it = {"x": 0.2, "y": 0.3, "w": 0.6, "h": 0.08, "start": 1.0, "end": 3.0, "color": "#ffffff",
              "box": None, "wording": "BEST HIKE"}
        it.update(kw)
        return it

    def test_white_text_on_dark_is_readable(self):
        res, _ = cv.score_frame(self.frame((30, 40, 60)), None, [self.item()], 2.0, False)
        self.assertGreater(res["scores"]["text"], 0.9)
        self.assertTrue(any("readable" in r for r in res["reasons"]))

    def test_white_text_on_white_is_not(self):
        res, _ = cv.score_frame(self.frame((235, 235, 235)), None, [self.item()], 2.0, False)
        self.assertLess(res["scores"]["text"], 0.1)
        self.assertTrue(any("hard to read" in r for r in res["problems"]))

    def test_text_box_colour_counts_as_background(self):
        res, _ = cv.score_frame(self.frame((235, 235, 235)), None, [self.item(box="#000000")], 2.0, False)
        self.assertGreater(res["scores"]["text"], 0.9)

    def test_fading_text_and_frames_without_text(self):
        dark = self.frame((30, 40, 60))
        fading, _ = cv.score_frame(dark, None, [self.item()], 1.05, False)
        settled, _ = cv.score_frame(dark, None, [self.item()], 2.0, False)
        none, _ = cv.score_frame(dark, None, [self.item()], 0.5, False)
        self.assertLess(fading["scores"]["text"], 0.4)
        self.assertTrue(any("fading" in r for r in fading["problems"]))
        self.assertEqual(none["scores"]["text"], 0.35)
        self.assertGreater(settled["score"], none["score"])
        plain, _ = cv.score_frame(dark, None, [], 2.0, False)
        self.assertNotIn("text", plain["scores"])            # no text in the reel: not part of the score

    def test_text_outside_profile_grid_crop(self):
        res, _ = cv.score_frame(self.frame((30, 40, 60)), None, [self.item(y=0.03)], 2.0, False)
        self.assertTrue(any("3:4 profile-grid" in r for r in res["problems"]))
        ok, _ = cv.score_frame(self.frame((30, 40, 60)), None, [self.item()], 2.0, False)
        self.assertLess(res["scores"]["framing"], ok["scores"]["framing"])

    def test_text_items_need_wording(self):
        t = {"onscreen_text": {"enabled": True, "items": [self.item(), self.item(wording=None)]}}
        self.assertEqual(len(cv.text_items_of(t)), 1)
        t["onscreen_text"]["enabled"] = False
        self.assertEqual(cv.text_items_of(t), [])


class TestImages(unittest.TestCase):
    def test_write_and_choose(self):
        video, t = reel()
        sec = json.loads(json.dumps(analysis()[0]))
        folder = p("imgs")
        main = cv.write_images(sec, video, folder)
        self.assertEqual(main, os.path.join(folder, "cover_reel_cover.jpg"))
        for c in sec["top"]:
            info = media.probe(c["image"])
            self.assertEqual((info["width"], info["height"]), (1080, 1920))
        self.assertTrue(filecmp.cmp(main, sec["top"][0]["image"], shallow=False))
        cv.choose(sec, rank=2, video=video)
        self.assertTrue(filecmp.cmp(main, sec["top"][1]["image"], shallow=False))
        self.assertEqual(sec["chosen"], 2)
        cv.choose(sec, video=video, at=0.5)
        self.assertEqual((sec["chosen"], sec["custom"]["frame"]), (None, 15))
        with self.assertRaises(cv.CoverError):
            cv.choose(sec, rank=4, video=video)
        with self.assertRaises(cv.CoverError):
            cv.choose(sec, video=video, at=99)

    def test_exact_frame_is_extracted(self):
        # frame 44 is the last of slot 1 (dark), 45 the first of slot 2 (bright): the JPGs must differ a lot
        a, b = cv.extract_frame(reel()[0], 44, p("f44.jpg")), cv.extract_frame(reel()[0], 45, p("f45.jpg"))
        ya, yb = (cv.light_stats(cv.gray_of(next(cv._frames(x))[1]))[0] for x in (a, b))
        self.assertLess(ya, 80)
        self.assertGreater(yb, 100)


class TestCLI(unittest.TestCase):
    def test_cover_and_choose(self):
        video, _ = reel()
        d = p("cli")
        out = run("cover", video, "--dir", d).stdout
        self.assertIn("#1 (chosen)", out)
        side = os.path.join(d, "cover_reel_cover.json")
        sec = load(side)
        self.assertEqual(sec["top"][0]["slot"], cf.BEST_SLOT)
        for k in (1, 2, 3):
            self.assertTrue(os.path.isfile(os.path.join(d, f"cover_reel_cover_{k}.jpg")))
        run("cover-choose", video, "3", "--dir", d)
        self.assertEqual(load(side)["chosen"], 3)
        self.assertTrue(filecmp.cmp(os.path.join(d, "cover_reel_cover.jpg"),
                                    os.path.join(d, "cover_reel_cover_3.jpg"), shallow=False))
        res = run("cover-choose", video, "--dir", d, check=False)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("suggestion number", res.stderr)
        res = run("cover-choose", p("nothing.mp4"), "1", check=False)
        self.assertIn("no such video", res.stderr)
        js = json.loads(run("cover", video, "--dir", d, "--json", "--no-images").stdout)
        self.assertEqual(js["top"][0]["slot"], cf.BEST_SLOT)

    def test_template_render_pick(self):
        video, _ = reel()
        tj = p("tpl.json")
        run("template", video, "-o", tj)
        t = load(tj)
        self.assertTrue(t["cover"]["enabled"])
        for k in ("onscreen_text", "voiceover", "loop", "hook", "media_type"):
            self.assertIn(k, t)       # earlier layers' sections are still there
        n = len(t["template"]["slots"])
        self.assertGreaterEqual(n, 5)
        for s in t["template"]["slots"]:   # my clips: the same shots
            run("fill", tj, str(s["index"]), video, "--in", f"{s['start']:.3f}")
        out = p("render", "mine.mp4")
        text = run("render", tj, "-o", out, "--no-labels", "--mode", "end").stdout
        self.assertIn("Cover:", text)
        res = load(p("render", "mine_result.json"))
        sec = res["cover_layer"]
        self.assertEqual(res["cover"], p("render", "mine_cover.jpg"))
        self.assertTrue(3.0 <= sec["top"][0]["time"] < 4.5, cv.summary_text(sec))
        self.assertTrue(all(tm < t["template"]["duration"] for tm in sec["scores"]["times"]))   # not the end card
        self.assertTrue(filecmp.cmp(res["cover"], sec["top"][0]["image"], shallow=False))
        self.assertTrue(os.path.isfile(p("render", "mine_cover.json")))
        run("cover-choose", p("render", "mine_result.json"), "2")
        self.assertTrue(filecmp.cmp(res["cover"], sec["top"][1]["image"], shallow=False))
        # off: Layer 1b's cover (middle of slot 1) stays
        run("render", tj, "-o", p("render", "plain.mp4"), "--no-labels", "--mode", "end", "--no-cover-pick")
        res = load(p("render", "plain_result.json"))
        self.assertIsNone(res["cover_layer"])
        self.assertTrue(os.path.isfile(p("render", "plain_cover.jpg")))
        # snapshot with the render's suggestions
        page = p("render", "snap.html")
        run("snapshot", tj, page, "--render", out)
        with open(page, encoding="utf-8") as f:
            html = f.read()
        self.assertIn('"cover_render"', html)
        self.assertIn("mine_cover_1.jpg", html)

    def test_earlier_commands_pass_through(self):
        self.assertIn("reelcopier6.py voice", run("voice", "--help").stdout)


class TestServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import reelcopier1b as rc
        import reelcopier7 as l7
        cls.rc = rc
        cls.saved = (dict(rc.SOURCES), rc.CACHE, rc.RENDERS, rc.TEMPLATES)
        base = p("server")
        os.makedirs(os.path.join(base, "reels"), exist_ok=True)
        shutil.copy(reel()[0], os.path.join(base, "reels", "c.mp4"))
        cls.httpd = l7.make_server(_free_port())
        rc.SOURCES.update(test=os.path.join(base, "none"), reel=os.path.join(base, "reels"),
                          clip=os.path.join(base, "reels"), brand=os.path.join(base, "brand"),
                          render=os.path.join(base, "renders"), voice=os.path.join(base, "voice"))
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

    def test_page_render_choose(self):
        page = self.get("/").decode()
        for needle in ('id="coverOn"', 'id="coverPanel"', "Layer 7", "/api/cover/choose", 'id="voOn"', "Layer 6"):
            self.assertIn(needle, page)
        t = json.loads(self.get("/api/template?src=reel&name=c.mp4"))
        fills = {str(s["index"]): {"name": "c.mp4", "in": s["start"]} for s in t["template"]["slots"]}
        ref = {"src": "reel", "name": "c.mp4"}
        st, out = self.post("/api/render", {"reference": ref, "fills": fills, "loop": {"mode": "end"}})
        self.assertEqual(st, 200, out)
        sec = out["cover_layer"]
        self.assertEqual(len(sec["top"]), 3)
        self.assertTrue(3.0 <= sec["top"][0]["time"] < 4.5, sec["summary"])
        for c in sec["top"]:
            self.assertTrue(c["url"].startswith("/media/render/"))
            self.assertGreater(len(self.get(c["url"])), 10000)
        self.assertIn("?v=1", out["cover"])
        name = out["render_name"]
        st, res = self.post("/api/cover/choose", {"render": name, "rank": 2})
        self.assertEqual((st, res["chosen"]), (200, 2), res)
        main, picks = cv.cover_paths(out["path"])
        self.assertTrue(filecmp.cmp(main, picks[1], shallow=False))
        with open(picks[1], "rb") as f:
            self.assertEqual(self.get(res["cover"]), f.read())
        st, res = self.post("/api/cover/choose", {"render": name, "at": 0.5})
        self.assertEqual((st, res["custom"]["frame"]), (200, 15), res)
        for bad in ({"render": name, "rank": 7}, {"render": "../../etc/passwd", "rank": 1},
                    {"render": "nope.mp4", "rank": 1}, {"render": name, "at": 999}, {"render": name, "rank": "x"}):
            st, err = self.post("/api/cover/choose", bad)
            self.assertEqual(st, 400, (bad, err))
        st, out = self.post("/api/render", {"reference": ref, "loop": {"mode": "end"}, "cover": {"enabled": False}})
        self.assertEqual(st, 200, out)
        self.assertIsNone(out["cover_layer"])


class TestVendored(unittest.TestCase):
    def test_earlier_layers_are_verbatim_copies_of_phase_07(self):
        names = ["reelcopier1b.py", "reelcopier2.py", "reelcopier3.py", "reelcopier4.py", "reelcopier5.py",
                 "reelcopier6.py", "web/carousel.html", "tests/fixtures.py", "tests/speech_synth.py",
                 "tests/test_layer5.py", "tests/test_layer6.py"]
        names += [f"layers/{f}" for f in os.listdir(os.path.join(P07, "layers")) if f.endswith(".py")]
        for n in [x for x in names if x not in P15_CHANGED]:   # (phase 15 changed these on purpose)
            with self.subTest(n):
                self.assertTrue(filecmp.cmp(os.path.join(ROOT, n), os.path.join(P07, n), shallow=False))


if __name__ == "__main__":
    unittest.main()
