"""Synthetic reels with known on-screen text (ground truth for the Layer 5 tests and demo).

The footage is the first seconds of the reference reel (real, moving, with cuts at 2.50 and
4.50 s), so the detector has to find the text over real backgrounds, not a flat colour.
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from layers import media  # noqa: E402

REEL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")
FONT_BOLD = media.find_font()
FONT_REGULAR = next((p for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                                 "/System/Library/Fonts/Supplemental/Arial.ttf") if os.path.isfile(p)), FONT_BOLD)

# Times are frame-exact at 30 fps: start frame = start * 30, last frame = end * 30 - 1.
TRUTH = [
    {"text": "3 PLACES\nYOU MISSED", "start": 0.50, "end": 2.80, "size": 96, "color": "#ffffff",
     "weight": "bold", "align": "center", "top": 300, "box": None},
    {"text": "ask a local", "start": 3.00, "end": 5.00, "size": 64, "color": "#000000",
     "weight": "bold", "align": "left", "left": 100, "top": 1500, "box": "#ffffff"},
    {"text": "worth the drive", "start": 4.20, "end": 6.40, "size": 72, "color": "#ffd400",
     "weight": "regular", "align": "center", "top": 900, "box": None},
]
DURATION = 7.0


def _esc(path):
    return path.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def drawtext_chain(items, tmp):
    chains = []
    for k, it in enumerate(items):
        font = FONT_BOLD if it["weight"] == "bold" else FONT_REGULAR
        lines = it["text"].split("\n")
        pitch = int(it["size"] * 1.2)
        for i, line in enumerate(lines):
            tf = os.path.join(tmp, f"fx{k}_{i}.txt")
            with open(tf, "w", encoding="utf-8") as f:
                f.write(line)
            x = "(w-text_w)/2" if it["align"] == "center" else str(it.get("left", 100))
            box = (f":box=1:boxcolor=0x{it['box'].lstrip('#')}@1:boxborderw={int(it['size'] * 0.3)}"
                   if it["box"] else "")
            # half a frame of slack so float t never lands on the edge
            en = f"gte(t\\,{it['start'] - 1 / 60:.4f})*lt(t\\,{it['end'] - 1 / 60:.4f})"
            chains.append(f"drawtext=fontfile='{_esc(font)}':textfile='{_esc(tf)}':fontsize={it['size']}:"
                          f"fontcolor=0x{it['color'].lstrip('#')}:x={x}:y={it['top'] + i * pitch}{box}:enable='{en}'")
    return chains


def make_text_reel(out, tmp, items=TRUTH, duration=DURATION):
    """1080x1920 30 fps H.264 reel: reference footage + the given text items."""
    os.makedirs(tmp, exist_ok=True)
    vf = ",".join(["scale=1080:1920,setsar=1,fps=30"] + drawtext_chain(items, tmp) + ["format=yuv420p"])
    subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", REEL, "-t", f"{duration}",
                    "-vf", vf, "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", out], check=True)
    return out


if __name__ == "__main__":
    make_text_reel(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "/tmp/fx")
