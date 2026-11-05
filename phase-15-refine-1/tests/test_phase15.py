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

from layers import captionfit as cfit  # noqa: E402
from layers import fastbuild  # noqa: E402
from layers import fullframe  # noqa: E402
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


# ---------------------------------------------------------------- 5. your footage full frame (L10 + render)

def _ls(kind, conf=0.97, source="detected", bg=None, filled=()):
    if kind == "split":
        panels = [{"id": 1, "role": "panel", "rect": [0, 0, 1, 0.5]}, {"id": 2, "role": "panel", "rect": [0, 0.5, 1, 0.5]}]
    elif kind == "pip":
        panels = [{"id": 1, "role": "background", "rect": [0, 0, 1, 1]}, {"id": 2, "role": "overlay", "rect": [0.6, 0.06, 0.34, 0.24]}]
    else:
        panels = [{"id": 1, "role": "overlay", "rect": [0, 0.34, 1, 0.31]}]
        if (bg or "clip") == "clip":
            panels.append({"id": 2, "role": "background", "rect": [0, 0, 1, 1]})
    for p_ in panels:
        if p_["id"] in filled:
            p_["fill"] = {"path": "x.mp4", "kind": "video", "in": 0}
    out = {"slot": 1, "type": kind, "panels": panels, "apply": True, "confidence": conf, "source": source}
    if kind == "clip_over_clip":
        out["background"] = {"kind": bg or "clip"}
    return out


class TestFullFrame(unittest.TestCase):
    MAIN = {"path": "mine.mp4", "kind": "video", "in": 0}

    def test_decide(self):
        d = fullframe.decide
        self.assertEqual(d(_ls("split"), self.MAIN)[0], "full")                      # P2 empty
        self.assertEqual(d(_ls("split", filled=(2,)), self.MAIN), ("layout", None))  # both panels mine
        self.assertEqual(d(_ls("pip"), self.MAIN)[0], "full")
        self.assertEqual(d(_ls("pip", filled=(2,)), self.MAIN)[0], "layout")
        self.assertEqual(d(_ls("clip_over_clip", bg="blur"), self.MAIN)[0], "full")  # single clip in a box
        self.assertEqual(d(_ls("clip_over_clip", bg="blur", source="edited"), self.MAIN)[0], "layout")
        self.assertEqual(d(_ls("split", conf=0.6, filled=(2,)), self.MAIN)[0], "full")   # not confident
        self.assertEqual(d(_ls("split", conf=0.6, filled=(2,), source="edited"), self.MAIN)[0], "layout")
        self.assertEqual(d(dict(_ls("split", filled=(2,)), apply=False), self.MAIN)[0], "full")
        self.assertEqual(d({"type": "full", "panels": []}, self.MAIN), ("full", None))

    def test_default_apply_and_confidence(self):
        self.assertTrue(fullframe.default_apply({"type": "split", "confidence": 0.95}))
        self.assertFalse(fullframe.default_apply({"type": "split", "confidence": 0.7}))
        self.assertFalse(fullframe.default_apply({"type": "clip_over_clip", "confidence": 1.0,
                                                  "background": {"kind": "blur"}}))
        self.assertFalse(fullframe.default_apply({"type": "full", "confidence": 1.0}))
        hi = layout.layout_confidence({"score": 1.0, "persist": 1.0, "panel_motion": 5.0})
        short = layout.layout_confidence({"score": 1.0, "persist": 0.5, "panel_motion": 5.0})
        still = layout.layout_confidence({"score": 1.0, "persist": 1.0, "panel_motion": 0.0})
        self.assertEqual(hi, 1.0)
        self.assertLess(short, fullframe.APPLY_CONF)
        self.assertLess(still, fullframe.APPLY_CONF)

    def test_normalize_size(self):
        t = {"template": {"width": 720, "height": 1280, "fps": "30/1", "slots": []},
             "layout": {"slots": [dict(_ls("pip"), panels=[dict(p_, px=[0, 0, 2, 2]) for p_ in _ls("pip")["panels"]])]}}
        n = fullframe.normalize_size(t)
        self.assertEqual((n["template"]["width"], n["template"]["height"]), (1080, 1920))
        self.assertEqual(n["template"]["reference_size"], [720, 1280])
        self.assertEqual(n["layout"]["slots"][0]["panels"][1]["px"], layout._px([0.6, 0.06, 0.34, 0.24], 1080, 1920))
        self.assertEqual(t["template"]["width"], 720)                                  # the original is untouched
        same = {"template": {"width": 1080, "height": 1920}}
        self.assertIs(fullframe.normalize_size(same), same)

    def test_render_fills_the_frame(self):
        """A 720x1280 template whose slot 1 is a detected PiP and slot 2 a clip in a blurred box, filled
        with a 16:9 clip and a landscape photo: the render is 1080x1920 and both slots are the fill scaled
        to cover + center-cropped (no inset, no grey or blurred background)."""
        import reelcopier10 as l10
        clip = p("wide.mp4")
        ff("-ss", "4", "-t", "3", "-i", REAL, "-vf", "scale=1920:1080,setsar=1", "-r", "30",
           "-c:v", "libx264", "-preset", "veryfast", "-an", clip)
        photo = p("wide.jpg")
        ff("-ss", "14", "-i", REAL, "-frames:v", "1", "-vf", "scale=1600:900,setsar=1", photo)
        slots = [{"index": 1, "start_frame": 0, "frames": 30, "start": 0.0, "end": 1.0, "length": 1.0,
                  "placeholder": "#2563eb", "fill": {"path": clip, "kind": "video", "in": 0.0}},
                 {"index": 2, "start_frame": 30, "frames": 30, "start": 1.0, "end": 2.0, "length": 1.0,
                  "placeholder": "#2563eb", "fill": {"path": photo, "kind": "photo", "in": 0.0}}]
        lay = {"enabled": True, "slots": [dict(_ls("pip"), slot=1, start=0.0, end=1.0),
                                          dict(_ls("clip_over_clip", bg="blur"), slot=2, start=1.0, end=2.0)]}
        for s_ in lay["slots"]:
            for p_ in s_["panels"]:
                p_["px"] = layout._px(p_["rect"], 720, 1280)
        t = {"template": {"width": 720, "height": 1280, "fps": "30/1", "frames": 60, "duration": 2.0,
                          "slots": slots, "end_card": {"enabled": False, "duration": 2.0}}, "layout": lay}
        out = p("ff.mp4")
        fullframe.install()
        try:
            from layers import render as render_1b
            l10.install_render_hook()
            info = render_1b.render(t, out, labels=False, cover=False, preset="veryfast")
        finally:
            fullframe.uninstall()
        self.assertEqual(media.probe(out)["width"], 1080)
        self.assertEqual(media.probe(out)["height"], 1920)
        self.assertEqual([n["slot"] for n in fullframe._last["fullframe"]], [1, 2], info.get("warnings"))

        def gray(path, ss, vf):
            return subprocess.run([FFMPEG, "-v", "error", "-ss", str(ss), "-i", path, "-frames:v", "1", "-vf",
                                   vf + ",scale=54:96,format=gray", "-f", "rawvideo", "-"],
                                  capture_output=True, check=True).stdout
        cover = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"
        for t_out, src, t_src in ((0.5, clip, 0.5), (1.5, photo, 0)):
            got = gray(out, t_out, "null")
            want = gray(src, t_src, cover)
            diff = sum(abs(a - b) for a, b in zip(got, want)) / len(got)
            self.assertLess(diff, 12, (src, diff))


# ---------------------------------------------------------------- 6. captions fit the safe area

ITEM = {"id": 1, "start": 0.0, "end": 2.0, "x": 0.25, "y": 0.72, "w": 0.48, "h": 0.077, "font_size": 197,
        "line_pitch": 236, "line_em": 1.2, "align": "center", "position": "bottom", "weight": "bold",
        "lines": [{"x": 0.25, "y": 0.72, "w": 0.48, "h": 0.077, "words": 2}], "color": "#ffffff", "box": None}
C = {"width": 1080, "height": 1920}


class TestCaptionFit(unittest.TestCase):
    def test_long_wording_wraps_and_shrinks_inside_the_safe_area(self):
        for text in ("POV: the whole crew finally made it to the coast after six hours in the car",
                     "This is the most ridiculously long caption anyone has ever typed into a reel template, "
                     "honestly, and it keeps going for a while longer than anyone would read",
                     "Hi"):
            lay = cfit.fit(C, ITEM, text)
            self.assertTrue(cfit.inside_safe(lay, "center", 1080, 1920), (text, lay))
            self.assertEqual(" ".join(lay["lines"]).split(), text.split())       # every word kept, in order
            self.assertGreaterEqual(lay["size"], cfit.MIN_SIZE)
        self.assertEqual(cfit.fit(C, ITEM, "Hi")["size"], 197)                    # short wording: unchanged

    def test_measured_width_matches_drawtext(self):
        lay = cfit.fit(C, ITEM, "Save this for later and send it to a friend")
        font = media.find_font()
        exact = ta.text_widths(font, lay["size"], lay["lines"])
        for l in lay["lines"]:
            self.assertLessEqual(exact[l], 1080 * (1 - 2 * cfit.SAFE_X) + 1, l)

    def test_left_aligned_box_near_the_edge_is_moved_in(self):
        it = dict(ITEM, x=0.7, w=0.28, align="left", font_size=80, line_pitch=96)
        lay = cfit.fit(C, it, "A caption that starts near the right edge")
        self.assertTrue(cfit.inside_safe(lay, "left", 1080, 1920), lay)

    def test_box_at_the_very_top_or_bottom_moves_into_the_safe_area(self):
        for y in (0.0, 0.95):
            it = dict(ITEM, y=y, position="top", font_size=90, line_pitch=108)
            lay = cfit.fit(C, it, "Tag a friend who needs this")
            self.assertTrue(cfit.inside_safe(lay, "center", 1080, 1920), (y, lay))

    def test_unbreakable_word_and_explicit_lines(self):
        lay = cfit.fit(C, ITEM, "Supercalifragilisticexpialidociousandthensomemorewordsandmore")
        self.assertTrue(cfit.inside_safe(lay, "center", 1080, 1920), lay)
        lay = cfit.fit(C, dict(ITEM, font_size=60, line_pitch=72), "line one\nline two\nline three")
        self.assertEqual(lay["lines"], ["line one", "line two", "line three"])

    def test_simultaneous_captions_do_not_overlap(self):
        items = [dict(ITEM, id=k, y=0.5, h=0.1, font_size=110, line_pitch=132, start=0.0, end=3.0) for k in (1, 2, 3)]
        texts = {1: "POV: the whole crew finally made it", 2: "Wait for it...", 3: "Save this for the next trip"}
        font = media.find_font()
        lays = cfit.fit_all(C, items, lambda i: texts[i["id"]], lambda i: font)
        rects = [cfit.block_rect(lays[k], "center") for k in (1, 2, 3)]
        for a in range(3):
            self.assertTrue(cfit.inside_safe(lays[a + 1], "center", 1080, 1920))
            for b in range(a + 1, 3):
                ra, rb = rects[a], rects[b]
                self.assertFalse(ra[1] < rb[3] and rb[1] < ra[3], (ra, rb))
        # captions at different times may share the same place
        later = [dict(items[0], start=0.0, end=1.0), dict(items[1], start=1.0, end=2.0)]
        lays = cfit.fit_all(C, later, lambda i: texts[i["id"]], lambda i: font)
        self.assertNotIn("moved_from", lays[2])

    def test_rendered_caption_stays_in_frame(self):
        """Layer 5's static text pass draws a long caption: every drawn pixel is inside the safe area."""
        src = p("black.mp4")
        ff("-f", "lavfi", "-i", "color=c=black:s=1080x1920:r=30:d=1", "-c:v", "libx264", "-preset", "veryfast",
           "-pix_fmt", "yuv420p", src)
        sec = {"width": 1080, "height": 1920, "items": [dict(ITEM, wording="POV: the whole crew finally made it to "
                                                              "the coast after six hours in the car and more")]}
        out = p("cap.mp4")
        ot.overlay(src, out, sec, preset="veryfast")
        g = subprocess.run([FFMPEG, "-v", "error", "-ss", "0.5", "-i", out, "-frames:v", "1", "-vf", "format=gray",
                            "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
        xs, ys = [], []
        for y in range(0, 1920, 2):
            row = g[y * 1080:(y + 1) * 1080]
            for x in range(0, 1080, 2):
                if row[x] > 128:
                    xs.append(x)
                    ys.append(y)
        self.assertTrue(xs)
        sx0, sy0, sx1, sy1 = cfit.safe_area(1080, 1920)
        self.assertGreaterEqual(min(xs), sx0 - 4)
        self.assertLessEqual(max(xs), sx1 + 4)
        self.assertGreaterEqual(min(ys), sy0 - 4)
        self.assertLessEqual(max(ys), sy1 + 4)


# ---------------------------------------------------------------- 7. UI variants: Render button

UI = os.path.join(os.path.dirname(os.path.dirname(ROOT)), "reel-copier-ui")


class TestUIRenderButton(unittest.TestCase):
    def setUp(self):
        if not os.path.isdir(UI):
            self.skipTest("UI worktree not present")

    def test_every_variant_mounts_the_render_panel(self):
        variants = sorted(d for d in os.listdir(UI) if d.startswith("ui-0"))
        self.assertEqual(len(variants), 5)
        node = shutil.which("node")
        for d in variants:
            with self.subTest(variant=d):
                with open(os.path.join(UI, d, "index.html"), encoding="utf-8") as f:
                    page = f.read()
                self.assertIn('id="rcr"', page)
                self.assertIn("RC.renderPanel(", page)
                with open(os.path.join(UI, d, "shared.js"), encoding="utf-8") as f:
                    js = f.read()
                for needle in ("/api/render", "uploadClip", "renderPanel(el", "kind=clip"):
                    self.assertIn(needle, js)
                if node:
                    r = subprocess.run([node, "--check", os.path.join(UI, d, "shared.js")], capture_output=True, text=True)
                    self.assertEqual(r.returncode, 0, r.stderr)

    def test_serve_prefers_the_phase15_backend(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("ui_serve", os.path.join(UI, "ui-01-techy", "serve.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        old = os.environ.pop("RC_BACKEND", None)
        try:
            self.assertEqual(os.path.basename(mod.find_backend()), "phase-15-refine-1")
        finally:
            if old is not None:
                os.environ["RC_BACKEND"] = old

    def test_render_button_headless(self):
        """Drive a variant's Render button in headless Chrome (tests/ui_headless.mjs, DevTools protocol, no
        npm): analyse a reel, add a clip and a photo, type a caption, click Render. The render is 1080x1920
        and carries the reel's own audio at lag 0."""
        import socket
        import urllib.request
        node, chrome = shutil.which("node"), os.environ.get("CHROME") or shutil.which("google-chrome")
        if not node or not chrome:
            self.skipTest("node or google-chrome not installed")
        reel = p("ui_reel.mp4")
        ff("-ss", "2", "-t", "4", "-i", REAL, "-vf", "scale=540:960", "-r", "30", "-c:v", "libx264",
           "-preset", "veryfast", "-c:a", "aac", reel)
        clip = p("ui_clip.mp4")
        ff("-ss", "10", "-t", "4", "-i", REAL, "-vf", "scale=1920:1080", "-r", "30", "-c:v", "libx264",
           "-preset", "veryfast", "-an", clip)
        photo = p("ui_photo.jpg")
        ff("-ss", "15", "-i", REAL, "-frames:v", "1", "-vf", "scale=1600:900", photo)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env = dict(os.environ, REELCOPIER_CACHE=p("ui-cache"), CHROME=chrome)
        srv = subprocess.Popen([sys.executable, os.path.join(UI, "ui-02-simple", "serve.py"), "--port", str(port)],
                               cwd=os.path.join(UI, "ui-02-simple"), env=env, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
        try:
            base = f"http://127.0.0.1:{port}"
            for _ in range(60):
                try:
                    urllib.request.urlopen(base + "/api/backend", timeout=2).read()
                    break
                except OSError:
                    time.sleep(0.5)
            with open(reel, "rb") as fh:
                req = urllib.request.Request(base + "/api/upload?kind=reel", data=fh.read(), method="POST",
                                             headers={"X-Filename": "ui_reel.mp4"})
            urllib.request.urlopen(req, timeout=60).read()
            r = subprocess.run([node, os.path.join(HERE, "ui_headless.mjs"), base + "/?reel=ui_reel.mp4&src=reel",
                                clip, photo], capture_output=True, text=True, env=env, timeout=900)
            res = json.loads(r.stdout.strip().splitlines()[-1])
            self.assertEqual(r.returncode, 0, res)
            self.assertTrue(res["status"].startswith("done"), res)
            self.assertTrue(res["song_box"])
            self.assertFalse(res["sfx_box"])
            self.assertIn("ui_clip.mp4", res["assigned"])
            out = p("ui_render.mp4")
            with open(out, "wb") as fh:
                fh.write(urllib.request.urlopen(res["video"], timeout=60).read())
        finally:
            srv.kill()
            srv.wait()
        info = media.probe(out)
        self.assertEqual((info["width"], info["height"]), (1080, 1920))
        a, b = _pcm(reel), _pcm(out)
        c = _corr(a, b, range(-200, 201), 2000, 6000)
        self.assertEqual(max(c, key=c.get), 0)
        self.assertGreater(c[0], 0.95)

    def test_slot_assignment_logic(self):
        """RC.assign: photos to photo/screen/short slots, clips to the rest (run in node if present)."""
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        with open(os.path.join(UI, "ui-01-techy", "shared.js"), encoding="utf-8") as fh:
            js = fh.read()
        prog = js + """
const T = {template: {slots: [{index: 1, length: 2}, {index: 2, length: 0.3}, {index: 3, length: 1.5}]},
           media_type: {slots: [{index: 3, type: "screen"}]}};
const files = [{name: "a.mp4", kind: "video"}, {name: "b.jpg", kind: "photo"}];
const m = RC.assign(T, files);
console.log(JSON.stringify([m[1].name, m[2].name, m[3].name]));"""
        f = p("assign.js")
        with open(f, "w") as fh:
            fh.write(prog)
        r = subprocess.run([node, f], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), ["a.mp4", "b.jpg", "b.jpg"])


# ---------------------------------------------------------------- 8. the reference's own audio in the render

def _pcm(path, rate=4000):
    """Mono s16 samples of a file's audio at `rate` (empty if it has none)."""
    import array
    b = subprocess.run([FFMPEG, "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"],
                       capture_output=True).stdout
    a = array.array("h")
    a.frombytes(b[:len(b) // 2 * 2])
    return a


def _corr(a, b, lags, n0, n):
    """{lag: normalised correlation of b[k + lag] with a[k]} over k in [n0, n0 + n)."""
    import math
    ea = math.sqrt(sum(a[k] * a[k] for k in range(n0, n0 + n))) or 1.0
    out = {}
    for lag in lags:
        if n0 + lag < 0 or n0 + n + lag > len(b):
            continue
        num = sum(a[k] * b[k + lag] for k in range(n0, n0 + n))
        eb = math.sqrt(sum(b[k + lag] ** 2 for k in range(n0, n0 + n))) or 1.0
        out[lag] = num / (ea * eb)
    return out


class TestSourceAudio(unittest.TestCase):
    """The render carries the reference's own audio (the song) from its first frame; Layer 8's synthetic
    sound effects are off unless asked for."""

    @classmethod
    def setUpClass(cls):
        cls.cache = p("sa-cache")
        song = ("anoisesrc=c=pink:r=44100:a=0.5:d=6:seed=7,"
                "volume='0.25+0.75*gt(mod(t\\,0.5)\\,0.3)':eval=frame")
        cls.ref = p("song_ref.mp4")
        ff("-f", "lavfi", "-i", "testsrc2=size=540x960:rate=30:duration=6", "-f", "lavfi", "-i", song,
           "-shortest", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
           cls.ref)
        # the same reel, but its audio starts 0.25 s after the first video frame
        cls.late = p("song_late.mp4")
        ff("-i", cls.ref, "-itsoffset", "0.25", "-i", cls.ref, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
           "-c:a", "aac", "-b:a", "192k", cls.late)       # (re-encoded: a stream copy would expose AAC priming)
        # a fill clip with a different song of its own (it must not be heard)
        cls.fill = p("fill_with_audio.mp4")
        ff("-ss", "2", "-t", "4", "-i", REAL, "-vf", "scale=1920:1080", "-r", "30", "-c:v", "libx264",
           "-preset", "veryfast", "-c:a", "aac", cls.fill)
        env = dict(os.environ, REELCOPIER_CACHE=cls.cache)
        cls.env = env
        cls.tj = p("song_tpl.json")
        r = subprocess.run([sys.executable, os.path.join(ROOT, "reelcopier15.py"), "template", cls.ref, "-o", cls.tj,
                            "--serial"], capture_output=True, text=True, env=env, timeout=900)
        assert r.returncode == 0, r.stderr[-2000:]
        from layers import template as tpl_
        with open(cls.tj) as fh:
            t = json.load(fh)
        for s_ in t["template"]["slots"]:
            tpl_.fill(t, s_["index"], cls.fill, 0.0)
        if t.get("sfx"):
            from layers import sfx as sfx_
            t["sfx"]["hits"] = []
            sfx_.add_hit(t["sfx"], "click", 1.0)
            sfx_.assign_slots(t["sfx"], t)                  # gives the hit its library sound
        cls.t = t
        with open(cls.tj, "w") as fh:
            json.dump(t, fh)
        late = dict(t, reference=os.path.abspath(cls.late))
        cls.tj_late = p("song_tpl_late.json")
        with open(cls.tj_late, "w") as fh:
            json.dump(late, fh)
        cls.fmt = t["template"]["frames"] / float(media.fps_fraction(t["template"]["fps"]))

    def render(self, tj, out, *extra):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "reelcopier15.py"), "render", tj, "-o", out,
                            "--preset", "veryfast", *extra], capture_output=True, text=True, env=self.env, timeout=900)
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        with open(os.path.splitext(out)[0] + "_result.json") as fh:
            return r.stdout, json.load(fh)

    def test_render_audio_is_the_source_song_at_zero_offset(self):
        out = p("song_render.mp4")
        log, info = self.render(self.tj, out)
        self.assertTrue(info["source_audio"]["enabled"], info.get("source_audio"))
        self.assertFalse(info["sfx_on"])
        self.assertIn("synthetic sound effects off", log)
        a, b = _pcm(self.ref), _pcm(out)
        self.assertGreater(len(b), 4000 * self.fmt * 0.98)
        c = _corr(a, b, range(-400, 401), 2000, 8000)          # +-100 ms around 0.5..2.5 s
        lag = max(c, key=c.get)
        self.assertEqual(lag, 0, (lag, c[lag]))
        self.assertGreater(c[0], 0.95)
        self.assertLess(max(v for k, v in c.items() if abs(k) > 20), 0.5)   # one sharp peak
        # later in the format too (no drift): 3.5..4.5 s
        self.assertGreater(_corr(a, b, [0], 14000, 4000)[0], 0.95)

    def test_audio_that_starts_late_stays_late(self):
        """A reference whose audio starts ~0.25 s after its first video frame: the render plays it at the same
        place, matching the source's audio laid on the source's own timeline (silence before it)."""
        out = p("song_late_render.mp4")
        _, info = self.render(self.tj_late, out)
        self.assertGreater(info["source_audio"]["offset"], 0.2)
        timeline = p("late_timeline.wav")       # the source's audio from its video's frame 0, as a player plays it
        ff("-i", self.late, "-vn", "-af", "aresample=async=1:first_pts=0", "-ac", "1", "-ar", "4000", timeline)
        a, b = _pcm(timeline), _pcm(out)
        c = _corr(a, b, range(-400, 401), 3000, 6000)
        lag = max(c, key=c.get)
        self.assertEqual(lag, 0, (lag, c[lag]))
        self.assertGreater(c[0], 0.95)
        # and the song really arrives late: the first 0.2 s of the render are (near) silent
        self.assertLess(max(abs(v) for v in b[:800]), 400)

    def test_no_source_audio_and_sfx_opt_in(self):
        out = p("song_off.mp4")
        _, info = self.render(self.tj, out, "--no-source-audio")
        self.assertFalse((info["source_audio"] or {}).get("enabled"))
        b = _pcm(out)
        self.assertLess(max((abs(v) for v in b), default=0), 50)     # silent (or no audio track at all)
        if self.t.get("sfx"):
            out = p("song_sfx.mp4")
            log, info = self.render(self.tj, out, "--sfx")
            self.assertTrue(info["sfx_on"])
            self.assertEqual(len(info.get("sfx_placed") or []), 1)

    def test_graph_keeps_the_video_concat_last(self):
        """With the song mixed in, Layer 1b's video concat is still the graph's last chain, so Layer 11 can
        rewrite it into transitions (a render with audio + transitions used to fail)."""
        import reelcopier12 as l12
        base = l12._base_build_command                     # Layer 1b's own build_command (no hooks)
        t = dict(self.t, source_audio={"enabled": True, "path": self.ref, "offset": 0.0, "gain_db": 0.0})
        args, _ = base(t, p("x.mp4"), tempfile.mkdtemp(dir=TMP))
        graph = args[args.index("-filter_complex") + 1].split(";\n")
        self.assertRegex(graph[-1], r"concat=n=\d+:v=1:a=0\[v\]$")
        self.assertTrue(any("[srcaudio]" in g for g in graph))
        self.assertIn("[a]", args[args.index("-map", args.index("-map") + 1) + 1])

    def test_page_render_defaults(self):
        """The page's render request: original audio on and sound effects off unless the body asks."""
        import reelcopier1b as rc
        seen = {}

        def fake(body):
            seen["sfx"] = (body.get("sfx") or {}).get("enabled")
            seen["audio"] = fullframe.audio_settings()
            return {}
        old = rc.render_request
        rc.render_request = fake
        try:
            fullframe.install_server_hooks()
            rc.render_request({"reference": {}})
            self.assertEqual((seen["sfx"], seen["audio"]["source"]), (False, True))
            rc.render_request({"reference": {}, "sfx": {"enabled": True}, "source_audio": {"enabled": False}})
            self.assertEqual((seen["sfx"], seen["audio"]["source"]), (True, False))
            self.assertTrue(fullframe.audio_settings()["source"])    # reset after each request
        finally:
            rc.render_request = old


class TestPhotoPrescale(unittest.TestCase):
    def test_big_photo_is_prescaled_small_one_kept(self):
        big, small = p("big.jpg"), p("small.jpg")
        ff("-f", "lavfi", "-i", "testsrc2=size=6000x3376:rate=1:duration=1", "-frames:v", "1", big)
        ff("-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=1:duration=1", "-frames:v", "1", small)
        t = {"template": {"slots": [{"index": 1, "fill": {"path": big, "kind": "photo"}},
                                    {"index": 2, "fill": {"path": small, "kind": "photo"}}]}}
        tmp = tempfile.mkdtemp(dir=TMP)
        t2, n = fullframe.prescale_photos(t, tmp)
        self.assertEqual(n, 1)
        self.assertEqual(t2["template"]["slots"][1]["fill"]["path"], small)
        info = media.probe(t2["template"]["slots"][0]["fill"]["path"])
        self.assertEqual(info["height"], fullframe.PHOTO_COVER[1])          # covers 1620x2880, not more
        self.assertGreaterEqual(info["width"], fullframe.PHOTO_COVER[0])
        self.assertEqual(t["template"]["slots"][0]["fill"]["path"], big)    # the template itself is untouched


class TestManySlotRender(unittest.TestCase):
    """More than SEGMENT_MIN_SLOTS slots: each slot is pre-rendered and read with an on-demand `movie=`
    source (a one-pass graph with one input per slot ran ffmpeg out of memory on r4)."""

    def test_segment_mode_matches_one_pass(self):
        from layers import render as render_1b
        from layers import template as tpl_
        import reelcopier12 as l12
        clip = p("many_clip.mp4")
        ff("-ss", "3", "-t", "6", "-i", REAL, "-vf", "scale=1920:1080", "-r", "30", "-c:v", "libx264",
           "-preset", "veryfast", "-an", clip)
        photo = p("many_photo.jpg")
        ff("-ss", "9", "-i", REAL, "-frames:v", "1", "-vf", "scale=1600:900", photo)
        n, per = 14, 6
        slots = []
        for k in range(n):
            s_ = {"index": k + 1, "start_frame": k * per, "frames": per, "start": k * per / 30,
                  "end": (k + 1) * per / 30, "length": per / 30, "placeholder": "#2563eb", "fill": None}
            if k % 3 == 0:
                s_["fill"] = {"path": photo, "kind": "photo", "in": 0.0}
            elif k % 3 == 1:
                s_["fill"] = {"path": clip, "kind": "video", "in": round(0.2 * k, 2)}
            slots.append(s_)                                   # every 3rd slot: an empty placeholder
        t = {"template": {"width": 360, "height": 640, "fps": "30/1", "frames": n * per, "duration": n * per / 30,
                          "slots": slots, "end_card": {"enabled": False, "duration": 2.0}}}
        base = l12._base_build_command                         # Layer 1b's own build_command
        outs = {}
        old = render_1b.SEGMENT_MIN_SLOTS
        try:
            for mode, limit in (("segments", 12), ("one_pass", 999)):
                render_1b.SEGMENT_MIN_SLOTS = limit
                tmp = tempfile.mkdtemp(dir=TMP)
                out = p(f"many_{mode}.mp4")
                args, _ = base(t, out, tmp, labels=True, preset="veryfast")
                g = args[args.index("-filter_complex") + 1]
                self.assertEqual(g.count("movie="), n if mode == "segments" else 0)
                subprocess.run(args, check=True, capture_output=True)
                outs[mode] = out
        finally:
            render_1b.SEGMENT_MIN_SLOTS = old
        for out in outs.values():
            got = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                                  "stream=nb_read_frames", "-of", "csv=p=0", out], capture_output=True, text=True).stdout
            self.assertEqual(int(got.strip()), n * per)
        r = subprocess.run([FFMPEG, "-v", "info", "-i", outs["segments"], "-i", outs["one_pass"], "-lavfi", "psnr",
                            "-f", "null", "-"], capture_output=True, text=True)
        psnr = float(r.stderr.rsplit("average:", 1)[1].split()[0])
        self.assertGreater(psnr, 40, r.stderr[-400:])


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
