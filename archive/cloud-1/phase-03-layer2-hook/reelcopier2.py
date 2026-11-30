#!/usr/bin/env python3
"""Reel Format Copier, Layer 2: hook pattern (the first 1 to 3 seconds).

Usage:
  python3 reelcopier2.py hook <video | template.json | cuts.json> [--reference video]
                              [--window 3] [--wording TEXT] [--json] [-o hook.json]
  python3 reelcopier2.py template <video> -o tpl.json [--beats] [--end-text T] [--window 3]
                              [--wording TEXT]         Layer 1b template + `hook` section
  python3 reelcopier2.py add tpl.json [--window 3] [--wording TEXT]   add/refresh `hook`
  python3 reelcopier2.py wording tpl.json "Would you live here?"     set the hook's wording
  python3 reelcopier2.py show tpl.json                                slots + hook breakdown
  python3 reelcopier2.py check <video | tpl.json> -o check.mp4        side-by-side check video
  python3 reelcopier2.py serve [--port 8767] [--open]                 local page (127.0.0.1)
  python3 reelcopier2.py snapshot tpl.json out.html                   self-contained page

Rendering is unchanged from Layer 1b: `python3 reelcopier1b.py render tpl.json -o out.mp4`
(the vendored copy in this folder; it ignores the `hook` section).

Stdlib only; needs ffmpeg + ffprobe. Layer 1 (../phase-01-layer1-cuts) is run read-only as a
subprocess. Layer 1b is a verbatim copy (reelcopier1b.py, layers/{media,template,beats,render}.py).
No network calls.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys

# Layer 1 runs as a subprocess from ../phase-01-layer1-cuts: never write .pyc files there.
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
sys.dont_write_bytecode = True

import reelcopier1b as rc  # noqa: E402  (vendored Layer 1b, unchanged)
from layers import hook as hook_layer  # noqa: E402
from layers import hook_check  # noqa: E402
from layers import media  # noqa: E402
from layers import template as tpl  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
HOOK_CACHE_VERSION = hook_layer.VERSION


class CLIError(Exception):
    pass


# ---------------------------------------------------------------- analysis helpers

def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def source_and_timing(source, reference=None):
    """(video, json with Layer 1 timing) from a video, a cuts JSON or a template JSON."""
    if source.lower().endswith(".json"):
        data = load_json(source)
        video = reference or data.get("reference")
        if not video:
            raise CLIError(f"{source} has no reference video: pass --reference <video>")
        if not os.path.isfile(video):
            raise CLIError(f"no such reference video: {video}")
        return video, data
    if not os.path.isfile(source):
        raise CLIError(f"no such file: {source}")
    return source, tpl.cuts_from_video(source)


def add_hook(t, video, window=hook_layer.WINDOW, wording=None):
    """Analyse the hook of `video` and store it as the template's `hook` section."""
    old = (t.get("hook") or {}).get("text", {}).get("wording")
    t["hook"] = hook_layer.analyze(video, t, window=window,
                                   wording=wording if wording is not None else old)
    return t


def show(t):
    out = []
    if "template" in t:
        out.append(tpl.summary(t))
        out.append("")
    if t.get("hook"):
        out.append(hook_layer.summary_text(t["hook"]))
    else:
        out.append("no hook section yet: run `reelcopier2.py add`")
    return "\n".join(out)


# ---------------------------------------------------------------- web server (extends 1b)

_base_template_cached = rc.template_cached


def template_cached(video):
    """Layer 1b template (cached by 1b) plus the hook section (cached here)."""
    t = _base_template_cached(video)
    st = os.stat(video)
    key = hashlib.sha1(f"{os.path.abspath(video)}|{st.st_size}|{st.st_mtime_ns}|hook"
                       f"{HOOK_CACHE_VERSION}".encode()).hexdigest()[:16]
    cache_file = os.path.join(rc.CACHE, key + ".hook.json")
    if os.path.exists(cache_file):
        t["hook"] = load_json(cache_file)
    else:
        try:
            t["hook"] = hook_layer.analyze(video, t)
        except Exception as e:  # a broken later layer must never break the template page
            t["hook"] = None
            t["hook_error"] = str(e)
            return t
        os.makedirs(rc.CACHE, exist_ok=True)
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump(t["hook"], f)
    return t


def hook_wording_request(body):
    """Relabel the hook of a server-side reel with the wording typed on the page."""
    ref = body.get("reference") or {}
    path = rc.resolve(ref.get("src"), ref.get("name"))
    if not path:
        raise tpl.TemplateError("reference video not found")
    t = template_cached(path)
    if not t.get("hook"):
        raise tpl.TemplateError("no hook analysis for this reel")
    return hook_layer.set_wording(t["hook"], str(body.get("wording") or "")[:300])


def save_named_template(body):
    """1b's save, plus the hook section with the wording typed on the page."""
    name = rc.safe_filename(body.get("name"), "")
    if not name:
        raise tpl.TemplateError("template needs a name")
    ref = body.get("reference") or {}
    path = rc.resolve(ref.get("src"), ref.get("name"))
    if not path:
        raise tpl.TemplateError("reference video not found")
    t = template_cached(path)
    if t.get("hook") and body.get("hook_wording") is not None:
        hook_layer.set_wording(t["hook"], str(body["hook_wording"])[:300])
    t["name"] = name
    out = os.path.join(rc.TEMPLATES, name + ".json")
    tpl.save(t, out)
    return {"path": out}


class Handler(rc.Handler):
    server_version = "ReelCopier2/1"

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/api/hook-wording":
            return super().do_POST()
        if not self._local_only():
            return
        try:
            body = self._read_json()
            with self.work_lock:
                return self._send(200, hook_wording_request(body))
        except (tpl.TemplateError, ValueError, KeyError, TypeError) as e:
            return self._send(400, {"error": str(e)})


def install_server_hooks():
    """Point the vendored 1b server at this layer's template/hook functions."""
    rc.template_cached = template_cached
    rc.save_named_template = save_named_template
    rc.Handler = Handler


def serve(port, open_browser=False):
    install_server_hooks()
    rc.serve(port, open_browser)


def make_server(port):
    install_server_hooks()
    return rc.make_server(port)


# ---------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(prog="reelcopier2.py", description="Reel Format Copier, Layer 2: hook")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def hook_opts(p):
        p.add_argument("--window", type=float, default=hook_layer.WINDOW,
                       help="seconds of the opening to analyse (1 to 3, default 3)")
        p.add_argument("--wording", help="the original's on-screen hook text (labels question / "
                                         "bold statement; this layer can't read text from pixels)")

    p = sub.add_parser("hook", help="hook breakdown of a reel")
    p.add_argument("source", help="reference video, or a Layer 1 cuts / Layer 1b template JSON")
    p.add_argument("--reference", help="reference video when SOURCE is a JSON without one")
    p.add_argument("--json", action="store_true", help="print the hook section as JSON")
    p.add_argument("-o", "--out", help="also write the result JSON here")
    hook_opts(p)

    p = sub.add_parser("template", help="Layer 1b template + hook section from a reference video")
    p.add_argument("video")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--beats", action="store_true", help="add beat markers (Layer 1b)")
    p.add_argument("--end-text", default=tpl.DEFAULT_END_TEXT)
    hook_opts(p)

    p = sub.add_parser("add", help="add or refresh the hook section of a template JSON")
    p.add_argument("template")
    p.add_argument("--reference", help="reference video if the template has none")
    hook_opts(p)

    p = sub.add_parser("wording", help="set the hook's on-screen wording and relabel")
    p.add_argument("template")
    p.add_argument("text")

    p = sub.add_parser("show", help="print slots and the hook breakdown")
    p.add_argument("template")

    p = sub.add_parser("check", help="side-by-side check video of the hook window")
    p.add_argument("source", help="reference video or template JSON (with `reference`)")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--reference")
    hook_opts(p)

    p = sub.add_parser("serve", help="local web page with the hook panel (127.0.0.1 only)")
    p.add_argument("--port", type=int, default=8767)
    p.add_argument("--open", action="store_true")

    p = sub.add_parser("snapshot", help="self-contained static page")
    p.add_argument("template")
    p.add_argument("out")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "hook":
            video, data = source_and_timing(args.source, args.reference)
            h = data.get("hook") if args.source.lower().endswith(".json") and data.get("hook") \
                and args.wording is None and args.window == hook_layer.WINDOW else None
            h = h or hook_layer.analyze(video, data, window=args.window, wording=args.wording)
            result = {"video": os.path.basename(video), "hook": h}
            if args.out:
                tpl.save(result, args.out)
            print(json.dumps(result, indent=2) if args.json else hook_layer.summary_text(h))
            if args.out and not args.json:
                print(f"\nwrote {args.out}")
        elif args.cmd == "template":
            if not os.path.isfile(args.video):
                raise CLIError(f"no such file: {args.video}")
            t = rc.make_template(args.video, None, args.beats, args.end_text)
            add_hook(t, args.video, args.window, args.wording)
            tpl.save(t, args.out)
            print(show(t))
            print(f"\nwrote {args.out}")
        elif args.cmd == "add":
            t = load_json(args.template)
            video = args.reference or t.get("reference")
            if not video or not os.path.isfile(video):
                raise CLIError("the template has no reference video: pass --reference <video>")
            add_hook(t, video, args.window, args.wording)
            tpl.save(t, args.template)
            print(show(t))
        elif args.cmd == "wording":
            t = load_json(args.template)
            if not t.get("hook"):
                raise CLIError("no hook section yet: run `reelcopier2.py add` first")
            hook_layer.set_wording(t["hook"], args.text)
            tpl.save(t, args.template)
            print(hook_layer.summary_text(t["hook"]))
        elif args.cmd == "show":
            print(show(load_json(args.template)))
        elif args.cmd == "check":
            video, data = source_and_timing(args.source, args.reference)
            h = data.get("hook") or hook_layer.analyze(video, data, window=args.window,
                                                       wording=args.wording)
            print(f"wrote {hook_check.render(video, h, args.out)}")
        elif args.cmd == "serve":
            serve(args.port, args.open)
        elif args.cmd == "snapshot":
            rc.snapshot(load_json(args.template), args.out)
            print(f"wrote {args.out}")
    except media.FFmpegNotFound as e:
        sys.exit(f"error: {e}. Put ffmpeg and ffprobe in ~/bin or on your PATH.")
    except (CLIError, hook_layer.HookError, tpl.TemplateError) as e:
        sys.exit(f"error: {e}")
    except subprocess.CalledProcessError as e:
        sys.exit(f"error: {os.path.basename(e.cmd[0])} failed: {(e.stderr or '').strip()}")


if __name__ == "__main__":
    main()
