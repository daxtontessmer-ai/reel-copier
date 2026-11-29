#!/usr/bin/env python3
"""The Hook section of the full editor (UI 3 at /) clicked through in headless Chrome, desktop + phone.
tests/test_simple_browser.py checks the same Hook step on /quick; this one checks UI 3 uses the same API and keeps it.

  python3 tests/test_ui3_hook.py      # exit 0 when everything behaves

On a scratch copy of DfBga-4xuEQ (a reel with on-screen words): a library line picked in Hook is saved on the server
(T.hook + one text item marked hook per wrapped row); the Words table and word count leave the hook line out; a later autosave from
another control (renaming the template, a whole-template PUT) keeps the hook; the hook survives a page reload; an own
typed line replaces it; clearing it removes the hook item; no script errors; at 390 px no sideways scroll.
Needs Playwright (system python3); the server runs in the pipeline's venv.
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
TID = "DfBga-4xuEQ"
PY = next((p for p in (os.path.join(REPO, ".venv", "bin", "python"), "/workspace/venv-rc16/bin/python") if os.path.exists(p)),
          sys.executable)
results = []


def expect(name, cond, info=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  ({info})" if info else ""), flush=True)


def main():
    from playwright.sync_api import sync_playwright
    scratch = os.path.join(REPO, ".scratch", "ui3_hook_test")
    shutil.rmtree(scratch, ignore_errors=True)
    shutil.copytree(os.path.join(HERE, "templates", TID), os.path.join(scratch, TID),
                    ignore=shutil.ignore_patterns("renders", "media", "plates", ".regress", ".ownclips", ".cache"))
    with socket.socket() as s_:
        s_.bind(("127.0.0.1", 0))
        port = s_.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    srv = subprocess.Popen([PY, os.path.join(HERE, "reelcopier16.py"), "serve", "--port", str(port), "--templates", scratch],
                           stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)

    def tpl():
        return json.load(urllib.request.urlopen(f"{base}/api/t/{TID}"))

    def n_hook(t):  # one text item per wrapped row of the line
        return len([it for it in t["text"] if it.get("hook")])

    def rows_ok(t):
        return (t.get("hook") or {}).get("rows", 0) >= 1 and n_hook(t) == t["hook"]["rows"]

    def open_hook(pg):
        pg.goto(f"{base}/?t={TID}")
        pg.wait_for_selector("#secHook")
        pg.evaluate("document.querySelector('#secHook').open=true")
        pg.wait_for_selector("#hookPick")

    try:
        for _ in range(150):
            try:
                urllib.request.urlopen(f"{base}/api/templates")
                break
            except OSError:
                time.sleep(0.2)
        n_words = len([it for it in tpl()["text"] if not it.get("hook")])
        with sync_playwright() as pw:
            br = pw.chromium.launch(executable_path=shutil.which("google-chrome") or None, args=["--no-sandbox"])
            pg = br.new_page(viewport={"width": 1366, "height": 1000})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            open_hook(pg)
            hid = pg.evaluate("document.querySelector('#hookPick optgroup option').value")
            pg.select_option("#hookPick", hid)
            line = pg.input_value("#hookText")
            pg.click("#hookBtn")
            pg.wait_for_function("document.querySelector('#rstat') && document.querySelector('#rstat').textContent.includes('hook saved')",
                                 timeout=30000)
            t = tpl()
            expect("library hook line saved on the server", line and (t.get("hook") or {}).get("text") == line and rows_ok(t),
                   f"{line} · {n_hook(t)} row item(s)")
            expect("Hook section stays open after saving", pg.evaluate("document.querySelector('#secHook').open"))
            rows = pg.evaluate("document.querySelectorAll('#secWords tr[data-i]').length")
            expect("Words table leaves the hook line out", rows == n_words, f"{rows} rows, {n_words} words")
            cnt = pg.inner_text("#secWords summary .cnt")
            expect("Words count leaves the hook line out", cnt.startswith(f"{n_words} "), cnt)
            expect("Hook summary shows it is on", "on" in pg.inner_text("#hookCnt"))
            # another control's autosave PUTs the whole template: the hook must survive it
            pg.fill("#tname", "Renamed after hook")
            pg.dispatch_event("#tname", "change")
            pg.wait_for_timeout(1200)
            t = tpl()
            expect("a later whole-template autosave keeps the hook",
                   t.get("name") == "Renamed after hook" and (t.get("hook") or {}).get("text") == line and rows_ok(t))
            open_hook(pg)
            expect("hook line shows again after a page reload", pg.input_value("#hookText") == line)
            own = "Nobody warned me about this part"
            pg.fill("#hookText", own)
            pg.click("#hookBtn")
            pg.wait_for_function("document.querySelector('#rstat').textContent.includes('hook saved')", timeout=30000)
            t = tpl()
            expect("own typed line replaces the library line",
                   (t.get("hook") or {}).get("text") == own and rows_ok(t))
            pg.fill("#hookText", "")
            pg.click("#hookBtn")
            pg.wait_for_function("document.querySelector('#rstat').textContent.includes('hook removed')", timeout=30000)
            t = tpl()
            expect("clearing the line removes the hook", not (t.get("hook") or {}).get("text")
                   and not any(it.get("hook") for it in t["text"]) and len(t["text"]) == n_words)
            expect("no script errors on the editor", not errs, "; ".join(errs)[:200])
            ph = br.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            perrs = []
            ph.on("pageerror", lambda e: perrs.append(str(e)))
            open_hook(ph)
            sw = ph.evaluate("document.documentElement.scrollWidth")
            expect("phone: Hook section fits, no sideways scroll", sw <= 391, f"scrollWidth {sw}")
            expect("phone: no script errors", not perrs, "; ".join(perrs)[:200])
            br.close()
    finally:
        srv.terminate()
        srv.wait(timeout=10)
        shutil.rmtree(scratch, ignore_errors=True)
    ok = sum(r for _, r in results)
    print(f"{ok}/{len(results)} passed")
    return 0 if ok == len(results) and results else 1


if __name__ == "__main__":
    sys.exit(main())
