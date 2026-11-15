import json
import pathlib
import sys
import tempfile
import threading
import time
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import envguard  # noqa: E402  (OpenCV 5 Pythons such as venv-rc16 segfault: re-run under setup_env.sh's)
envguard.reexec_if_needed(__file__)
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from http.server import ThreadingHTTPServer
from remake import server


with tempfile.TemporaryDirectory(prefix="retrim-guard-") as temp:
    folder = pathlib.Path(temp) / "test"
    folder.mkdir()
    (folder / "template.json").write_text(json.dumps({
        "id": "test", "fps": 30, "fps_num": 30, "fps_den": 1,
        "slots": [{"id": 7, "start": 0, "end": 90, "fill": {"path": "media/a.mp4"}, "needs_retrim": True}],
    }))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(temp))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    try:
        request = urllib.request.Request(base + "/api/t/test/render", data=b"", method="POST")
        job = json.load(urllib.request.urlopen(request))["job"]
        deadline = time.time() + 5
        while time.time() < deadline:
            state = json.load(urllib.request.urlopen(base + "/api/job/" + job))
            if state["state"] != "running":
                break
            time.sleep(.05)
        assert state["state"] == "error", state
        assert state["error"] == "retrim extended scenes before rendering: 7", state
        print("PASS: server rejects render when a duration-extended filled scene still requires retrimming")
    finally:
        httpd.shutdown()
        httpd.server_close()
