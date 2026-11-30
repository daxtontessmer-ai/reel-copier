#!/usr/bin/env python3
"""Reel Format Copier — Layer 1 (cut timestamps on a basic timeline).

Usage:
  python3 reelcopier.py cuts <video> [--json]      print the detected cut list
  python3 reelcopier.py serve [--port 8765] [--open]  local web app on 127.0.0.1
  python3 reelcopier.py snapshot <video> out.html  self-contained static timeline

Stdlib only; needs ffmpeg + ffprobe (PATH or ~/bin). No network calls.
"""

import argparse
import base64
import hashlib
import html
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from layers import timing

ROOT = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(ROOT, "web")
TEST_REELS = os.path.join(os.path.dirname(ROOT), "test_reels")
OUTPUTS = os.path.join(ROOT, "outputs")
UPLOADS = os.path.join(OUTPUTS, "uploads")
CACHE = os.path.join(OUTPUTS, "cache")
VIDEO_EXTS = (".mp4", ".mov", ".m4v", ".webm", ".mkv")
MAX_UPLOAD = 4 * 1024 ** 3
RANGE_CHUNK = 4 * 1024 ** 2
TEMPLATE_VERSION = 1


# ---------------------------------------------------------------- analysis

def thumbnails(path, clips, height=160):
    """One small JPEG (data URI) per clip, taken just after the clip starts."""
    ffmpeg = timing.find_tool("ffmpeg")
    out = []
    for c in clips:
        t = c["start"] + min(0.1, c["length"] / 2)
        res = subprocess.run(
            [ffmpeg, "-v", "error", "-nostdin", "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1",
             "-vf", f"scale=-2:{height}", "-q:v", "5", "-f", "image2pipe", "-c:v", "mjpeg", "-"],
            capture_output=True)
        out.append("data:image/jpeg;base64," + base64.b64encode(res.stdout).decode()
                   if res.returncode == 0 and res.stdout else None)
    return out


def analyze(path, with_thumbs=False):
    """Template JSON for this video. Each layer adds its own section; Layer 1 = 'timing'."""
    template = {"version": TEMPLATE_VERSION, "source": os.path.basename(path),
                "timing": timing.detect_cuts(path)}
    if with_thumbs:
        template["thumbs"] = thumbnails(path, template["timing"]["clips"])
    return template


def analyze_cached(path):
    st = os.stat(path)
    key = hashlib.sha1(f"{os.path.abspath(path)}|{st.st_size}|{st.st_mtime_ns}|"
                       f"{TEMPLATE_VERSION}".encode()).hexdigest()[:16]
    cache_file = os.path.join(CACHE, key + ".json")
    if os.path.exists(cache_file):
        with open(cache_file) as f:
            return json.load(f)
    result = analyze(path, with_thumbs=True)
    os.makedirs(CACHE, exist_ok=True)
    with open(cache_file, "w") as f:
        json.dump(result, f)
    return result


# ---------------------------------------------------------------- web server

SOURCES = {"test": TEST_REELS, "upload": UPLOADS}


def list_reels():
    reels = []
    for src, d in SOURCES.items():
        if os.path.isdir(d):
            for name in sorted(os.listdir(d)):
                if name.lower().endswith(VIDEO_EXTS):
                    reels.append({"src": src, "name": name})
    return reels


def resolve(src, name):
    """Map (src, name) to a file inside an allowed folder, or None."""
    d = SOURCES.get(src)
    name = os.path.basename(name or "")
    if not d or not name or name.startswith("."):
        return None
    path = os.path.join(d, name)
    return path if os.path.isfile(path) else None


def safe_filename(name):
    name = os.path.basename(urllib.parse.unquote(name or ""))
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .")
    return name or "upload.mp4"


class Handler(BaseHTTPRequestHandler):
    server_version = "ReelCopier/1"
    protocol_version = "HTTP/1.1"
    analyze_lock = threading.Lock()

    def log_message(self, fmt, *args):
        sys.stderr.write("  %s\n" % (fmt % args))

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(url.query)
        if url.path in ("/", "/index.html"):
            with open(os.path.join(WEB_DIR, "index.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if url.path == "/api/reels":
            return self._send(200, list_reels())
        if url.path == "/api/cuts":
            path = resolve(q.get("src", [""])[0], q.get("name", [""])[0])
            if not path:
                return self._send(404, {"error": "video not found"})
            try:
                with self.analyze_lock:
                    return self._send(200, analyze_cached(path))
            except Exception as e:  # report ffmpeg errors etc. to the page
                return self._send(500, {"error": str(e)})
        m = re.fullmatch(r"/video/(\w+)/(.+)", url.path)
        if m:
            path = resolve(m.group(1), urllib.parse.unquote(m.group(2)))
            if not path:
                return self._send(404, {"error": "video not found"})
            return self._send_file(path)
        return self._send(404, {"error": "not found"})

    def _send_file(self, path):
        """Serve a file with HTTP Range support (Safari needs it to play/seek video)."""
        size = os.path.getsize(path)
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", rng.strip()) if rng else None
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                # open-ended ranges get a bounded chunk; browsers ask for the rest as needed
                end = min(int(m.group(2)), size - 1) if m.group(2) else min(size - 1, start + RANGE_CHUNK - 1)
            else:
                start = max(0, size - int(m.group(2)))
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        length = end - start + 1
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(path, "rb") as f:
            f.seek(start)
            remaining = length
            try:
                while remaining > 0:
                    chunk = f.read(min(1 << 20, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass  # browser cancelled the range request (normal while seeking)

    def do_POST(self):
        if urllib.parse.urlparse(self.path).path != "/api/upload":
            return self._send(404, {"error": "not found"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_UPLOAD:
            return self._send(400, {"error": "missing or too large upload"})
        name = safe_filename(self.headers.get("X-Filename"))
        if not name.lower().endswith(VIDEO_EXTS):
            name += ".mp4"
        os.makedirs(UPLOADS, exist_ok=True)
        dest = os.path.join(UPLOADS, name)
        tmp = dest + ".part"
        remaining = length
        with open(tmp, "wb") as f:
            while remaining > 0:
                chunk = self.rfile.read(min(1 << 20, remaining))
                if not chunk:
                    break
                f.write(chunk)
                remaining -= len(chunk)
        if remaining:
            os.remove(tmp)
            return self._send(400, {"error": "upload interrupted"})
        os.replace(tmp, dest)
        return self._send(200, {"src": "upload", "name": name})


def serve(port, open_browser=False):
    timing.find_tool("ffmpeg"), timing.find_tool("ffprobe")  # fail early with a clear message
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"Reel Copier running at {url}  (Ctrl+C to stop)", flush=True)
    if open_browser:
        import webbrowser
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()


# ---------------------------------------------------------------- snapshot

def snapshot(video, out_path):
    """Write a self-contained HTML timeline (no external assets; thumbnails embedded).

    The player references the video by relative path, so it plays when the HTML sits
    near the video; the timeline and cut list work on their own.
    """
    data = analyze(video, with_thumbs=True)
    with open(os.path.join(WEB_DIR, "index.html"), encoding="utf-8") as f:
        page = f.read()
    rel = os.path.relpath(os.path.abspath(video), os.path.dirname(os.path.abspath(out_path)))
    payload = json.dumps({"data": data, "video": urllib.parse.quote(rel.replace(os.sep, "/"))})
    payload = payload.replace("</", "<\\/")  # never close the <script> early
    inject = f"<script>window.REEL_SNAPSHOT = {payload};</script>"
    page = page.replace("<!--SNAPSHOT-->", inject, 1)
    page = page.replace("<title>Reel Copier</title>",
                        f"<title>Reel Copier · {html.escape(data['source'])}</title>", 1)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(page)
    return data


# ---------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(prog="reelcopier.py", description="Reel Format Copier — Layer 1")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("cuts", help="print the detected cut list")
    p.add_argument("video")
    p.add_argument("--json", action="store_true", help="print the template JSON instead")
    p = sub.add_parser("serve", help="run the local web app (127.0.0.1 only)")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--open", action="store_true", help="open the page in the default browser")
    p = sub.add_parser("snapshot", help="write a self-contained HTML timeline")
    p.add_argument("video")
    p.add_argument("out")
    args = ap.parse_args(argv)

    try:
        if args.cmd == "cuts":
            if not os.path.isfile(args.video):
                ap.error(f"no such file: {args.video}")
            data = analyze(args.video)
            print(json.dumps(data, indent=2) if args.json else timing.format_cut_list(data["timing"]))
        elif args.cmd == "serve":
            serve(args.port, args.open)
        elif args.cmd == "snapshot":
            if not os.path.isfile(args.video):
                ap.error(f"no such file: {args.video}")
            data = snapshot(args.video, args.out)
            print(timing.format_cut_list(data["timing"]))
            print(f"\nwrote {args.out}")
    except timing.FFmpegNotFound as e:
        sys.exit(f"error: {e}. Put ffmpeg and ffprobe in ~/bin or on your PATH.")
    except subprocess.CalledProcessError as e:
        sys.exit(f"error: {os.path.basename(e.cmd[0])} failed: {(e.stderr or '').strip()}")


if __name__ == "__main__":
    main()
