#!/usr/bin/env python3
"""Serve this UI on top of the unchanged Layer 13 backend (phase-14-layer13-textanim).

Only "/" is swapped for this folder's index.html; every /api and /media route is the
original Layer 1b-13 server, so no analysis code is duplicated or changed.
"""
import os, sys, webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(os.path.dirname(HERE), "phase-14-layer13-textanim")
PORT = int(os.environ.get("PORT", "8781"))
sys.path.insert(0, BACKEND)
os.chdir(BACKEND)
import reelcopier13 as l13  # noqa: E402
import reelcopier1b as rc  # noqa: E402

l13.install_server_hooks()
Base = rc.Handler


class Handler(Base):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            if not self._local_only():
                return
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        return super().do_GET()


rc.Handler = Handler
if __name__ == "__main__":
    srv = rc.make_server(PORT)
    url = f"http://127.0.0.1:{PORT}/"
    print("Reel copier UI on", url, flush=True)
    if "--open" in sys.argv:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
