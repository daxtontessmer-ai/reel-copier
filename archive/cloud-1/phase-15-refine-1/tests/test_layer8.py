"""Layer 8 tests: sound effect markers and the CC0 library.

    python3 -m unittest tests.test_layer8 -v        (from the phase-09 folder; ~3 min)

Ground truth: tests/sfx_fixtures.py lays five ffmpeg-made effects (whoosh 4.50, boom 7.00,
click 8.20, riser ending 11.50, whoosh 13.00) over a synthetic song with kicks, strums, hats and
a sung-like melody, over the reference reel's own song, and over silence. None of them is a
library sound, so the detector isn't just finding the library in itself.
"""

import filecmp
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
import urllib.error
import urllib.request
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True

import sfx_fixtures as fx  # noqa: E402
from layers import media  # noqa: E402
from layers import sfx  # noqa: E402
from layers import sfx_library as lib  # noqa: E402

P08 = os.path.join(os.path.dirname(ROOT), "phase-08-layer7-cover")
TMP = tempfile.mkdtemp(prefix="reelcopier8-test-")
CLI = [sys.executable, os.path.join(ROOT, "reelcopier8.py")]
REAL = fx.REEL
# how close a detected hit must be to the truth, per type (s)
TOL = {"whoosh": 0.15, "boom": 0.03, "click": 0.03, "riser": 0.05}
_cache = {}


def p(*names):
    return os.path.join(TMP, *names)


def audio(name, **kw):
    """Audio-only fixtures (fast)."""
    if name not in _cache:
        _cache[name] = fx.make_sfx_reel(p(name + ".wav"), p("tmp_" + name), video=False, **kw)
    return _cache[name]


def video_reel():
    if "video" not in _cache:
        _cache["video"] = fx.make_sfx_reel(p("fx_reel.mp4"), p("tmp_video"))
    return _cache["video"]


def cli(*args, check=True):
    res = subprocess.run([*CLI, *args], capture_output=True, text=True, cwd=ROOT)
    if check and res.returncode != 0:
        raise AssertionError(f"{' '.join(args)} failed:\n{res.stdout}\n{res.stderr}")
    return res


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


from phase15_changed import CHANGED as P15_CHANGED  # noqa: E402


class TruthMixin:
    def assertMatchesTruth(self, sec, truth=fx.TRUTH):
        hits = sec["hits"]
        self.assertEqual([h["type"] for h in hits], [t["type"] for t in truth],
                         [(h["type"], sfx.anchor_time(h)) for h in hits])
        for h, t in zip(hits, truth):
            self.assertAlmostEqual(sfx.anchor_time(h), t["at"], delta=TOL[t["type"]], msg=f"{h['type']} at {t['at']}")
            if t["type"] == "riser":
                self.assertLess(h["start"], t["at"] - 0.5, "a riser is at least half a second of climb")
                self.assertGreaterEqual(h["start"], t["start"] - 0.1)
            self.assertEqual(h["sound"]["type"], t["type"], "filled with a library sound of the same type")
            self.assertTrue(os.path.isfile(h["sound"]["path"]))


# ---------------------------------------------------------------- detection

class TestDetection(TruthMixin, unittest.TestCase):
    def test_synthetic_song(self):
        """Drums, strums, hats and a melody under the effects: all 5 found, right type, right time."""
        self.assertMatchesTruth(sfx.analyze(audio("synth")))

    def test_synthetic_song_louder_effects(self):
        self.assertMatchesTruth(sfx.analyze(audio("synth6", sfx_gain_db=6)))

    def test_real_song(self):
        """The reference reel's own song under the effects (mixed 6 dB up, as editors put them on top)."""
        self.assertMatchesTruth(sfx.analyze(audio("song6", music="song", sfx_gain_db=6)))

    def test_silence(self):
        self.assertMatchesTruth(sfx.analyze(audio("clean", music=None)))

    def test_music_alone_has_no_effects(self):
        """The synthetic song alone: kicks, strums, hats and melody notes are all rejected, with reasons."""
        sec = sfx.analyze(audio("bed", truth=[]))
        self.assertEqual(sec["hits"], [])
        self.assertGreater(sec["candidates"], 20)
        self.assertTrue(all(r["reason"] for r in sec["rejected"]))
        reasons = " ".join(r["reason"] for r in sec["rejected"])
        self.assertIn("kick drum", reasons)
        self.assertIn("tonal", reasons)

    def test_real_reel_has_no_effects(self):
        """Story_RiversAndRoads is a folk song with no sound effects: nothing is flagged."""
        sec = sfx.analyze(REAL)
        self.assertTrue(sec["has_audio"])
        self.assertEqual(sec["hits"], [], sfx.summary_text(sec))
        self.assertEqual(sec["summary"], "no sound effects found")
        self.assertGreater(sec["candidates"], 10)

    def test_no_audio_track(self):
        out = p("silent.mp4")
        subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i",
                        "color=c=blue:s=180x320:d=2:r=30", "-c:v", "libx264", out], check=True)
        sec = sfx.analyze(out)
        self.assertFalse(sec["has_audio"])
        self.assertEqual(sec["summary"], "no audio track")
        self.assertEqual(sec["hits"], [])

    def test_repeating_boom_is_music(self):
        """The same boom on a regular 1 s grid six times is a drum in the song; two booms are effects."""
        six = [{"type": "boom", "at": 1.0 + i, "start": 1.0 + i, "end": 2.0 + i} for i in range(6)]
        sec = sfx.analyze(fx.make_sfx_reel(p("six.wav"), p("tmp_six"), music=None, truth=six, duration=8.0, video=False))
        self.assertEqual(sec["hits"], [])
        self.assertTrue(any("music pattern" in r["reason"] for r in sec["rejected"]))
        two = [{"type": "boom", "at": 1.0, "start": 1.0, "end": 2.0}, {"type": "boom", "at": 4.3, "start": 4.3, "end": 5.3}]
        sec = sfx.analyze(fx.make_sfx_reel(p("two.wav"), p("tmp_two"), music=None, truth=two, duration=6.0, video=False))
        self.assertEqual([round(h["start"], 1) for h in sec["hits"] if h["type"] == "boom"], [1.0, 4.3])

    def test_regular(self):
        self.assertTrue(sfx.regular([0, 0.5, 1.0, 2.0, 2.5]))
        self.assertFalse(sfx.regular([2.5, 4.5, 7.0, 9.0, 11.5, 13.0]))   # the reel's cuts
        self.assertFalse(sfx.regular([1.0, 2.0]))

    def test_slots_and_cuts(self):
        """With the reel's template, every hit knows its slot and the cut it lands on."""
        t = {"template": {"slots": [{"index": i + 1, "start": a, "end": b} for i, (a, b) in enumerate(
            [(0, 2.5), (2.5, 4.5), (4.5, 7.0), (7.0, 9.0), (9.0, 11.5), (11.5, 13.0), (13.0, 15.5), (15.5, 16.0)])]}}
        sec = sfx.analyze(audio("synth"), t)
        # whoosh 4.55 s (just after the 4.50 cut), boom 7.00, click 8.20, riser ending 11.50, whoosh 12.92 s
        self.assertEqual([h["slot"] for h in sec["hits"]], [3, 4, 4, 5, 6])
        self.assertEqual(sec["hits"][3]["slot"], 5, "a riser belongs to the slot it leads out of")
        self.assertEqual([h["on_cut"] for h in sec["hits"]], [True, True, False, True, True])
        self.assertEqual(sec["counts"], {"whoosh": 2, "boom": 1, "click": 1, "riser": 1})


# ---------------------------------------------------------------- library

class TestLibrary(unittest.TestCase):
    def test_contents_and_license(self):
        ls = lib.sounds()
        self.assertEqual(len(ls), len(lib.RECIPES))
        self.assertEqual({s["type"] for s in ls}, set(sfx.TYPES))
        for k in sfx.TYPES:
            self.assertGreaterEqual(len(lib.sounds(k)), 3, k)
        with open(os.path.join(lib.DIR, "LICENSE.txt"), encoding="utf-8") as f:
            self.assertIn("CC0 1.0", f.read())
        for s in ls:
            self.assertEqual(s["license"], "CC0-1.0")
            with wave.open(s["path"]) as w:
                self.assertEqual((w.getframerate(), w.getnchannels()), (lib.SR, 1))
                self.assertAlmostEqual(w.getnframes() / lib.SR, s["duration"], places=3)
            self.assertLessEqual(s["anchor"], s["duration"])
            if s["type"] == "riser":
                self.assertEqual(s["anchor"], s["duration"])
            if s["type"] in ("boom", "click"):
                self.assertEqual(s["anchor"], 0.0)
            if s["type"] == "whoosh":
                self.assertTrue(0.2 * s["duration"] < s["anchor"] < 0.8 * s["duration"])

    def test_reproducible(self):
        """The same recipe writes the same bytes (the files are code, not downloads)."""
        out = p("again.wav")
        samples, _ = lib.RECIPES["whoosh_fast"][2]()
        lib._write_wav(out, samples)
        self.assertTrue(filecmp.cmp(out, os.path.join(lib.DIR, "whoosh_fast.wav"), shallow=False))

    def test_library_sounds_are_detected_as_their_type(self):
        """Each library sound, alone, is recognised as its own type (they sound like what they say)."""
        for s in lib.sounds():
            pad = p(f"lib_{s['id']}.wav")
            subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-i", s["path"], "-af",
                            "adelay=1000:all=1,apad=pad_dur=1.5", pad], check=True)
            sec = sfx.analyze(pad)
            types = [h["type"] for h in sec["hits"]]
            self.assertIn(s["type"], types, f"{s['id']}: {types}")

    def test_match(self):
        m = lib.match({"type": "riser", "length": 2.4})
        self.assertEqual(m["id"], "riser_noise")
        self.assertEqual(lib.match({"type": "whoosh", "length": 0.4, "brightness_hz": 3500})["id"], "whoosh_fast")
        self.assertEqual(lib.match({"type": "click", "length": 0.02})["type"], "click")
        with self.assertRaises(ValueError):
            lib.entry("laser")


# ---------------------------------------------------------------- edits and placement

class TestEdits(unittest.TestCase):
    def sec(self):
        return sfx.assign_slots({"hits": [dict(h, sound=None) for h in json.loads(json.dumps(self.base))],
                                 "has_audio": True}, None)

    @classmethod
    def setUpClass(cls):
        cls.base = sfx.analyze(audio("synth"))["hits"]

    def test_type_time_sound_gain(self):
        sec = self.sec()
        h = sfx.edit(sec, 1, kind="boom")
        sfx.assign_slots(sec, None)
        self.assertEqual(h["sound"]["type"], "boom", "a new type gets a sound of that type")
        sfx.edit(sec, 4, at=12.0, duration=16.0)
        self.assertEqual(sfx._find(sec, 4)["end"], 12.0, "a riser's time is its end")
        sfx.edit(sec, 2, sound="click_pop")
        sfx.assign_slots(sec, None)
        self.assertEqual(sfx._find(sec, 2)["sound"]["id"], "click_pop", "a chosen sound is kept")
        self.assertIn("note", sfx._find(sec, 2)["sound"])
        sfx.edit(sec, 2, gain_db=-6)
        self.assertEqual(sfx._find(sec, 2)["sound"]["gain_db"], -6.0)
        for bad in (dict(kind="laser"), dict(at=-1.0), dict(at=99.0, duration=16.0), dict(gain_db=40),
                    dict(sound="nope"), dict(file="/no/such.wav")):
            with self.assertRaises((sfx.SfxError, ValueError), msg=str(bad)):
                sfx.edit(sec, 2, **bad)
        with self.assertRaises(sfx.SfxError):
            sfx.edit(sec, 99, gain_db=0)

    def test_add_remove_page(self):
        sec = self.sec()
        h = sfx.add_hit(sec, "whoosh", 2.0, 16.0)
        sfx.assign_slots(sec, None)
        self.assertAlmostEqual(sfx.anchor_time(h), 2.0)
        self.assertEqual(h["sound"]["type"], "whoosh")
        sfx.remove_hit(sec, h["id"])
        sfx.apply_page_hits(sec, [{"id": 1, "removed": True}, {"id": 2, "type": "boom", "at": 8.0, "sound": "boom_thud"},
                                  {"new": True, "type": "click", "at": 1.5, "gain_db": -3}], 16.0)
        sfx.assign_slots(sec, None)
        self.assertEqual([h["type"] for h in sec["hits"]], ["click", "boom", "click", "riser", "whoosh"])
        self.assertEqual(sfx._find(sec, 2)["sound"]["id"], "boom_thud")
        with self.assertRaises(sfx.SfxError):
            sfx.apply_page_hits(sec, [{"new": True, "type": "laser", "at": 1}], 16.0)

    def test_placements_line_up_anchors(self):
        sec = self.sec()
        pl = {x["hit"]: x for x in sfx.placements(sec, 16.0)}
        for h in sec["hits"]:
            x, s = pl[h["id"]], h["sound"]
            self.assertAlmostEqual(x["at"] - x["skip"] + s["anchor"], sfx.anchor_time(h), places=3, msg=h["type"])
            if h["type"] == "riser":
                self.assertGreaterEqual(x["at"], h["start"] - 1e-6, "a riser never starts before its climb")
        self.assertEqual(len(sfx.placements(sec, 16.0, limit=6.0)), 1, "nothing past the copied format")


# ---------------------------------------------------------------- CLI: template -> fill -> render

class TestCLI(TruthMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tj, cls.fj, cls.out = p("tpl.json"), p("filled.json"), p("out.mp4")
        cli("template", video_reel(), "-o", cls.tj)
        shutil.copy(cls.tj, cls.fj)
        with open(cls.tj, encoding="utf-8") as f:
            cls.t = json.load(f)
        for s in cls.t["template"]["slots"]:
            cli("fill", cls.fj, str(s["index"]), video_reel(), "--in", f"{s['start']:.3f}")
        cls.res = cli("render", cls.fj, "-o", cls.out, "--no-labels", "--no-cover-pick")

    def test_template_has_sfx(self):
        self.assertMatchesTruth(self.t["sfx"])
        self.assertEqual(self.t["sfx"]["hits"][1]["slot"], 4)
        for key in ("cover", "voiceover", "onscreen_text", "template"):
            self.assertIn(key, self.t, "earlier layers are still there")

    def test_render_has_the_effects_at_the_same_moments(self):
        """Re-detect on the render: the library sounds sit where the original's effects were, same types."""
        self.assertIn("sound effects: 5 mixed in", self.res.stdout)
        info = media.probe(self.out)
        self.assertTrue(info["has_audio"])
        self.assertEqual((info["width"], info["height"]), (1080, 1920))
        again = sfx.analyze(self.out)
        self.assertMatchesTruth(again)
        with open(p("out_result.json"), encoding="utf-8") as f:
            r = json.load(f)
        self.assertEqual(len(r["sfx_placed"]), 5)
        self.assertEqual(r["sfx_layer"]["summary"], self.t["sfx"]["summary"])

    def test_no_sfx_and_layer_off(self):
        cli("render", self.fj, "-o", p("plain.mp4"), "--no-labels", "--no-cover-pick", "--no-sfx")
        self.assertEqual(sfx.analyze(p("plain.mp4"))["hits"], [])
        off = p("off.json")
        shutil.copy(self.fj, off)
        self.assertIn("[sfx layer OFF]", cli("sfx-off", off).stdout)
        res = cli("render", off, "-o", p("off.mp4"), "--no-labels", "--no-cover-pick")
        self.assertIn("sound effects: 0 mixed in", res.stdout)

    def test_edit_commands(self):
        e = p("edit.json")
        shutil.copy(self.tj, e)
        self.assertIn("Deep boom", cli("sfx-set", e, "2", "--sound", "boom_deep", "--gain", "-3").stdout)
        own = p("own.wav")
        fx.make_sound("click", own)
        out = cli("sfx-set", e, "3", "--file", own).stdout
        self.assertIn("own.wav (your file)", out)
        self.assertIn("added FX6", cli("sfx-add", e, "--type", "riser", "--at", "4.5").stdout)
        cli("sfx-remove", e, "1")
        with open(e, encoding="utf-8") as f:
            sec = json.load(f)["sfx"]
        self.assertEqual([h["id"] for h in sec["hits"]], [6, 2, 3, 4, 5])   # the riser ending at 4.5 s starts at 2.5 s
        self.assertEqual(sfx._find(sec, 3)["sound"]["custom"], True)
        self.assertNotEqual(cli("sfx-set", e, "9", "--gain", "1", check=False).returncode, 0)
        self.assertNotEqual(cli("sfx-add", e, "--type", "riser", "--at", "99", check=False).returncode, 0)
        self.assertIn("FX2", cli("show", e).stdout)

    def test_sfx_command_and_library(self):
        res = cli("sfx", REAL, "--rejected")
        self.assertIn("no sound effects found", res.stdout)
        self.assertIn("not an effect", res.stdout)
        data = json.loads(cli("sfx", self.tj, "--json").stdout)
        self.assertEqual(len(data["sfx"]["hits"]), 5)
        ls = json.loads(cli("sfx-library", "--json").stdout)
        self.assertEqual(len(ls), len(lib.RECIPES))
        self.assertIn("whoosh", cli("sfx-library").stdout)

    def test_passthrough_and_snapshot(self):
        self.assertIn("slot", cli("show", self.fj).stdout)            # Layer 1b's show via Layer 6/7
        self.assertIn("usage", cli("cover", "--help").stdout)          # Layer 7 command
        html = p("snap", "page.html")
        os.makedirs(p("snap"), exist_ok=True)
        cli("snapshot", self.fj, html)
        with open(html, encoding="utf-8") as f:
            page = f.read()
        self.assertIn('id="sfxPanel"', page)
        data = json.loads(page.split("window.REEL_SNAPSHOT = ", 1)[1].split(";</script>", 1)[0].replace("<\\/", "</"))
        self.assertEqual(len(data["sfx"]["hits"]), 5)
        for s in data["sfx_library"]:
            self.assertTrue(os.path.isfile(os.path.normpath(os.path.join(p("snap"), urllib.parse.unquote(s["url"])))))
        self.assertFalse(os.path.exists(html + ".tpl.json"))


# ---------------------------------------------------------------- server

def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TestServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import reelcopier1b as rc
        import reelcopier8 as l8
        cls.rc = rc
        cls.saved = (dict(rc.SOURCES), rc.CACHE, rc.RENDERS, rc.TEMPLATES)
        base = p("server")
        os.makedirs(os.path.join(base, "reels"), exist_ok=True)
        shutil.copy(video_reel(), os.path.join(base, "reels", "fx.mp4"))
        cls.httpd = l8.make_server(_free_port())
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

    def post(self, path, body, raw=None, headers=None):
        req = urllib.request.Request(self.url + path, data=raw if raw is not None else json.dumps(body).encode(),
                                     method="POST", headers=headers or {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_page_library_render(self):
        page = self.get("/").decode()
        for needle in ('id="sfxOn"', 'id="sfxPanel"', "Layer 8", 'id="coverOn"', 'id="voOn"'):
            self.assertIn(needle, page)
        ls = json.loads(self.get("/api/sfx/library"))
        self.assertEqual(len(ls), len(lib.RECIPES))
        wav = self.get(ls[0]["url"])
        with open(os.path.join(lib.DIR, ls[0]["id"] + ".wav"), "rb") as f:
            self.assertEqual(hashlib.sha1(wav).hexdigest(), hashlib.sha1(f.read()).hexdigest())
        t = json.loads(self.get("/api/template?src=reel&name=fx.mp4"))
        self.assertEqual(len(t["sfx"]["hits"]), 5)
        self.assertEqual(len(t["sfx_library"]), len(lib.RECIPES))
        # your own sound, uploaded like the page does
        with open(lib.sounds("click")[0]["path"], "rb") as f:
            st, up = self.post("/api/upload?kind=sfx", None, raw=f.read(), headers={"X-Filename": "mine.wav"})
        self.assertEqual(st, 200, up)
        fills = {str(s["index"]): {"name": "fx.mp4", "in": s["start"]} for s in t["template"]["slots"]}
        ref = {"src": "reel", "name": "fx.mp4"}
        edits = [{"id": 1, "removed": True}, {"id": 2, "sound": "boom_deep", "gain_db": -2},
                 {"id": 3, "file": "mine.wav"}, {"new": True, "type": "whoosh", "at": 2.4}]
        st, out = self.post("/api/render", {"reference": ref, "fills": fills, "loop": {"mode": "end"},
                                            "cover": {"enabled": False}, "sfx": {"hits": edits}})
        self.assertEqual(st, 200, out)
        self.assertEqual(len(out["sfx_placed"]), 5)
        side = os.path.splitext(out["path"])[0] + ".template.json"
        with open(side, encoding="utf-8") as f:
            saved = json.load(f)["sfx"]
        self.assertEqual(sfx._find(saved, 2)["sound"]["id"], "boom_deep")
        self.assertTrue(sfx._find(saved, 3)["sound"]["custom"])
        again = sfx.analyze(out["path"])
        self.assertTrue(any(h["type"] == "whoosh" and abs(sfx.anchor_time(h) - 2.4) < 0.15 for h in again["hits"]),
                        [(h["type"], sfx.anchor_time(h)) for h in again["hits"]])
        self.assertFalse(any(abs(sfx.anchor_time(h) - 4.5) < 0.2 for h in again["hits"]), "FX1 was removed")
        # layer off: no effects
        st, out = self.post("/api/render", {"reference": ref, "fills": fills, "loop": {"mode": "end"},
                                            "cover": {"enabled": False}, "sfx": {"enabled": False}})
        self.assertEqual(st, 200, out)
        self.assertEqual(out["sfx_placed"], [])
        # bad edits are 400s
        for bad in ([{"new": True, "type": "laser", "at": 1}], [{"id": 99, "gain_db": 0}],
                    [{"id": 2, "sound": "nope"}], [{"id": 2, "file": "../../etc/passwd"}]):
            st, out = self.post("/api/render", {"reference": ref, "fills": fills, "sfx": {"hits": bad}})
            self.assertEqual(st, 400, (bad, out))


# ---------------------------------------------------------------- earlier layers untouched

class TestVendored(unittest.TestCase):
    def test_identical_to_phase_08(self):
        if not os.path.isdir(P08):
            self.skipTest("phase-08 folder not present")
        names = [f"reelcopier{n}.py" for n in ("1b", "2", "3", "4", "5", "6", "7")]
        names += [os.path.join("layers", f) for f in os.listdir(os.path.join(P08, "layers"))
                  if f.endswith(".py")]
        names += [os.path.join("tests", f) for f in os.listdir(os.path.join(P08, "tests")) if f.endswith(".py")]
        names.append(os.path.join("web", "carousel.html"))
        for n in [x for x in names if x not in P15_CHANGED]:   # (phase 15 changed these on purpose)
            self.assertTrue(filecmp.cmp(os.path.join(ROOT, n), os.path.join(P08, n), shallow=False), n)


if __name__ == "__main__":
    unittest.main()
