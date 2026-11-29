#!/usr/bin/env python3
"""The /simple page clicked through in a real browser (headless Chrome via Playwright), desktop + phone.
tests/test_simple_page.py checks the same steps through the API; this one checks the page itself does them.

  python3 tests/test_simple_browser.py [--shots DIR]     # exit 0 when everything behaves

On a scratch copy of the DboT template with Daxton's clips: 5 files picked in the real file input all upload
(resetting the input empties its live FileList, so the page must copy it first); Auto-assign puts a clip on every shot and
every "your clip" still loads; dragging shot #2 onto #3 swaps the two shots' clips on the server; dragging a clip from the tray
(pinned above the shots) onto #4 puts it there; the timeline shows every shot on Your clips, a waveform, and a click on a block moves the
playhead to that shot; the clip menu on #6
puts that clip on #6 and leaves the others alone; a hook line picked in the Hook menu is saved; no script errors on /simple, / or /classic; at 390 px (phone) no
sideways scroll, Render is on screen, and a touch hold-and-drag from the tray puts a clip on a shot. Needs Playwright (system python3); the server runs in the pipeline's venv.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(HERE)
TID = "DboTvwWBLWT"
CLIPS = [os.path.join(REPO, "user_clips", f) for f in ("C0128.mp4", "C0130.mp4", "C0131.mp4", "C0133.mp4", "DAX09042.jpg")]
PY = next((p for p in (os.path.join(REPO, ".venv", "bin", "python"), "/workspace/venv-rc16/bin/python") if os.path.exists(p)),
          sys.executable)
results = []


def expect(name, cond, info=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  ({info})" if info else ""), flush=True)


def mouse_drag(pg, src, dst):
    """Press on src, move past the 5 px threshold, glide onto dst, release (the page's pointer-event drag)."""
    a, b = pg.locator(src).bounding_box(), pg.locator(dst).bounding_box()
    pg.mouse.move(a["x"] + a["width"] / 2, a["y"] + a["height"] / 2)
    pg.mouse.down()
    pg.mouse.move(a["x"] + a["width"] / 2 + 12, a["y"] + a["height"] / 2 + 12, steps=3)
    pg.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, steps=12)
    pg.mouse.up()
    pg.wait_for_timeout(200)


def wait_idle(pg):
    pg.wait_for_function("!document.querySelector('#assignBtn').disabled && !document.querySelector('.working')", timeout=600000)


def main():
    shots = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else None
    from playwright.sync_api import sync_playwright
    scratch = os.path.join(REPO, ".scratch", "simple_browser_test")
    shutil.rmtree(scratch, ignore_errors=True)
    shutil.copytree(os.path.join(HERE, "templates", TID), os.path.join(scratch, TID),
                    ignore=shutil.ignore_patterns("renders", "media", "plates", ".regress", ".ownclips", ".cache"))
    with socket.socket() as s_:
        s_.bind(("127.0.0.1", 0))
        port = s_.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    srv = subprocess.Popen([PY, os.path.join(HERE, "reelcopier16.py"), "serve", "--port", str(port), "--templates", scratch],
                           stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)

    def fills():
        t = json.load(urllib.request.urlopen(f"{base}/api/t/{TID}"))
        return {s["id"]: s.get("fill") for s in t["slots"]}

    try:
        for _ in range(150):
            try:
                urllib.request.urlopen(f"{base}/api/templates")
                break
            except OSError:
                time.sleep(0.2)
        with sync_playwright() as pw:
            br = pw.chromium.launch(executable_path=shutil.which("google-chrome") or None, args=["--no-sandbox"])
            for path in ("/", "/classic"):
                pg = br.new_page()
                errs = []
                pg.on("pageerror", lambda e: errs.append(str(e)))
                pg.goto(base + path)
                pg.wait_for_timeout(1500)
                expect(f"{path} loads with no script errors", not errs, "; ".join(errs)[:200])
                pg.close()
            pg = br.new_page(viewport={"width": 1366, "height": 1000})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(base + "/quick")
            pg.click(f".card[data-id='{TID}']")
            pg.wait_for_selector("#dropHere input", state="attached")
            pg.set_input_files("#dropHere input", CLIPS)
            pg.wait_for_function(f"document.querySelectorAll('#clips .clip').length=={len(CLIPS)}", timeout=300000)
            expect(f"all {len(CLIPS)} picked files upload through the file input", True)
            pg.click("#assignBtn")
            pg.wait_for_function("document.querySelector('#rstat') && document.querySelector('#rstat').textContent.includes('assigned')",
                                 timeout=1800000)
            f0 = fills()
            expect("Auto-assign: every shot has one of the uploaded clips",
                   all(f and str(f.get("path", "")).startswith("media/") for f in f0.values()), f"{len(f0)} shots")
            pg.wait_for_timeout(3000)
            n_img = pg.locator("#slots img[alt='your clip']").count()
            blank = pg.evaluate("[...document.querySelectorAll(\"#slots img[alt='your clip']\")].filter(i=>!i.complete||!i.naturalWidth).length")
            expect("every shot shows a loaded still of the user's clip", n_img == len(f0) and blank == 0, f"{n_img} shown, {blank} blank")
            if shots:
                os.makedirs(shots, exist_ok=True)
                pg.screenshot(path=os.path.join(shots, "simple_browser_desktop.png"), full_page=True)
            expect("no Swap buttons any more (drag replaces them)", pg.locator("#slots .sw").count() == 0)
            pg.locator("#slots .slot[data-id='2']").evaluate("e=>e.scrollIntoView({block:'center'})")   # not under the pinned tray
            pg.wait_for_timeout(200)
            mouse_drag(pg, "#slots .slot[data-id='2'] .ims", "#slots .slot[data-id='3']")
            wait_idle(pg)
            f1 = fills()
            expect("drag shot #2 onto #3: the two traded clips on the server", f1[2]["path"] == f0[3]["path"] and f1[3]["path"] == f0[2]["path"],
                   f"{f1[2]['path']} / {f1[3]['path']}")
            pg.locator("#slots .slot[data-id='4']").evaluate("e=>e.scrollIntoView({block:'center'})")
            pg.wait_for_timeout(200)
            tile = pg.locator("#clips .clip").nth(1)
            want = tile.get_attribute("data-drag").split(":", 1)[1]
            tray_box, slot_box = pg.locator("#tray").bounding_box(), pg.locator("#slots .slot[data-id='4']").bounding_box()
            expect("the tray sits right above the shots, on screen with them",
                   tray_box and slot_box and 0 <= tray_box["y"] < slot_box["y"] < 1000, f"tray y {tray_box and round(tray_box['y'])}, #4 y {slot_box and round(slot_box['y'])}")
            mouse_drag(pg, "#clips .clip >> nth=1", "#slots .slot[data-id='4']")
            wait_idle(pg)
            f1 = fills()
            expect("drag a clip from the tray onto #4 puts that clip on #4", f1[4]["path"] == want, f1[4]["path"])
            n_blk = pg.locator("#tlin .track.yours .blk").count()
            expect("timeline: one block per shot on Your clips, and the Audio waveform drawn",
                   n_blk == len(f1) and pg.evaluate("(()=>{const c=document.querySelector('#wave'); if(!c||!c.width) return false;"
                                                     "const d=c.getContext('2d').getImageData(0,0,c.width,c.height).data; for(let i=1;i<d.length;i+=4) if(d[i]>150) return true; return false})()"),
                   f"{n_blk} blocks")
            pg.locator("#tlin .track.yours .blk[data-sel='5']").click()
            pg.wait_for_timeout(300)
            t5 = next(s["t0"] for s in json.load(urllib.request.urlopen(f"{base}/api/t/{TID}"))["slots"] if s["id"] == 5)
            tc = pg.inner_text("#tlTc").split("/")[0].strip()
            secs = int(tc.split(":")[0]) * 60 + float(tc.split(":")[1])
            expect("timeline: clicking block #5 moves the playhead to shot #5", abs(secs - t5) < 0.1 and "#5" in pg.inner_text("#tlSel"), tc)
            other = next(x["path"] for x in f1.values() if x["path"] != f1[6]["path"] and not x["path"].endswith(".jpg"))
            pg.select_option("#slots select[data-id='6']", other)
            pg.wait_for_function(f"document.querySelector(\"#slots select[data-id='6']\").value=={json.dumps(other)} && "
                                 "!document.querySelector('#assignBtn').disabled", timeout=600000)
            f2 = fills()
            expect("clip menu: #6 gets the chosen clip, picked by hand", f2[6]["path"] == other and not f2[6].get("auto"))
            expect("clip menu: the other shots keep their clips", all(f2[k] == f1[k] for k in f1 if k != 6))
            pg.wait_for_selector("#hookPick")
            hid = pg.evaluate("document.querySelector('#hookPick optgroup option').value")
            pg.select_option("#hookPick", hid)
            line = pg.input_value("#hookText")
            pg.click("#hookBtn")
            pg.wait_for_function("document.querySelector('#rstat').textContent.includes('hook saved') && "
                                 "!document.querySelector('#assignBtn').disabled", timeout=60000)
            t = json.load(urllib.request.urlopen(f"{base}/api/t/{TID}"))
            expect("Hook: the picked line fills the box and is saved on the template",
                   line and (t.get("hook") or {}).get("text") == line and any(it.get("hook") for it in t["text"]), line)
            expect("Hook: the page shows the saved line after reload", pg.input_value("#hookText") == line)
            expect("/quick: no script errors", not errs, "; ".join(errs)[:200])
            ctx = br.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            ph = ctx.new_page()
            ph.goto(f"{base}/quick?t={TID}")
            ph.wait_for_selector("#slots .slot")
            # touch: hold a tray tile ~0.4 s, then drag it onto shot #7 (real touch events through the DevTools protocol)
            ph.locator("#slots .slot[data-id='7']").scroll_into_view_if_needed()
            ph.wait_for_timeout(300)
            tile = ph.locator("#clips .clip").nth(0)
            want = tile.get_attribute("data-drag").split(":", 1)[1]
            a, b = tile.bounding_box(), ph.locator("#slots .slot[data-id='7']").bounding_box()
            cdp = ctx.new_cdp_session(ph)
            ax, ay, bx, by = a["x"] + a["width"] / 2, a["y"] + a["height"] / 2, b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
            cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": ax, "y": ay}]})
            ph.wait_for_timeout(400)
            for i in range(1, 16):
                cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": ax + (bx - ax) * i / 15, "y": ay + (by - ay) * i / 15}]})
                ph.wait_for_timeout(25)
            cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
            ph.wait_for_timeout(300)
            wait_idle(ph)
            expect("phone: hold-and-drag a tray clip onto #7 puts it there", fills()[7]["path"] == want, fills()[7]["path"])
            sw = ph.evaluate("document.documentElement.scrollWidth")
            ph.locator("#renderBtn").scroll_into_view_if_needed()
            expect("phone 390 px: no sideways scroll, Render reachable", sw <= 390 and ph.locator("#renderBtn").is_visible(),
                   f"scrollWidth {sw}")
            if shots:
                ph.screenshot(path=os.path.join(shots, "simple_browser_phone.png"), full_page=True)
            br.close()
    finally:
        srv.terminate()
        srv.wait()
    bad = [n for n, ok in results if not ok]
    print(f"{len(results) - len(bad)}/{len(results)} pass" + (f"; FAIL: {bad}" if bad else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
