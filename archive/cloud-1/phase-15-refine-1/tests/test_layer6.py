"""Layer 6 tests: talking found (and music/singing not), sections marked per slot, takes placed and rendered.

    python3 -m unittest tests.test_layer6 -v        (from the phase-07 folder; ~3 min)

Ground truth: synthetic formant speech (tests/speech_synth.py) mixed at known times over the
reference reel's own song, which has sung vocals, so "singing is not talking" is tested on a real song.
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

import fixtures as fx  # noqa: E402
from layers import media  # noqa: E402
from layers import voiceover as vo  # noqa: E402

P06 = os.path.join(os.path.dirname(ROOT), "phase-06-layer5-onscreen-text")
TMP = tempfile.mkdtemp(prefix="reelcopier6-test-")
_cache = {}
OVER_MUSIC_TOL = 0.35    # s: section edges over a stereo song (score crossing)
ALONE_TOL = 0.10         # s: talking on its own (snapped to the first/last syllable)


def p(*names):
    return os.path.join(TMP, *names)


def reel(name="song8", **kw):
    if name not in _cache:
        os.makedirs(p("reels"), exist_ok=True)
        _cache[name] = fx.make_vo_reel(p("reels", f"{name}.mp4"), p("fx", name), **kw)
    return _cache[name]


def analysis(name="song8", **kw):
    key = "sec_" + name
    if key not in _cache:
        _cache[key] = vo.analyze(reel(name, **kw)[0])
    return _cache[key]


def take(name="take", **kw):
    if name not in _cache:
        os.makedirs(p("takes"), exist_ok=True)
        _cache[name] = fx.make_take(p("takes", f"{name}.wav"), **kw)
    return _cache[name]


def cli(*args, check=True):
    res = subprocess.run([sys.executable, os.path.join(ROOT, "reelcopier6.py"), *args], capture_output=True,
                         text=True, cwd=ROOT, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    if check and res.returncode != 0:
        raise AssertionError(f"reelcopier6 {' '.join(args)} failed:\n{res.stdout}\n{res.stderr}")
    return res


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


from phase15_changed import CHANGED as P15_CHANGED  # noqa: E402


class TestDetection(unittest.TestCase):
    def test_voiceover_over_the_song(self):
        """Talking 8 dB over the reference song: both sections, edges within 0.35 s."""
        _, truth = reel()
        secs = analysis()["sections"]
        self.assertEqual(len(secs), len(truth), secs)
        for s, (a, b) in zip(secs, truth):
            self.assertAlmostEqual(s["start"], a, delta=OVER_MUSIC_TOL)
            self.assertAlmostEqual(s["end"], b, delta=OVER_MUSIC_TOL)
            self.assertTrue(s["over_music"])
            self.assertIn("record voiceover here", s["label"])
            self.assertGreater(s["words_estimate"], 3)

    def test_talking_alone_is_syllable_exact(self):
        _, truth = reel("alone", music=False)
        sec = analysis("alone", music=False)
        self.assertFalse(sec["stereo"])
        self.assertEqual(len(sec["sections"]), 2, sec["sections"])
        for s, (a, b) in zip(sec["sections"], truth):
            self.assertAlmostEqual(s["start"], a, delta=ALONE_TOL)
            self.assertAlmostEqual(s["end"], b, delta=ALONE_TOL)
            self.assertFalse(s["over_music"])
            self.assertEqual(s["confidence"], "high")

    def test_quieter_voiceover_still_found(self):
        """Talking only 4 dB over the song: both sections found, mostly overlapping the truth."""
        _, truth = reel("song4", smr_db=4.0)
        secs = analysis("song4", smr_db=4.0)["sections"]
        self.assertEqual(len(secs), 2, secs)
        for s, (a, b) in zip(secs, truth):
            overlap = min(s["end"], b) - max(s["start"], a)
            self.assertGreater(overlap, 0.5 * (b - a), (s, a, b))

    def test_the_reference_song_is_not_talking(self):
        """The real reel: a song with sung vocals, no voiceover. Nothing may be marked."""
        sec = vo.analyze(fx.REEL)
        self.assertTrue(sec["has_audio"])
        self.assertTrue(sec["stereo"])
        self.assertEqual(sec["sections"], [])
        self.assertIn("no talking found", sec["summary"])

    def test_no_audio_track(self):
        out = p("silent.mp4")
        subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", fx.REEL, "-t", "2",
                        "-an", "-vf", "scale=270:480", "-c:v", "libx264", "-preset", "veryfast", out], check=True)
        sec = vo.analyze(out)
        self.assertFalse(sec["has_audio"])
        self.assertEqual(sec["sections"], [])
        self.assertIn("no audio", sec["summary"])


class TestSlotsTakesEdits(unittest.TestCase):
    def template(self):
        """A minimal template with the reference's first cuts (2.5 / 4.5 / 7.0 / 9.0 / 11.5 / 13.0 s)."""
        edges = [0, 2.5, 4.5, 7.0, 9.0, 11.5, 13.0, 16.0]
        return {"template": {"duration": 16.0, "slots": [
            {"index": i + 1, "start": a, "end": b} for i, (a, b) in enumerate(zip(edges, edges[1:]))]}}

    def test_slot_marks(self):
        t = self.template()
        sec = json.loads(json.dumps(analysis()))
        vo.assign_slots(sec, t)
        marked = {m["slot"]: m for m in sec["slot_marks"]}
        # VO1 ~1.5-5.5 s covers slots 1-3; VO2 ~9.0-13.5 covers slots 5-7; slot 4 (7.0-9.0) is quiet
        # (at most the edge tolerance of VO2 may spill into it)
        self.assertTrue({1, 2, 3, 5, 6, 7} <= set(marked), marked)
        self.assertLessEqual(marked[4]["seconds"] if 4 in marked else 0, OVER_MUSIC_TOL)
        self.assertEqual(sec["sections"][0]["slots"], [1, 2, 3])
        self.assertAlmostEqual(marked[2]["seconds"], 2.0, delta=0.01)
        self.assertIn("record voiceover here: 2.0 s of this 2.0 s slot (VO1)", marked[2]["label"])
        total = sum(m["seconds"] for m in sec["slot_marks"])
        self.assertAlmostEqual(total, sum(s["length"] for s in sec["sections"]), delta=0.02)

    def test_take_skips_the_silence_before_you_talk(self):
        path, a, b = take(lead_silence=0.6)
        info = vo.take_info(path)
        self.assertAlmostEqual(info["speech_start"], a, delta=0.08)
        self.assertAlmostEqual(info["speech_end"], b, delta=0.12)
        sec = json.loads(json.dumps(analysis()))
        s = vo.set_take(sec, 1, path)
        self.assertAlmostEqual(s["take"]["trim_in"], info["speech_start"], delta=1e-6)

    def test_edits_validation_and_checks(self):
        sec = json.loads(json.dumps(analysis()))
        vo.assign_slots(sec, self.template())
        msgs = [w["message"] for w in vo.check(sec)]
        self.assertTrue(all("no take yet" in m for m in msgs) and len(msgs) == 2, msgs)
        long_take, _, _ = take("long", seconds=7.0, lead_silence=0.2, seed=5)
        vo.set_take(sec, 1, long_take)
        w = vo.check(sec)[0]
        self.assertEqual(w["level"], "warn")
        self.assertIn("gets cut", w["message"])
        for bad in (lambda: vo.edit(sec, 1, start=5, end=4, duration=16),
                    lambda: vo.edit(sec, 1, end=99, duration=16),
                    lambda: vo.add_section(sec, 3, 3.1, duration=16),
                    lambda: vo.set_take(sec, 9, long_take),
                    lambda: vo.set_take(sec, 1, long_take, gain_db=99),
                    lambda: vo.set_take(sec, 1, p("nope.wav")),
                    lambda: vo.set_take(sec, 1, os.path.join(ROOT, "README.md"))):
            with self.assertRaises(vo.VoiceoverError):
                bad()
        new = vo.add_section(sec, 7.2, 8.6, duration=16)
        self.assertTrue(new["user_added"])
        vo.remove_section(sec, 2)
        vo.assign_slots(sec, self.template())
        self.assertEqual([s["id"] for s in sec["sections"]], [1, 3])
        self.assertEqual(sec["sections"][1]["slots"], [4])


class TestCliRoundTrip(unittest.TestCase):
    def test_template_take_render_and_find_again(self):
        """template -> vo-take x2 -> render; the render's audio is talking exactly where the takes went."""
        video, truth = reel()
        tj = p("rt.json")
        res = cli("template", video, "-o", tj)
        self.assertIn("2 voiceover sections", res.stdout)
        t = json.load(open(tj))
        self.assertIn("onscreen_text", t)                  # earlier layers still there
        self.assertEqual(len(t["voiceover"]["sections"]), 2)
        self.assertTrue(t["voiceover"]["slot_marks"])
        t1, a1, _ = take("t1", seconds=3.0, lead_silence=0.6, seed=11)
        t2, a2, _ = take("t2", seconds=3.5, lead_silence=0.3, seed=12, voice="female")
        cli("vo-take", tj, "1", t1)
        cli("vo-take", tj, "2", t2, "--offset", "0.5")
        show = cli("show", tj).stdout
        self.assertIn("take: t1.wav", show)
        out = p("rt.mp4")
        cli("render", tj, "-o", out)
        info = json.load(open(p("rt_result.json")))
        self.assertEqual(info["voiceover_takes"], 2)
        self.assertTrue(media.probe(out)["has_audio"])
        found = vo.analyze(out)["sections"]
        secs = t["voiceover"]["sections"]
        self.assertEqual(len(found), 2, found)
        # the render has no music, so the found edges are syllable-exact: the takes start on time
        self.assertAlmostEqual(found[0]["start"], secs[0]["start"], delta=0.12)
        self.assertAlmostEqual(found[1]["start"], secs[1]["start"] + 0.5, delta=0.12)
        self.assertLessEqual(found[0]["end"], secs[0]["end"] + vo.TAIL + 0.1)
        # the layer can be switched off
        cli("render", tj, "-o", p("rt_off.mp4"), "--no-voiceover")
        self.assertEqual(json.load(open(p("rt_off_result.json")))["voiceover_takes"], 0)
        page = p("rt.html")
        cli("snapshot", tj, page)
        html = open(page, encoding="utf-8").read()
        self.assertIn('"voiceover"', html)
        self.assertIn("t1.wav", html)

    def test_earlier_commands_pass_through(self):
        res = cli("text", fx.REEL)
        self.assertIn("no on-screen text", res.stdout)


class TestServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import reelcopier1b as rc
        import reelcopier6 as l6
        cls.rc = rc
        cls.saved = (dict(rc.SOURCES), rc.CACHE, rc.RENDERS, rc.TEMPLATES)
        base = p("server")
        os.makedirs(os.path.join(base, "reels"), exist_ok=True)
        shutil.copy(reel()[0], os.path.join(base, "reels", "vo.mp4"))
        cls.httpd = l6.make_server(_free_port())
        rc.SOURCES.update(test=os.path.join(base, "none"), reel=os.path.join(base, "reels"),
                          clip=os.path.join(base, "clips"), brand=os.path.join(base, "brand"),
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

    def post(self, path, body, raw=None, headers=None):
        data = raw if raw is not None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, method="POST",
                                     headers=headers or {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_page_upload_take_render_save(self):
        page = self.get("/").decode()
        for needle in ('id="voOn"', 'id="voPanel"', "Layer 6", "startRecording", "/api/voiceover/take"):
            self.assertIn(needle, page)
        t = json.loads(self.get("/api/template?src=reel&name=vo.mp4"))
        self.assertEqual(len(t["voiceover"]["sections"]), 2)
        self.assertIn("onscreen_text", t)
        # a browser recording arrives as webm/opus
        webm = p("rec.webm")
        subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", take()[0],
                        "-c:a", "libopus", "-b:a", "48k", webm], check=True)
        with open(webm, "rb") as f:
            st, up = self.post("/api/upload?kind=voice", None, raw=f.read(),
                               headers={"X-Filename": "vo1_take_1.webm"})
        self.assertEqual(st, 200, up)
        st, info = self.post("/api/voiceover/take", {"name": up["name"]})
        self.assertEqual(st, 200, info)
        self.assertAlmostEqual(info["speech_start"], take()[1], delta=0.1)
        self.assertTrue(info["url"].startswith("/media/voice/"))
        self.assertEqual(len(self.get(info["url"])), os.path.getsize(webm))
        st, bad = self.post("/api/upload?kind=voice", None, raw=b"x", headers={"X-Filename": "evil.exe"})
        self.assertEqual(st, 400)
        ref = {"src": "reel", "name": "vo.mp4"}
        st, err = self.post("/api/render", {"reference": ref, "voiceover": {"sections": [
            {"id": 1, "start": 3, "end": 2, "take": None}]}})
        self.assertEqual(st, 400, err)
        st, err = self.post("/api/render", {"reference": ref, "voiceover": {"sections": [
            {"id": 1, "take": {"name": "../../etc/passwd"}}]}})
        self.assertEqual(st, 400, err)
        edits = [{"id": 1, "start": t["voiceover"]["sections"][0]["start"], "end": t["voiceover"]["sections"][0]["end"],
                  "take": {"name": up["name"], "trim_in": info["speech_start"], "offset": 0, "gain_db": -3}},
                 {"id": 2, "removed": True}]
        st, out = self.post("/api/render", {"reference": ref, "voiceover": {"enabled": True, "sections": edits}})
        self.assertEqual(st, 200, out)
        self.assertEqual(out["voiceover_takes"], 1)
        saved = json.load(open(os.path.splitext(out["path"])[0] + ".template.json"))
        self.assertEqual([s["id"] for s in saved["voiceover"]["sections"]], [1])
        self.assertEqual(saved["voiceover"]["sections"][0]["take"]["gain_db"], -3.0)
        st, out = self.post("/api/render", {"reference": ref, "voiceover": {"enabled": False, "sections": edits}})
        self.assertEqual((st, out["voiceover_takes"]), (200, 0))
        st, res = self.post("/api/save-template", {"name": "talky", "reference": ref,
                                                  "voiceover": {"enabled": True, "sections": edits}})
        self.assertEqual(st, 200, res)
        self.assertEqual(len(json.load(open(res["path"]))["voiceover"]["sections"]), 1)


class TestVendored(unittest.TestCase):
    def test_earlier_layers_are_verbatim_copies_of_phase_06(self):
        names = ["reelcopier1b.py", "reelcopier2.py", "reelcopier3.py", "reelcopier4.py", "reelcopier5.py",
                 "web/carousel.html"]
        names += [f"layers/{f}" for f in os.listdir(os.path.join(P06, "layers")) if f.endswith(".py")]
        for n in [x for x in names if x not in P15_CHANGED]:   # (phase 15 changed these on purpose)
            with self.subTest(n):
                self.assertTrue(filecmp.cmp(os.path.join(ROOT, n), os.path.join(P06, n), shallow=False))


if __name__ == "__main__":
    unittest.main()
