"""Layer 1 tests: cut detection on the reference reel.

Run:  python3 -m unittest discover -s tests -v
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from layers import timing  # noqa: E402

REEL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")

# Ground truth, checked frame by frame (frame N-1 is the old shot, frame N the new one).
# The 13.00-15.50 s clip is one continuous whip-pan shot: it must NOT be split.
TRUE_CUT_FRAMES = [75, 135, 210, 270, 345, 390, 465, 540, 570, 630]
FPS = 30
ONE_FRAME = 1.0 / FPS


def have_ffmpeg():
    try:
        timing.find_tool("ffmpeg"), timing.find_tool("ffprobe")
        return True
    except timing.FFmpegNotFound:
        return False


@unittest.skipUnless(have_ffmpeg() and os.path.exists(REEL), "needs ffmpeg and test_reels/Story_RiversAndRoads.mp4")
class TestRiversAndRoads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = timing.detect_cuts(REEL)

    def test_video_info(self):
        r = self.result
        self.assertEqual(r["frames"], 729)
        self.assertAlmostEqual(r["fps"], 30.0)
        self.assertAlmostEqual(r["duration"], 24.30, places=2)

    def test_every_cut_found_no_false_cuts(self):
        found = [c["frame"] for c in self.result["cuts"]]
        self.assertEqual(len(found), len(TRUE_CUT_FRAMES), f"found {found}")
        for f, t in zip(found, TRUE_CUT_FRAMES):
            self.assertLessEqual(abs(f - t), 1, f"cut at frame {f}, expected {t}")

    def test_cut_times_within_one_frame(self):
        for c, f in zip(self.result["cuts"], TRUE_CUT_FRAMES):
            self.assertLessEqual(abs(c["time"] - f / FPS), ONE_FRAME + 1e-6)

    def test_clips_tile_the_video(self):
        clips = self.result["clips"]
        self.assertEqual(len(clips), len(TRUE_CUT_FRAMES) + 1)
        self.assertEqual(clips[0]["start"], 0.0)
        self.assertAlmostEqual(clips[-1]["end"], self.result["duration"], places=2)
        for a, b in zip(clips, clips[1:]):
            self.assertEqual(a["end"], b["start"])
        self.assertAlmostEqual(sum(c["length"] for c in clips), self.result["duration"], places=1)

    def test_cli_json_and_snapshot(self):
        out = subprocess.run([sys.executable, os.path.join(ROOT, "reelcopier.py"), "cuts", REEL, "--json"],
                             capture_output=True, text=True, check=True).stdout
        data = json.loads(out)
        self.assertEqual([c["frame"] for c in data["timing"]["cuts"]],
                         [c["frame"] for c in self.result["cuts"]])
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "snap.html")
            subprocess.run([sys.executable, os.path.join(ROOT, "reelcopier.py"), "snapshot", REEL, path],
                           capture_output=True, check=True)
            with open(path, encoding="utf-8") as f:
                page = f.read()
            self.assertIn("window.REEL_SNAPSHOT", page)
            self.assertNotIn("http://", page.replace("http://127.0.0.1", ""))
            self.assertNotIn("https://", page)


class TestPickCuts(unittest.TestCase):
    """Synthetic score sequences for the adaptive threshold."""

    def test_isolated_spike_is_a_cut(self):
        s = [0.0] + [0.02] * 30
        s[15] = 0.4
        self.assertEqual(timing.pick_cuts(s), [15])

    def test_busy_motion_is_not_a_cut(self):
        s = [0.0] + [0.15, 0.2, 0.18, 0.22, 0.17, 0.21] * 6  # whip pan: uniformly high
        self.assertEqual(timing.pick_cuts(s), [])

    def test_cut_next_to_fast_pan(self):
        s = [0.0] + [0.02] * 15 + [0.35] + [0.12, 0.15, 0.1, 0.14] * 4
        self.assertEqual(timing.pick_cuts(s), [16])

    def test_single_frame_flash_rejected(self):
        s = [0.0] + [0.02] * 30
        s[10] = 0.5
        s[11] = 0.5
        flash = [1.0] * len(s)
        flash[10] = 0.03  # frame 11 looks like frame 9 again
        self.assertEqual(timing.pick_cuts(s, flash), [])


if __name__ == "__main__":
    unittest.main()
