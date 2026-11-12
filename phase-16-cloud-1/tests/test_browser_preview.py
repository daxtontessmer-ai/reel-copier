import hashlib
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from remake.browser_preview import ensure_browser_preview, probe


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg tools required")
class BrowserPreviewTests(unittest.TestCase):
    def test_sony_pcm_style_audio_becomes_aac_and_original_is_unchanged(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            media = root / "media"
            media.mkdir()
            original = media / "sony-pcm.mov"
            subprocess.run([
                "ffmpeg", "-nostdin", "-v", "error", "-y",
                "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=1",
                "-f", "lavfi", "-i", "sine=frequency=1000:sample_rate=48000:duration=1",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16be", str(original),
            ], check=True)
            before = hashlib.sha256(original.read_bytes()).hexdigest()

            relative = ensure_browser_preview(root, original)
            preview = root / relative
            info = probe(preview)

            self.assertEqual(before, hashlib.sha256(original.read_bytes()).hexdigest())
            self.assertNotEqual(original, preview)
            self.assertEqual("h264", next(s for s in info["streams"] if s["codec_type"] == "video")["codec_name"])
            self.assertEqual("aac", next(s for s in info["streams"] if s["codec_type"] == "audio")["codec_name"])
            data = preview.read_bytes()
            self.assertLess(data.index(b"moov"), data.index(b"mdat"), "faststart must place moov before media data")

            mtime = preview.stat().st_mtime_ns
            self.assertEqual(relative, ensure_browser_preview(root, original))
            self.assertEqual(mtime, preview.stat().st_mtime_ns)


if __name__ == "__main__":
    unittest.main()
