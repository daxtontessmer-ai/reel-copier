"""Main branch warehouse: fetch and launch Claude and ChatGPT in isolated git worktrees.
Run with the app's Python environment: python warehouse.py
Git credentials and the branch apps' dependencies must already be installed.
"""
import argparse
import hashlib
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parent
BRANCH_PORTS = {"claude": 8641, "chatgpt": 8642}

def git(*args):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True, env=env).strip()

def ready(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
            return True
    except OSError:
        return False

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8640)
    args = parser.parse_args()
    if args.port in BRANCH_PORTS.values():
        parser.error("The warehouse port must differ from the version ports.")
    # Bind first so port collisions cannot disturb an already running instance.
    class Hub(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.split("?")[0] not in ("/", "/index.html"):
                self.send_error(404)
                return
            body = (ROOT / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
    hub = ThreadingHTTPServer(("127.0.0.1", args.port), Hub)
    processes = []
    logs = []
    try:
        for port in BRANCH_PORTS.values():
            if ready(port):
                raise RuntimeError(f"Version port {port} is in use; stop the old comparison runner first.")
        git("fetch", "origin", "refs/heads/claude:refs/remotes/origin/claude",
            "refs/heads/chatgpt:refs/remotes/origin/chatgpt")
        key = hashlib.sha256(str(ROOT).encode()).hexdigest()[:12]
        cache = Path(tempfile.gettempdir()) / ("reel-copier-warehouse-" + key)
        cache.mkdir(exist_ok=True)
        for branch, port in BRANCH_PORTS.items():
            sha = git("rev-parse", f"origin/{branch}")
            work = cache / (branch + "-" + sha)
            if not work.exists():
                git("worktree", "add", "--detach", str(work), sha)
            app = work / "phase-16-cloud-1"
            if not (app / "reelcopier16.py").is_file():
                raise RuntimeError(f"{branch}: missing phase-16-cloud-1/reelcopier16.py")
            logfile = (cache / (branch + ".log")).open("a")
            logs.append(logfile)
            proc = subprocess.Popen([sys.executable, "reelcopier16.py", "serve", "--port", str(port)],
                                    cwd=app, stdout=logfile, stderr=subprocess.STDOUT)
            processes.append(proc)
            deadline = time.monotonic() + 45
            while not ready(port):
                if proc.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(f"{branch} failed to start; inspect {cache / (branch + '.log')}")
                time.sleep(0.2)
            print(f"{branch}: {sha[:12]} at http://127.0.0.1:{port}/", flush=True)
        print(f"Warehouse: http://127.0.0.1:{args.port}/", flush=True)
        hub.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        hub.server_close()
        for proc in processes:
            proc.terminate()
        for proc in processes:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        for logfile in logs:
            logfile.close()

if __name__ == "__main__":
    main()
