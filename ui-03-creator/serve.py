#!/usr/bin/env python3
"""UI-variant launcher: serves this folder's index.html + shared.js on top of the Layer 13 backend.
No analysis code lives here.

Backend, first found: $RC_BACKEND, then phase-15-refine-1 (cached/parallel analysis, 1080x1920 output,
your clips full frame, captions fitted to the safe area), then phase-14-layer13-textanim. Each is
looked for next to this worktree's root and next to the main checkout (../reel-copier/)."""
import os, sys, argparse
HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "PORT")) as _f:
    PORT = int(_f.read().strip())
PHASES = ("phase-15-refine-1", "phase-14-layer13-textanim")


def find_backend():
    roots = [os.path.join(HERE, ".."), os.path.join(HERE, "..", ".."),
             os.path.join(HERE, "..", "..", "reel-copier")]
    cands = [os.environ.get("RC_BACKEND", "")] + [os.path.join(r, p) for p in PHASES for r in roots]
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "reelcopier13.py")):
            return os.path.abspath(c)
    sys.exit("Can't find phase-15-refine-1 or phase-14-layer13-textanim; set RC_BACKEND=/path/to/it")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=PORT)
    a = ap.parse_args()
    be = find_backend()
    sys.path.insert(0, be)
    os.chdir(be)
    import reelcopier13 as l13
    import reelcopier1b as rc
    if os.path.isfile(os.path.join(be, "reelcopier15.py")):
        from layers import fastbuild, fullframe      # phase 15: analysis cache + full-frame render rules
        fastbuild.install()
        fullframe.install()
    l13.install_server_hooks()
    if os.path.isfile(os.path.join(be, "reelcopier15.py")):
        fullframe.install_server_hooks()               # original song on, synthetic sfx off, by default
    base = rc.Handler

    class Handler(base):
        def do_GET(self):
            p = self.path.split("?", 1)[0]
            if p in ("/", "/index.html") and self._local_only():
                with open(os.path.join(HERE, "index.html"), "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            if p == "/shared.js" and self._local_only():
                with open(os.path.join(HERE, "shared.js"), "rb") as f:
                    return self._send(200, f.read(), "text/javascript; charset=utf-8")
            if p == "/api/backend" and self._local_only():
                return self._send(200, {"backend": os.path.basename(be)})
            return base.do_GET(self)

    rc.Handler = Handler
    httpd = rc.make_server(a.port)
    print(f"{os.path.basename(HERE)} running at http://127.0.0.1:{a.port}/  (backend {be})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
