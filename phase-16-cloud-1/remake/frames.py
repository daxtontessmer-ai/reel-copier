"""Frame I/O: decode a video to numpy arrays with ffmpeg, encode arrays back."""
import json
import subprocess

import numpy as np


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "stream=codec_type,width,height,r_frame_rate,nb_frames,sample_rate:stream_tags=rotate"
                          ":stream_side_data=rotation",
                          "-show_entries", "format=duration", "-of", "json", path],
                         capture_output=True, text=True, check=True).stdout
    d = json.loads(out)
    v = next(s for s in d["streams"] if s["codec_type"] == "video")
    a = next((s for s in d["streams"] if s["codec_type"] == "audio"), None)
    num, den = (int(x) for x in v["r_frame_rate"].split("/"))
    # ffmpeg decodes a phone clip upright (display rotation applied), so report the shown size, not the coded one
    w, h = int(v["width"]), int(v["height"])
    if rotation(v) in (90, 270):
        w, h = h, w
    return {"w": w, "h": h, "fps_num": num, "fps_den": den,
            "fps": num / den, "nb_frames": int(v.get("nb_frames") or 0),
            "duration": float(d["format"]["duration"]),
            "audio_rate": int(a["sample_rate"]) if a else None}


def rotation(stream):
    """Display rotation of an ffprobe video stream in degrees (0, 90, 180, 270)."""
    r = (stream.get("tags") or {}).get("rotate") or next(
        (x["rotation"] for x in stream.get("side_data_list", []) if x.get("rotation") is not None), 0)
    try:
        return int(round(float(r))) % 360
    except (TypeError, ValueError):
        return 0


def read_frames(path, w=None, h=None, gray=False, start=None, count=None):
    """Yield frames (HxWx3 uint8, or HxW if gray), in decode order, every frame (no fps change)."""
    info = probe(path)
    W, H = (w or info["w"]), (h or info["h"])
    cmd = ["ffmpeg", "-nostdin", "-v", "error"]
    if start:
        cmd += ["-ss", f"{start:.6f}"]
    cmd += ["-i", path, "-an", "-fps_mode", "passthrough"]
    if count:
        cmd += ["-frames:v", str(count)]
    vf = []
    if (W, H) != (info["w"], info["h"]):
        vf.append(f"scale={W}:{H}:flags=area")
    if vf:
        cmd += ["-vf", ",".join(vf)]
    pix = "gray" if gray else "rgb24"
    cmd += ["-f", "rawvideo", "-pix_fmt", pix, "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    n = W * H * (1 if gray else 3)
    try:
        while True:
            buf = p.stdout.read(n)
            if len(buf) < n:
                break
            a = np.frombuffer(buf, np.uint8)
            yield a.reshape(H, W) if gray else a.reshape(H, W, 3)
    finally:
        p.stdout.close()
        p.wait()


def load_all(path, w=None, h=None, gray=False):
    return np.stack(list(read_frames(path, w, h, gray)))


class Writer:
    """Encode RGB frames to an mp4 (H.264, yuv420p) at an exact rational frame rate."""

    def __init__(self, path, w, h, fps_num, fps_den, crf=12, audio=None, audio_offset=0.0):
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{w}x{h}", "-r", f"{fps_num}/{fps_den}", "-i", "-"]
        if audio:
            if audio_offset > 0:
                cmd += ["-itsoffset", f"{audio_offset:.6f}"]
            cmd += ["-stream_loop", "-1", "-i", audio]          # a song shorter than the reel loops
            if audio_offset < 0:
                cmd[-2:-2] = ["-ss", f"{-audio_offset:.6f}"]
        cmd += ["-map", "0:v"] + (["-map", "1:a", "-c:a", "aac", "-b:a", "256k", "-shortest"] if audio else [])
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", str(crf), "-pix_fmt", "yuv420p",
                "-video_track_timescale", str(fps_num * 10 if fps_den != 1 else fps_num * 100), path]
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        self.shape = (h, w, 3)

    def write(self, frame):
        assert frame.shape == self.shape, (frame.shape, self.shape)
        self.p.stdin.write(np.ascontiguousarray(frame, np.uint8).tobytes())

    def close(self):
        self.p.stdin.close()
        if self.p.wait():
            raise RuntimeError("ffmpeg encode failed")
