#!/usr/bin/env python3
"""Reel Format Copier, Layer 1b: blank template, drop-in clips, beat markers, end card, render.

Usage:
  python3 reelcopier1b.py template <video | cuts.json> -o tpl.json [--reference video] [--beats]
                                   [--end-text TEXT]
  python3 reelcopier1b.py fill tpl.json SLOT FILE [--in SECONDS]   put a clip/photo in a slot
  python3 reelcopier1b.py clear tpl.json SLOT                      empty a slot again
  python3 reelcopier1b.py show tpl.json                            print the slot list
  python3 reelcopier1b.py beats <video> [--json]                   beat markers + song start
  python3 reelcopier1b.py render tpl.json -o out.mp4 [end card / --beat-guide options]
  python3 reelcopier1b.py serve [--port 8766] [--open]             local web page (127.0.0.1)
  python3 reelcopier1b.py snapshot tpl.json out.html               self-contained static page

Stdlib only; needs ffmpeg + ffprobe (PATH or ~/bin). Layer 1 cut detection is read from
../phase-01-layer1-cuts/ (run as a subprocess, never modified). No network calls.
"""

import argparse
import hashlib
import html
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from layers import beats as beats_layer
from layers import media
from layers import render as render_layer
from layers import template as tpl

ROOT = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(ROOT, "web")
TEST_REELS = os.path.join(os.path.dirname(ROOT), "test_reels")
OUTPUTS = os.path.join(ROOT, "outputs")
UPLOADS = os.path.join(OUTPUTS, "uploads")
CACHE = os.path.join(OUTPUTS, "cache")
RENDERS = os.path.join(OUTPUTS, "renders")
TEMPLATES = os.path.join(OUTPUTS, "templates")
MAX_UPLOAD = 4 * 1024 ** 3
RANGE_CHUNK = 4 * 1024 ** 2
CACHE_VERSION = 1


# ---------------------------------------------------------------- template building

def make_template(source, reference=None, with_beats=False, end_text=tpl.DEFAULT_END_TEXT):
    """Template JSON from a reference video (runs Layer 1) or from a Layer 1 cuts JSON."""
    if source.lower().endswith(".json"):
        with open(source, encoding="utf-8") as f:
            cuts = json.load(f)
    else:
        reference = reference or source
        cuts = tpl.cuts_from_video(source)
    fps = None
    if reference:
        if not os.path.isfile(reference):
            raise tpl.TemplateError(f"no such reference video: {reference}")
        info = media.probe(reference)
        fps = f"{info['fps'].numerator}/{info['fps'].denominator}"
    t = tpl.build(cuts, end_text=end_text, fps=fps)
    if reference:
        t["reference"] = os.path.abspath(reference)
    if with_beats:
        if not reference:
            raise tpl.TemplateError("--beats needs the reference video (use --reference)")
        t["beats"] = beats_layer.detect(reference)
    return t


def template_cached(video):
    """Template + beats for a reference video, cached by path/size/mtime."""
    st = os.stat(video)
    key = hashlib.sha1(f"{os.path.abspath(video)}|{st.st_size}|{st.st_mtime_ns}|"
                       f"{CACHE_VERSION}".encode()).hexdigest()[:16]
    cache_file = os.path.join(CACHE, key + ".json")
    if os.path.exists(cache_file):
        with open(cache_file, encoding="utf-8") as f:
            return json.load(f)
    t = make_template(video)
    try:
        t["beats"] = beats_layer.detect(video)
    except beats_layer.NoAudio:
        t["beats"] = None
    os.makedirs(CACHE, exist_ok=True)
    with open(cache_file, "w", encoding="utf-8") as f:
        json.dump(t, f)
    return t


def apply_end_card(t, args):
    card = t["template"]["end_card"]
    if getattr(args, "no_end_card", False):
        card["enabled"] = False
    for attr, key in (("end_text", "text"), ("end_color", "background"),
                      ("end_text_color", "text_color")):
        v = getattr(args, attr, None)
        if v is not None:
            card[key] = v
    for attr, key in (("end_logo", "logo"), ("end_audio", "audio")):
        v = getattr(args, attr, None)
        if v:
            if not os.path.isfile(v):
                raise tpl.TemplateError(f"no such file: {v}")
            card[key] = os.path.abspath(v)


# ---------------------------------------------------------------- web server

SOURCES = {
    "test": TEST_REELS,
    "reel": os.path.join(UPLOADS, "reels"),
    "clip": os.path.join(UPLOADS, "clips"),
    "brand": os.path.join(UPLOADS, "brand"),
    "render": RENDERS,
}
UPLOAD_KINDS = {"reel": media.VIDEO_EXTS, "clip": media.VIDEO_EXTS + media.IMAGE_EXTS,
                "brand": media.IMAGE_EXTS + media.AUDIO_EXTS}


def list_reels():
    reels = []
    for src in ("test", "reel"):
        d = SOURCES[src]
        if os.path.isdir(d):
            for name in sorted(os.listdir(d)):
                if name.lower().endswith(media.VIDEO_EXTS) and not name.startswith("."):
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


def safe_filename(name, default="upload"):
    name = os.path.basename(urllib.parse.unquote(name or ""))
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .")
    return name or default


def web_template(src, name):
    path = resolve(src, name)
    if not path:
        return None
    t = template_cached(path)
    t["reference_url"] = f"/media/{src}/{urllib.parse.quote(name)}"
    t["reference_ref"] = {"src": src, "name": name}
    return t


def render_request(body):
    """Build + render a template from the web page's JSON request. Returns info for the page."""
    ref = body.get("reference") or {}
    path = resolve(ref.get("src"), ref.get("name"))
    if not path:
        raise tpl.TemplateError("reference video not found")
    t = template_cached(path)
    for key, f in (body.get("fills") or {}).items():
        clip = resolve("clip", f.get("name"))
        if not clip:
            raise tpl.TemplateError(f"slot {key}: clip not found")
        tpl.fill(t, int(key), clip, float(f.get("in") or 0.0))
    card = t["template"]["end_card"]
    ec = body.get("end_card") or {}
    card["enabled"] = bool(ec.get("enabled", True))
    for key in ("text", "background", "text_color"):
        if isinstance(ec.get(key), str):
            card[key] = ec[key][:200]
    for key in ("logo", "audio"):
        if ec.get(key):
            p = resolve("brand", ec[key])
            if not p:
                raise tpl.TemplateError(f"end card {key} not found")
            card[key] = p
    stem = safe_filename(os.path.splitext(ref["name"])[0], "reel").replace(" ", "_")
    out = os.path.join(RENDERS, f"{stem}_{time.strftime('%Y%m%d-%H%M%S')}.mp4")
    info = render_layer.render(t, out, beat_guide=bool(body.get("beat_guide")))
    tpl.save(t, os.path.splitext(out)[0] + ".template.json")
    return {"url": f"/media/render/{urllib.parse.quote(os.path.basename(out))}",
            "cover": f"/media/render/{urllib.parse.quote(os.path.basename(info['cover']))}",
            "path": out, "frames": info["frames"], "duration": info["duration"],
            "warnings": info["warnings"]}


def save_named_template(body):
    name = safe_filename(body.get("name"), "")
    if not name:
        raise tpl.TemplateError("template needs a name")
    ref = body.get("reference") or {}
    path = resolve(ref.get("src"), ref.get("name"))
    if not path:
        raise tpl.TemplateError("reference video not found")
    t = template_cached(path)
    t["name"] = name
    out = os.path.join(TEMPLATES, name + ".json")
    tpl.save(t, out)
    return {"path": out}


class Handler(BaseHTTPRequestHandler):
    server_version = "ReelCopier1b/1"
    protocol_version = "HTTP/1.1"
    work_lock = threading.Lock()

    def log_message(self, fmt, *args):
        sys.stderr.write("  %s\n" % (fmt % args))

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _local_only(self):
        """Refuse requests whose Host isn't this machine (DNS-rebinding guard)."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        if host not in ("127.0.0.1", "localhost", "::1"):
            self._send(403, {"error": "local requests only"})
            return False
        return True

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self._local_only():
            return
        url = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(url.query)
        if url.path in ("/", "/index.html"):
            with open(os.path.join(WEB_DIR, "index.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if url.path == "/api/reels":
            return self._send(200, list_reels())
        if url.path == "/api/template":
            try:
                with self.work_lock:
                    t = web_template(q.get("src", [""])[0], q.get("name", [""])[0])
            except Exception as e:  # ffmpeg / Layer 1 errors go to the page
                return self._send(500, {"error": str(e)})
            return self._send(200, t) if t else self._send(404, {"error": "video not found"})
        m = re.fullmatch(r"/media/(\w+)/(.+)", url.path)
        if m:
            path = resolve(m.group(1), urllib.parse.unquote(m.group(2)))
            if not path:
                return self._send(404, {"error": "file not found"})
            return self._send_file(path)
        return self._send(404, {"error": "not found"})

    def _send_file(self, path):
        """Serve a file with HTTP Range support (Safari needs it to play/seek video)."""
        size = os.path.getsize(path)
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", rng.strip()) if rng else None
        if m and (m.group(1) or m.group(2)) and size:
            if m.group(1):
                start = int(m.group(1))
                end = (min(int(m.group(2)), size - 1) if m.group(2)
                       else min(size - 1, start + RANGE_CHUNK - 1))
            else:
                start = max(0, size - int(m.group(2)))
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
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

    def _read_json(self, limit=1 << 20):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > limit:
            raise tpl.TemplateError("missing or too large request body")
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_POST(self):
        if not self._local_only():
            return
        url = urllib.parse.urlparse(self.path)
        if url.path == "/api/upload":
            return self._upload(urllib.parse.parse_qs(url.query).get("kind", [""])[0])
        handlers = {"/api/render": render_request, "/api/save-template": save_named_template}
        if url.path not in handlers:
            return self._send(404, {"error": "not found"})
        try:
            body = self._read_json()
            with self.work_lock:
                return self._send(200, handlers[url.path](body))
        except (tpl.TemplateError, ValueError, KeyError, TypeError) as e:
            return self._send(400, {"error": str(e)})
        except Exception as e:
            return self._send(500, {"error": str(e)})

    def _upload(self, kind):
        if kind not in UPLOAD_KINDS:
            return self._send(400, {"error": "unknown upload kind"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_UPLOAD:
            return self._send(400, {"error": "missing or too large upload"})
        name = safe_filename(self.headers.get("X-Filename"))
        if not name.lower().endswith(UPLOAD_KINDS[kind]):
            return self._send(400, {"error": f"unsupported file type for {kind}: {name}"})
        folder = SOURCES[kind]
        os.makedirs(folder, exist_ok=True)
        dest = os.path.join(folder, name)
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
        info = {"src": kind, "name": name, "kind": media.kind_of(dest),
                "url": f"/media/{kind}/{urllib.parse.quote(name)}"}
        if info["kind"] == "video":
            try:
                info["duration"] = media.probe(dest)["duration"]
            except (subprocess.CalledProcessError, KeyError, ValueError):
                pass
        return self._send(200, info)


def make_server(port):
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(port, open_browser=False):
    media.find_tool("ffmpeg"), media.find_tool("ffprobe")  # fail early with a clear message
    httpd = make_server(port)
    url = f"http://127.0.0.1:{port}/"
    print(f"Reel Copier (Layer 1b) running at {url}  (Ctrl+C to stop)", flush=True)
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

def snapshot(t, out_path):
    """Self-contained HTML: same page as `serve`, with the template baked in.

    Clips dropped into the snapshot preview live in the browser only (object URLs);
    rendering needs `serve` or the `render` command.
    """
    with open(os.path.join(WEB_DIR, "index.html"), encoding="utf-8") as f:
        page = f.read()
    out_dir = os.path.dirname(os.path.abspath(out_path))
    data = json.loads(json.dumps(t))
    ref = t.get("reference")
    if ref:
        rel = os.path.relpath(ref, out_dir).replace(os.sep, "/")
        data["reference_url"] = urllib.parse.quote(rel)
    for s in data["template"]["slots"]:
        if s.get("fill"):
            rel = os.path.relpath(s["fill"]["path"], out_dir).replace(os.sep, "/")
            s["fill"]["url"] = urllib.parse.quote(rel)
    payload = json.dumps(data).replace("</", "<\\/")  # never close the <script> early
    page = page.replace("<!--SNAPSHOT-->", f"<script>window.REEL_SNAPSHOT = {payload};</script>", 1)
    page = page.replace("<title>Reel Copier · Template</title>",
                        f"<title>Reel Copier · Template · {html.escape(t.get('source', ''))}</title>", 1)
    os.makedirs(out_dir, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(page)


# ---------------------------------------------------------------- CLI

def add_end_card_args(p):
    p.add_argument("--end-text", help="end card text (default: from the template)")
    p.add_argument("--end-color", help="end card background, #rrggbb")
    p.add_argument("--end-text-color", help="end card text colour, #rrggbb")
    p.add_argument("--end-logo", help="logo PNG/JPG shown centred on the end card")
    p.add_argument("--end-audio", help="MP3/WAV/M4A played only during the end card (trimmed + faded)")
    p.add_argument("--no-end-card", action="store_true", help="leave the 2 s end card off")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="reelcopier1b.py", description="Reel Format Copier, Layer 1b")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("template", help="cuts JSON or reference video -> blank slot template")
    p.add_argument("source", help="reference video, or a Layer 1 cuts JSON")
    p.add_argument("-o", "--out", required=True, help="template JSON to write")
    p.add_argument("--reference", help="reference video (for exact fps, beats, the web player)")
    p.add_argument("--beats", action="store_true", help="add beat markers from the reference audio")
    p.add_argument("--end-text", default=tpl.DEFAULT_END_TEXT)

    p = sub.add_parser("fill", help="put a clip or photo into a slot")
    p.add_argument("template")
    p.add_argument("slot", type=int)
    p.add_argument("file")
    p.add_argument("--in", dest="in_point", type=float, default=0.0, help="in-point in the clip (s)")

    p = sub.add_parser("clear", help="empty a slot")
    p.add_argument("template")
    p.add_argument("slot", type=int)

    p = sub.add_parser("show", help="print the slot list")
    p.add_argument("template")

    p = sub.add_parser("beats", help="beat markers and song start of a video's audio")
    p.add_argument("video")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("render", help="render the template to MP4 (+ cover JPG)")
    p.add_argument("template")
    p.add_argument("-o", "--out", required=True)
    add_end_card_args(p)
    p.add_argument("--beat-guide", action="store_true",
                   help="add a click track on the beat markers (preview only)")
    p.add_argument("--no-labels", action="store_true", help="no 'SLOT n' text on placeholders")
    p.add_argument("--crf", type=int, default=18)
    p.add_argument("--preset", default="medium")

    p = sub.add_parser("serve", help="run the local web page (127.0.0.1 only)")
    p.add_argument("--port", type=int, default=8766)
    p.add_argument("--open", action="store_true")

    p = sub.add_parser("snapshot", help="write a self-contained static HTML page")
    p.add_argument("template")
    p.add_argument("out")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "template":
            if not os.path.isfile(args.source):
                ap.error(f"no such file: {args.source}")
            t = make_template(args.source, args.reference, args.beats, args.end_text)
            tpl.save(t, args.out)
            print(tpl.summary(t))
            print(f"\nwrote {args.out}")
        elif args.cmd == "fill":
            t = tpl.load(args.template)
            for w in tpl.fill(t, args.slot, args.file, args.in_point):
                print("warning:", w)
            tpl.save(t, args.template)
            print(tpl.summary(t))
        elif args.cmd == "clear":
            t = tpl.load(args.template)
            tpl.clear(t, args.slot)
            tpl.save(t, args.template)
            print(tpl.summary(t))
        elif args.cmd == "show":
            print(tpl.summary(tpl.load(args.template)))
        elif args.cmd == "beats":
            b = beats_layer.detect(args.video)
            if args.json:
                print(json.dumps(b, indent=2))
            else:
                print(f"song start: {b['song_start']:.2f}s   tempo: ~{b['bpm']} bpm")
                print("beats:  " + " ".join(f"{x:.2f}" for x in b["beats"]))
                print("onsets: " + " ".join(f"{o['time']:.2f}" for o in b["onsets"]))
        elif args.cmd == "render":
            t = tpl.load(args.template)
            apply_end_card(t, args)
            info = render_layer.render(t, args.out, labels=not args.no_labels,
                                       beat_guide=args.beat_guide, crf=args.crf, preset=args.preset)
            for w in info["warnings"]:
                print("warning:", w)
            print(f"wrote {info['path']}  ({info['frames']} frames, {info['duration']:.2f}s)")
            print(f"cover {info['cover']}")
        elif args.cmd == "serve":
            serve(args.port, args.open)
        elif args.cmd == "snapshot":
            snapshot(tpl.load(args.template), args.out)
            print(f"wrote {args.out}")
    except media.FFmpegNotFound as e:
        sys.exit(f"error: {e}. Put ffmpeg and ffprobe in ~/bin or on your PATH.")
    except (tpl.TemplateError, beats_layer.NoAudio) as e:
        sys.exit(f"error: {e}")
    except subprocess.CalledProcessError as e:
        sys.exit(f"error: {os.path.basename(e.cmd[0])} failed: {(e.stderr or '').strip()}")


if __name__ == "__main__":
    main()
