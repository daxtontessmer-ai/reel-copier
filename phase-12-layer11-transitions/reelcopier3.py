#!/usr/bin/env python3
"""Reel Format Copier, Layer 3: loop point.

Usage:
  python3 reelcopier3.py loop <video | template.json | cuts.json> [--reference video]
                              [--assume loop|no-loop] [--json] [-o loop.json]
  python3 reelcopier3.py template <video> -o tpl.json [--beats] [--end-text T] [--assume ...]
                              Layer 1b template + `hook` (Layer 2) + `loop` sections
  python3 reelcopier3.py add tpl.json [--reference video] [--assume ...]   add/refresh `loop`
  python3 reelcopier3.py assume tpl.json loop|no-loop|auto                  override the verdict
  python3 reelcopier3.py show tpl.json                                      slots + hook + loop
  python3 reelcopier3.py render tpl.json -o out.mp4 [--mode auto|overlay|bridge|end|off]
                              [--blend 0.5] [--result out.json] [end card options, --beat-guide]
  python3 reelcopier3.py seam <video.mp4> [--json]          how smooth is this video's wrap?
  python3 reelcopier3.py check <reference.mp4> <render.mp4> -o check.mp4   side-by-side seam video
  python3 reelcopier3.py serve [--port 8768] [--open]       local page (127.0.0.1 only)
  python3 reelcopier3.py snapshot tpl.json out.html         self-contained page

Fill slots exactly as in Layer 1b: `python3 reelcopier1b.py fill tpl.json 1 clip.mov --in 1.0`.

Stdlib only; needs ffmpeg + ffprobe. Layer 1 (../phase-01-layer1-cuts) runs read-only as a
subprocess; Layer 1b and Layer 2 are verbatim copies in this folder. No network calls.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.parse

os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
sys.dont_write_bytecode = True

import reelcopier1b as rc  # noqa: E402  (vendored Layer 1b, unchanged)
import reelcopier2 as l2  # noqa: E402  (vendored Layer 2, unchanged)
from layers import loop as loop_layer  # noqa: E402
from layers import loop_check  # noqa: E402
from layers import loop_render  # noqa: E402
from layers import media  # noqa: E402
from layers import template as tpl  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))


class CLIError(Exception):
    pass


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def add_loop(t, video, assume=None):
    old = (t.get("loop") or {}).get("override")
    t["loop"] = loop_layer.analyze(video, t, assume=assume if assume is not None else old)
    return t


def assume_arg(value):
    return None if value in (None, "auto") else value


def show(t):
    out = [l2.show(t)] if ("template" in t or t.get("hook")) else []
    out.append("")
    out.append(loop_layer.summary_text(t["loop"]) if t.get("loop")
               else "no loop section yet: run `reelcopier3.py add`")
    return "\n".join(out).strip("\n")


def render_text(info):
    lines = [f"wrote {info['path']}  ({info['frames']} frames, {info['duration']:.2f} s, mode {info['mode']})",
             f"  {info['description']}"]
    if info.get("blend"):
        lines.append(f"  dissolve: last {info['blend']:.2f} s into {info.get('lead_in')}")
    if info.get("overlay"):
        lines.append(f"  brand overlay from {info['overlay']['start']:.2f} s")
    s = info.get("seam")
    if s:
        lines.append(f"  loop seam: {s['diff']:.1f} = {s['ratio']:.2f}x an ordinary step -> "
                     f"{'SMOOTH' if s['smooth'] else 'NOT smooth (visible jump at the wrap)'}")
    b = info.get("seam_without_loop_pass")
    if b:
        lines.append(f"  (without the loop pass it would be {b['ratio']:.2f}x)")
    for w in info.get("warnings", []):
        lines.append("  warning: " + w)
    if info.get("cover"):
        lines.append(f"cover {info['cover']}")
    return "\n".join(lines)


# ---------------------------------------------------------------- web server (extends Layer 2)

def template_cached(video):
    """Layer 2's template (1b + hook, cached there) plus the loop section (cached here)."""
    t = l2.template_cached(video)
    st = os.stat(video)
    key = hashlib.sha1(f"{os.path.abspath(video)}|{st.st_size}|{st.st_mtime_ns}|loop"
                       f"{loop_layer.VERSION}".encode()).hexdigest()[:16]
    cache_file = os.path.join(rc.CACHE, key + ".loop.json")
    if os.path.exists(cache_file):
        t["loop"] = load_json(cache_file)
    else:
        try:
            t["loop"] = loop_layer.analyze(video, t)
        except Exception as e:  # a broken later layer must never break the earlier ones
            t["loop"] = None
            t["loop_error"] = str(e)
            return t
        os.makedirs(rc.CACHE, exist_ok=True)
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump(t["loop"], f)
    return t


def _template_for(body):
    ref = body.get("reference") or {}
    path = rc.resolve(ref.get("src"), ref.get("name"))
    if not path:
        raise tpl.TemplateError("reference video not found")
    t = template_cached(path)
    if t.get("loop") and "loop_assume" in (body or {}):
        loop_layer.set_override(t["loop"], assume_arg(body.get("loop_assume")))
    return t, ref


def loop_assume_request(body):
    t, _ = _template_for(body)
    if not t.get("loop"):
        raise tpl.TemplateError("no loop analysis for this reel")
    return t["loop"]


def render_request(body):
    """1b's render request, rendered with the loop layer (mode + dissolve from the page)."""
    t, ref = _template_for(body)
    for key, f in (body.get("fills") or {}).items():
        clip = rc.resolve("clip", f.get("name"))
        if not clip:
            raise tpl.TemplateError(f"slot {key}: clip not found")
        tpl.fill(t, int(key), clip, float(f.get("in") or 0.0))
    card = t["template"]["end_card"]
    ec = body.get("end_card") or {}
    card["enabled"] = bool(ec.get("enabled", True))
    for key in ("text", "background", "text_color"):
        if isinstance(ec.get(key), str):
            card[key] = ec[key][:200]
    for key in ("logo", "audio"):
        if ec.get(key):
            p = rc.resolve("brand", ec[key])
            if not p:
                raise tpl.TemplateError(f"end card {key} not found")
            card[key] = p
    lp = body.get("loop") or {}
    mode = lp.get("mode") or "auto"
    blend = max(0.0, min(2.0, float(lp.get("blend", loop_layer.DEFAULT_BLEND))))
    if lp.get("enabled") is False:  # Loop layer switched off on the page: plain 1b render
        mode, blend = "end", 0.0
    stem = rc.safe_filename(os.path.splitext(ref["name"])[0], "reel").replace(" ", "_")
    out = os.path.join(rc.RENDERS, f"{stem}_{time.strftime('%Y%m%d-%H%M%S')}.mp4")
    info = loop_render.render(t, out, mode=mode, blend=blend, beat_guide=bool(body.get("beat_guide")))
    t["loop_render"] = {k: v for k, v in info.items() if k != "path"}
    tpl.save(t, os.path.splitext(out)[0] + ".template.json")
    return {"url": f"/media/render/{urllib.parse.quote(os.path.basename(out))}",
            "cover": f"/media/render/{urllib.parse.quote(os.path.basename(info['cover']))}",
            "path": out, "frames": info["frames"], "duration": info["duration"],
            "warnings": info["warnings"], "mode": info["mode"], "blend": info.get("blend", 0.0),
            "lead_in": info.get("lead_in"), "seam": info.get("seam"),
            "seam_without_loop_pass": info.get("seam_without_loop_pass")}


def save_named_template(body):
    """Layer 2's save (hook wording) plus the loop section with the page's verdict override."""
    name = rc.safe_filename(body.get("name"), "")
    if not name:
        raise tpl.TemplateError("template needs a name")
    t, _ = _template_for(body)
    if t.get("hook") and body.get("hook_wording") is not None:
        l2.hook_layer.set_wording(t["hook"], str(body["hook_wording"])[:300])
    lp = body.get("loop") or {}
    if t.get("loop") and lp.get("mode"):
        t["loop"]["plan"] = loop_layer.plan(t["loop"], lp["mode"],
                                            float(lp.get("blend", loop_layer.DEFAULT_BLEND)))
    t["name"] = name
    out = os.path.join(rc.TEMPLATES, name + ".json")
    tpl.save(t, out)
    return {"path": out}


class Handler(l2.Handler):
    server_version = "ReelCopier3/1"

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/api/loop-assume":
            return super().do_POST()
        if not self._local_only():
            return
        try:
            body = self._read_json()
            with self.work_lock:
                return self._send(200, loop_assume_request(body))
        except (tpl.TemplateError, loop_layer.LoopError, ValueError, KeyError, TypeError) as e:
            return self._send(400, {"error": str(e)})


def install_server_hooks():
    """Layer 2's hooks first, then point the vendored 1b server at this layer's functions."""
    l2.install_server_hooks()
    rc.template_cached = template_cached
    rc.render_request = render_request
    rc.save_named_template = save_named_template
    rc.Handler = Handler


def serve(port, open_browser=False):
    install_server_hooks()
    rc.serve(port, open_browser)


def make_server(port):
    install_server_hooks()
    return rc.make_server(port)


# ---------------------------------------------------------------- CLI

def source_and_timing(source, reference=None):
    try:
        return l2.source_and_timing(source, reference)
    except l2.CLIError as e:
        raise CLIError(str(e))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="reelcopier3.py", description="Reel Format Copier, Layer 3: loop point")
    sub = ap.add_subparsers(dest="cmd", required=True)
    assume_help = "override the detected verdict (your call beats the heuristic)"

    p = sub.add_parser("loop", help="loop-point analysis of a reel")
    p.add_argument("source", help="reference video, or a Layer 1 cuts / template JSON")
    p.add_argument("--reference", help="reference video when SOURCE is a JSON without one")
    p.add_argument("--assume", choices=["loop", "no-loop"], help=assume_help)
    p.add_argument("--json", action="store_true")
    p.add_argument("-o", "--out", help="also write the result JSON here")

    p = sub.add_parser("template", help="Layer 1b template + hook + loop sections from a reference video")
    p.add_argument("video")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--beats", action="store_true", help="add beat markers (Layer 1b)")
    p.add_argument("--end-text", default=tpl.DEFAULT_END_TEXT)
    p.add_argument("--no-hook", action="store_true", help="skip the Layer 2 hook section")
    p.add_argument("--assume", choices=["loop", "no-loop"], help=assume_help)

    p = sub.add_parser("add", help="add or refresh the loop section of a template JSON")
    p.add_argument("template")
    p.add_argument("--reference")
    p.add_argument("--assume", choices=["loop", "no-loop"], help=assume_help)

    p = sub.add_parser("assume", help="override the loop verdict of a template (auto = detected)")
    p.add_argument("template")
    p.add_argument("value", choices=["loop", "no-loop", "auto"])

    p = sub.add_parser("show", help="print slots, hook and loop")
    p.add_argument("template")

    p = sub.add_parser("render", help="render MP4 + cover so it loops like the original")
    p.add_argument("template")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--mode", choices=loop_layer.MODES, default="auto",
                   help="end card handling: auto (overlay if the original loops, else end), overlay, "
                        "bridge, end (plain 1b), off")
    p.add_argument("--blend", type=float, default=loop_layer.DEFAULT_BLEND,
                   help="seconds of dissolve from the end into slot 1 (0 = hard wrap)")
    p.add_argument("--result", help="write the render info (incl. seam check) as JSON here")
    rc.add_end_card_args(p)
    p.add_argument("--beat-guide", action="store_true")
    p.add_argument("--no-labels", action="store_true")
    p.add_argument("--crf", type=int, default=18)
    p.add_argument("--preset", default="medium")

    p = sub.add_parser("seam", help="measure how smoothly a video wraps from its end to its start")
    p.add_argument("video")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("check", help="side-by-side seam video: original | my render")
    p.add_argument("reference")
    p.add_argument("render")
    p.add_argument("-o", "--out", required=True)

    p = sub.add_parser("serve", help="local web page with the loop panel (127.0.0.1 only)")
    p.add_argument("--port", type=int, default=8768)
    p.add_argument("--open", action="store_true")

    p = sub.add_parser("snapshot", help="self-contained static page")
    p.add_argument("template")
    p.add_argument("out")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "loop":
            video, data = source_and_timing(args.source, args.reference)
            lp = data.get("loop") if args.source.lower().endswith(".json") else None
            if lp and args.assume:
                loop_layer.set_override(lp, args.assume)
            lp = lp or loop_layer.analyze(video, data, assume=args.assume)
            result = {"video": os.path.basename(video), "loop": lp}
            if args.out:
                tpl.save(result, args.out)
            print(json.dumps(result, indent=2) if args.json else loop_layer.summary_text(lp))
            if args.out and not args.json:
                print(f"\nwrote {args.out}")
        elif args.cmd == "template":
            if not os.path.isfile(args.video):
                raise CLIError(f"no such file: {args.video}")
            t = rc.make_template(args.video, None, args.beats, args.end_text)
            if not args.no_hook:
                try:
                    l2.add_hook(t, args.video)
                except Exception as e:  # Layer 2 failing must not stop Layer 3
                    t["hook"], t["hook_error"] = None, str(e)
            add_loop(t, args.video, args.assume)
            tpl.save(t, args.out)
            print(show(t))
            print(f"\nwrote {args.out}")
        elif args.cmd == "add":
            t = load_json(args.template)
            video = args.reference or t.get("reference")
            if not video or not os.path.isfile(video):
                raise CLIError("the template has no reference video: pass --reference <video>")
            add_loop(t, video, args.assume)
            tpl.save(t, args.template)
            print(show(t))
        elif args.cmd == "assume":
            t = load_json(args.template)
            if not t.get("loop"):
                raise CLIError("no loop section yet: run `reelcopier3.py add` first")
            loop_layer.set_override(t["loop"], assume_arg(args.value))
            tpl.save(t, args.template)
            print(loop_layer.summary_text(t["loop"]))
        elif args.cmd == "show":
            print(show(load_json(args.template)))
        elif args.cmd == "render":
            t = load_json(args.template)
            rc.apply_end_card(t, args)
            info = loop_render.render(t, args.out, mode=args.mode, blend=args.blend,
                                      labels=not args.no_labels, beat_guide=args.beat_guide,
                                      crf=args.crf, preset=args.preset)
            if args.result:
                tpl.save(info, args.result)
            print(render_text(info))
        elif args.cmd == "seam":
            s = loop_layer.seam_of_video(args.video)
            if args.json:
                print(json.dumps({k: v for k, v in s.items() if not k.endswith("_thumb")}, indent=2))
            else:
                print(f"{os.path.basename(args.video)}: {s['frames']} frames; wrap difference {s['diff']:.1f} = "
                      f"{s['ratio']:.2f}x an ordinary step -> {'SMOOTH' if s['smooth'] else 'NOT smooth'}")
        elif args.cmd == "check":
            for f in (args.reference, args.render):
                if not os.path.isfile(f):
                    raise CLIError(f"no such file: {f}")
            print(f"wrote {loop_check.render(args.reference, args.render, args.out)}")
        elif args.cmd == "serve":
            serve(args.port, args.open)
        elif args.cmd == "snapshot":
            rc.snapshot(load_json(args.template), args.out)
            print(f"wrote {args.out}")
    except media.FFmpegNotFound as e:
        sys.exit(f"error: {e}. Put ffmpeg and ffprobe in ~/bin or on your PATH.")
    except (CLIError, loop_layer.LoopError, l2.hook_layer.HookError, tpl.TemplateError) as e:
        sys.exit(f"error: {e}")
    except subprocess.CalledProcessError as e:
        sys.exit(f"error: {os.path.basename(e.cmd[0])} failed: {(e.stderr or '').strip()}")


if __name__ == "__main__":
    main()
