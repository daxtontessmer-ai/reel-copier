#!/usr/bin/env python3
"""Reel Format Copier, Layer 9: zoom and motion (punch-ins, slow zooms, pans and shake).

  python3 reelcopier9.py zoom <video | template.json> [--json] [-o zoom.json]
                              find the zooms and camera moves in each slot of a reel
  python3 reelcopier9.py template <video> -o tpl.json [Layer 8 template options]   + `zoom`
  python3 reelcopier9.py add tpl.json [--reference video]     add/refresh `zoom`
  python3 reelcopier9.py zoom-set tpl.json M [--copy | --skip] [--scale S] [--dx DX] [--dy DY]
                              [--amplitude A] [--start S] [--end S] [--easing E]
  python3 reelcopier9.py zoom-add tpl.json --slot K --type T [--scale ... as zoom-set]
  python3 reelcopier9.py zoom-remove tpl.json M
  python3 reelcopier9.py zoom-off tpl.json | zoom-on tpl.json   turn the layer off/on for this template
  python3 reelcopier9.py render tpl.json -o out.mp4 [--no-zoom] [Layer 8 render options]
                              each filled slot gets the original's moves (copied ones only)
  python3 reelcopier9.py show tpl.json
  python3 reelcopier9.py serve [--port 8774] [--open]         local page (127.0.0.1 only)
  python3 reelcopier9.py snapshot tpl.json out.html [--render out.mp4]
  (sfx, cover, voice, text, fill, types, carousel ...: as in reelcopier8.py)

Scale: x1.20 = the picture ends 20 % bigger (zoom in); below 1 = zoom out. dx/dy: how far the
camera travels, in frame widths/heights (dx > 0 = pan right, dy > 0 = tilt down). Shake amplitude:
RMS offset in frame widths (0.02 = 2 %).

Stdlib only; needs ffmpeg + ffprobe. Layers 1b-8 are verbatim copies in this folder.
"""

import argparse
import copy
import hashlib
import json
import os
import sys
import threading

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import reelcopier1b as rc  # noqa: E402  (vendored Layer 1b, unchanged)
import reelcopier4 as l4  # noqa: E402  (vendored Layer 4, unchanged)
import reelcopier8 as l8  # noqa: E402  (vendored Layer 8, unchanged)
from layers import media  # noqa: E402
from layers import render as render_1b  # noqa: E402
from layers import template as tpl  # noqa: E402
from layers import zoom  # noqa: E402

DEFAULT_PORT = 8774
OWN = {"zoom", "template", "add", "zoom-set", "zoom-add", "zoom-remove", "zoom-off", "zoom-on",
       "render", "show", "serve", "snapshot"}


class CLIError(Exception):
    pass


def add_zoom(t, video):
    try:
        t["zoom"] = zoom.analyze(video, t)
        t.pop("zoom_error", None)
    except Exception as e:  # a broken later layer must never break the earlier ones
        t["zoom"], t["zoom_error"] = None, str(e)
    return t


def section(t):
    if not t.get("zoom"):
        raise CLIError("no zoom section yet: run `reelcopier9.py add` first")
    return t["zoom"]


def show(t):
    out = [l8.show(t), ""]
    sec = t.get("zoom")
    if sec:
        out.append(zoom.summary_text(sec))
        out += ["  " + w["message"] for w in zoom.check(sec, t)]
    else:
        out.append("no zoom section yet: run `reelcopier9.py add`"
                   + (f" (last error: {t['zoom_error']})" if t.get("zoom_error") else ""))
    return "\n".join(out)


# ---------------------------------------------------------------- the render hook

_state = threading.local()
_orig_build_command = render_1b.build_command


def _zoomed_build_command(template, out_path, tmp, **kw):
    """Layer 1b's slot render, with every filled slot's copied moves applied first (zoompan)."""
    sec = template.get("zoom") or getattr(_state, "section", None)   # (the page's edited copy)
    if getattr(_state, "off", False) or not sec or not sec.get("enabled", True):
        return _orig_build_command(template, out_path, tmp, **kw)
    t, warnings, done = zoom.prerender(template, sec, tmp)
    _state.placed = getattr(_state, "placed", []) + done
    args, w = _orig_build_command(t, out_path, tmp, **kw)
    return args, warnings + w


def install_render_hook():
    render_1b.build_command = _zoomed_build_command


class _Rendering:
    """Collect what the hook did during one render (and switch it off for --no-zoom)."""

    def __init__(self, enabled=True, section=None):
        self.enabled, self.section = enabled, section

    def __enter__(self):
        install_render_hook()
        _state.placed, _state.off, _state.section = [], not self.enabled, self.section
        return self

    def __exit__(self, *exc):
        self.placed = list(getattr(_state, "placed", []))
        _state.placed, _state.off, _state.section = [], False, None
        # a loop render may render the base twice (check pass): keep each slot once
        seen, uniq = set(), []
        for p in self.placed:
            if p["slot"] not in seen:
                seen.add(p["slot"])
                uniq.append(p)
        self.placed = uniq
        return False


# ---------------------------------------------------------------- web server (extends Layer 8)

_override = threading.local()


def template_cached(video):
    """Layer 8's template (cached there) plus `zoom` (cached here; or the page's edited copy)."""
    t = l8.template_cached(video)
    st = os.stat(video)
    key = hashlib.sha1(f"{os.path.abspath(video)}|{st.st_size}|{st.st_mtime_ns}|zoom{zoom.VERSION}".encode()).hexdigest()[:16]
    cache_file = os.path.join(rc.CACHE, key + ".zoom.json")
    if os.path.exists(cache_file):
        t["zoom"] = l4.load_json(cache_file)
    else:
        add_zoom(t, video)
        if t.get("zoom") is not None:
            os.makedirs(rc.CACHE, exist_ok=True)
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(t["zoom"], f)
    pending = getattr(_override, "section", "unset")
    if pending != "unset":
        t["zoom"] = copy.deepcopy(pending)
    return t


def _page_section(body):
    """The reference's zoom section with the page's edits (None if the layer is off)."""
    path, _ = l4._reference(body)
    t = template_cached(path)
    sec = copy.deepcopy(t.get("zoom"))
    opts = body.get("zoom") or {}
    if not sec or opts.get("enabled") is False:
        return None, t
    if opts.get("moves") is not None:
        if not isinstance(opts["moves"], list):
            raise ValueError("zoom moves must be a list")
        zoom.set_moves(sec, opts["moves"], t)
    return sec, t


def render_request(body):
    """Layer 8's render (slots, loop, end card, text, voiceover, cover, sfx) with the zooms applied."""
    sec, _ = _page_section(body)          # validate before spending time on the render
    _override.section = sec
    try:
        with _Rendering(enabled=sec is not None, section=sec) as r:
            out = l8.render_request(body)
    finally:
        _override.section = "unset"
    out["zoom_placed"] = r.placed
    out["zoom_warnings"] = zoom.check(sec) if sec else []
    side = os.path.splitext(out["path"])[0] + ".template.json"
    if os.path.isfile(side):
        saved = l4.load_json(side)
        saved["zoom"] = sec
        tpl.save(saved, side)
    return out


def save_named_template(body):
    res = l8.save_named_template(body)
    sec, _ = _page_section(body)
    saved = l4.load_json(res["path"])
    saved["zoom"] = sec
    tpl.save(saved, res["path"])
    return res


def install_server_hooks():
    l8.install_server_hooks()
    install_render_hook()
    rc.template_cached = template_cached
    rc.render_request = render_request
    rc.save_named_template = save_named_template
    base = rc.Handler

    class Handler(base):
        server_version = "ReelCopier9/1"

    rc.Handler = Handler   # (a bad zoom edit is a ValueError: Layer 1b's /api/render answers 400)


def serve(port, open_browser=False):
    install_server_hooks()
    rc.serve(port, open_browser)


def make_server(port):
    install_server_hooks()
    return rc.make_server(port)


# ---------------------------------------------------------------- CLI

def _move_args(p):
    p.add_argument("--scale", type=float, help="zoom: x1.2 = 20 %% in, 0.8 = out")
    p.add_argument("--dx", type=float, help="pan: frame widths, + = right")
    p.add_argument("--dy", type=float, help="tilt: frame heights, + = down")
    p.add_argument("--amplitude", type=float, help="shake: RMS in frame widths")
    p.add_argument("--start", type=float, help="s (on the reel's timeline)")
    p.add_argument("--end", type=float)
    p.add_argument("--easing", choices=zoom.EASINGS)


def _apply_move_args(m, args):
    for k in ("scale", "dx", "dy", "amplitude", "start", "end", "easing"):
        v = getattr(args, k, None)
        if v is not None:
            m[k] = v
    return m


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in OWN and argv[0] not in ("-h", "--help"):
        return l8.main(argv)   # Layer 8 (and earlier) commands, unchanged
    ap = argparse.ArgumentParser(prog="reelcopier9.py", description="Reel Format Copier, Layer 9: zoom and motion")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("zoom", help="find the zooms and camera moves in a reel")
    p.add_argument("source", help="reference video, or a template JSON with a reference")
    p.add_argument("--json", action="store_true")
    p.add_argument("-o", "--out")

    p = sub.add_parser("template", help="Layer 8 template + zoom section")
    p.add_argument("video")
    p.add_argument("-o", "--out", required=True)

    p = sub.add_parser("add", help="add or refresh the zoom section")
    p.add_argument("template")
    p.add_argument("--reference")

    p = sub.add_parser("zoom-set", help="change a move: copy or skip it, its amount, timing or easing")
    p.add_argument("template")
    p.add_argument("move", type=int)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--copy", action="store_true", help="copy it into the render")
    g.add_argument("--skip", action="store_true", help="leave it out of the render")
    _move_args(p)

    p = sub.add_parser("zoom-add", help="add a move the detector missed (or one of your own)")
    p.add_argument("template")
    p.add_argument("--slot", type=int, required=True)
    p.add_argument("--type", choices=zoom.TYPES, required=True)
    p.add_argument("--at-cut", action="store_true", help="punch in/out at the slot's first frame")
    _move_args(p)

    p = sub.add_parser("zoom-remove")
    p.add_argument("template")
    p.add_argument("move", type=int)

    for name in ("zoom-off", "zoom-on"):
        p = sub.add_parser(name)
        p.add_argument("template")

    p = sub.add_parser("render", help="Layer 8 render with the zooms applied to your clips")
    p.add_argument("template")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--no-zoom", action="store_true", help="render the clips without the moves")
    p.add_argument("--result", help="write the render info as JSON here")

    p = sub.add_parser("show")
    p.add_argument("template")

    p = sub.add_parser("serve", help="local web page (127.0.0.1 only)")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--open", action="store_true")

    p = sub.add_parser("snapshot", help="self-contained static page")
    p.add_argument("template")
    p.add_argument("out")
    p.add_argument("--render", help="a render whose cover suggestions the page shows")

    args, rest = ap.parse_known_args(argv)
    if rest and args.cmd not in ("template", "render"):
        ap.error("unrecognized arguments: " + " ".join(rest))
    try:
        if args.cmd == "zoom":
            if args.source.endswith(".json"):
                t = l4.load_json(args.source)
                video = t.get("reference")
            else:
                video = args.source
                if not os.path.isfile(video):
                    raise CLIError(f"no such video: {video}")
                t = tpl.build(tpl.cuts_from_video(video), fps=str(media.probe(video)["fps"]))
            if not video or not os.path.isfile(video):
                raise CLIError(f"no such video: {video}")
            sec = zoom.analyze(video, t)
            result = {"video": os.path.basename(video), "zoom": sec}
            if args.out:
                tpl.save(result, args.out)
            print(json.dumps(result, indent=2) if args.json else zoom.summary_text(sec))
        elif args.cmd == "template":
            l8.main(["template", args.video, "-o", args.out, *rest])
            t = l4.load_json(args.out)
            add_zoom(t, args.video)
            tpl.save(t, args.out)
            print(zoom.summary_text(t["zoom"]) if t.get("zoom") else f"zoom failed: {t.get('zoom_error')}")
            print(f"wrote {args.out}")
        elif args.cmd == "add":
            t = l4.load_json(args.template)
            video = args.reference or t.get("reference")
            if not video or not os.path.isfile(video):
                raise CLIError("the template has no reference video: pass --reference <video>")
            add_zoom(t, video)
            if t.get("zoom") is None:
                raise CLIError(f"zoom failed: {t.get('zoom_error')}")
            tpl.save(t, args.template)
            print(zoom.summary_text(t["zoom"]))
        elif args.cmd in ("zoom-set", "zoom-add", "zoom-remove", "zoom-off", "zoom-on"):
            t = l4.load_json(args.template)
            sec = section(t)
            moves = copy.deepcopy(sec["moves"])
            if args.cmd == "zoom-set":
                m = next((x for x in moves if x["id"] == args.move), None)
                if m is None:
                    raise CLIError(f"no move M{args.move}")
                _apply_move_args(m, args)
                if args.copy or args.skip:
                    m["apply"] = bool(args.copy)
                if any(getattr(args, k) is not None for k in ("scale", "dx", "dy", "amplitude", "start", "end", "easing")):
                    m["source"] = "edited"
                zoom.set_moves(sec, moves, t)
            elif args.cmd == "zoom-add":
                s = zoom._slot(t, args.slot)
                m = {"type": args.type, "slot": args.slot, "start": s["start"], "end": s["end"],
                     "source": "added", "apply": True, "at_cut": args.at_cut}
                _apply_move_args(m, args)
                moves.append(m)
                zoom.set_moves(sec, moves, t)
                print(f"added M{max(x['id'] for x in sec['moves'])}")
            elif args.cmd == "zoom-remove":
                if not any(x["id"] == args.move for x in moves):
                    raise CLIError(f"no move M{args.move}")
                zoom.set_moves(sec, [x for x in moves if x["id"] != args.move], t)
            else:
                sec["enabled"] = args.cmd == "zoom-on"
            tpl.save(t, args.template)
            print(zoom.summary_text(sec))
            for w in zoom.check(sec, t):
                print("  " + w["message"])
        elif args.cmd == "render":
            t = l4.load_json(args.template)
            result = args.result or os.path.splitext(args.out)[0] + "_result.json"
            on = not args.no_zoom and bool(t.get("zoom")) and t["zoom"].get("enabled", True)
            with _Rendering(enabled=on) as r:
                l8.main(["render", args.template, "-o", args.out, "--result", result, *rest])
            info = l4.load_json(result)
            info["zoom_placed"] = r.placed
            info["zoom_warnings"] = zoom.check(t["zoom"], t) if on else []
            info["zoom_layer"] = copy.deepcopy(t["zoom"]) if on else None
            tpl.save(info, result)
            print(f"zoom: moves applied to {len(r.placed)} slot(s)"
                  + "".join(f"\n  slot {p['slot']}: M{', M'.join(map(str, p['moves']))} (up to x{p['max_zoom']})"
                            for p in r.placed))
            for w in info["zoom_warnings"]:
                print("  " + w["message"])
        elif args.cmd == "show":
            print(show(l4.load_json(args.template)))
        elif args.cmd == "serve":
            serve(args.port, args.open)
        elif args.cmd == "snapshot":
            l8.main(["snapshot", args.template, args.out] + (["--render", args.render] if args.render else []))
        return 0
    except media.FFmpegNotFound as e:
        sys.exit(f"error: {e}. Put ffmpeg and ffprobe in ~/bin or on your PATH.")
    except (CLIError, zoom.ZoomError, tpl.TemplateError, ValueError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
