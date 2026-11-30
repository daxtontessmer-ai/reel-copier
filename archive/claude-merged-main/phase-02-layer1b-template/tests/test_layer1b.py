"""Layer 1b tests: template slots, fills, frame-accurate render, beats, end card, CLI, web.

Run from phase-02-layer1b-template/:  python3 -m unittest discover -s tests -v
"""

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import wave
from array import array

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import reelcopier1b as app  # noqa: E402
from layers import beats, media, render, template as tpl  # noqa: E402

REEL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")
REEL_CUTS = [2.5, 4.5, 7.0, 9.0, 11.5, 13.0, 15.5, 18.0, 19.0, 21.0]  # Layer 1 ground truth
FFMPEG = media.find_tool("ffmpeg")


def synthetic_cuts(frame_counts, fps=30.0, w=180, h=320):
    """A Layer 1 style cuts JSON with clips of the given frame counts."""
    clips, start = [], 0
    for i, n in enumerate(frame_counts):
        clips.append({"index": i + 1, "start": start / fps, "end": (start + n) / fps,
                      "length": n / fps, "start_frame": start, "end_frame": start + n - 1})
        start += n
    return {"version": 1, "source": "synthetic.mp4",
            "timing": {"video": "synthetic.mp4", "fps": fps, "duration": start / fps, "frames": start,
                       "width": w, "height": h, "clips": clips,
                       "cuts": [{"frame": c["start_frame"], "time": c["start"]} for c in clips[1:]]}}


def ramp_clip(path, n=32, step=8, size=64, fps=30):
    """Lossless clip whose frame i is flat gray at level i*step (frame identity is readable)."""
    raw = b"".join(bytes([i * step]) * (size * size) for i in range(n))
    subprocess.run([FFMPEG, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray",
                    "-s", f"{size}x{size}", "-r", str(fps), "-i", "-", "-c:v", "libx264", "-qp", "0",
                    "-pix_fmt", "yuv444p", path], input=raw, check=True)


def frame_count(path):
    out = subprocess.run([media.find_tool("ffprobe"), "-v", "error", "-count_frames", "-select_streams", "v:0",
                          "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", path],
                         capture_output=True, text=True, check=True).stdout
    return int(out.strip())


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def nearest(rgb, palette):
    return min(palette, key=lambda k: sum((a - b) ** 2 for a, b in zip(rgb, palette[k])))


def mean_rgb(frame):
    n = len(frame) // 3
    return tuple(sum(frame[c::3]) / n for c in range(3))


class TestTemplate(unittest.TestCase):
    def test_slots_match_clip_frames_exactly(self):
        counts = [75, 60, 1, 44, 99]
        t = tpl.build(synthetic_cuts(counts))
        slots = t["template"]["slots"]
        self.assertEqual([s["frames"] for s in slots], counts)
        self.assertEqual(t["template"]["frames"], sum(counts))
        self.assertEqual(t["template"]["fps"], "30/1")
        start = 0
        for s, n in zip(slots, counts):
            self.assertEqual(s["start_frame"], start)
            self.assertAlmostEqual(s["start"], start / 30, places=4)
            self.assertAlmostEqual(s["length"], n / 30, places=4)
            self.assertIsNone(s["fill"])
            start += n
        self.assertEqual(slots[-1]["end"], t["template"]["duration"])
        self.assertEqual(t["template"]["end_card"]["duration"], 2.0)
        self.assertEqual(tpl.end_card_frames(t), 60)
        self.assertEqual(tpl.total_frames(t), sum(counts) + 60)
        self.assertIn("timing", t)  # earlier layer's section is kept, not rewritten

    def test_ntsc_rate_is_exact(self):
        t = tpl.build(synthetic_cuts([100, 50], fps=29.97))
        self.assertEqual(t["template"]["fps"], "30000/1001")
        self.assertEqual(tpl.end_card_frames(t), 60)  # round(2.0 * 29.97)

    def test_bad_cuts_rejected(self):
        with self.assertRaises(tpl.TemplateError):
            tpl.build({"timing": {"fps": 30}})
        bad = synthetic_cuts([10, 10])
        bad["timing"]["clips"][1]["start_frame"] = 0
        with self.assertRaises(tpl.TemplateError):
            tpl.build(bad)

    def test_reference_reel_template(self):
        t = app.make_template(REEL, with_beats=False)
        tt = t["template"]
        self.assertEqual((tt["width"], tt["height"], tt["fps"]), (1080, 1920, "30/1"))
        self.assertEqual(tt["frames"], 729)
        self.assertAlmostEqual(tt["duration"], 24.30, places=6)
        self.assertEqual([s["start"] for s in tt["slots"][1:]], REEL_CUTS)
        self.assertEqual([s["length"] for s in tt["slots"]],
                         [2.5, 2.0, 2.5, 2.0, 2.5, 1.5, 2.5, 2.5, 1.0, 2.0, 3.3])
        self.assertEqual(sum(s["frames"] for s in tt["slots"]), 729)


class TestFill(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.clip = os.path.join(cls.tmp, "ramp.mp4")
        ramp_clip(cls.clip, n=32)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_fill_and_warnings(self):
        t = tpl.build(synthetic_cuts([20, 40]))
        self.assertEqual(tpl.fill(t, 1, self.clip, 0.1), [])
        self.assertEqual(t["template"]["slots"][0]["fill"]["kind"], "video")
        warn = tpl.fill(t, 2, self.clip, 0.5)  # 32 frames - 15 < 40 needed
        self.assertEqual(len(warn), 1)
        self.assertIn("held", warn[0])
        tpl.clear(t, 2)
        self.assertIsNone(t["template"]["slots"][1]["fill"])

    def test_fill_errors(self):
        t = tpl.build(synthetic_cuts([20]))
        with self.assertRaises(tpl.TemplateError):
            tpl.fill(t, 2, self.clip)
        with self.assertRaises(tpl.TemplateError):
            tpl.fill(t, 1, os.path.join(self.tmp, "missing.mp4"))
        with self.assertRaises(tpl.TemplateError):
            tpl.fill(t, 1, self.clip, -1)
        wav = os.path.join(self.tmp, "a.wav")
        with wave.open(wav, "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\0\0" * 800)
        with self.assertRaises(tpl.TemplateError):
            tpl.fill(t, 1, wav)


class TestRenderFrameAccurate(unittest.TestCase):
    """Decode the render and check every single frame lands in the right slot."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.ramp = os.path.join(cls.tmp, "ramp.mp4")
        ramp_clip(cls.ramp, n=32, step=8)
        cls.wide = os.path.join(cls.tmp, "wide.mp4")  # 16:9 source must be cropped to 9:16
        subprocess.run([FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i",
                        "color=c=0xff8800:s=640x360:r=25:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        cls.wide], check=True)
        cls.photo = os.path.join(cls.tmp, "photo.png")
        subprocess.run([FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x00ffff:s=300x500",
                        "-frames:v", "1", cls.photo], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_placeholder_boundaries_every_frame(self):
        counts = [7, 13, 1, 20, 2, 9]
        t = tpl.build(synthetic_cuts(counts), end_text="")
        t["template"]["end_card"]["background"] = "#ffffff"
        palette = {s["index"]: hex_rgb(s["placeholder"]) for s in t["template"]["slots"]}
        palette["end"] = (255, 255, 255)
        out = os.path.join(self.tmp, "ph.mp4")
        info = render.render(t, out, labels=False, cover=False, preset="ultrafast")
        self.assertEqual(info["frames"], sum(counts) + 60)
        frames = [mean_rgb(f) for f in media.decode_rgb(out, 8, 8)]
        self.assertEqual(len(frames), sum(counts) + 60)
        expected = [i + 1 for i, n in enumerate(counts) for _ in range(n)] + ["end"] * 60
        got = [nearest(f, palette) for f in frames]
        self.assertEqual(got, expected)
        p = media.probe(out)
        self.assertEqual((p["width"], p["height"], p["fps"]), (180, 320, 30))
        self.assertAlmostEqual(p["duration"], (sum(counts) + 60) / 30, places=3)
        self.assertFalse(p["has_audio"])  # silent unless an end-card sound is given

    def test_clip_in_points_trim_and_hold(self):
        counts = [10, 12, 20, 6, 8]
        t = tpl.build(synthetic_cuts(counts), end_text="Brand")
        tpl.fill(t, 2, self.ramp, in_point=10 / 30)   # source frames 10..21
        tpl.fill(t, 3, self.ramp, in_point=20 / 30)   # 20..31, then holds 31 for 8 frames
        tpl.fill(t, 4, self.wide)                     # 16:9 25 fps source, cropped + resampled
        tpl.fill(t, 5, self.photo)
        out = os.path.join(self.tmp, "fill.mp4")
        info = render.render(t, out, labels=False, preset="ultrafast")
        self.assertTrue(any("holding the last frame" in w for w in info["warnings"]))
        self.assertTrue(os.path.isfile(info["cover"]))
        gray = [sum(f) / len(f) for f in media.decode_gray(out, 8, 8)]
        self.assertEqual(len(gray), sum(counts) + 60)
        rgb = [mean_rgb(f) for f in media.decode_rgb(out, 8, 8)]

        def src_frame(level):
            return round(level / 8)

        s2 = [src_frame(g) for g in gray[10:22]]
        self.assertEqual(s2, list(range(10, 22)))
        s3 = [src_frame(g) for g in gray[22:42]]
        self.assertEqual(s3, list(range(20, 32)) + [31] * 8)
        for f in rgb[42:48]:
            self.assertEqual(nearest(f, {"orange": (255, 136, 0), "cyan": (0, 255, 255)}), "orange")
        for f in rgb[48:56]:
            self.assertEqual(nearest(f, {"orange": (255, 136, 0), "cyan": (0, 255, 255)}), "cyan")
        p = media.probe(out)
        self.assertEqual((p["width"], p["height"]), (180, 320))

    def test_end_card_audio_and_logo(self):
        t = tpl.build(synthetic_cuts([30, 15]), end_text="Hi")
        wav = os.path.join(self.tmp, "jingle.wav")
        with wave.open(wav, "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(48000)
            w.writeframes(array("h", (int(8000 * math.sin(i / 10)) for i in range(48000 * 3))).tobytes())
        t["template"]["end_card"].update(audio=wav, logo=self.photo)
        out = os.path.join(self.tmp, "card.mp4")
        render.render(t, out, cover=False, preset="ultrafast")
        p = media.probe(out)
        self.assertTrue(p["has_audio"])
        self.assertEqual(frame_count(out), 45 + 60)

        def max_volume(start, end):
            res = subprocess.run([FFMPEG, "-v", "info", "-ss", str(start), "-to", str(end), "-i", out,
                                  "-vn", "-af", "volumedetect", "-f", "null", "-"],
                                 capture_output=True, text=True)
            line = [x for x in res.stderr.splitlines() if "max_volume" in x][0]
            return float(line.split("max_volume:")[1].split()[0])

        self.assertLess(max_volume(0, 1.45), -60)      # silent during the template
        self.assertGreater(max_volume(1.55, 3.4), -30)  # jingle during the end card

    def test_no_end_card(self):
        t = tpl.build(synthetic_cuts([5, 5]))
        t["template"]["end_card"]["enabled"] = False
        out = os.path.join(self.tmp, "nocard.mp4")
        info = render.render(t, out, cover=False, preset="ultrafast")
        self.assertEqual(info["frames"], 10)
        self.assertEqual(frame_count(out), 10)


class TestReferenceRender(unittest.TestCase):
    """Render the real reference's template and re-detect cuts with Layer 1 (phase-01)."""

    def test_reference_boundaries_redetected(self):
        tmp = tempfile.mkdtemp()
        try:
            t = app.make_template(REEL, with_beats=False, end_text="Test Brand")
            # alternate real footage (shifted, from inside single shots) with placeholders
            for slot, at in {1: 21.4, 2: 0.3, 4: 4.8, 6: 7.2, 8: 13.0, 10: 15.8}.items():
                tpl.fill(t, slot, REEL, at)
            out = os.path.join(tmp, "ref.mp4")
            info = render.render(t, out, cover=False, preset="ultrafast")
            self.assertEqual(info["frames"], 729 + 60)
            p = media.probe(out)
            self.assertEqual((p["width"], p["height"], p["fps"]), (1080, 1920, 30))
            self.assertAlmostEqual(p["duration"], 26.30, places=3)
            self.assertEqual(frame_count(out), 789)
            cuts = tpl.cuts_from_video(out)["timing"]
            frames = [c["frame"] for c in cuts["cuts"]]
            expected = [s["start_frame"] for s in t["template"]["slots"][1:]] + [729]
            self.assertEqual(frames, expected)  # exact frame of every slot boundary + end card
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def click_wav(path, times, seconds, rate=44100):
    buf = array("h", bytes(2 * int(seconds * rate)))
    for t in times:
        i0 = int(t * rate)
        for k in range(int(0.04 * rate)):
            if i0 + k < len(buf):
                buf[i0 + k] = int(20000 * math.exp(-k / 300) * math.sin(k * 0.6))
    with wave.open(path, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate), w.writeframes(buf.tobytes())


class TestBeats(unittest.TestCase):
    def test_click_track(self):
        tmp = tempfile.mkdtemp()
        try:
            clicks = [0.5 + 0.5 * k for k in range(16)]  # 120 bpm, song starts at 0.5 s
            path = os.path.join(tmp, "clicks.wav")
            click_wav(path, clicks, 9.0)
            b = beats.detect(path)
            self.assertAlmostEqual(b["song_start"], 0.5, delta=0.03)
            self.assertAlmostEqual(b["bpm"], 120, delta=2)
            onsets = [o["time"] for o in b["onsets"]]
            self.assertEqual(len(onsets), len(clicks))
            for got, want in zip(onsets, clicks):
                self.assertAlmostEqual(got, want, delta=0.03)
            self.assertGreaterEqual(len(b["beats"]), 15)
            self.assertAlmostEqual(b["beats"][0], 0.5, delta=0.05)
            for got, want in zip(b["beats"], clicks):
                self.assertAlmostEqual(got, want, delta=0.06)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_no_audio(self):
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, "silent.mp4")
            subprocess.run([FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=1",
                            "-c:v", "libx264", path], check=True)
            with self.assertRaises(beats.NoAudio):
                beats.detect(path)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_reference_has_beats(self):
        b = beats.detect(REEL)
        self.assertLess(b["song_start"], 1.0)
        self.assertTrue(MIN_BPM_OK <= b["bpm"] <= 180)
        self.assertGreater(len(b["beats"]), 20)
        self.assertTrue(all(0 <= x <= 24.3 for x in b["beats"]))


MIN_BPM_OK = 70


class TestCLI(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, os.path.join(ROOT, "reelcopier1b.py"), *args],
                              capture_output=True, text=True, cwd=ROOT)

    def test_template_fill_render_from_cuts_json(self):
        tmp = tempfile.mkdtemp()
        try:
            cuts = os.path.join(tmp, "cuts.json")
            with open(cuts, "w") as f:
                json.dump(synthetic_cuts([15, 30, 15]), f)
            clip = os.path.join(tmp, "ramp.mp4")
            ramp_clip(clip)
            tj = os.path.join(tmp, "t.json")
            r = self.run_cli("template", cuts, "-o", tj, "--end-text", "CLI Brand")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("3 slots", r.stdout)
            r = self.run_cli("fill", tj, "2", clip, "--in", "0.1")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("ramp.mp4", r.stdout)
            r = self.run_cli("fill", tj, "9", clip)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("slot 9 does not exist", r.stderr)
            out = os.path.join(tmp, "out.mp4")
            r = self.run_cli("render", tj, "-o", out, "--preset", "ultrafast", "--end-color", "#123456")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("120 frames, 4.00s", r.stdout)
            self.assertEqual(frame_count(out), 120)
            r = self.run_cli("render", tj, "-o", out, "--preset", "ultrafast", "--no-end-card")
            self.assertIn("60 frames, 2.00s", r.stdout)
            snap = os.path.join(tmp, "snap.html")
            r = self.run_cli("snapshot", tj, snap)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(snap) as f:
                page = f.read()
            self.assertIn("window.REEL_SNAPSHOT", page)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_template_from_video_with_beats(self):
        tmp = tempfile.mkdtemp()
        try:
            tj = os.path.join(tmp, "t.json")
            r = self.run_cli("template", REEL, "-o", tj, "--beats")
            self.assertEqual(r.returncode, 0, r.stderr)
            t = tpl.load(tj)
            self.assertEqual(len(t["template"]["slots"]), 11)
            self.assertIn("beats", t)
            self.assertEqual(t["reference"], os.path.abspath(REEL))
            r = self.run_cli("beats", REEL)
            self.assertIn("song start", r.stdout)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestSnapshot(unittest.TestCase):
    def test_snapshot_is_self_contained(self):
        tmp = tempfile.mkdtemp()
        try:
            t = app.make_template(REEL, with_beats=True, end_text="</script><b>x")
            tpl.fill(t, 1, REEL, 21.4)
            out = os.path.join(tmp, "s.html")
            app.snapshot(t, out)
            with open(out, encoding="utf-8") as f:
                page = f.read()
            start = page.index("window.REEL_SNAPSHOT = ") + len("window.REEL_SNAPSHOT = ")
            payload = page[start:page.index(";</script>", start)]
            self.assertNotIn("</script", payload)
            data = json.loads(payload.replace("<\\/", "</"))
            self.assertEqual(len(data["template"]["slots"]), 11)
            self.assertEqual(data["template"]["end_card"]["text"], "</script><b>x")
            self.assertFalse(data["reference_url"].startswith("/"))
            self.assertIn("url", data["template"]["slots"][0]["fill"])
            self.assertNotIn("http://", page.replace("http://127.0.0.1", ""))
            self.assertNotIn("https://", page)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.saved = (dict(app.SOURCES), app.CACHE, app.RENDERS, app.TEMPLATES)
        for k in ("reel", "clip", "brand"):
            app.SOURCES[k] = os.path.join(cls.tmp, k)
        app.SOURCES["render"] = app.RENDERS = os.path.join(cls.tmp, "renders")
        app.CACHE = os.path.join(cls.tmp, "cache")
        app.TEMPLATES = os.path.join(cls.tmp, "templates")
        cls.httpd = app.make_server(0)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        app.SOURCES.clear()
        app.SOURCES.update(cls.saved[0])
        app.CACHE, app.RENDERS, app.TEMPLATES = cls.saved[1:]
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def req(self, path, data=None, headers=None, method=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data,
                                     headers=headers or {}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def test_binds_localhost_only(self):
        self.assertEqual(self.httpd.server_address[0], "127.0.0.1")

    def test_page_and_template(self):
        code, body, _ = self.req("/")
        self.assertEqual(code, 200)
        self.assertIn(b"Reel Copier", body)
        code, body, _ = self.req("/api/reels")
        self.assertIn({"src": "test", "name": "Story_RiversAndRoads.mp4"}, json.loads(body))
        code, body, _ = self.req("/api/template?src=test&name=Story_RiversAndRoads.mp4")
        self.assertEqual(code, 200)
        t = json.loads(body)
        self.assertEqual(len(t["template"]["slots"]), 11)
        self.assertEqual(t["template"]["frames"], 729)
        self.assertIsNotNone(t["beats"])
        code, _, h = self.req(t["reference_url"], headers={"Range": "bytes=0-99"})
        self.assertEqual(code, 206)
        self.assertEqual(h["Content-Length"], "100")

    def test_guards(self):
        code, _, _ = self.req("/media/test/..%2f..%2fSPEC.md")
        self.assertEqual(code, 404)
        code, _, _ = self.req("/api/reels", headers={"Host": "evil.example.com"})
        self.assertEqual(code, 403)
        code, _, _ = self.req("/api/upload?kind=clip", data=b"x", headers={"X-Filename": "a.sh"})
        self.assertEqual(code, 400)
        code, _, _ = self.req("/api/upload?kind=../../x", data=b"x", headers={"X-Filename": "a.mp4"})
        self.assertEqual(code, 400)

    def test_upload_and_render(self):
        clip = os.path.join(self.tmp, "ramp_src.mp4")
        ramp_clip(clip)
        with open(clip, "rb") as f:
            code, body, _ = self.req("/api/upload?kind=clip", data=f.read(),
                                     headers={"X-Filename": "my%20clip.mp4"})
        self.assertEqual(code, 200, body)
        up = json.loads(body)
        self.assertEqual(up["kind"], "video")
        req = {"reference": {"src": "test", "name": "Story_RiversAndRoads.mp4"},
               "fills": {"9": {"name": up["name"], "in": 0}},
               "end_card": {"enabled": True, "text": "Server Brand", "background": "#202020",
                            "text_color": "#ffffff"}}
        code, body, _ = self.req("/api/render", data=json.dumps(req).encode(),
                                 headers={"Content-Type": "application/json"})
        self.assertEqual(code, 200, body)
        info = json.loads(body)
        self.assertEqual(info["frames"], 789)
        self.assertAlmostEqual(info["duration"], 26.30)
        self.assertTrue(info["path"].startswith(self.tmp))
        self.assertEqual(frame_count(info["path"]), 789)
        code, _, _ = self.req(info["url"], method="HEAD")
        self.assertEqual(code, 200)
        req["fills"] = {"1": {"name": "../../SPEC.md"}}
        code, body, _ = self.req("/api/render", data=json.dumps(req).encode())
        self.assertEqual(code, 400)


if __name__ == "__main__":
    unittest.main()
