#!/usr/bin/env python3
"""UI-variant launcher: serves this folder's index.html on top of the unchanged
Layer 13 backend (phase-14-layer13-textanim). No analysis code lives here."""
import os, sys, argparse
HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(open(os.path.join(HERE, "PORT")).read().strip())

def find_backend():
    cands = [os.environ.get("RC_BACKEND", ""),
             os.path.join(HERE, "..", "phase-14-layer13-textanim"),
             os.path.join(HERE, "..", "..", "phase-14-layer13-textanim")]
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "reelcopier13.py")):
            return os.path.abspath(c)
    sys.exit("Can't find phase-14-layer13-textanim; set RC_BACKEND=/path/to/it")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=PORT)
    a = ap.parse_args()
    be = find_backend()
    sys.path.insert(0, be)
    os.chdir(be)
    import reelcopier13 as l13
    import reelcopier1b as rc
    l13.install_server_hooks()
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
