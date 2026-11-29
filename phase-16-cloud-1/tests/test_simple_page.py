#!/usr/bin/env python3
"""The simple page (/simple, PRIORITIES_NOV5 #3) and its API, on a scratch copy of a shipped template:

  python3 tests/test_simple_page.py          # exit 0 when every step works (add --render to also render)

pages / , /classic, /simple load; upload (kind=media) -> assign fills every shot with a clip from the
template's own media folder (relative paths); a hand pick survives a second assign; swap trades two shots'
clips; keep=True leaves every clip in place; removemedia empties the shots that used it; thumbs are JPGs;
the hook API (/api/hooks, /api/t/<id>/hook) sets a line from frame 0 that a words assign leaves alone, and clears it.
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import envguard  # noqa: E402  (OpenCV 5 Pythons such as venv-rc16 segfault: re-run under setup_env.sh's)
envguard.reexec_if_needed(__file__)
sys.path.insert(0, HERE)
REPO = os.path.dirname(HERE)
from remake import server  # noqa: E402

TID = "DZ-InDltsgq"
CLIPS = [os.path.join(REPO, "user_clips", f) for f in ("C0128.mp4", "C0131.mp4", "C0132.mp4", "DAX09042.jpg")]
results = []


def expect(name, cond):
    results.append((name, bool(cond)))
    print(f"{'ok  ' if cond else 'FAIL'} {name}")


def main(render=False):
    root = tempfile.mkdtemp(prefix="simple_")
    shutil.copytree(os.path.join(HERE, "templates", TID), os.path.join(root, TID))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(root))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    B = f"http://127.0.0.1:{srv.server_address[1]}"

    def req(path, data=None, method=None, headers=None, raw=False):
        r = urllib.request.urlopen(urllib.request.Request(B + path, data=data, method=method or ("POST" if data is not None else "GET"),
                                                          headers=headers or {}), timeout=900)
        b = r.read()
        return (r.status, r.headers.get("Content-Type"), b) if raw else json.loads(b)

    def job(path, body):
        j = req(path, json.dumps(body).encode())["job"]
        while True:
            s = req(f"/api/job/{j}")
            if s["state"] != "running":
                return s
            time.sleep(0.5)

    try:
        for p in ("/", "/classic", "/simple", "/quick"):
            st, ct, b = req(p, raw=True)
            expect(f"page {p} loads", st == 200 and b"<html" in b[:400].lower())
        for f in CLIPS:
            req(f"/api/t/{TID}/upload?kind=media", open(f, "rb").read(), headers={"X-Filename": os.path.basename(f)})
        T = req(f"/api/t/{TID}")
        media = ["media/" + f for f in T["media_files"]]
        expect(f"{len(CLIPS)} clips uploaded", len(media) == len(CLIPS))
        r = job(f"/api/t/{TID}/assign", {})
        expect("assign job done", r["state"] == "done" and r.get("report"))
        T = req(f"/api/t/{TID}")
        paths = [(s.get("fill") or {}).get("path") for s in T["slots"]]
        expect(f"every shot has a clip ({sum(map(bool, paths))}/{len(paths)})", all(paths))
        expect("fills are relative media/ paths", all(p in media for p in paths))
        a, b = T["slots"][0], next(s for s in T["slots"][1:] if s["fill"]["path"] != T["slots"][0]["fill"]["path"]
                                   and not s.get("group") and s["kind"] == "video")
        req(f"/api/t/{TID}/swap?a={a['id']}&b={b['id']}", b"")
        T2 = req(f"/api/t/{TID}")
        s_ = {s["id"]: s["fill"]["path"] for s in T2["slots"]}
        expect("swap trades the two shots' clips", s_[a["id"]] == b["fill"]["path"] and s_[b["id"]] == a["fill"]["path"])
        third = next(s for s in T2["slots"] if s["id"] not in (a["id"], b["id"]) and not s.get("group") and s["kind"] == "video")
        other = next(m for m in media if m.endswith(".mp4") and m != third["fill"]["path"])
        req(f"/api/t/{TID}/pick?kind=slot&id={third['id']}&file={urllib.request.quote(other)}", b"")
        T3 = req(f"/api/t/{TID}")
        f3 = next(s for s in T3["slots"] if s["id"] == third["id"])["fill"]
        expect("pick puts that clip on the shot (by hand, not auto)", f3["path"] == other and not f3.get("auto"))
        before = {s["id"]: s["fill"] for s in T3["slots"]}
        job(f"/api/t/{TID}/assign", {"keep": True})
        T4 = req(f"/api/t/{TID}")
        expect("assign keep=True leaves every clip in place", all(s["fill"] == before[s["id"]] for s in T4["slots"]))
        job(f"/api/t/{TID}/assign", {})
        T5 = req(f"/api/t/{TID}")
        expect("a hand pick survives a fresh auto-assign",
               next(s for s in T5["slots"] if s["id"] == third["id"])["fill"]["path"] == other)
        st, ct, b_ = req(f"/api/t/{TID}/thumb?file={urllib.request.quote(media[0])}&t=1", raw=True)
        expect("clip thumb is a JPG", st == 200 and b_[:2] == b"\xff\xd8")
        try:
            req(f"/api/t/{TID}/thumb?file=../template.json", raw=True)
            expect("thumb refuses files outside media/", False)
        except urllib.error.HTTPError as e:
            expect("thumb refuses files outside media/", e.code == 404)
        req(f"/api/t/{TID}/removemedia?file={urllib.request.quote(other)}", b"")
        T6 = req(f"/api/t/{TID}")
        expect("removemedia empties the shots that used it",
               not any((s.get("fill") or {}).get("path") == other for s in T6["slots"])
               and not os.path.exists(os.path.join(root, TID, other)))
        H = req("/api/hooks")
        expect("hooks library: word lines and video openings", H["words"] and H["video"] and H["styles"])
        w = H["words"][0]
        h = req(f"/api/t/{TID}/hook", json.dumps({"id": w["id"]}).encode())
        T7 = req(f"/api/t/{TID}")
        hook_rows = [it["text"] for it in T7["text"] if it.get("hook")]
        expect("hook: a library line goes on from frame 0",
               h["hook"]["text"] == w["text"] and T7["hook"]["text"] == w["text"] and hook_rows
               and all(it["start"] == 0 for it in T7["text"] if it.get("hook")))
        job(f"/api/t/{TID}/assign", {"words": "my own caption words here", "keep": True})
        T8 = req(f"/api/t/{TID}")
        expect("hook: assign with words leaves the hook line alone",
               [it["text"] for it in T8["text"] if it.get("hook")] == hook_rows and T8["hook"]["text"] == w["text"])
        vid = next(v["id"] for v in H["video"] if v["id"] != TID)
        req(f"/api/t/{TID}/hook", json.dumps({"text": "my own hook line", "video": vid}).encode())
        T9 = req(f"/api/t/{TID}")
        expect("hook: own line + video opening saved", T9["hook"]["text"] == "my own hook line" and T9["hook_video"] == vid)
        try:
            req(f"/api/t/{TID}/hook", json.dumps({"video": "no-such-template"}).encode())
            expect("hook: unknown video opening refused", False)
        except urllib.error.HTTPError as e:
            expect("hook: unknown video opening refused", e.code == 400)
        req(f"/api/t/{TID}/hook", json.dumps({"text": "", "video": ""}).encode())
        T10 = req(f"/api/t/{TID}")
        expect("hook: empty line + no video clears both",
               not any(it.get("hook") for it in T10["text"]) and "hook" not in T10 and "hook_video" not in T10)
        if render:
            job(f"/api/t/{TID}/assign", {"keep": True})
            r = job(f"/api/t/{TID}/render", {})
            T7 = req(f"/api/t/{TID}")
            expect("render writes the reel", r["state"] == "done" and os.path.isfile(os.path.join(root, TID, T7["last_render"])))
    finally:
        srv.shutdown()
        shutil.rmtree(root, ignore_errors=True)
    bad = [n for n, ok in results if not ok]
    print(f"{len(results) - len(bad)}/{len(results)} ok")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(render="--render" in sys.argv))
