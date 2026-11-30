"""Web UI for edit templates (stdlib http.server).

Binds 127.0.0.1 with no password unless `--remote` is set (see remake/access.py).
/ is UI 3 "Creator" (web/ui3.html, responsive desktop + phone); /classic is the previous editor (web/editor.html);
/simple is the Trim First editor (web/simple.html: trim each clip, phone view, delete scene).
/quick is the upload/replace-clips page (web/quick.html: pick, upload, auto-assign, swap, render).

Every copied reel is a template folder under TEMPLATES/<id>/template.json and shows as a pill.
"""
import html
import json
import mimetypes
import os
import queue
import re
import shutil
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

from . import access
from . import render as rd
from . import template as tp
from . import verify as vf

mimetypes.add_type("application/manifest+json", ".webmanifest")

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(os.path.dirname(HERE), "web")
TEMPLATES_SHIPPED = os.path.join(os.path.dirname(HERE), "templates")   # the layout catalog is read from these
REPO = os.path.dirname(os.path.dirname(HERE))
JOBS = {}
LOCK = threading.Lock()


def _safe_name(s):
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(s))[:80]
    return s or "file"


def _within(root, path):
    root = os.path.realpath(root)
    p = os.path.realpath(path)
    return p == root or p.startswith(root + os.sep)


CLIP_EXT = (".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".jpg", ".jpeg", ".png", ".heic", ".webp")


def _is_clip(name):
    return name.lower().endswith(CLIP_EXT)


def thumb(d, f, t=0.0, width=240):
    """A small JPG of clip / photo f at t seconds, cached under <template>/.cache/thumbs."""
    import cv2
    st = os.stat(f)
    out = os.path.join(d, ".cache", "thumbs",
                       f"{_safe_name(os.path.basename(f))}_{int(st.st_mtime)}_{st.st_size}_{int(round(t * 10))}.jpg")
    if os.path.isfile(out):
        return out
    os.makedirs(os.path.dirname(out), exist_ok=True)
    img = None
    if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
        img = cv2.imread(f)
    else:
        cap = cv2.VideoCapture(f)
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t) * 1000 + 40)
        ok, img = cap.read()
        if not ok:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, img = cap.read()
        cap.release()
    if img is None:
        import numpy as np
        img = np.full((427, 240, 3), 40, np.uint8)
    h, w = img.shape[:2]
    img = cv2.resize(img, (width, max(1, int(h * width / w))), interpolation=cv2.INTER_AREA)
    tmp = f"{out}.{threading.get_ident()}.jpg"          # written aside, then renamed: two requests for the same still never clash
    cv2.imwrite(tmp, img, [cv2.IMWRITE_JPEG_QUALITY, 82])
    os.replace(tmp, out)
    return out


def _quiet(fn, *a):
    try:
        fn(*a)
    except Exception:
        pass


def fonts():
    from .textrender import FONT_DIRS
    out = set()
    for d in FONT_DIRS:
        for r, _, fs in os.walk(d):
            for f in fs:
                if f.lower().endswith((".ttf", ".otf")):
                    out.add(os.path.splitext(f)[0])
    return sorted(out)


# Browser previews (an H.264 copy of each uploaded video for the trim page) are made one at a time in the
# background, so an upload returns as soon as its bytes are on disk instead of waiting for ffmpeg.
# The same background worker first scans each uploaded clip (faces, sharpness, motion: `media.prescan`, ~10 s for
# a phone clip), so dropping it on a shot or Auto-assign reads the scan from the cache instead of waiting for it.
# Scans go before previews (a drop needs the scan; only the trim page uses the preview).
PREVIEW_Q = queue.PriorityQueue()
PREVIEWS = {}          # absolute source path -> "pending" | "ready" | "error: ..."
_SEQ = iter(range(1 << 62))


def _bg(kind, d, src):
    PREVIEW_Q.put((0 if kind == "scan" else 1, next(_SEQ), kind, d, src))


def _preview_worker():
    from .browser_preview import ensure_browser_preview
    from . import media
    while True:
        _, _, kind, d, src = PREVIEW_Q.get()
        try:
            if kind == "scan":
                media.prescan(src, os.path.join(d, ".cache"))
                continue
            if os.path.isfile(src):
                ensure_browser_preview(d, src)
            PREVIEWS[src] = "ready"
        except Exception as e:      # the original stays usable; the trim page falls back to it, a drop scans it then
            if kind != "scan":
                PREVIEWS[src] = f"error: {e}"
        finally:
            PREVIEW_Q.task_done()


threading.Thread(target=_preview_worker, daemon=True).start()


def peaks(d, tpl, per_second=100):
    """The loudness outline of the reel's sound (the swapped song if there is one), per_second values a second, 0..1.
    The /quick timeline draws it on the Audio track. Cached under <template>/.cache/peaks."""
    import subprocess
    import numpy as np
    au = tpl.get("audio") or {}
    src = au.get("swap") or au.get("original") or ""
    f = src if os.path.isabs(src) else os.path.join(d, src)
    if not os.path.isfile(f):
        return {"source": None, "per_second": per_second, "peaks": []}
    off = float(au.get("offset") or 0.0) if au.get("swap") else 0.0
    st = os.stat(f)
    out = os.path.join(d, ".cache", "peaks",
                       f"{_safe_name(os.path.basename(f))}_{int(st.st_mtime)}_{st.st_size}_{int(off * 1000)}_{per_second}.json")
    if os.path.isfile(out):
        with open(out) as fh:
            return json.load(fh)
    rate = 8000
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{off:.3f}", "-i", f, "-t", f"{float(tpl.get('duration') or 600):.3f}",
                          "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"], capture_output=True, check=True).stdout
    a = np.abs(np.frombuffer(raw, np.int16).astype(np.float32)) / 32768.0
    step = rate // per_second
    n = len(a) // step
    pk = a[:n * step].reshape(n, step).max(axis=1) if n else np.zeros(0)
    top = float(np.percentile(pk, 99)) if n else 0.0
    pk = np.clip(pk / top, 0, 1) if top > 0 else pk
    res = {"source": os.path.basename(f), "per_second": per_second, "peaks": [round(float(x), 3) for x in pk]}
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as fh:
        json.dump(res, fh)
    return res


def _job(fn, *a):
    jid = uuid.uuid4().hex[:10]
    JOBS[jid] = {"state": "running", "progress": 0.0, "started": time.time()}

    def run():
        try:
            JOBS[jid].update(fn(jid, *a) or {})
            JOBS[jid]["state"] = "done"
        except Exception as e:
            JOBS[jid].update(state="error", error=str(e), trace=traceback.format_exc()[-2000:])
    threading.Thread(target=run, daemon=True).start()
    return jid


# Added to the HTML pages only while a password is on (phone / --remote). Local serve
# sends the files unchanged, so the Mac browser does not gain an install banner.
PWA_HEAD = (
    '<link rel="manifest" href="/manifest.webmanifest">\n'
    '<link rel="apple-touch-icon" href="/icons/apple-touch-icon.png">\n'
    '<meta name="apple-mobile-web-app-capable" content="yes">\n'
    '<meta name="mobile-web-app-capable" content="yes">\n'
    '<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">\n'
    '<meta name="apple-mobile-web-app-title" content="Reel Copier">\n'
)
ICON_FILES = {
    "/icons/apple-touch-icon.png": "apple-touch-icon.png",
    "/icons/icon-192.png": "icon-192.png",
    "/icons/icon-512.png": "icon-512.png",
}


def make_handler(troot, token=None, max_upload=None, trust_loopback=True, login_limit=None):
    """token=None is local mode: no password. trust_loopback lets 127.0.0.1 skip the password
    when a token is set, which is how the Mac keeps working while the phone has to sign in.
    Tests pass trust_loopback=False so they can exercise the password from this machine."""
    token = (str(token).strip() if token else "") or None
    if max_upload is None:
        max_upload = access.DEFAULT_MAX_UPLOAD
    if login_limit is None:
        login_limit = access.AttemptLimit()

    def tdir(tid):
        clean = access.safe_id(tid)
        if not clean:
            raise FileNotFoundError(tid)
        d = os.path.join(troot, clean)
        if not os.path.isfile(os.path.join(d, "template.json")):
            raise FileNotFoundError(tid)
        return d

    def do_render(jid, tid):
        d = tdir(tid)
        from . import assets
        with LOCK:
            tpl = tp.load(d)
            retrim = [s.get("id") for s in tpl.get("slots", []) if s.get("needs_retrim") and s.get("fill")]
            if retrim:
                raise RuntimeError("retrim extended scenes before rendering: " + ", ".join(map(str, retrim)))
            # a fresh checkout: rebuild the audio / graphics (and the plates if an original fill is used)
            if assets.ensure(tpl, d, plates=any(assets.is_original(d, x.get("fill"))
                                                for x in tpl["slots"] + (tpl.get("overlays") or []))):
                tp.save(tpl, d)
        os.makedirs(os.path.join(d, "renders"), exist_ok=True)
        name = time.strftime("render_%Y%m%d_%H%M%S.mp4")
        out = os.path.join(d, "renders", name)
        snap = {}
        hv = tpl.get("hook_video")
        body_tpl = tpl
        if hv:                     # the hook line goes on the video hook (frame 0 of the result), not on the body
            from . import hooks
            body_tpl = json.loads(json.dumps(tpl))
            hooks.remove_text_hook(body_tpl)
        rd.render(body_tpl, out, base=d, progress=lambda p: JOBS[jid].update(progress=round(p * (0.8 if hv else 1), 3)),
                  info=snap)
        if hv:
            out = _with_video_hook(d, tpl, hv, out)
            name = os.path.basename(out)
        with LOCK:
            tpl = tp.load(d)
            tpl["beat_snap_last"] = snap.get("beat_snap")
            tpl["last_render"] = "renders/" + name
            tpl["last_render_all_original"] = all((s.get("fill") or {}).get("original") for s in tpl["slots"])
            tp.save(tpl, d)
        return {"out": f"/files/{tid}/renders/{name}"}

    def _with_video_hook(d, tpl, hv, body):
        """Render template `hv`'s opening with this template's clips (and its hook line) and put it in front."""
        from . import autorun, hooks
        src = os.path.join(troot, hv) if os.path.isfile(os.path.join(troot, hv, "template.json")) \
            else os.path.join(TEMPLATES_SHIPPED, hv)
        work = os.path.join(d, "renders", "_hook")
        hdir = hooks.extract(src, os.path.join(work, "template"))
        line = (tpl.get("hook") or {}).get("text")
        rep = autorun.run(hdir, os.path.join(d, "media"), os.path.join(work, "out"), compare=False, publish=False,
                          hook=line)
        out = body[:-4] + "_hook.mp4"
        hooks.join(rep["reel"], body, out)
        return out

    def do_auto(jid, tid, clips, words):
        """Zero-touch: fill every empty slot/layer from a clips folder (default: the clips dropped into this
        template), the words typed (or none), render, side-by-side + contact sheet."""
        from . import autorun
        d = tdir(tid)
        folder = clips if clips and os.path.isdir(clips) else os.path.join(d, "media")
        if not os.path.isdir(folder) or not os.listdir(folder):
            raise RuntimeError("no clips: drop clips into 'Your clips' or give a folder path")
        name = time.strftime("auto_%Y%m%d_%H%M%S")
        out_dir = os.path.join(d, "renders", name)
        with LOCK:
            rep = autorun.run(d, folder, out_dir, words_text=words, keep_fills=True, save_template=True,
                              progress=lambda p: JOBS[jid].update(progress=round(p, 3)), log=lambda *a: None)
            tpl = tp.load(d)
            tpl["last_render"] = f"renders/{name}/reel.mp4"
            tpl["last_auto"] = {"dir": f"renders/{name}", "report": rep["decisions"], "checks": rep["checks"],
                                "compare": bool(rep.get("compare")), "contact": bool(rep.get("contact"))}
            if words:
                tpl["words_script"] = words
            tp.save(tpl, d)
        return {"out": f"/files/{tid}/renders/{name}/reel.mp4", "report": rep["decisions"]}

    def do_assign(jid, tid, words, keep=False):
        """The simple page: fill every slot the user did not pick by hand from the uploaded clips (no render)."""
        from . import autorun
        d = tdir(tid)
        folder = os.path.join(d, "media")
        if not os.path.isdir(folder) or not any(_is_clip(f) for f in os.listdir(folder)):
            raise RuntimeError("no clips yet: upload your videos or photos first")
        with LOCK:
            rep = autorun.assign(d, folder, words_text=words, keep=keep,
                                 progress=lambda p: JOBS[jid].update(progress=round(p, 3)))
        return {"report": rep["decisions"]}

    def pick(tpl, d, kind, ident, rel):
        """Put one uploaded clip (media/<file>) on a slot or layer: its best part, cropped (auto.fit_one)."""
        from . import auto
        # Only media/<file> inside this template. `..`, an absolute path, and a symlink
        # that leaves the folder all fail the same way.
        if not isinstance(rel, str) or not rel.startswith("media/"):
            raise KeyError(rel)
        f = access.safe_child(d, rel)
        inside = access.safe_child(os.path.join(d, "media"), rel[len("media/"):])
        if not (f and inside == f and os.path.isfile(f)):
            raise KeyError(rel)
        auto.fit_one(tpl, kind, ident, f, cache_dir=os.path.join(d, ".cache"))
        for x in tpl["slots"] + tpl.get("overlays", []):
            if x.get("fill") and x["fill"].get("path") == f:
                x["fill"]["path"] = rel

    def do_carousel(jid, tid, clips, words):
        """Fill every empty panel from the clips (photos + video stills), labels from the words, export
        numbered 3:4 JPGs + a contact sheet (original over yours)."""
        from . import carousel
        d = tdir(tid)
        folder = clips if clips and os.path.isdir(clips) else os.path.join(d, "media")
        if not os.path.isdir(folder) or not os.listdir(folder):
            raise RuntimeError("no photos: drop photos/clips or give a folder path")
        name = time.strftime("export_%Y%m%d_%H%M%S")
        out = os.path.join(d, "renders", name)
        os.makedirs(out, exist_ok=True)
        wpath = None
        if words.strip():
            wpath = os.path.join(out, "words.txt")
            with open(wpath, "w", encoding="utf-8") as f:
                f.write(words)
        with LOCK:
            tpl = tp.load(d)
            keep = {(s["id"], i): b["fill"] for s in tpl["slides"] for i, b in enumerate(s["boxes"])
                    if b.get("fill") and not b["fill"].get("auto")}
        rep = carousel.auto(d, folder, out, words=wpath, keep=keep, log=lambda *a: None)
        with LOCK:
            tpl = tp.load(d)
            tpl["last_export"] = {"dir": f"renders/{name}", "slides": rep["slides"], "checks": rep["checks"],
                                  "decisions": rep["decisions"]}
            if words:
                tpl["words_script"] = words
            tp.save(tpl, d)
        return {"out": f"/files/{tid}/renders/{name}/contact.jpg"}

    def do_verify(jid, tid, ocr):
        d = tdir(tid)
        tpl = tp.load(d)
        if not tpl.get("last_render"):
            raise RuntimeError("render first")
        out = os.path.join(d, tpl["last_render"])
        from . import assets
        res = vf.verify(assets.reference(tpl), out, ocr=ocr, box=(tpl.get("canvas") or {}).get("box"))
        res["layers"] = vf.layer_report(tpl, out, base=d)
        res.pop("_ssim_all", None)
        res["summary"] = vf.summary(res)
        res["all_original_fills"] = tpl.get("last_render_all_original", False)
        with open(os.path.join(d, "verify.json"), "w") as f:
            json.dump(res, f, indent=1)
        return {"report": res}

    def do_copy(jid, path, name, text):
        from reelcopier16 import copy_reel
        tpl, wd = copy_reel(path, troot, name=name, do_text=text)
        return {"id": tpl["id"]}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            # No request log: a password in a header or a path must not land in a file.
            pass

        def end_headers(self):
            if not getattr(self, "_hardened", False):
                self._hardened = True
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
            super().end_headers()

        def _send(self, code, body, ctype="application/json"):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            elif isinstance(body, str):
                body = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def handle(self):
            # Closing or seeking a browser video can cancel an in-flight response.
            try:
                super().handle()
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _file(self, path, download=False):
            if not os.path.isfile(path):
                return self._send(404, {"error": "not found"})
            size = os.path.getsize(path)
            ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
            # iPhone Safari plays an mp4 link instead of saving it, and it ignores the
            # <a download> attribute for video. ?download=1 sends the bytes as a file
            # (octet-stream + attachment) so Files keeps the .mp4. Playback URLs omit
            # the flag and still answer Range requests, which the player needs to scrub.
            if download:
                name = os.path.basename(path).replace("\\", "").replace('"', "").replace("\r", "").replace("\n", "")
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", f'attachment; filename="{name}"')
                self.send_header("Content-Length", str(size))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                with open(path, "rb") as f:
                    left = size
                    while left > 0:
                        chunk = f.read(min(1 << 20, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
                return
            start, end = 0, size - 1
            partial = False
            rng = self.headers.get("Range", "")
            # Ignore malformed or multipart ranges and serve the complete resource.
            match = re.fullmatch(r"bytes=(\d*)-(\d*)", rng)
            if match and any(match.groups()):
                a, b = match.groups()
                partial = True
                if a:
                    start = int(a)
                    end = min(int(b), size - 1) if b else size - 1
                    valid = size > 0 and start < size and start <= end
                else:
                    suffix = int(b)
                    start = max(0, size - suffix)
                    end = size - 1
                    valid = size > 0 and suffix > 0
                if not valid:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            self.send_response(206 if partial else 200)
            if partial:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(max(0, end - start + 1)))
            self.end_headers()
            with open(path, "rb") as f:
                f.seek(start)
                left = max(0, end - start + 1)
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)

        def _save_body(self, fn):
            """Write the request body straight to fn, 1 MB at a time (a phone video never sits whole in memory).
            The bytes land in fn + ".part" first, so a half-sent upload never shows up as a clip.
            A Content-Length over the cap is refused before any of it is read."""
            n = access.check_length(self.headers.get("Content-Length"), max_upload)
            part = fn + ".part"
            with open(part, "wb") as f:
                while n > 0:
                    chunk = self.rfile.read(min(1 << 20, n))
                    if not chunk:
                        break
                    f.write(chunk)
                    n -= len(chunk)
            if n > 0:
                os.remove(part)
                raise ValueError("the upload was cut off")
            os.replace(part, fn)

        def _body(self, limit=access.JSON_BODY_LIMIT):
            n = access.check_length(self.headers.get("Content-Length"), limit)
            return self.rfile.read(n) if n else b""

        def _open(self):
            ip = self.client_address[0]
            local = trust_loopback and access.peer_is_loopback(ip)
            if token and not local and login_limit.blocked(ip):
                self._send(429, {"error": "too many tries. wait a few minutes"})
                return False
            if access.request_allowed(token, ip, self.headers, trust_loopback):
                return True
            # A guess is a wrong password. Loading the page with no password is not one.
            if access.presented_token(self.headers):
                login_limit.fail(ip)
            path = unquote(urlparse(self.path).path)
            if path.startswith("/api") or path.startswith("/files") or path.startswith("/ref") \
                    or path.startswith("/icons") or path == "/manifest.webmanifest":
                self._send(401, {"error": "sign in required"})
            else:
                # 401 with the form, so the status is a refusal and the phone still sees it.
                self._login_page(nxt=path if path.startswith("/") else "/quick", status=401)
            return False

        def _login_page(self, error="", nxt=None, status=None):
            if nxt is None:
                q = parse_qs(urlparse(self.path).query)
                nxt = access.safe_next((q.get("next") or ["/quick"])[0])
            else:
                nxt = access.safe_next(nxt)
            if access.request_allowed(token, self.client_address[0], self.headers, trust_loopback):
                self.send_response(302)
                self.send_header("Location", nxt)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            err = f'<p class="err">{html.escape(error)}</p>' if error else ""
            if status is None:
                status = 401 if error else 200
            page = f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#0a0a0a">
{PWA_HEAD}
<title>Reel Copier · sign in</title>
<style>
body{{margin:0;background:#0a0a0a;color:#fff;font:16px/1.4 -apple-system,BlinkMacSystemFont,system-ui,sans-serif}}
main{{max-width:420px;margin:0 auto;padding:calc(28px + env(safe-area-inset-top)) 20px calc(28px + env(safe-area-inset-bottom))}}
h1{{font-size:26px;margin:8px 0 8px}}
label{{display:block;color:#a3a3a3;font-size:14px;margin-top:14px}}
input{{width:100%;box-sizing:border-box;font-size:16px;padding:14px;border-radius:12px;border:1px solid #333;background:#141414;color:#fff;margin-top:6px}}
button{{width:100%;margin-top:16px;font-size:17px;font-weight:800;padding:14px;border:0;border-radius:14px;color:#fff;
  background:linear-gradient(90deg,#f58529,#dd2a7b,#8134af)}}
.err{{color:#f87171;margin:8px 0 0}}
.mute{{color:#a3a3a3}}
</style></head><body><main>
<h1>Reel Copier</h1>
<p class="mute">Type the password printed in Terminal on the Mac. It is the line that starts with Password.</p>
{err}
<form method="post" action="/login">
<input type="hidden" name="next" value="{html.escape(nxt, quote=True)}">
<label for="token">Password</label>
<input id="token" name="token" type="password" autocomplete="current-password" autocapitalize="off" autocorrect="off" spellcheck="false" required>
<button type="submit">Continue</button>
</form>
</main></body></html>"""
            self._send(status, page, "text/html; charset=utf-8")

        def _login_post(self):
            raw = self._body(limit=access.LOGIN_BODY_LIMIT)
            form = parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True)
            nxt = access.safe_next((form.get("next") or ["/quick"])[0])
            got = (form.get("token") or [""])[0]
            ip = self.client_address[0]
            if token and login_limit.blocked(ip):
                return self._login_page("Too many tries. Wait a few minutes, then try again.", nxt, status=429)
            if not token:
                self.send_response(303)
                self.send_header("Location", nxt)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if not access.token_ok(got, token):
                login_limit.fail(ip)
                if login_limit.blocked(ip):
                    return self._login_page("Too many tries. Wait a few minutes, then try again.", nxt, status=429)
                # The page does not repeat what was typed, and the password is never put in the URL.
                return self._login_page("That password is wrong.", nxt, status=401)
            login_limit.success(ip)
            self.send_response(303)
            self.send_header("Set-Cookie",
                             f"{access.COOKIE}={quote(token, safe='')}; HttpOnly; SameSite=Lax; Path=/; Max-Age=2592000")
            self.send_header("Location", nxt)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _page(self, path):
            """An HTML page. With a password on, the install tags are inserted.
            Without one, the file is sent exactly as it is on disk."""
            if not token:
                return self._file(path)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            if 'rel="manifest"' not in text and "</head>" in text:
                text = text.replace("</head>", PWA_HEAD + "</head>", 1)
            return self._send(200, text, "text/html; charset=utf-8")

        def do_HEAD(self):
            if not self._open():
                return
            self.send_response(405)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_OPTIONS(self):
            # No Access-Control-Allow-Origin: a page on another site cannot read this API.
            if not self._open():
                return
            self.send_response(204)
            self.send_header("Allow", "GET, HEAD, POST, PUT")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_DELETE(self):
            if not self._open():
                return
            self.send_response(405)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            u = urlparse(self.path)
            p = unquote(u.path)
            if p in ("/login", "/login/"):
                return self._login_page()
            if not self._open():
                return
            try:
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                if p in ("/", "/index.html"):
                    return self._page(os.path.join(WEB, "ui3.html"))       # UI 3 "Creator" (responsive)
                if p in ("/simple", "/simple/"):
                    return self._page(os.path.join(WEB, "simple.html"))    # Trim First editor (trim, phone view, delete scene)
                if p in ("/quick", "/quick/"):
                    return self._page(os.path.join(WEB, "quick.html"))     # pick, upload, auto-assign, swap, render
                if p in ("/classic", "/classic/"):
                    return self._page(os.path.join(WEB, "editor.html"))    # the previous editor, unchanged
                if p == "/manifest.webmanifest":
                    return self._file(os.path.join(WEB, "manifest.webmanifest"))
                if p in ICON_FILES:
                    return self._file(os.path.join(WEB, "icons", ICON_FILES[p]))
                if p == "/api/limits":
                    return self._send(200, {"max_upload": max_upload})
                if p == "/api/templates":
                    out = []
                    for tid in sorted(os.listdir(troot)) if os.path.isdir(troot) else []:
                        f = os.path.join(troot, tid, "template.json")
                        if os.path.isfile(f):
                            t = tp.load(os.path.dirname(f))
                            if t.get("kind") == "carousel":
                                out.append({"id": tid, "name": t["name"], "kind": "carousel", "w": t["w"], "h": t["h"],
                                            "slides": len(t["slides"]),
                                            "panels": sum(len(x["boxes"]) for x in t["slides"]),
                                            "thumb": (t["slides"][0].get("thumb") if t["slides"] else None)})
                                continue
                            out.append({"id": tid, "name": t["name"], "w": t["w"], "h": t["h"],
                                        "duration": t["duration"], "slots": len(t["slots"]),
                                        "overlays": len(t.get("overlays", [])), "text": len(t.get("text", [])),
                                        "thumb": (t["slots"][0].get("thumb") if t["slots"] else None)})
                    return self._send(200, out)
                if p == "/api/hooks":
                    from . import hooks
                    return self._send(200, {"styles": list(hooks.STYLES), "words": hooks.load_words()["lines"],
                                            "video": hooks.rank_video_hooks()})
                if p == "/api/layouts":
                    from . import layouts
                    return self._send(200, layouts.catalog(TEMPLATES_SHIPPED if os.path.isdir(TEMPLATES_SHIPPED) else troot))
                if p == "/api/fonts":
                    return self._send(200, fonts())
                if p == "/api/reels":
                    # Names only. The old list was absolute paths on this computer (`/Users/…/targets/x.mp4`),
                    # which /api/copy then opened. A signed-in phone does not need to learn those paths.
                    tg = os.path.join(REPO, "targets")
                    return self._send(200, sorted(f for f in os.listdir(tg) if f.endswith(".mp4")))
                m = re.match(r"^/api/t/([^/]+)$", p)
                if m:
                    d = tdir(m.group(1))
                    t = tp.load(d)
                    md_ = os.path.join(d, "media")
                    t["media_files"] = sorted(os.listdir(md_)) if os.path.isdir(md_) else []
                    return self._send(200, t)
                m = re.match(r"^/api/t/([^/]+)/thumb$", p)
                if m:      # a still of an uploaded clip at t seconds (the simple page's clip tiles), cached
                    d = tdir(m.group(1))
                    q = {k: v[0] for k, v in parse_qs(u.query).items()}
                    rel = q.get("file", "")
                    f = access.safe_child(os.path.join(d, "media"), rel[len("media/"):] if rel.startswith("media/") else rel)
                    if not (f and os.path.isfile(f)):
                        return self._send(404, {"error": "no such clip"})
                    return self._file(thumb(d, f, float(q.get("t") or 0)))
                m = re.match(r"^/api/t/([^/]+)/peaks$", p)
                if m:      # the Audio track's waveform on the /quick timeline
                    d = tdir(m.group(1))
                    return self._send(200, peaks(d, tp.load(d)))
                m = re.match(r"^/api/job/([0-9a-f]+)$", p)
                if m:
                    return self._send(200, JOBS.get(m.group(1), {"state": "unknown"}))
                m = re.match(r"^/ref/([^/]+)$", p)
                if m:
                    from . import assets
                    return self._file(assets.reference(tp.load(tdir(m.group(1)))))
                m = re.match(r"^/files/([^/]+)/(.+)$", p)
                if m:
                    d = tdir(m.group(1))
                    f = access.safe_child(d, m.group(2))
                    if f is None:
                        return self._send(403, {"error": "outside the template"})
                    if not os.path.isfile(f):
                        return self._send(404, {"error": "not found"})
                    return self._file(f, download=q.get("download") == "1")
                return self._send(404, {"error": "not found"})
            except FileNotFoundError as e:
                return self._send(404, {"error": f"no template {e}"})

        def do_PUT(self):
            if not self._open():
                return
            m = re.match(r"^/api/t/([^/]+)$", urlparse(self.path).path)
            if not m:
                return self._send(404, {"error": "not found"})
            try:
                raw = self._body()
            except access.UploadTooLarge as e:
                self.close_connection = True
                return self._send(413, {"error": access.limit_message(e.limit)})
            d = tdir(m.group(1))
            tpl = json.loads(raw or b"{}")
            with LOCK:
                old = tp.load(d)
                tpl.pop("media_files", None)
                for k in ("reference", "id", "motion"):     # not editable
                    tpl[k] = old.get(k)
                tp.save(tpl, d)
            return self._send(200, {"ok": True})

        def do_POST(self):
            u = urlparse(self.path)
            p = unquote(u.path)
            if p == "/login":
                try:
                    return self._login_post()
                except access.UploadTooLarge as e:
                    self.close_connection = True
                    return self._send(413, {"error": access.limit_message(e.limit)})
            if not self._open():
                return
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                if p == "/api/copy":
                    b = json.loads(self._body() or b"{}")
                    # Only a reel in targets/ or an upload. A path like /etc/passwd is the same
                    # answer as a missing file, and the file is never opened.
                    path = access.resolve_reel(b.get("path"), REPO, troot)
                    if not path:
                        return self._send(400, {"error": "no such reel file"})
                    return self._send(200, {"job": _job(do_copy, path, b.get("name"), bool(b.get("text", True)))})
                if p == "/api/copy-upload":
                    os.makedirs(os.path.join(troot, "_uploads"), exist_ok=True)
                    fn = os.path.join(troot, "_uploads", _safe_name(unquote(self.headers.get("X-Filename", "reel.mp4"))))
                    # Streamed to disk under the same size cap as a clip upload. The old handler
                    # did f.write(self._body()), which held the whole reel in memory.
                    self._save_body(fn)
                    if not os.path.isfile(fn) or os.path.getsize(fn) == 0:
                        try:
                            os.remove(fn)
                        except OSError:
                            pass
                        return self._send(400, {"error": "empty upload"})
                    return self._send(200, {"job": _job(do_copy, fn, q.get("name"), q.get("text", "1") == "1")})
                m = re.match(r"^/api/t/([^/]+)/(upload|originals|clear|render|verify|addpip|auto|carousel|layout|removelayer|assign|pick|swap|removemedia|hook)$", p)
                if not m:
                    return self._send(404, {"error": "not found"})
                tid, act = m.groups()
                d = tdir(tid)
                if act == "render":
                    return self._send(200, {"job": _job(do_render, tid)})
                if act == "carousel":
                    b = json.loads(self._body() or b"{}")
                    folder = access.confine_dir(b.get("clips") or "", d, self.client_address[0], trust_loopback)
                    return self._send(200, {"job": _job(do_carousel, tid, folder, b.get("words") or "")})
                if act == "auto":
                    b = json.loads(self._body() or b"{}")
                    folder = access.confine_dir(b.get("clips") or "", d, self.client_address[0], trust_loopback)
                    return self._send(200, {"job": _job(do_auto, tid, folder, b.get("words") or "")})
                if act == "assign":
                    b = json.loads(self._body() or b"{}")
                    return self._send(200, {"job": _job(do_assign, tid, b.get("words") or "", bool(b.get("keep")))})
                if act == "verify":
                    return self._send(200, {"job": _job(do_verify, tid, q.get("ocr") == "1")})
                if act == "hook":
                    # {"text": "<line>" | "id": "<word-hook id>", "video": "<template id>" | "", "clear": true}
                    from . import hooks
                    b = json.loads(self._body() or b"{}")
                    with LOCK:
                        tpl = tp.load(d)
                        if b.get("clear"):
                            hooks.remove_text_hook(tpl)
                            tpl.pop("hook_video", None)
                        else:
                            e = hooks.find_words(b["id"]) if b.get("id") else None
                            line = (e or {}).get("text") or (b.get("text") or "").strip()
                            if line:
                                hooks.add_text_hook(tpl, line, place=b.get("place") or "auto")
                            elif "text" in b or "id" in b:
                                hooks.remove_text_hook(tpl)
                            if "video" in b:
                                v = (b.get("video") or "").strip()
                                if v and not os.path.isfile(os.path.join(troot, v, "template.json")) \
                                        and not os.path.isfile(os.path.join(TEMPLATES_SHIPPED, v, "template.json")):
                                    return self._send(400, {"error": f"no template {v}"})
                                if v:
                                    tpl["hook_video"] = v
                                else:
                                    tpl.pop("hook_video", None)
                        tp.save(tpl, d)
                    return self._send(200, {"hook": tpl.get("hook"), "hook_video": tpl.get("hook_video")})
                uploaded = None
                if act == "upload":
                    md = os.path.join(d, "media")
                    os.makedirs(md, exist_ok=True)
                    fn = f"{int(time.time() * 1000)}_{_safe_name(unquote(self.headers.get('X-Filename', 'clip')))}"
                    source = os.path.join(md, fn)
                    self._save_body(source)
                    preview = None
                    from .browser_preview import VIDEO_EXTENSIONS, PreviewError, probe
                    if os.path.splitext(source)[1].lower() in VIDEO_EXTENSIONS:
                        # a quick check that it really is a video (ffprobe reads the header only), then the
                        # browser preview is made in the background (PREVIEW_Q) instead of holding up the upload
                        try:
                            if not any(s_.get("codec_type") == "video" for s_ in probe(source).get("streams", [])):
                                raise PreviewError(f"{fn} has no video stream")
                        except Exception:
                            try:
                                os.remove(source)
                            except FileNotFoundError:
                                pass
                            raise
                        PREVIEWS[source] = "pending"
                        _bg("preview", d, source)
                        preview = "pending"
                    if q.get("kind", "slot") == "media" and _is_clip(source):
                        _bg("scan", d, source)
                    # the tray tile's still (t = 1 s) is made now, so it is ready when the page asks for it
                    threading.Thread(target=lambda: _quiet(thumb, d, source, 1.0), daemon=True).start()
                    uploaded = {"fn": fn, "preview": preview}
                with LOCK:
                    tpl = tp.load(d)
                    if act == "upload":
                        fn = uploaded["fn"]
                        rel = "media/" + fn
                        kind = q.get("kind", "slot")
                        if kind == "audio":
                            tpl["audio"]["swap"] = rel
                        elif kind == "media":
                            pass                    # into the template's clip folder, for Auto-fill
                        elif kind == "panel":       # a carousel panel: the photo, cropped around its subject
                            from . import carousel, media as md_
                            sl = next(x for x in tpl["slides"] if str(x["id"]) == q["slide"])
                            b = sl["boxes"][int(q["box"])]
                            m = md_.scan_file(os.path.join(d, rel))
                            x0, y0, x1, y1 = b["box"]
                            from .auto import crop_for
                            if m["kind"] == "video":
                                t_ = max(m["samples"], key=lambda x: x["score"])["t"]
                                b["fill"] = {"path": rel, "t": t_, "crop": crop_for(dict(m, kind="photo", samples=[max(m["samples"], key=lambda x: x["score"])]), 0, 0, (x1 - x0) / (y1 - y0))}
                            else:
                                b["fill"] = {"path": rel, "t": None, "crop": crop_for(m, 0, 0, (x1 - x0) / (y1 - y0))}
                        else:
                            # the best part of the dropped clip (not dark, sharp, motion, subject), cropped
                            # around the subject; an A-roll drop fills every slot of the group
                            from . import auto
                            ident = q["id"] if kind == "overlay" else q["slot"]
                            auto.fit_one(tpl, "overlay" if kind == "overlay" else "slot", ident,
                                         os.path.join(d, rel))
                            for x in tpl["slots"] + tpl.get("overlays", []):
                                if x.get("fill") and x["fill"].get("path") == os.path.join(d, rel):
                                    x["fill"]["path"] = rel
                    elif act == "originals":
                        from reelcopier16 import use_originals
                        use_originals(tpl)
                    elif act == "clear":
                        if q.get("kind") == "audio":
                            tpl["audio"]["swap"] = None
                        elif q.get("kind") == "overlay":
                            next(o for o in tpl["overlays"] if str(o["id"]) == q["id"])["fill"] = None
                        else:
                            next(s for s in tpl["slots"] if str(s["id"]) == q["slot"])["fill"] = None
                    elif act == "layout":
                        # a layout from the catalog (`layouts.py`) over [at, at + dur) seconds
                        from . import layouts
                        b = json.loads(self._body() or b"{}")
                        L = layouts.get(TEMPLATES_SHIPPED if os.path.isdir(TEMPLATES_SHIPPED) else troot, b["layout"])
                        fps = tpl.get("fps") or tpl["fps_num"] / tpl["fps_den"]
                        a = max(0, int(round(float(b.get("at", 0)) * fps)))
                        e = min(tpl["n_frames"], a + max(1, int(round(float(b.get("dur", 2)) * fps))))
                        layouts.apply(tpl, L, a, e, each=bool(b.get("each")))
                    elif act == "pick":
                        # one uploaded clip onto one slot / layer (the simple page's "use this clip")
                        pick(tpl, d, q.get("kind", "slot"), q["id"], q["file"])
                    elif act == "swap":
                        # two slots trade clips; each gets the best part of the other's clip for its own length
                        A = next(x for x in tpl["slots"] if str(x["id"]) == q["a"])
                        B = next(x for x in tpl["slots"] if str(x["id"]) == q["b"])
                        fa, fb = (A.get("fill") or {}).get("path"), (B.get("fill") or {}).get("path")
                        A["fill"] = B["fill"] = None
                        for x, f in ((A, fb), (B, fa)):
                            if f and not os.path.isabs(f) and f.startswith("media/"):
                                pick(tpl, d, "slot", str(x["id"]), f)
                    elif act == "removemedia":
                        # delete one uploaded clip; slots / layers that used it are emptied
                        rel = q["file"]
                        if not isinstance(rel, str) or not rel.startswith("media/"):
                            raise KeyError(rel)
                        f = access.safe_child(d, rel)
                        inside = access.safe_child(os.path.join(d, "media"), rel[len("media/"):])
                        if not (f and inside == f and os.path.isfile(f)):
                            raise KeyError(rel)
                        os.remove(f)
                        for x in tpl["slots"] + tpl.get("overlays", []):
                            if (x.get("fill") or {}).get("path") == q["file"]:
                                x["fill"] = None
                    elif act == "removelayer":
                        tpl["overlays"] = [o for o in tpl.get("overlays", []) if str(o["id"]) != q["id"]]
                    elif act == "addpip":
                        ids = [o["id"] for o in tpl.get("overlays", [])]
                        W, H = tpl["w"], tpl["h"]
                        w = int(W * 0.33)
                        h = int(w * 16 / 9) if H >= W else int(w * 9 / 16)
                        o = {"id": (max(ids) + 1) if ids else 1, "kind": "video", "role": "pip",
                             "frame0": 0, "frame1": tpl["n_frames"], "t0": 0.0, "t1": tpl["duration"],
                             "keys": [{"frame": 0, "x": W - w - int(0.04 * W), "y": int(0.04 * W), "w": w, "h": h,
                                       "opacity": 1.0}],
                             "radius": 0.0, "border": 0, "border_rgb": [255, 255, 255], "fill": None,
                             "label": "PiP (added)"}
                        tpl.setdefault("overlays", []).append(o)
                    tp.save(tpl, d)
                return self._send(200, tpl)
            except access.UploadTooLarge as e:
                self.close_connection = True
                return self._send(413, {"error": access.limit_message(e.limit)})
            except FileNotFoundError as e:
                return self._send(404, {"error": f"no template {e}"})
            except (KeyError, StopIteration, ValueError) as e:
                return self._send(400, {"error": f"bad request {e}"})
            except Exception as e:
                from .browser_preview import PreviewError
                if isinstance(e, PreviewError):
                    return self._send(422, {"error": str(e)})
                raise

    return H


def serve(port, troot, host="127.0.0.1", token=None, max_upload=None):
    token = (str(token).strip() if token else "") or None
    if not access.loopback_host(host) and not token:
        raise SystemExit(
            f"Refusing to listen on {host} without a password.\n"
            "On the Mac, keep using:  sh start.sh\n"
            "To open it for the iPhone:  sh start.sh --remote\n"
            "That writes a password to phase-16-cloud-1/.reel-token and listens on every interface.")
    os.makedirs(troot, exist_ok=True)
    srv = ThreadingHTTPServer((host, port), make_handler(troot, token=token, max_upload=max_upload,
                                                         trust_loopback=True))
    where = f"http://{host}:{port}/"
    print(f"edit templates: {where}  (quick fill: /quick, classic UI: /classic)  ({troot})", flush=True)
    if token and not access.loopback_host(host):
        mb = (max_upload if max_upload is not None else access.DEFAULT_MAX_UPLOAD) // (1024 * 1024)
        print(f"Phone access is on. This Mac at http://127.0.0.1:{port}/quick does not ask for the password.",
              flush=True)
        print("Any other device opens /quick and types the password from .reel-token.", flush=True)
        print(f"A reel copy only reads files in targets/ or an upload. Uploads over {mb} MB are refused.",
              flush=True)
    srv.serve_forever()
