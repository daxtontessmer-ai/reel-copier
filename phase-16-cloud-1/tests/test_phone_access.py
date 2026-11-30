#!/usr/bin/env python3
"""Phone access stays off unless a password is set, and the two copy endpoints cannot be abused.

  python3 tests/test_phone_access.py

Local mode (no token, the way `sh start.sh` runs): /quick is open, and so is /login (it sends you on).
With a token and trust_loopback off (what a phone looks like): pages redirect to /login, /api is 401
until the password is posted or sent as a bearer token, and 127.0.0.1 is not a free pass.

/api/copy refuses a path outside targets/ and _uploads/. /api/copy-upload and clip upload stream to
disk and refuse a body over the cap without reading it. ?download=1 on a render is an attachment
with a non-video content type, which is what makes iPhone Safari save the file.
"""
import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import envguard  # noqa: E402
envguard.reexec_if_needed(__file__)
from http.server import ThreadingHTTPServer  # noqa: E402

from remake import access, server  # noqa: E402

results = []


def expect(name, cond):
    results.append((name, bool(cond)))
    print(f"{'ok  ' if cond else 'FAIL'} {name}")


def start(root, **kw):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(root, **kw))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def call(base, path, data=None, headers=None, method=None):
    """Does not follow redirects, so a 302/303 is visible."""
    u = urlparse(base)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
    try:
        c.request(method or ("POST" if data is not None else "GET"), path, body=data, headers=headers or {})
        r = c.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
    finally:
        c.close()


def security(root):
    """A non-loopback client (trust_loopback off): every route refuses a missing password,
    and a signed-in client still cannot climb out of a template."""
    d = os.path.join(root, "T1")
    os.symlink("/etc/passwd", os.path.join(d, "leak.mp4"))
    lim = access.AttemptLimit(max_fails=3, window=60, lock_for=120)
    srv, base = start(root, token="s3cret", trust_loopback=False, login_limit=lim)
    try:
        routes = [
            "/", "/quick", "/simple", "/classic",
            "/api/templates", "/api/limits", "/api/reels", "/api/fonts", "/api/hooks", "/api/layouts",
            "/api/t/T1", "/api/t/T1/thumb?file=../reel.mp4", "/api/t/T1/peaks", "/api/job/abcdef",
            "/files/T1/reel.mp4", "/files/T1/browser-previews/x.mp4", "/ref/T1",
            "/manifest.webmanifest", "/icons/icon-192.png", "/icons/icon-512.png", "/icons/apple-touch-icon.png",
        ]
        for path in routes:
            st, hdrs, body = call(base, path)
            expect(f"no token {path}", st in (401, 403) and b"root:" not in body and b"0123456789" not in body)
            expect(f"no cors {path}", "access-control-allow-origin" not in hdrs)
        for method, path, data in (
                ("HEAD", "/quick", None), ("HEAD", "/files/T1/reel.mp4", None),
                ("OPTIONS", "/api/templates", None), ("DELETE", "/api/t/T1", None),
                ("PUT", "/api/t/T1", b"{}")):
            st, hdrs, body = call(base, path, data, method=method)
            expect(f"no token {method} {path}", st in (401, 403) and "access-control-allow-origin" not in hdrs)
        st, _, _ = call(base, "/api/limits", headers={"Authorization": "Bearer nope"})
        expect("wrong bearer fails", st == 401)
        st, hdrs, _ = call(base, "/login", b"token=s3cret&next=/quick",
                           {"Content-Type": "application/x-www-form-urlencoded"})
        cookie = {"Cookie": hdrs.get("set-cookie", "").split(";")[0]}
        climbs = [
            "/files/T1/../../etc/passwd",
            "/files/T1/%2e%2e/%2e%2e/etc/passwd",
            "/files/T1/%2e%2e%2f%2e%2e%2fetc/passwd",
            "/files/..%2f..%2fetc/passwd/x",
            "/files/T1//etc/passwd",
            "/files/T1/leak.mp4",
            "/api/t/T1/thumb?file=../../../../etc/passwd",
            "/api/t/T1/thumb?file=/etc/passwd",
        ]
        for path in climbs:
            st, _, body = call(base, path, headers=cookie)
            expect(f"traversal {path}", st in (400, 403, 404) and b"root:" not in body)
        st, _, body = call(base, "/api/copy", json.dumps({"path": "/etc/passwd"}).encode(),
                           dict(cookie, **{"Content-Type": "application/json"}))
        expect("signed-in copy of /etc/passwd refused", st == 400 and b"root:" not in body)
        st, _, body = call(base, "/api/t/T1/auto", json.dumps({"clips": "/etc"}).encode(),
                           dict(cookie, **{"Content-Type": "application/json"}))
        expect("auto folder confined", st in (400, 403) and b"outside" in body)
        st, hdrs, body = call(base, "/manifest.webmanifest", headers=cookie)
        man = json.loads(body) if st == 200 else {}
        expect("manifest", st == 200 and man.get("name") == "Reel Copier" and man.get("short_name") == "Reel Copier"
               and man.get("display") == "standalone" and man.get("start_url") == "/quick"
               and man.get("theme_color") == "#0a0a0a"
               and {i.get("sizes") for i in man.get("icons", [])} >= {"180x180", "192x192", "512x512"}
               and hdrs.get("content-type", "").startswith("application/manifest+json"))
        for path in ("/icons/apple-touch-icon.png", "/icons/icon-192.png", "/icons/icon-512.png"):
            st, hdrs, body = call(base, path, headers=cookie)
            expect(path, st == 200 and body[:8] == b"\x89PNG\r\n\x1a\n" and hdrs.get("content-type", "").startswith("image/png"))
        for i in range(2):
            st, _, _ = call(base, "/login", b"token=no&next=/quick",
                            {"Content-Type": "application/x-www-form-urlencoded"})
            expect(f"miss {i} still asks", st == 401)
        st, _, body = call(base, "/login", b"token=no&next=/quick",
                           {"Content-Type": "application/x-www-form-urlencoded"})
        expect("third miss locks", st == 429 and b"Too many" in body)
        st, _, _ = call(base, "/login", b"token=s3cret&next=/quick",
                        {"Content-Type": "application/x-www-form-urlencoded"})
        expect("right password also waits", st == 429)
    finally:
        srv.shutdown()
        srv.server_close()


def main():
    # --- pure rules, no server ---
    repo = tempfile.mkdtemp(prefix="phone_repo_")
    troot = tempfile.mkdtemp(prefix="phone_t_")
    try:
        targets = os.path.join(repo, "targets")
        os.makedirs(targets)
        reel = os.path.join(targets, "Demo.mp4")
        open(reel, "wb").write(b"reel")
        uploads = os.path.join(troot, "_uploads")
        os.makedirs(uploads)
        up = os.path.join(uploads, "up.mp4")
        open(up, "wb").write(b"up")
        outside = os.path.join(repo, "secret.mp4")
        open(outside, "wb").write(b"nope")
        # a link inside targets that points outside must not count
        os.symlink(outside, os.path.join(targets, "linked.mp4"))
        expect("bare name in targets", access.resolve_reel("Demo.mp4", repo, troot) == os.path.realpath(reel))
        expect("absolute path in targets", access.resolve_reel(reel, repo, troot) == os.path.realpath(reel))
        expect("upload folder", access.resolve_reel(up, repo, troot) == os.path.realpath(up))
        expect("outside path refused", access.resolve_reel(outside, repo, troot) is None)
        expect("/etc/passwd refused", access.resolve_reel("/etc/passwd", repo, troot) is None)
        expect("relative escape refused", access.resolve_reel("../secret.mp4", repo, troot) is None)
        expect("symlink out of targets refused", access.resolve_reel(os.path.join(targets, "linked.mp4"), repo, troot) is None)
        expect("missing name is the same answer", access.resolve_reel("nope.mp4", repo, troot) is None)
        expect("not a video refused", access.resolve_reel("notes.txt", repo, troot) is None)
        expect("open redirect blocked", access.safe_next("https://evil.example") == "/quick")
        expect("protocol-relative blocked", access.safe_next("//evil.example") == "/quick")
        expect("quick path kept", access.safe_next("/quick?t=abc") == "/quick?t=abc")
        expect("newline in next blocked", access.safe_next("/quick\r\nSet-Cookie: x") == "/quick")
        expect("no password means allowed", access.request_allowed(None, "8.8.8.8", {}))
        expect("wrong password refused", not access.request_allowed("s3cret", "10.0.0.5", {"Authorization": "Bearer no"}))
        expect("bearer accepted", access.request_allowed("s3cret", "10.0.0.5", {"Authorization": "Bearer s3cret"}))
        expect("cookie accepted", access.request_allowed("s3cret", "10.0.0.5", {"Cookie": "reel_auth=s3cret"}))
        expect("loopback trusted", access.request_allowed("s3cret", "127.0.0.1", {}, trust_loopback=True))
        expect("loopback not trusted when asked", not access.request_allowed("s3cret", "127.0.0.1", {}, trust_loopback=False))
        try:
            access.check_length(str(access.DEFAULT_MAX_UPLOAD + 1), access.DEFAULT_MAX_UPLOAD)
            expect("over-cap length raises", False)
        except access.UploadTooLarge:
            expect("over-cap length raises", True)
        expect("local host is loopback", access.loopback_host("127.0.0.1") and not access.loopback_host("0.0.0.0"))
        expect("id .. rejected", access.safe_id("..") is None and access.safe_id(".") is None)
        expect("normal id kept", access.safe_id("DZ-InDltsgq") == "DZ-InDltsgq")
        secret = os.path.join(repo, "secret.txt")
        open(secret, "w").write("hidden")
        os.symlink(secret, os.path.join(targets, "link.txt"))
        expect("child .. rejected", access.safe_child(targets, "../secret.txt") is None)
        expect("child absolute rejected", access.safe_child(targets, "/etc/passwd") is None)
        expect("child symlink leaves", access.safe_child(targets, "link.txt") is None)
        expect("child file kept", access.safe_child(targets, "Demo.mp4") == os.path.realpath(reel))
        outside_dir = os.path.join(repo, "elsewhere")
        os.makedirs(outside_dir)
        try:
            access.confine_dir(outside_dir, targets, "10.0.0.8", trust_loopback=False)
            expect("phone folder confined", False)
        except ValueError:
            expect("phone folder confined", True)
        expect("mac folder allowed", access.confine_dir(outside_dir, targets, "127.0.0.1", True) == os.path.realpath(outside_dir))
        lim = access.AttemptLimit(max_fails=3, window=100, lock_for=50)
        expect("two misses stay open", lim.fail("9.9.9.9", 1000) is False and lim.fail("9.9.9.9", 1001) is False)
        expect("third miss locks", lim.fail("9.9.9.9", 1002) is True and lim.blocked("9.9.9.9", 1010))
        expect("lock expires", not lim.blocked("9.9.9.9", 1060))
        lim.success("9.9.9.9")
        expect("success clears", not lim.blocked("9.9.9.9", 1005))
        try:
            server.serve(9, troot, "0.0.0.0", token=None)
            expect("listening on every interface without a password is refused", False)
        except SystemExit:
            expect("listening on every interface without a password is refused", True)
    finally:
        shutil.rmtree(repo)
        shutil.rmtree(troot)

    # --- the page, local mode: nothing asks for a password ---
    root = tempfile.mkdtemp(prefix="phone_srv_")
    try:
        tid = "T1"
        d = os.path.join(root, tid)
        os.makedirs(d)
        open(os.path.join(d, "template.json"), "w").write("{}")
        open(os.path.join(d, "reel.mp4"), "wb").write(b"0123456789")
        quick = open(os.path.join(HERE, "web", "quick.html"), encoding="utf-8").read()
        expect("quick save link asks for a download", '?download=1' in quick and "Save video" in quick)
        expect("quick inputs are 16px on a phone", "font-size:16px" in quick)

        srv, base = start(root)  # no token: today's Mac behavior
        try:
            st, _, body = call(base, "/quick")
            expect("local /quick is open", st == 200 and b"<html" in body[:400].lower())
            expect("local page has no install manifest", b"manifest.webmanifest" not in body)
            st, hdrs, _ = call(base, "/login")
            expect("local /login sends you on", st == 302 and "/quick" in hdrs.get("location", ""))
            st, hdrs, body = call(base, f"/files/{tid}/reel.mp4?download=1")
            disp = hdrs.get("content-disposition", "")
            expect("download is an attachment", st == 200 and body == b"0123456789"
                   and "attachment" in disp and "reel.mp4" in disp
                   and hdrs.get("content-type", "").startswith("application/octet-stream"))
            st, hdrs, body = call(base, f"/files/{tid}/reel.mp4")
            expect("playback stays a video", st == 200 and body == b"0123456789"
                   and "attachment" not in hdrs.get("content-disposition", "")
                   and hdrs.get("content-type", "").startswith("video/"))
            st, hdrs, body = call(base, "/api/limits")
            expect("limits are published", st == 200 and json.loads(body)["max_upload"] == access.DEFAULT_MAX_UPLOAD)
            st, _, body = call(base, "/api/copy", json.dumps({"path": "/etc/passwd"}).encode(),
                               {"Content-Type": "application/json"})
            expect("copy of /etc/passwd refused", st == 400 and b"no such reel" in body and b"root:" not in body)
            st, _, body = call(base, "/api/copy", json.dumps({"path": os.path.join(d, "reel.mp4")}).encode(),
                               {"Content-Type": "application/json"})
            expect("copy of a template file refused", st == 400 and b"no such reel" in body)
            # a real upload path is accepted (the job then fails; the fake file is not a reel)
            up = os.path.join(root, "_uploads")
            os.makedirs(up, exist_ok=True)
            clip = os.path.join(up, "clip.mp4")
            open(clip, "wb").write(b"not-a-reel")
            st, _, body = call(base, "/api/copy", json.dumps({"path": clip}).encode(),
                               {"Content-Type": "application/json"})
            expect("copy of an upload is accepted", st == 200 and b"job" in body)
        finally:
            srv.shutdown()
            srv.server_close()

        srv, base = start(root, max_upload=100)
        try:
            st, _, body = call(base, f"/api/t/{tid}/upload?kind=media", b"x" * 101,
                               {"X-Filename": "big.mp4"})
            expect("upload over the cap is 413", st == 413 and b"limit" in body)
            media = os.path.join(d, "media")
            names = os.listdir(media) if os.path.isdir(media) else []
            expect("over-cap upload was not stored", not any(name.endswith("big.mp4") for name in names))
            st, _, body = call(base, "/api/copy-upload", b"y" * 40, {"X-Filename": "reel.mp4"})
            saved = os.path.join(root, "_uploads", "reel.mp4")
            expect("copy-upload streams to disk", st == 200 and os.path.isfile(saved) and open(saved, "rb").read() == b"y" * 40)
            st, _, body = call(base, "/api/copy-upload", b"z" * 101, {"X-Filename": "huge.mp4"})
            expect("copy-upload over the cap is 413", st == 413 and not os.path.isfile(os.path.join(root, "_uploads", "huge.mp4")))
        finally:
            srv.shutdown()
            srv.server_close()

        # password on, and this connection is treated like a phone (not trusted for being local)
        srv, base = start(root, token="s3cret", trust_loopback=False)
        try:
            st, hdrs, body = call(base, "/quick")
            expect("phone /quick asks you to sign in", st == 401 and b'name="token"' in body and b"Password" in body)
            expect("no cross-site read header", "access-control-allow-origin" not in hdrs)
            expect("referrer is not sent", hdrs.get("referrer-policy") == "no-referrer")
            st, _, body = call(base, "/api/templates")
            expect("phone /api is 401", st == 401 and b"sign in" in body)
            st, _, body = call(base, "/login")
            expect("login page is the form", st == 200 and b'name="token"' in body and b"Password" in body)
            st, hdrs, _ = call(base, "/login", b"token=nope&next=/quick",
                               {"Content-Type": "application/x-www-form-urlencoded"})
            expect("wrong password stays on the form", st == 401 and "reel_auth" not in hdrs.get("set-cookie", "")
                   and b"nope" not in body)
            st, hdrs, _ = call(base, "/login", b"token=s3cret&next=/quick",
                               {"Content-Type": "application/x-www-form-urlencoded"})
            cookie = hdrs.get("set-cookie", "")
            expect("right password sets a cookie", st == 303 and "reel_auth=" in cookie and "HttpOnly" in cookie
                   and "SameSite=Lax" in cookie and hdrs.get("location") == "/quick"
                   and "s3cret" not in (hdrs.get("location") or ""))
            st, _, body = call(base, "/quick", headers={"Cookie": cookie.split(";")[0]})
            expect("cookie opens /quick", st == 200 and b"<html" in body[:500].lower())
            st, _, body = call(base, "/api/limits", headers={"Authorization": "Bearer s3cret"})
            expect("bearer opens the api", st == 200 and b"max_upload" in body)
            st, hdrs, _ = call(base, "/login", b"token=s3cret&next=https://evil.example",
                               {"Content-Type": "application/x-www-form-urlencoded"})
            expect("login will not leave the site", hdrs.get("location") == "/quick")
        finally:
            srv.shutdown()
            srv.server_close()

        # the real remote mode trusts the Mac's own browser
        srv, base = start(root, token="s3cret", trust_loopback=True)
        try:
            st, _, body = call(base, "/quick")
            expect("the Mac skips the password", st == 200 and b"<html" in body[:400].lower())
            expect("phone mode adds the install tags", b"manifest.webmanifest" in body
                   and b"apple-mobile-web-app-capable" in body)
        finally:
            srv.shutdown()
            srv.server_close()

        security(root)
    finally:
        shutil.rmtree(root, ignore_errors=True)

    bad = [n for n, ok in results if not ok]
    print(f"{len(results) - len(bad)}/{len(results)}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
