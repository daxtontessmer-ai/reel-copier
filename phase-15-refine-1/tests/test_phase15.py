"""Phase 15 (refine 1) tests: one group per fix, on synthetic ffmpeg fixtures.

    python3 -m unittest tests.test_phase15 -v        (from the phase-15 folder; ~3 min)
"""

import json
import os
import random
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True

from layers import fastbuild  # noqa: E402
from layers import layout  # noqa: E402
from layers import media  # noqa: E402
from layers import media_type as mt  # noqa: E402
from layers import onscreen_text as ot  # noqa: E402
from layers import sfx  # noqa: E402
from layers import textanim as ta  # noqa: E402
from layers import voiceover as vo  # noqa: E402

REAL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")
TMP = tempfile.mkdtemp(prefix="reelcopier15-test-")
FFMPEG = media.find_tool("ffmpeg")
FONT = media.find_font()
_cache = {}


def p(*names):
    return os.path.join(TMP, *names)


def ff(*args):
    subprocess.run([FFMPEG, "-v", "error", "-y", "-nostdin", *args], check=True)


def long_caption_reel():
    """12 s, 60 fps, 540x960: footage-like noise with one white caption on screen 1.0-11.0 s.

    Phase 14 asked ffmpeg for its frames with one select term per sampled frame; this caption needs
    far more than 150 of them."""
    if "long" not in _cache:
        out = p("long_caption.mp4")
        ff("-f", "lavfi", "-i", "testsrc2=size=540x960:rate=60:duration=12",
           "-vf", f"drawtext=fontfile={FONT}:text='A LONG CAPTION THAT STAYS':fontsize=44:fontcolor=white:"
                  f"box=1:boxcolor=black@0.6:x=(w-tw)/2:y=700:enable='between(t,1,11)'",
           "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", out)
        _cache["long"] = out
    return _cache["long"]


def caption_item():
    """A Layer 5 item for the long caption (as Layer 5 would report it)."""
    return {"id": 1, "slot": 1, "start": 1.0, "end": 11.0, "start_frame": 60, "end_frame": 660,
            "x": 0.17, "y": 0.72, "w": 0.66, "h": 0.06, "color": "#ffffff", "box": None,
            "lines": [{"x": 0.17, "y": 0.72, "w": 0.66, "h": 0.06, "words": 5}]}


# ---------------------------------------------------------------- 1. Layer 13 decoding

class TestTextanimDecode(unittest.TestCase):
    def test_more_than_150_sparse_frames_decode(self):
        """>150 separate frames (the old select expression died past ~100 terms, exit 244)."""
        want = list(range(5, 700, 3))           # 232 non-adjacent frames
        self.assertGreater(len(want), 150)
        got = ta._decode(long_caption_reel(), want, ta.A_W, ta.A_H)
        self.assertEqual(sorted(got), want)
        self.assertTrue(all(len(v) == ta.A_W * ta.A_H * 3 for v in got.values()))
        # the same bytes as decoding every frame and picking
        every = ta.Frames(long_caption_reel(), ta.A_W, ta.A_H, set(range(0, 100)))
        for n in (5, 50, 98):
            self.assertEqual(got[n], every.get(n))
        every.close()

    def test_frames_stride_and_early_stop(self):
        fr = ta.Frames(long_caption_reel(), 64, 112, {0, 2, 3, 40}, every=2)
        self.assertEqual(sorted(fr.index), [0, 2, 40])     # 3 is off the stride-2 grid
        fr.close()

    def test_layer5_decode_with_200_ranges(self):
        want = list(range(0, 600, 3))
        got = dict(ot._decode(long_caption_reel(), want, 54, 96))
        self.assertEqual(sorted(got), want)

    def test_seek_decode_matches_sequential(self):
        v = long_caption_reel()
        cfr = ot.cfr_info(v)
        self.assertIsNotNone(cfr)
        a = dict(ot._pipe_seek(v, [(300, 305), (420, 421)], 1, 54, 96, cfr))
        b = dict(ot._decode(v, list(range(300, 306)) + [420, 421], 54, 96))
        self.assertEqual(a, b)

    def test_vectorised_textmask_equals_per_pixel(self):
        rnd = random.Random(7)
        rgb = bytes(rnd.randrange(256) for _ in range(3 * 4000))
        for colour in ([255, 255, 255], [250, 200, 10], [0, 0, 0]):
            ref = bytes(1 if sum((rgb[3 * i + c] - colour[c]) ** 2 for c in range(3)) <= 40 ** 2 else 0
                        for i in range(4000))
            got = ta._textmask(rgb, colour)
            diff = [i for i in range(4000) if ref[i] != got[i]]
            # the quantised test may only accept a few pixels just past the edge (distance < 40.8)
            for i in diff:
                d = sum((rgb[3 * i + c] - colour[c]) ** 2 for c in range(3)) ** 0.5
                self.assertTrue(ref[i] == 0 and d < 40.8, (colour, i, d))

    def test_long_caption_60fps_analysis(self):
        """A 10 s caption at 60 fps: analysed on every 2nd frame, quickly, no crash."""
        v = long_caption_reel()
        t0 = time.time()
        sec = ta.analyze(v, None, {"items": [caption_item()]})
        took = time.time() - t0
        self.assertEqual(sec["sample_stride"], 2)
        self.assertEqual(len(sec["items"]), 1)
        a = sec["items"][0]
        self.assertIn(a["entrance"]["type"], ta.ENTRANCES)
        self.assertLess(abs(a["visible_start"] - 1.0), 0.1, a)
        self.assertLess(abs(a["visible_end"] - 11.0), 0.1, a)
        self.assertLess(took, 60)


# ---------------------------------------------------------------- 2. cache + parallel build

class TestFastbuild(unittest.TestCase):
    def setUp(self):
        self.old = fastbuild.CACHE_DIR
        fastbuild.CACHE_DIR = p("cache-" + self._testMethodName)

    def tearDown(self):
        fastbuild.CACHE_DIR = self.old

    def test_cache_by_file_hash_and_slots(self):
        calls = []

        def analyze(video, template, extra=1):
            calls.append(extra)
            return {"n": len(calls)}
        f = fastbuild.cached("dummy", 1, analyze)
        v = long_caption_reel()
        t1 = {"template": {"fps": "60/1", "frames": 720, "slots": [{"index": 1, "start_frame": 0, "frames": 720}]}}
        self.assertEqual(f(v, t1), {"n": 1})
        self.assertEqual(f(v, dict(t1, other="ignored")), {"n": 1})      # other sections: same key
        self.assertEqual(f(v, t1, extra=1), {"n": 1})                    # default == explicit
        self.assertEqual(f(v, t1, extra=2), {"n": 2})
        t2 = {"template": dict(t1["template"], slots=[{"index": 1, "start_frame": 0, "frames": 360},
                                                       {"index": 2, "start_frame": 360, "frames": 360}])}
        self.assertEqual(f(v, t2), {"n": 3})
        copy = p("renamed.mp4")                                          # same bytes, other name: hit
        shutil.copyfile(v, copy)
        self.assertEqual(f(copy, t1), {"n": 1})
        self.assertEqual(len(calls), 3)

    def test_dependency_sections_are_in_the_key(self):
        n = []
        f = fastbuild.cached("dep", 1, lambda video, template: n.append(1) or {"k": len(n)}, deps=("voiceover",))
        v = long_caption_reel()
        t = {"template": {"fps": "60/1", "frames": 720, "slots": []}}
        f(v, dict(t, voiceover={"sections": []}))
        f(v, dict(t, voiceover={"sections": [{"start": 1, "end": 2}]}))
        self.assertEqual(len(n), 2)

    def test_parallel_template_build_then_all_hits(self):
        clip = p("short.mp4")
        ff("-ss", "2", "-t", "4", "-i", REAL, "-vf", "scale=540:960", "-c:v", "libx264", "-preset", "veryfast",
           "-c:a", "aac", clip)
        env = dict(os.environ, REELCOPIER_CACHE=fastbuild.CACHE_DIR)
        cmd = [sys.executable, os.path.join(ROOT, "reelcopier15.py"), "template", clip, "-o", p("short_tpl.json")]
        r1 = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=900)
        self.assertEqual(r1.returncode, 0, r1.stderr[-2000:])
        with open(p("short_tpl.json")) as fh:
            t = json.load(fh)
        for key in ("hook", "loop", "media_type", "onscreen_text", "voiceover", "sfx", "zoom", "layout",
                    "transitions", "color", "textanim"):
            self.assertIn(key, t)
            self.assertIsNotNone(t[key], (key, t.get(key + "_error")))
        r2 = subprocess.run(cmd + ["--serial"], capture_output=True, text=True, env=env, timeout=900)
        self.assertEqual(r2.returncode, 0, r2.stderr[-2000:])
        self.assertIn("misses 0", r2.stdout)
        with open(p("short_tpl.json")) as fh:
            t2 = json.load(fh)
        for key in ("media_type", "onscreen_text", "sfx", "layout", "textanim"):
            self.assertEqual(t[key], t2[key], key)


# ---------------------------------------------------------------- 3a. Layer 4 black / screen

class TestMediaTypeStillKinds(unittest.TestCase):
    def test_black_screen_photo(self):
        out = p("stills.mp4")
        photo = p("photo.png")
        ff("-ss", "6", "-i", REAL, "-frames:v", "1", "-vf", "scale=540:960", photo)
        ui = (f"color=c=0xf2f2f7:size=540x960:rate=30:duration=1.5,"
              f"drawbox=x=0:y=0:w=540:h=90:color=0x1c1c1e:t=fill,drawbox=x=30:y=160:w=480:h=110:color=white:t=fill,"
              f"drawbox=x=30:y=300:w=480:h=110:color=white:t=fill,drawbox=x=30:y=440:w=480:h=110:color=white:t=fill,"
              f"drawtext=fontfile={FONT}:text='Settings':fontsize=40:fontcolor=white:x=30:y=25,"
              f"drawtext=fontfile={FONT}:text='Filters   Adjust   Effects':fontsize=30:fontcolor=black:x=50:y=200,"
              f"drawtext=fontfile={FONT}:text='Video quality  1080p':fontsize=30:fontcolor=black:x=50:y=340,"
              f"drawtext=fontfile={FONT}:text='Export  Share  Save':fontsize=30:fontcolor=black:x=50:y=480")
        ff("-f", "lavfi", "-i", "color=c=black:size=540x960:rate=30:duration=1.0",
           "-f", "lavfi", "-i", ui,
           "-loop", "1", "-t", "1.5", "-r", "30", "-i", photo,
           "-filter_complex", "[0:v]format=yuv420p[a];[1:v]format=yuv420p[b];[2:v]scale=540:960,format=yuv420p[c];"
                              "[a][b][c]concat=n=3:v=1[v]",
           "-map", "[v]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", out)
        slots = [{"index": 1, "start_frame": 0, "frames": 30, "start": 0.0, "end": 1.0, "length": 1.0},
                 {"index": 2, "start_frame": 30, "frames": 45, "start": 1.0, "end": 2.5, "length": 1.5},
                 {"index": 3, "start_frame": 75, "frames": 45, "start": 2.5, "end": 4.0, "length": 1.5}]
        t = {"template": {"width": 1080, "height": 1920, "fps": "30/1", "frames": 120, "slots": slots}}
        sec = mt.analyze(out, t)
        types = [e["type"] for e in sec["slots"]]
        self.assertEqual(types, ["black", "screen", "photo"], json.dumps(sec["slots"], indent=1)[:3000])
        self.assertIn("1 black slot", sec["summary"])
        # overrides and fill checks still work with the new kinds
        mt.set_override(sec, 2, "photo")
        self.assertEqual(sec["slots"][1]["type"], "photo")
        self.assertEqual(mt.check_fill(sec["slots"][0], slots[0], {"kind": "photo", "path": photo}), [])

    def test_natural_footage_is_not_a_screen(self):
        for ts in (1, 8, 16):
            fr = mt._sharp_frame(REAL, ts)
            flat, edge = mt.screen_features(fr, mt.SCREEN_W, mt.SCREEN_H)
            self.assertFalse(flat >= mt.SCREEN_FLAT and edge >= mt.SCREEN_EDGE, (ts, flat, edge))


# ---------------------------------------------------------------- 3b. Layer 8 speech plosives

class TestSfxSpeechFilter(unittest.TestCase):
    @staticmethod
    def hit(kind, start, conf=0.85, db=10.0, length=0.05):
        return {"type": kind, "start": start, "peak": start + length / 2, "end": start + length,
                "confidence": conf, "level_db": db, "source": "detected"}

    def test_clicks_and_whooshes_inside_speech_are_dropped_unless_on_a_cut(self):
        hits = [self.hit("click", 1.20), self.hit("whoosh", 2.0, length=0.3), self.hit("click", 3.02),
                self.hit("boom", 4.0, length=0.4), self.hit("click", 5.5, db=22.0), self.hit("click", 8.0)]
        rejected = []
        kept = sfx.speech_filter(hits, rejected, voice=[(1.0, 7.0)], cuts=[3.0, 6.0])
        self.assertEqual([(h["type"], h["start"]) for h in kept],
                         [("click", 3.02), ("boom", 4.0), ("click", 5.5), ("click", 8.0)])
        self.assertEqual(len(rejected), 2)
        self.assertTrue(all(r["reason"].startswith("speech:") for r in rejected))

    def test_no_voice_no_filter(self):
        hits = [self.hit("click", 1.2), self.hit("whoosh", 2.0)]
        self.assertEqual(len(sfx.speech_filter(list(hits), [], [], [])), 2)

    def test_voice_regions_come_from_the_template(self):
        t = {"voiceover": {"sections": [{"start": 0.5, "end": 3.0}]}}
        self.assertEqual(sfx.voice_regions("unused.mp4", t), [(0.5, 3.0)])


# ---------------------------------------------------------------- 3c. Layer 6 speech under music

class TestVoiceUnderMusic(unittest.TestCase):
    @staticmethod
    def feats(n, glide, peaks, vfrac):
        return [{"glide": glide, "peaks": peaks, "vfrac": vfrac} for _ in range(n)]

    def test_under_music_pass(self):
        f = self.feats(30, 0.05, 2, 0.2) + self.feats(40, 0.22, 3, 0.4) + self.feats(30, 0.05, 2, 0.2)
        times = [0.5 + 0.1 * i for i in range(len(f))]
        scores = [-1.5] * 30 + [0.0] * 40 + [-1.5] * 30
        secs = vo.under_music_sections(times, f, scores)
        self.assertEqual(len(secs), 1)
        s, e, _ = secs[0]
        self.assertLess(abs(s - 3.0), 0.6)
        self.assertLess(abs(e - 7.5), 0.6)
        # already found by the main pass: not added twice
        self.assertEqual(vo.under_music_sections(times, f, scores, taken=[(3.0, 7.0)]), [])

    def test_music_alone_is_not_talking(self):
        f = self.feats(60, 0.1, 2, 0.35)
        self.assertEqual(vo.under_music_sections([0.1 * i for i in range(60)], f, [0.0] * 60), [])

    def test_reference_song_still_has_no_talking(self):
        sec = vo.analyze(REAL, None)
        self.assertEqual(sec["sections"], [])


# ---------------------------------------------------------------- 3d. Layer 10 persistent borders

class TestLayoutPersistence(unittest.TestCase):
    def test_phone_ui_is_full_screen_and_true_split_survives(self):
        ui = p("ui_rec.mp4")
        # a "screen recording": static app chrome with hard lines, a small strip that scrolls
        ff("-f", "lavfi", "-i", "color=c=0x101014:size=270x480:rate=30:duration=3",
           "-f", "lavfi", "-i", "testsrc2=size=270x120:rate=30:duration=3",
           "-filter_complex",
           f"[0:v]drawbox=x=0:y=60:w=270:h=2:color=white:t=fill,drawbox=x=0:y=300:w=270:h=2:color=white:t=fill,"
           f"drawbox=x=0:y=420:w=270:h=60:color=0x2c2c30:t=fill,"
           f"drawtext=fontfile={FONT}:text='Filters  Adjust':fontsize=18:fontcolor=white:x=20:y=440,"
           f"drawtext=fontfile={FONT}:text='00\\:02 / 00\\:12':fontsize=16:fontcolor=white:x=20:y=20[bg];"
           f"[1:v]crop=270:120:0:'mod(n*2,60)'[s];[bg][s]overlay=0:120:eval=frame,format=yuv420p[v]",
           "-map", "[v]", "-c:v", "libx264", "-preset", "veryfast", ui)
        split = p("true_split.mp4")
        ff("-ss", "3", "-t", "3", "-i", REAL, "-ss", "12", "-t", "3", "-i", REAL, "-filter_complex",
           "[0:v]scale=270:234,setsar=1[a];[1:v]scale=270:234,setsar=1[b];"
           "[a]pad=270:480:0:0:white[ap];[ap][b]overlay=0:246,format=yuv420p[v]",
           "-map", "[v]", "-r", "30", "-c:v", "libx264", "-preset", "veryfast", split)
        for path, want in ((ui, {"full"}), (split, {"split"})):
            t = {"template": {"fps": "30/1", "frames": 90, "slots": [
                {"index": 1, "start_frame": 0, "frames": 90, "start": 0.0, "end": 3.0, "length": 3.0}]}}
            sec = layout.analyze(path, t)
            s = sec["slots"][0]
            self.assertIn(s["type"], want, json.dumps(s.get("evidence"))[:1500])

    def test_same_layout_tolerance(self):
        a = {"type": "split", "panels": [("panel", (0, 0, 100, 50)), ("panel", (0, 50, 100, 100))]}
        b = {"type": "split", "panels": [("panel", (0, 0, 100, 52)), ("panel", (0, 52, 100, 100))]}
        c = {"type": "split", "panels": [("panel", (0, 0, 100, 70)), ("panel", (0, 70, 100, 100))]}
        self.assertTrue(layout._same_layout(a, b, 100, 100))
        self.assertFalse(layout._same_layout(a, c, 100, 100))
        self.assertFalse(layout._same_layout(a, dict(b, type="pip"), 100, 100))


# ---------------------------------------------------------------- 4. OCR hook

class TestTesseractHook(unittest.TestCase):
    def test_tesseract_on_path_is_used_automatically(self):
        bindir = p("fakebin")
        os.makedirs(bindir, exist_ok=True)
        fake = os.path.join(bindir, "tesseract")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\necho 'HELLO WORLD'\n")
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
        old = os.environ["PATH"]
        try:
            os.environ["PATH"] = bindir + os.pathsep + old
            self.assertEqual(ot.tesseract_path(), fake)
            it = dict(caption_item(), start=2.0, end=4.0)
            self.assertEqual(ot.ocr_item(long_caption_reel(), it, ot.tesseract_path()), "HELLO WORLD")
        finally:
            os.environ["PATH"] = old
        if shutil.which("tesseract") is None:
            self.assertIsNone(ot.tesseract_path())


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
