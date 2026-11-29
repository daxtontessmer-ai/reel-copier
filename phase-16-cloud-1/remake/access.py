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
