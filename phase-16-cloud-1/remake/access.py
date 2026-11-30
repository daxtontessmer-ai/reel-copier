"""Who may talk to the server, which reel files a copy may read, and how big an upload may be.

`reelcopier16.py serve` with no flags still listens on 127.0.0.1 and asks for nothing.
`--remote` (or any bind address that is not this machine) requires a password. The Mac's
own browser, connecting from 127.0.0.1, is let through so `start.sh` keeps opening the app.
Every other address has to send the password.

`/api/copy` used to open whatever path the request named. It now only accepts a file that
really lives in the repo's `targets/` folder or in this server's `_uploads/` folder.
"""
import hmac
import os
import re
import threading
import time
from urllib.parse import unquote

# A phone video of a few minutes fits; this stops a request from filling the disk.
DEFAULT_MAX_UPLOAD = 2 * 1024 * 1024 * 1024
# Template JSON and other API bodies. The biggest shipped template is about 0.5 MB.
JSON_BODY_LIMIT = 32 * 1024 * 1024
LOGIN_BODY_LIMIT = 4096
COOKIE = "reel_auth"
REEL_EXT = (".mp4", ".mov", ".m4v", ".webm", ".mkv")


class UploadTooLarge(ValueError):
    """Content-Length is over the cap. The body has not been read."""

    def __init__(self, size, limit):
        self.size = size
        self.limit = limit
        super().__init__(f"upload is {size} bytes; the limit is {limit}")


def loopback_host(host):
    return (host or "").strip().lower() in ("127.0.0.1", "::1", "localhost")


def peer_is_loopback(ip):
    return ip in ("127.0.0.1", "::1")


def token_ok(got, expected):
    """True when `got` is the password. A missing password (local mode) allows everyone."""
    if not expected:
        return True
    a = ("" if got is None else str(got)).encode("utf-8")
    b = str(expected).encode("utf-8")
    if len(a) != len(b):
        return False
    return hmac.compare_digest(a, b)


def presented_token(headers):
    """Password from `Authorization: Bearer …` or the reel_auth cookie. Empty when absent."""
    auth = headers.get("Authorization") or ""
    if auth[:7].lower() == "bearer ":
        return auth[7:].strip()
    for part in (headers.get("Cookie") or "").split(";"):
        key, _, value = part.strip().partition("=")
        if key == COOKIE:
            return unquote(value.strip().strip('"'))
    return ""


def request_allowed(token, peer_ip, headers, trust_loopback=True):
    """Local mode (no token) allows every request. Otherwise the password, or this machine."""
    if not token:
        return True
    if trust_loopback and peer_is_loopback(peer_ip):
        return True
    return token_ok(presented_token(headers), token)


def content_length(raw):
    if raw is None or raw == "":
        return 0
    try:
        n = int(raw)
    except (TypeError, ValueError):
        raise ValueError("bad Content-Length")
    if n < 0:
        raise ValueError("bad Content-Length")
    return n


def check_length(raw, limit):
    """Byte count, or UploadTooLarge when the caller said the body is over `limit`."""
    n = content_length(raw)
    if n > limit:
        raise UploadTooLarge(n, limit)
    return n


def safe_next(url):
    """A same-site path to send the browser to after login. Anything else becomes /quick."""
    if not isinstance(url, str):
        return "/quick"
    url = url.strip()
    if not url.startswith("/") or url.startswith("//") or url.startswith("/\\"):
        return "/quick"
    if any(c in url for c in "\r\n\x00\\"):
        return "/quick"
    return url


def read_token_file(path=None):
    if path is None:
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".reel-token")
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def _roots(repo, troot):
    out = []
    for root in (os.path.join(repo, "targets"), os.path.join(troot, "_uploads")):
        if os.path.isdir(root):
            out.append(os.path.realpath(root))
    return out


def resolve_reel(path, repo, troot):
    """Absolute path of a reel this server may copy, or None.

    A bare file name is looked up in `targets/`. A full path is accepted only when the
    file is really inside `targets/` or `_uploads/` after symlinks are resolved.
    The same None comes back for a missing file and for a path outside those folders,
    so a guess cannot tell those two cases apart.
    """
    if not isinstance(path, str) or "\x00" in path:
        return None
    path = path.strip()
    if not path:
        return None
    roots = _roots(repo, troot)
    if not roots:
        return None
    if os.path.isabs(path):
        candidate = path
    else:
        # A relative path with a slash (`../…`, `targets/…`) is not a name we look up.
        if os.path.basename(path) != path or path in (".", ".."):
            return None
        candidate = os.path.join(roots[0], path)
    real = os.path.realpath(candidate)
    if not any(real == root or real.startswith(root + os.sep) for root in roots):
        return None
    if not os.path.isfile(real):
        return None
    if not real.lower().endswith(REEL_EXT):
        return None
    return real


def limit_message(limit):
    mb = max(1, int(limit // (1024 * 1024)))
    return f"that file is over the {mb} MB upload limit"


_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")


def safe_id(tid):
    """A template folder name. `.` and `..` are not names, so `/files/../…` cannot climb out."""
    if not isinstance(tid, str) or not _ID.fullmatch(tid):
        return None
    if tid in (".", "..") or ".." in tid:
        return None
    return tid


def safe_child(root, rel):
    """Absolute path of `rel` inside `root`, or None.

    Rejects absolute paths, backslashes, nulls, `..` segments, and symlinks whose
    target leaves `root`. A missing file still returns its path when the path itself
    stays inside, so the caller can 404 it.
    """
    if not isinstance(rel, str) or "\x00" in rel:
        return None
    rel = rel.replace("\\", "/").strip()
    if not rel or rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
        return None
    parts = []
    for part in rel.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            return None
        parts.append(part)
    if not parts:
        return None
    try:
        root_real = os.path.realpath(root)
        real = os.path.realpath(os.path.join(root_real, *parts))
    except (OSError, ValueError):
        return None
    if not (real == root_real or real.startswith(root_real + os.sep)):
        return None
    return real


def confine_dir(requested, template_dir, peer_ip, trust_loopback):
    """A clips folder the auto/carousel jobs may read.

    Empty or missing falls back to the template's own media folder. A phone may only
    name a folder inside that template. The Mac at 127.0.0.1 may still name any folder
    that exists, which is what the desktop 'type a folder' box does.
    """
    default = os.path.join(template_dir, "media")
    if not requested:
        return default
    if not isinstance(requested, str) or "\x00" in requested or not os.path.isdir(requested):
        return default
    try:
        real = os.path.realpath(requested)
        root = os.path.realpath(template_dir)
    except (OSError, ValueError):
        raise ValueError("bad folder")
    inside = real == root or real.startswith(root + os.sep)
    if inside or (trust_loopback and peer_is_loopback(peer_ip)):
        return real
    raise ValueError("that folder is outside this template")


class AttemptLimit:
    """Wrong passwords from one address. After `max_fails` inside `window` seconds,
    further tries wait `lock_for` seconds. A right password clears the count.
    A request that sends no password is not a try (opening the page is not a guess)."""

    def __init__(self, max_fails=8, window=600, lock_for=900):
        self.max_fails = max_fails
        self.window = window
        self.lock_for = lock_for
        self._times = {}
        self._until = {}
        self._mu = threading.Lock()

    def blocked(self, ip, now=None):
        now = time.time() if now is None else now
        with self._mu:
            return now < self._until.get(ip, 0)

    def fail(self, ip, now=None):
        now = time.time() if now is None else now
        with self._mu:
            recent = [t for t in self._times.get(ip, []) if now - t < self.window]
            recent.append(now)
            self._times[ip] = recent
            if len(recent) >= self.max_fails:
                self._until[ip] = now + self.lock_for
                self._times[ip] = []
            return now < self._until.get(ip, 0)

    def success(self, ip):
        with self._mu:
            self._times.pop(ip, None)
            self._until.pop(ip, None)
