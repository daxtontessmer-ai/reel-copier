#!/usr/bin/env python3
"""Editing Skills: the catalog matches the creator UI, toggles change a render's spec, and the
section renders and toggles in UI 3 (desktop and phone). /classic and /simple still load.

  python3 tests/test_editing_skills.py
"""
import copy
import json
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(HERE, "web")
sys.path.insert(0, HERE)
from remake import skills  # noqa: E402

results = []
REQUIRED = [
    "Copy clip timing and cuts",
    "Capture audio",
    "On-screen words / captions",
    "All overlays (picture-in-picture, multi-pane, rectangles, cut-outs)",
    "Track people in frame (subject cut-outs, outlines, carrying subjects into the next clip)",
]


def expect(name, cond, info=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  ({info})" if info else ""), flush=True)


def ui_catalog():
    html = open(os.path.join(WEB, "ui3.html"), encoding="utf-8").read()
    m = re.search(r"const EDITING_SKILLS = (\[.*?\]);", html, re.S)
    if not m:
        raise AssertionError("EDITING_SKILLS missing from ui3.html")
    return json.loads(m.group(1)), html


def sample():
    return {
        "w": 100, "h": 100, "n_frames": 10, "fps": 10,
        "slots": [
            {"index": 0, "id": 1, "start": 0, "end": 4, "t0": 0.0, "t1": 0.4, "duration": 0.4, "frames": 4,
             "fill": None, "kind": "photo", "zoom": [{"t": 0, "mag": 1.4}], "pan": {"dx": 0.2, "dy": 0},
             "speed": [{"t": 0, "rate": 2}], "speed_kind": "ramp-up", "grade": {"match_original": True}},
            {"index": 1, "id": 2, "start": 4, "end": 10, "fill": {"path": "b.mp4", "in": 1.0}, "kind": "video",
             "zoom": [{"t": 0, "mag": 1.1}], "speed": [{"t": 0, "rate": 0.5}], "speed_kind": "ramp-down"},
        ],
        "transitions": [
            {"type": "inset", "id": 1}, {"type": "panels", "id": 2}, {"type": "wipe", "id": 3},
            {"type": "cutout", "id": 4, "stroke": {"width": 3}}, {"type": "layered", "id": 5},
            {"type": "carry", "id": 6}, {"type": "dissolve", "id": 7},
        ],
        "fx": [{"type": "fade"}, {"type": "whip"}, {"type": "flash"}, {"type": "cut"}],
        "fades": [{"start": 1, "end": 2}],
        "overlays": [{"id": 1, "kind": "card", "chrome": {"icons": 1}, "shape": {"quad": 1},
                      "backdrop": [0, 0, 0], "speed": [{"t": 0, "rate": 2}], "speed_kind": "ramp-up"}],
        "pip": [{"id": 9}],
        "text": [{"text": "hi", "animation": {"type": "type-on", "reveal": [[0, 0.2]]}}],
        "audio": {"use_original": True, "swap": "song.mp3", "snap_beats": True, "original": "a.m4a"},
        "grade": {"brightness": 0.2, "contrast": 1.3, "match_reel": True, "reel_look": {"a": 1}},
        "effects": {"hearts": True},
        "canvas": {"box": [0.1, 0.1, 0.9, 0.9], "rgb": [0, 0, 0]},
        "groups": [{"name": "A-roll", "slots": [0]}],
    }


def types(spec):
    return [t["type"] for t in spec.get("transitions") or []]


def off(base, *ids):
    spec = copy.deepcopy(base)
    spec["editing_skills"] = {s["id"]: s["id"] not in ids for s in skills.CATALOG}
    return spec


def check_catalog():
    labels = [s["label"] for s in skills.CATALOG]
    ids = [s["id"] for s in skills.CATALOG]
    expect("catalog ids are unique", len(ids) == len(set(ids)))
    for label in REQUIRED:
        expect(f"required skill: {label}", label in labels)
    for banned in skills.NOT_IN_THIS_APP:
        expect(f"{banned} is not a pill", banned not in ids)
    ui, html = ui_catalog()
    expect("UI pills match the renderer catalog", ui == [dict(s) for s in skills.CATALOG],
           f"ui={len(ui)} py={len(skills.CATALOG)}")
    expect("Editing Skills section is in the creator page", html.count('data-section="editing-skills"') == 2)
    expect("section title is Editing Skills", html.count(">Editing Skills<") == 2)
    expect("pills expose pressed state", "aria-pressed" in html and "dataset.skill" in html)
    src = open(os.path.join(HERE, "remake", "render.py"), encoding="utf-8").read()
    expect("render applies the skill selection", "spec = skills.prepare(spec)" in src)


def check_prepare():
    base = sample()
    expect("untouched template is rendered whole", skills.prepare(base) is base)
    all_on = copy.deepcopy(base)
    all_on["editing_skills"] = {s["id"]: True for s in skills.CATALOG}
    expect("every skill on is rendered whole", skills.prepare(all_on) is all_on)
    unknown = copy.deepcopy(base)
    unknown["editing_skills"] = {"not-a-skill": False}
    expect("unknown ids do not strip the render", skills.prepare(unknown) is unknown)

    original = sample()
    cut = skills.prepare(off(original, "cuts"))
    expect("turning cuts off does not edit the saved template", original["slots"][1]["end"] == 10 and len(original["transitions"]) == 7)
    expect("cuts off plays one clip across the reel", len(cut["slots"]) == 1 and cut["slots"][0]["start"] == 0
           and cut["slots"][0]["end"] == 10 and cut["slots"][0]["fill"]["path"] == "b.mp4" and cut["transitions"] == [])

    audio = skills.prepare(off(sample(), "audio"))
    expect("audio off drops the captured song", audio["audio"]["use_original"] is False and audio["audio"]["swap"] is None
           and audio["audio"]["snap_beats"] is False)

    caps = skills.prepare(off(sample(), "captions"))
    expect("captions off draws no on-screen words", caps["text"] == [])

    ov = skills.prepare(off(sample(), "overlays"))
    expect("overlays off drops layers and cut-out mattes", ov["overlays"] == [] and ov["pip"] == []
           and types(ov) == ["dissolve"])

    people = skills.prepare(off(sample(), "people"))
    expect("people off drops subject cut-outs, outlines, and carry",
           set(types(people)) == {"inset", "panels", "wipe", "dissolve"}
           and all("stroke" not in t for t in people["transitions"]))

    zoom = skills.prepare(off(sample(), "zoom"))
    expect("zoom off clears push-in keys", all(s["zoom"] == [] for s in zoom["slots"]))

    pan = skills.prepare(off(sample(), "pan"))
    expect("pan off leaves the frame still", pan["slots"][0]["pan_off"] is True and "pan_off" not in pan["slots"][1])

    speed = skills.prepare(off(sample(), "speed"))
    expect("speed ramps off plays at 1x", all(s["speed"] is None for s in speed["slots"])
           and speed["slots"][0]["speed_kind"] == "normal" and speed["overlays"][0]["speed"] is None)

    fades = skills.prepare(off(sample(), "fades"))
    expect("fade detection off keeps hard cuts", fades["fades"] == [] and "dissolve" not in types(fades)
           and [e["type"] for e in fades["fx"]] == ["whip", "flash", "cut"])

    whip = skills.prepare(off(sample(), "whip"))
    expect("whip off", "whip" not in [e["type"] for e in whip["fx"]] and "fade" in [e["type"] for e in whip["fx"]])
    flash = skills.prepare(off(sample(), "flash"))
    expect("flash off", "flash" not in [e["type"] for e in flash["fx"]] and "whip" in [e["type"] for e in flash["fx"]])

    music = skills.prepare(off(sample(), "music"))
    expect("music sync off keeps the song and the cut frames",
           music["audio"]["snap_beats"] is False and music["audio"]["swap"] == "song.mp3" and music["audio"]["use_original"] is True)

    color = skills.prepare(off(sample(), "color"))
    expect("color off skips the grade", color["grade"] == {} and color["slots"][0]["grade"]["match_original"] is False)

    anim = skills.prepare(off(sample(), "text_anim"))
    expect("text animation off shows the words still", anim["text"][0]["text"] == "hi" and anim["text"][0]["animation"] == {"type": "none"})

    hud = skills.prepare(off(sample(), "hud"))
    expect("game HUD off", hud["effects"] is None)

    cards = skills.prepare(off(sample(), "cards"))
    expect("graphic cards off", cards["overlays"][0]["kind"] == "graphic" and cards["overlays"][0]["chrome"]["icons"] == 1)

    social = skills.prepare(off(sample(), "social"))
    expect("social frame off", "chrome" not in social["overlays"][0] and social["overlays"][0]["kind"] == "card")

    layout = skills.prepare(off(sample(), "layout"))
    expect("layout off drops letterbox, pane windows, and shaped masks",
           layout["canvas"] is None and "panels" not in types(layout) and "shape" not in layout["overlays"][0]
           and "backdrop" not in layout["overlays"][0] and "inset" in types(layout))

    both = skills.prepare(off(sample(), "captions", "zoom"))
    expect("a subset can drop more than one skill", both["text"] == [] and all(s["zoom"] == [] for s in both["slots"])
           and both["audio"]["swap"] == "song.mp3")


VIDEO = {
    "id": "demo", "name": "Demo Template", "w": 1080, "h": 1920, "fps": 30, "duration": 1.0, "n_frames": 30,
    "slots": [{
        "id": 1, "index": 0, "duration": 1.0, "t0": 0.0, "t1": 1.0, "start": 0, "end": 30, "frames": 30,
        "thumb": "thumbs/1.jpg", "kind": "video", "orientation": "portrait", "label": "opener",
        "zoom": [], "speed": [], "speed_kind": "normal", "fill": None, "needs_seconds": 1.0,
    }],
    "audio": {"original": "audio.m4a", "use_original": True, "offset": 0, "swap": None},
    "text": [], "overlays": [], "timeline": [{"type": "cut", "id": 1, "start": 0, "end": 0, "t0": 0, "t1": 0}],
    "grade": {"brightness": 0, "contrast": 1, "saturation": 1, "temperature": 0},
    "export": {"aspect": "native", "width": 1080, "height": 1920, "crf": 18},
    "media_files": [], "words_script": "",
}
CAROUSEL = {
    "id": "car", "name": "Carousel Template", "kind": "carousel", "w": 1080, "h": 1440,
    "slides": [{"id": 1, "layout": "full", "thumb": "thumbs/1.jpg", "boxes": [{"box": [0, 0, 1080, 1440]}],
                "label": {"original_text": "Hello", "font": "serif", "align": "center"}}],
    "media_files": [], "words_script": "", "auto_clips": "",
}


def summary(t):
    if t.get("kind") == "carousel":
        return {"id": t["id"], "name": t["name"], "kind": "carousel", "w": t["w"], "h": t["h"],
                "slides": len(t["slides"]), "panels": 1, "thumb": None}
    return {"id": t["id"], "name": t["name"], "w": t["w"], "h": t["h"], "duration": t["duration"],
            "slots": len(t["slots"]), "overlays": 0, "text": 0, "thumb": None}


def check_browser():
    store = {"demo": copy.deepcopy(VIDEO), "car": copy.deepcopy(CAROUSEL)}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def _send(self, code, body, content="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", content)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _file(self, name):
            path = os.path.join(WEB, name)
            self._send(200, open(path, "rb").read(), "text/html; charset=utf-8")

        def do_GET(self):
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                return self._file("ui3.html")
            if path in ("/classic", "/classic/"):
                return self._file("editor.html")
            if path in ("/simple", "/simple/"):
                return self._file("simple.html")
            if path in ("/quick", "/quick/"):
                return self._file("quick.html")
            if path == "/api/templates":
                return self._send(200, [summary(store["demo"]), summary(store["car"])])
            if path in ("/api/fonts", "/api/reels"):
                return self._send(200, [])
            if path.startswith("/api/t/"):
                tid = path.split("/")[3]
                if tid not in store:
                    return self._send(404, {"error": "missing"})
                return self._send(200, store[tid])
            self._send(404, {"error": "no"})

        def do_PUT(self):
            path = urlparse(self.path).path
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            tid = path.split("/")[3]
            body["id"] = tid
            store[tid] = body
            self._send(200, {"ok": True})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        expect("browser toggle test", False, "playwright is not installed")
        srv.shutdown()
        return
    shots = os.environ.get("EDITING_SKILLS_SHOTS", "/tmp")
    os.makedirs(shots, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROME", "/usr/bin/google-chrome"),
                                      args=["--no-sandbox", "--disable-dev-shm-usage"])
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base + "/?t=demo", wait_until="domcontentloaded")
        page.wait_for_selector("#skills button")
        expect("creator page has no script errors", not errors, "; ".join(errors)[:300])
        n = page.locator("#skills button").count()
        expect("every skill is a pill", n == len(skills.CATALOG), str(n))
        expect("section sits in the creator sheet", page.locator(".sheet [data-section=editing-skills]").count() == 1)
        expect("heading reads Editing Skills", page.locator("#skillsHeading").inner_text() == "Editing Skills")
        pressed = page.eval_on_selector_all("#skills button", "els => els.every(b => b.getAttribute('aria-pressed')==='true' && b.classList.contains('on'))")
        expect("every pill starts on", pressed)
        with page.expect_response(lambda r: r.request.method == "PUT" and r.url.endswith("/api/t/demo")):
            page.locator("#skills button[data-skill=audio]").click()
        expect("Capture audio toggles off", page.locator("#skills button[data-skill=audio]").get_attribute("aria-pressed") == "false")
        expect("toggled pill drops the on style", "on" not in (page.locator("#skills button[data-skill=audio]").get_attribute("class") or "").split())
        with page.expect_response(lambda r: r.request.method == "PUT" and r.url.endswith("/api/t/demo")):
            page.locator("#skills button[data-skill=zoom]").click()
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#skills button[data-skill=zoom]")
        expect("audio stays off after reload", page.locator("#skills button[data-skill=audio]").get_attribute("aria-pressed") == "false")
        expect("zoom stays off after reload", page.locator("#skills button[data-skill=zoom]").get_attribute("aria-pressed") == "false")
        expect("other skills stay on", page.locator("#skills button[data-skill=cuts]").get_attribute("aria-pressed") == "true")
        saved = store["demo"]["editing_skills"]
        expect("toggle state is what the render will read", saved["audio"] is False and saved["zoom"] is False and saved["cuts"] is True)
        with page.expect_response(lambda r: r.request.method == "PUT" and r.url.endswith("/api/t/demo")):
            page.locator("#skills button[data-skill=audio]").click()
        expect("a pill toggles back on", page.locator("#skills button[data-skill=audio]").get_attribute("aria-pressed") == "true")
        page.screenshot(path=os.path.join(shots, "editing-skills-desktop.png"), full_page=True)
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(200)
        overflow = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
        box = page.evaluate("""() => {
          const b = document.querySelector('#skills button');
          const r = b.getBoundingClientRect();
          return {left: r.left, right: r.right, width: r.width};
        }""")
        expect("phone layout does not scroll sideways", overflow <= 1, str(overflow))
        expect("phone pills stay inside the screen", box["left"] >= -1 and box["right"] <= 391, str(box))
        page.screenshot(path=os.path.join(shots, "editing-skills-phone.png"), full_page=True)

        page.set_viewport_size({"width": 1280, "height": 900})
        errors.clear()
        page.goto(base + "/?t=car", wait_until="domcontentloaded")
        page.wait_for_selector("#skills button")
        expect("carousel editor shows Editing Skills", page.locator("#skills button").count() == len(skills.CATALOG) and not errors,
               "; ".join(errors)[:200])
        with page.expect_response(lambda r: r.request.method == "PUT" and r.url.endswith("/api/t/car")):
            page.locator("#skills button[data-skill=carousel]").click()
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#skills button[data-skill=carousel]")
        expect("carousel pill stays off", page.locator("#skills button[data-skill=carousel]").get_attribute("aria-pressed") == "false")

        for path, ready in (("/classic", ".pill"), ("/simple", "#templates"), ("/quick", "#picker")):
            page_errors = []
            pg = browser.new_page(viewport={"width": 1280, "height": 800})
            pg.on("pageerror", lambda e, bag=page_errors: bag.append(str(e)))
            pg.goto(base + path, wait_until="domcontentloaded")
            pg.wait_for_selector(ready, state="attached")
            expect(f"{path} still loads", not page_errors, "; ".join(page_errors)[:300])
            pg.close()
        browser.close()
    srv.shutdown()


def main():
    check_catalog()
    check_prepare()
    check_browser()
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
