"""Small ffmpeg/ffprobe helpers shared by the Layer 1b modules (stdlib only)."""

import json
import os
import shutil
import subprocess
from fractions import Fraction

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".heic")
VIDEO_EXTS = (".mp4", ".mov", ".m4v", ".webm", ".mkv")
AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".aac")


class FFmpegNotFound(RuntimeError):
    pass


def find_tool(name):
    """Locate ffmpeg/ffprobe on PATH, falling back to ~/bin and Homebrew folders."""
    path = shutil.which(name)
    if path:
        return path
    for cand in (os.path.expanduser(f"~/bin/{name}"), f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}"):
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    raise FFmpegNotFound(f"{name} not found on PATH or in ~/bin")


def fps_fraction(value):
    """'30000/1001', 29.97 or 30 -> Fraction (snapped to the usual 1001 denominators)."""
    if isinstance(value, str) and "/" in value:
        n, d = value.split("/")
        return Fraction(int(n), int(d))
    value = float(value)
    for n in range(1, 241):  # NTSC-style rates written as floats: 29.97 -> 30000/1001
        if abs(value - n * 1000 / 1001) < 0.005:
            return Fraction(n * 1000, 1001)
    if abs(value - round(value)) < 0.005:
        return Fraction(round(value))
    return Fraction(value).limit_denominator(1001)


def probe(path):
    """Video info of a media file: width, height, fps (Fraction), duration, has_audio."""
    out = subprocess.run(
        [find_tool("ffprobe"), "-v", "error", "-show_entries",
         "stream=codec_type,width,height,r_frame_rate,avg_frame_rate,duration,nb_frames:format=duration",
         "-of", "json", path],
        capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    info = {"has_audio": any(s.get("codec_type") == "audio" for s in data.get("streams", [])),
            "duration": float(data.get("format", {}).get("duration") or 0.0)}
    if video:
        fps = Fraction(0)
        for key in ("r_frame_rate", "avg_frame_rate"):
            try:
                fps = fps_fraction(video.get(key) or "0/1")
            except (ValueError, ZeroDivisionError):
                continue
            if fps:
                break
        info.update(width=int(video["width"]), height=int(video["height"]),
                    fps=fps or Fraction(30), nb_frames=int(video.get("nb_frames") or 0))
        if video.get("duration"):
            info["duration"] = float(video["duration"])
    return info


def kind_of(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in IMAGE_EXTS:
        return "photo"
    if ext in AUDIO_EXTS:
        return "audio"
    return "video"


def find_font():
    """A TTF/TTC for drawtext: macOS system fonts first, then common Linux fonts, then fc-match."""
    for cand in ("/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                 "/System/Library/Fonts/Helvetica.ttc",
                 "/System/Library/Fonts/SFNS.ttf",
                 "/Library/Fonts/Arial.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                 "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"):
        if os.path.isfile(cand):
            return cand
    fc = shutil.which("fc-match")
    if fc:
        res = subprocess.run([fc, "-f", "%{file}", "Sans:bold"], capture_output=True, text=True)
        if res.returncode == 0 and os.path.isfile(res.stdout.strip()):
            return res.stdout.strip()
    return None


def has_filter(name):
    res = subprocess.run([find_tool("ffmpeg"), "-hide_banner", "-filters"], capture_output=True, text=True)
    return any(len(parts) > 1 and parts[1] == name
               for parts in (line.split() for line in res.stdout.splitlines()))


def decode_gray(path, w=16, h=16):
    """Yield tiny gray frames (bytes, w*h) of a video in presentation order (used by tests/tools)."""
    cmd = [find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", path, "-an",
           "-vf", f"scale={w}:{h}:flags=area,format=gray", "-fps_mode", "passthrough",
           "-f", "rawvideo", "-"]
    yield from _read_frames(cmd, w * h)


def decode_rgb(path, w=8, h=8):
    """Yield tiny rgb24 frames (bytes, w*h*3)."""
    cmd = [find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", path, "-an",
           "-vf", f"scale={w}:{h}:flags=area,format=rgb24", "-fps_mode", "passthrough",
           "-f", "rawvideo", "-"]
    yield from _read_frames(cmd, w * h * 3)


def _read_frames(cmd, size):
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            yield buf
    finally:
        proc.stdout.close()
        err = proc.stderr.read().decode(errors="replace")
        proc.stderr.close()
        if proc.wait() != 0:
            raise RuntimeError(f"ffmpeg failed: {err.strip()}")
