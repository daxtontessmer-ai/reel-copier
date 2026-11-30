"""Layer 2 side-by-side check video: the reference's hook window on the left, what Layer 2
measured on the right, with time-synced markers (cuts, zooms, text boxes).

    left  540x960: the original (silent), a red frame for 0.3 s after each cut, yellow boxes
                   where on-screen text was found, a running clock
    right 540x960: the hook label, the label list, and live callouts ("CUT · punch-in",
                   "FAST ZOOM IN", "TEXT ON SCREEN") while each one happens

This is for checking the labels by eye ("Works when: the hook labels match what I see").
It is not part of the template render.
"""

import os
import shutil
import subprocess
import tempfile

from . import media

PANEL_W, PANEL_H = 540, 960
WRAP = 30  # characters per line on the right panel


def _wrap(text, width=WRAP):
    lines, cur = [], ""
    for word in text.split():
        if cur and len(cur) + 1 + len(word) > width:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    if cur:
        lines.append(cur)
    return lines


def build_command(video, hook, out_path, tmp):
    fps = media.probe(video)["fps"]
    rate = f"{fps.numerator}/{fps.denominator}"
    n = hook["window"]["frames"]
    end = hook["window"]["end"]
    font = media.find_font()
    has_text = media.has_filter("drawtext")
    k = [0]

    def text(content, size, x, y, color="white", enable=None, box=False):
        if not has_text:
            return ""
        k[0] += 1
        path = os.path.join(tmp, f"t{k[0]}.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        opts = [f"textfile={path}", f"fontsize={size}", f"fontcolor={color}", f"x={x}", f"y={y}"]
        if font:
            opts.insert(0, f"fontfile={font}")
        if box:
            opts += ["box=1", "boxcolor=black@0.55", "boxborderw=8"]
        if enable:
            opts.append(f"enable='{enable}'")
        return ",drawtext=" + ":".join(opts)

    left = (f"[0:v]trim=end_frame={n},setpts=PTS-STARTPTS,"
            f"scale={PANEL_W}:{PANEL_H}:force_original_aspect_ratio=increase,crop={PANEL_W}:{PANEL_H},"
            f"setsar=1,format=yuv420p")
    for b in hook["text"]["boxes"]:
        x, y = int(b["x"] * PANEL_W), int(b["y"] * PANEL_H)
        w, h = max(4, int(b["w"] * PANEL_W)), max(4, int(b["h"] * PANEL_H))
        left += (f",drawbox=x={x - 4}:y={y - 4}:w={w + 8}:h={h + 8}:color=yellow@0.9:t=4:"
                 f"enable='between(t,{b['start']:.3f},{b['end']:.3f})'")
    for c in hook["cuts"]["list"]:
        left += (f",drawbox=x=0:y=0:w=iw:h=ih:color=red@0.9:t=12:"
                 f"enable='between(t,{c['time']:.3f},{c['time'] + 0.3:.3f})'")
    left += text("%{eif:t:d}.%{eif:mod(t*100,100):d:2} s", 34, 16, 16, box=True)
    left += "[L]"

    right = f"color=c=0x111318:s={PANEL_W}x{PANEL_H}:r={rate}:d={end + 1:.3f},format=yuv420p"
    y = 30
    right += text(f"HOOK  0.00-{end:.2f} s", 30, 30, y, color="0x9ca3af")
    y += 52
    for line in _wrap(hook["primary"].upper(), 22):
        right += text(line, 40, 30, y, color="0xfacc15")
        y += 50
    y += 16
    for lab in hook["labels"]:
        for i, line in enumerate(_wrap(lab, WRAP - 2)):
            right += text(("- " if i == 0 else "  ") + line, 26, 30, y)
            y += 34
    y += 20
    live_y = max(y, PANEL_H - 300)
    for c in hook["cuts"]["list"]:
        right += text(f"CUT {c['time']:.2f} s  {c['type']}", 34, 30, live_y, color="0xf87171",
                      enable=f"between(t,{c['time']:.3f},{c['time'] + 0.6:.3f})")
    for s in hook["zoom"]["shots"]:
        for e in s["fast_zooms"]:
            right += text(f"{e['type'].upper()} x{e['scale']:.2f}", 30, 30, live_y + 50,
                          color="0x60a5fa", enable=f"between(t,{e['start']:.3f},{e['end']:.3f})")
        if not s["fast_zooms"] and s["zoom"] != "none":
            right += text(f"{s['zoom'].upper()} x{s['scale_change']:.2f}", 30, 30, live_y + 50,
                          color="0x60a5fa", enable=f"between(t,{s['start']:.3f},{s['end']:.3f})")
        right += text(s["camera"], 26, 30, live_y + 100, color="0x9ca3af",
                      enable=f"between(t,{s['start']:.3f},{s['end'] - 0.001:.3f})")
    for b in hook["text"]["boxes"]:
        right += text(f"TEXT ON SCREEN ({b['position']})", 30, 30, live_y + 150, color="0xfde047",
                      enable=f"between(t,{b['start']:.3f},{b['end']:.3f})")
    right += f",trim=end_frame={n},setpts=PTS-STARTPTS[R]"

    graph = ";".join([left, right, "[L][R]hstack=inputs=2[v]"])
    args = [media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", video,
            "-filter_complex", graph, "-map", "[v]", "-an", "-c:v", "libx264", "-preset", "medium",
            "-crf", "20", "-pix_fmt", "yuv420p", "-r", rate, "-frames:v", str(n),
            "-movflags", "+faststart", out_path]
    return args


def render(video, hook, out_path):
    """Write the check video. Returns its path."""
    out_path = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="reelhook-")
    try:
        part = out_path + ".part.mp4"
        res = subprocess.run(build_command(video, hook, part, tmp), capture_output=True, text=True)
        if res.returncode != 0:
            if os.path.exists(part):
                os.remove(part)
            raise RuntimeError(f"ffmpeg check-video failed: {res.stderr.strip()[-2000:]}")
        os.replace(part, out_path)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out_path
