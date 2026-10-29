#!/usr/bin/env python3
"""Build the Layer 1b demo: outputs/demo_template_fill.mp4 (+ template JSON, snapshot HTML).

Fills the template of test_reels/Story_RiversAndRoads.mp4 with *shifted* segments of the
same reel (each taken from inside one original clip, so no stray cut lands mid-slot), one
still photo grabbed from the reel, three empty slots (colour placeholders) and the 2 s end
card with a generated logo + chime. Expected length: 24.30 s + 2.00 s = 26.30 s (789 frames).
"""

import math
import os
import struct
import subprocess
import sys
import wave
import zlib
from array import array

from layers import media, render, template as tpl
import reelcopier1b as app

ROOT = os.path.dirname(os.path.abspath(__file__))
REEL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")
OUT = os.path.join(ROOT, "outputs")
ASSETS = os.path.join(OUT, "demo_assets")

# slot -> ("video", in-point in the reference) | ("photo", time to grab) ; missing = placeholder
DEMO_FILLS = {
    1: ("video", 21.40),   # 2.5 s from inside clip 11 (21.00-24.30)
    2: ("video", 0.30),    # 2.0 s from inside clip 1  (0.00-2.50)
    4: ("video", 4.80),    # 2.0 s from inside clip 3  (4.50-7.00)
    5: ("photo", 10.00),   # still frame from clip 5
    6: ("video", 7.20),    # 1.5 s from inside clip 4  (7.00-9.00)
    8: ("video", 13.00),   # 2.5 s = clip 7 (13.00-15.50, the whip pan)
    9: ("video", 19.50),   # 1.0 s from inside clip 10 (19.00-21.00)
    10: ("video", 15.80),  # 2.0 s from inside clip 8  (15.50-18.00)
}                          # slots 3, 7, 11 stay empty -> colour placeholders


def write_png(path, size=480):
    """A transparent PNG logo (white ring + dot) written with zlib only."""
    rows = []
    c = size / 2
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            r = math.hypot(x + 0.5 - c, y + 0.5 - c)
            ring = 1.0 - min(1.0, abs(r - size * 0.40) / (size * 0.04))
            dot = 1.0 if r < size * 0.16 else max(0.0, 1.0 - (r - size * 0.16))
            a = int(255 * max(0.0, min(1.0, max(ring, dot))))
            row += bytes((255, 255, 255, a)) if a else bytes(4)
        rows.append(bytes(row))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)

    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)


def write_chime(path, seconds=2.5, rate=48000):
    """A short two-note chime (longer than 2 s so the render has to trim + fade it)."""
    buf = array("h")
    for i in range(int(seconds * rate)):
        t = i / rate
        v = 0.0
        for start, freq in ((0.0, 659.25), (0.25, 987.77)):
            if t >= start:
                v += math.sin(2 * math.pi * freq * (t - start)) * math.exp(-3.0 * (t - start))
        buf.append(int(12000 * v))
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(buf.tobytes())


def main():
    os.makedirs(ASSETS, exist_ok=True)
    photo = os.path.join(ASSETS, "still_10s.jpg")
    for slot, (kind, at) in DEMO_FILLS.items():
        if kind == "photo":
            subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-ss", f"{at}", "-i", REEL,
                            "-frames:v", "1", "-q:v", "2", photo], check=True)
    logo = os.path.join(ASSETS, "logo.png")
    chime = os.path.join(ASSETS, "chime.wav")
    write_png(logo)
    write_chime(chime)

    t = app.make_template(REEL, with_beats=True, end_text="Rivers & Roads Travel")
    for slot, (kind, at) in DEMO_FILLS.items():
        for w in (tpl.fill(t, slot, photo) if kind == "photo" else tpl.fill(t, slot, REEL, at)):
            print("warning:", w)
    card = t["template"]["end_card"]
    card.update(background="#0f3d3e", logo=logo, audio=chime)

    tpl_path = os.path.join(OUT, "demo_template.json")
    tpl.save(t, tpl_path)
    print(tpl.summary(t))
    info = render.render(t, os.path.join(OUT, "demo_template_fill.mp4"))
    for w in info["warnings"]:
        print("warning:", w)
    app.snapshot(t, os.path.join(OUT, "demo_template_snapshot.html"))
    got = media.probe(info["path"])
    print(f"\nwrote {info['path']}: {info['frames']} frames, {got['duration']:.2f}s "
          f"({got['width']}x{got['height']} @ {got['fps']} fps)")
    print(f"wrote {tpl_path}\nwrote {info['cover']}\nwrote {os.path.join(OUT, 'demo_template_snapshot.html')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
