"""Layer 13 tests: text animation (pop, typewriter, slide, word-by-word highlights, outlines and boxes).

    python3 -m unittest tests.test_layer13 -v        (from the phase-14 folder; ~8 min, mostly Layer 5)

Ground truth: tests/textanim_fixtures.py draws 7 text items with known animations over real footage
(ffmpeg drawtext expressions). The detector only sees the frames, and Layer 5's items.
"""

import filecmp
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True

import textanim_fixtures as fx  # noqa: E402
from layers import carousel as car  # noqa: E402
from layers import onscreen_text as ot  # noqa: E402
from layers import textanim as ta  # noqa: E402

P13 = os.path.join(os.path.dirname(ROOT), "phase-13-layer12-color")
REAL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")
TMP = tempfile.mkdtemp(prefix="reelcopier13-test-")
CLI = [sys.executable, os.path.join(ROOT, "reelcopier13.py")]
_cache = {}


def p(*names):
    return os.path.join(TMP, *names)


def reel():
    if "reel" not in _cache:
        _cache["reel"] = fx.make_reel(p("anim.mp4"), p("fx"))
    return _cache["reel"]


def analysis():
    """(Layer 5 section, Layer 13 section) of the synthetic reel."""
    if "a" not in _cache:
        text = ot.analyze(reel(), None, ocr=False)
        _cache["a"] = (text, ta.analyze(reel(), None, text))
    return _cache["a"]


def render():
    """My wording rendered with the copied animations over plain footage, and Layer 13 on it."""
    if "r" not in _cache:
        text, anim = analysis()
        text = json.loads(json.dumps(text))
        for it, truth in zip(text["items"], fx.TRUTH):
            it["wording"] = truth["text"]
        plain = fx.make_plain(p("plain.mp4"), 0, fx.DURATION)
        import reelcopier5 as l5
        import reelcopier13 as l13
        t = {"template": {"fps": "30/1", "slots": [{"index": 1, "frames": 30}]}, "onscreen_text": text}
        out = p("render.mp4")
        shutil.copyfile(plain, out)
        with l13._Rendering(enabled=True, section=anim) as r:          # through Layer 5's own render
            l5.render(t, out, preset="veryfast")
        _cache["r"] = (out, r.placed, ta.analyze(out, None, text))
    return _cache["r"]


def by_id(sec):
    return {a["id"]: a for a in sec["items"]}


from phase15_changed import CHANGED as P15_CHANGED  # noqa: E402


class TestDetection(unittest.TestCase):
    def test_layer5_finds_all_seven_items(self):
        text, _ = analysis()
        self.assertEqual(len(text["items"]), len(fx.TRUTH))

    def test_entrance_and_exit_types(self):
        _, anim = analysis()
        got = by_id(anim)
        for t in fx.TRUTH:
            with self.subTest(item=t["id"], text=t["text"]):
                self.assertEqual(got[t["id"]]["entrance"]["type"], t["entrance"]["type"])
                self.assertEqual(got[t["id"]]["exit"]["type"], t["exit"]["type"])

    def test_durations_and_details(self):
        got = by_id(analysis()[1])
        for t in fx.TRUTH:
            for key in ("entrance", "exit"):
                d = t[key].get("duration")
                if not d:
                    continue
                if t[key]["type"] in ("typewriter", "word_by_word"):
                    # the fixture spreads n steps over d, so the line is complete at d * (n - 1) / n
                    n = len(t["text"].replace(" ", "")) if t[key]["type"] == "typewriter" else len(t["text"].split())
                    d = d * (n - 1) / n
                with self.subTest(item=t["id"], phase=key):
                    self.assertLess(abs(got[t["id"]][key]["duration"] - d), 0.16)
        self.assertEqual(got[2]["entrance"]["direction"], "left")
        self.assertLess(got[1]["entrance"]["from_scale"], 0.8)          # pop: starts small ...
        self.assertGreater(got[1]["entrance"]["overshoot"], 0.0)        # ... and overshoots
        self.assertEqual(got[4]["entrance"]["reveal_steps"], 5)         # word by word: 5 words
        self.assertGreater(got[3]["entrance"]["reveal_steps"], 5)       # typewriter: letter by letter

    def test_true_appearance_time(self):
        """Layer 5 starts an item once half of it is there; Layer 13 finds the first frame of the animation."""
        got = by_id(analysis()[1])
        for k in (1, 3, 4):          # (T2 slides in from off screen: it is on screen a little later)
            with self.subTest(item=k):
                self.assertLess(abs(got[k]["visible_start"] - fx.TRUTH[k - 1]["start"]), 0.07)

    def test_highlights(self):
        got = by_id(analysis()[1])
        for t in fx.TRUTH:
            with self.subTest(item=t["id"]):
                h, th = got[t["id"]]["highlight"], t.get("highlight")
                if not th:
                    self.assertIsNone(h)
                    continue
                self.assertEqual(h["style"], th["style"])
                self.assertLess(ta._d2(ta._hex2rgb(h["color"]), ta._hex2rgb(th["color"])), 50 ** 2)
                n = len(t["text"].split())
                self.assertEqual(len(h["steps"]), n)
                for k, s in enumerate(h["steps"]):
                    self.assertLess(abs(s["start"] - (th["first"] + k * th["per_word"])), 0.1)
                self.assertLess(abs(h["per_word"] - th["per_word"]), 0.1)

    def test_outline_fill_and_box(self):
        got = by_id(analysis()[1])
        o = got[6]["outline"]
        self.assertIsNotNone(o)
        self.assertLess(ta._d2(ta._hex2rgb(o["color"]), [0, 0, 0]), 40 ** 2)
        self.assertLessEqual(abs(o["width"] - 6), 2)
        self.assertLess(ta._d2(ta._hex2rgb(got[6]["fill_color"]), [255, 255, 255]), 30 ** 2)
        self.assertIsNotNone(got[3]["box"])
        for k in (2, 4, 5, 7):
            with self.subTest(item=k):
                self.assertIsNone(got[k]["outline"])
                self.assertIsNone(got[k]["box"])

    def test_real_reel_without_text(self):
        sec = ta.analyze(REAL, None, {"items": []})
        self.assertEqual(sec["items"], [])
        self.assertIn("no on-screen text", sec["summary"])


class TestRender(unittest.TestCase):
    def test_render_animates_and_round_trips(self):
        out, placed, again = render()
        self.assertEqual(len(placed), 7)
        got, orig = by_id(again), by_id(analysis()[1])
        for k in (1, 2, 3, 4, 5, 7):       # T6's wording reflows (Layer 5 read its size off the outline)
            with self.subTest(item=k):
                self.assertEqual(got[k]["entrance"]["type"], orig[k]["entrance"]["type"])
                self.assertEqual(got[k]["exit"]["type"], orig[k]["exit"]["type"])
        self.assertEqual(got[7]["highlight"]["style"], "box")
        self.assertEqual(len(got[7]["highlight"]["steps"]), 3)

    def test_off_gives_layer5_static_text(self):
        text, anim = analysis()
        text = json.loads(json.dumps(text))
        for it, truth in zip(text["items"], fx.TRUTH):
            it["wording"] = truth["text"]
        d = p("off")
        os.makedirs(d, exist_ok=True)
        off = dict(anim, enabled=False)
        self.assertEqual(ta.drawtext_filters(text, off, d)[0], ot.drawtext_filters(text, d)[0])
        on = ta.drawtext_filters(text, anim, d)[0]
        self.assertTrue(any("alpha=" in c for c in on))
        self.assertTrue(any("max(1" in c for c in on))          # pop: animated font size
        self.assertTrue(any("drawbox" in c for c in on))         # box highlight
        self.assertTrue(any("borderw" in c for c in on))         # outline

    def test_typewriter_plan(self):
        it = {"start": 1.0, "end": 3.0, "align": "left"}
        a = {"entrance": {"type": "typewriter", "duration": 0.5}, "exit": {"type": "cut"}}
        lay = {"lines": ["ab cd"]}
        plan = ta.plan_item(it, a, lay, {})
        texts = [s[0] for s in plan["segs"][0]]
        self.assertEqual(texts, ["a", "ab", "ab c", "ab cd"])
        self.assertAlmostEqual(plan["segs"][0][-1][1], 1.5)          # whole line from the end of the typing
        self.assertAlmostEqual(plan["segs"][0][-1][2], 3.0)
        a["entrance"]["type"] = "word_by_word"
        self.assertEqual([s[0] for s in ta.plan_item(it, a, lay, {})["segs"][0]], ["ab", "ab cd"])

    def test_text_widths(self):
        font = car._font_files()[0]
        w = ta.text_widths(font, 72, ["hello", "hello world", "world"])
        self.assertLess(w["hello"], w["hello world"])
        self.assertLess(abs(w["hello world"] - w["hello"] - w["world"] - 0.3 * 72), 0.3 * 72)


def _section():
    return {"version": 1, "enabled": True, "items": [
        {"id": 1, "start": 1.0, "end": 2.0, "apply": True, "box": None, "outline": None, "shadow": None,
         "entrance": {"type": "cut", "duration": 0.0}, "exit": {"type": "cut", "duration": 0.0},
         "highlight": {"style": "color", "color": "#ffd400", "per_word": 0.3, "apply": True,
                       "steps": [{"word": 0, "start": 1.1, "end": 1.4}, {"word": 1, "start": 1.4, "end": 1.7}]},
         "labels": []}], "summary": ""}


class TestEditing(unittest.TestCase):
    def test_edit_and_validation(self):
        sec = _section()
        ta.set_options(sec, {"items": [{"id": 1, "entrance": {"type": "slide", "duration": 0.4, "direction": "up"}}]})
        a = sec["items"][0]
        self.assertEqual((a["entrance"]["type"], a["entrance"]["direction"]), ("slide", "up"))
        self.assertIn("slide in from up 0.40s", a["labels"])
        ta.set_options(sec, {"items": [{"id": 1, "exit": {"type": "pop"}}]})
        self.assertEqual(a["exit"]["duration"], 0.3)
        ta.set_options(sec, {"items": [{"id": 1, "outline": {"apply": True, "color": "#112233", "width": 5},
                                        "highlight": {"apply": False}}]})
        self.assertEqual(a["outline"]["width"], 5)
        self.assertFalse(a["highlight"]["apply"])
        for bad in ({"id": 1, "entrance": {"type": "spin"}}, {"id": 1, "entrance": {"duration": 9}},
                    {"id": 1, "exit": {"direction": "sideways"}}, {"id": 9}, {"id": 1, "outline": {"color": "red"}}):
            with self.subTest(bad=bad):
                with self.assertRaises(ta.TextAnimError):
                    ta.set_options(sec, {"items": [bad]})

    def test_check_word_counts(self):
        sec = _section()
        msgs = ta.check(sec, {"items": [{"id": 1, "wording": "three short words", "lines": [{"words": 2}]}]})
        self.assertTrue(any("highlights 2 words, yours has 3" in m["message"] for m in msgs))

    def test_cli_set_off_on(self):
        path = p("tpl.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"textanim": _section(), "onscreen_text": {"items": []}}, f)
        r = subprocess.run(CLI + ["textanim-set", path, "--item", "1", "--in", "fade", "--in-duration", "0.5",
                                  "--outline", "#000000:6", "--no-highlight"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(path, encoding="utf-8") as f:
            a = json.load(f)["textanim"]["items"][0]
        self.assertEqual((a["entrance"]["type"], a["entrance"]["duration"]), ("fade", 0.5))
        self.assertEqual(a["outline"]["width"], 6)
        self.assertFalse(a["highlight"]["apply"])
        r = subprocess.run(CLI + ["textanim-set", path, "--item", "1", "--in", "spin"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        subprocess.run(CLI + ["textanim-off", path], check=True, capture_output=True)
        with open(path, encoding="utf-8") as f:
            self.assertFalse(json.load(f)["textanim"]["enabled"])


class TestPageAndVendored(unittest.TestCase):
    def test_page_has_layer13(self):
        with open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8") as f:
            html = f.read()
        for s in ('id="taOn"', 'id="taPanel"', "textanim: taBody()", "function taStyle", "drawText = function"):
            self.assertIn(s, html)
        self.assertEqual(html.count("textanim: taBody()"), 2)          # render and save
        node = shutil.which("node")
        if node:
            js = html[html.index("<script>") + 8:html.rindex("</script>")]
            f = p("page.js")
            with open(f, "w", encoding="utf-8") as fh:
                fh.write(js)
            r = subprocess.run([node, "--check", f], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_earlier_layers_byte_identical_to_phase13(self):
        names = [f for f in os.listdir(P13) if f.startswith("reelcopier") and f.endswith(".py")]
        names += [f"layers/{f}" for f in os.listdir(os.path.join(P13, "layers")) if f.endswith(".py")]
        names += [f"tests/{f}" for f in os.listdir(os.path.join(P13, "tests")) if f.endswith(".py")]
        names += ["web/carousel.html"]
        for n in names:
            if n in P15_CHANGED:   # changed on purpose in phase 15
                continue
            with self.subTest(file=n):
                self.assertTrue(filecmp.cmp(os.path.join(ROOT, n), os.path.join(P13, n), shallow=False))


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
