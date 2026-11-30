#!/usr/bin/env python3
"""Reel Format Copier, Layer 12: colour grade and overlays (brightness, contrast, colour tone, grain,
light leaks, vignette).

  python3 reelcopier12.py color <video | template.json> [--json] [-o color.json]
                              measure the look of every slot of a reel, and its overlays
  python3 reelcopier12.py template <video> -o tpl.json [Layer 11 template options]
                              Layers 1b-11 + `color`
  python3 reelcopier12.py add tpl.json [--reference video]       add/refresh `color`
  python3 reelcopier12.py color-set tpl.json [--mode slot|reel] [--strength 0..1] [--grade | --no-grade]
                              [--vignette AMOUNT | --no-vignette] [--grain SIGMA | --no-grain]
                              [--leaks | --no-leaks] [--skip-slot K ...] [--copy-slot K ...]
  python3 reelcopier12.py color-off tpl.json | color-on tpl.json
  python3 reelcopier12.py render tpl.json -o out.mp4 [--no-color] [Layer 11 render options]
  python3 reelcopier12.py compare tpl.json render.mp4 [--json]   the render's look vs the reference, slot by slot
  python3 reelcopier12.py show tpl.json
  python3 reelcopier12.py serve [--port 8777] [--open]           local page (127.0.0.1 only)
  python3 reelcopier12.py snapshot tpl.json out.html [--render out.mp4]
  (transitions, layouts, zoom, sfx, cover, voice, text, fill, types, carousel ...: as in reelcopier11.py)

The grade is per slot and keeps every slot's frame count, so the song still lines up.
Stdlib only; needs ffmpeg + ffprobe. Layers 1b-11 are verbatim copies in this folder.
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
import reelcopier11 as l11  # noqa: E402  (vendored Layer 11, unchanged)
from layers import color  # noqa: E402
from layers import media  # noqa: E402
from layers import template as tpl  # noqa: E402

DEFAULT_PORT = 8777
OWN = {"color", "template", "add", "color-set", "color-off", "color-on", "render", "compare", "show",
       "serve", "snapshot"}


class CLIError(Exception):
    pass


# ---------------------------------------------------------------- template building

def add_color(t, video):
    try:
        t["color"] = color.analyze(video, t)
        t.pop("color_error", None)
    except Exception as e:  # a broken later layer must never break the earlier ones
        t["color"], t["color_error"] = None, str(e)
    return t


def section(t):
    if not t.get("color"):
        raise CLIError("no color section yet: run `reelcopier12.py add` first")
    return t["color"]


def show(t):
    out = [l11.show(t), ""]
    sec = t.get("color")
    if sec:
        out.append(color.summary_text(sec))
        out += ["  " + w["message"] for w in color.check(sec, t)]
    else:
        out.append("no color section yet: run `reelcopier12.py add`"
                   + (f" (last error: {t['color_error']})" if t.get("color_error") else ""))
    return "\n".join(out)


# ---------------------------------------------------------------- the render hook

_state = threading.local()
_base_build_command = l11._real_build_command       # Layer 1b's own slot render


def _color_build_command(template, out_path, tmp, **kw):
    """Layer 1b's slot render with every slot graded and overlaid.

    Installed *under* Layer 11's transitions (and so under Layers 10 and 9): the slots are zoomed and
    laid out, then graded, then joined with their transitions."""
    sec = template.get("color") or getattr(_state, "section", None)
    if getattr(_state, "off", False) or not sec or not sec.get("enabled", True):
        return _base_build_command(template, out_path, tmp, **kw)
    args, warnings, p = color.build_command(_base_build_command, template, out_path, tmp, sec, **kw)
    _state.placed = getattr(_state, "placed", []) + color.placed(p)
    _state.warnings = getattr(_state, "warnings", []) + [w for w in warnings if "colour match" in w]
    return args, warnings


def install_render_hook():
    l11._real_build_command = _color_build_command
    l11.install_render_hook()


class _Rendering:
    def __init__(self, enabled=True, section=None):
        self.enabled, self.section = enabled, section

    def __enter__(self):
        install_render_hook()
        _state.placed, _state.warnings, _state.off, _state.section = [], [], not self.enabled, self.section
        return self

    def __exit__(self, *exc):
        placed = list(getattr(_state, "placed", []))
        self.warnings = list(dict.fromkeys(getattr(_state, "warnings", [])))
        _state.placed, _state.warnings, _state.off, _state.section = [], [], False, None
        seen, self.placed = set(), []
        for p in placed:          # a loop render may render the base twice: keep each slot once
            if p["slot"] not in seen:
                seen.add(p["slot"])
                self.placed.append(p)
        return False


# ---------------------------------------------------------------- web server (extends Layer 11)

_override = threading.local()


def template_cached(video):
    """Layer 11's template (cached there) plus `color` (cached here; or the page's edited copy)."""
    t = l11.template_cached(video)
    st = os.stat(video)
    slots = ",".join(str(s["frames"]) for s in t["template"]["slots"])
    key = hashlib.sha1(f"{os.path.abspath(video)}|{st.st_size}|{st.st_mtime_ns}|{slots}|color{color.VERSION}"
                       .encode()).hexdigest()[:16]
    cache_file = os.path.join(rc.CACHE, key + ".color.json")
    if os.path.exists(cache_file):
        t["color"] = l4.load_json(cache_file)
    else:
        add_color(t, video)
        if t.get("color") is not None:
            os.makedirs(rc.CACHE, exist_ok=True)
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(t["color"], f)
    pending = getattr(_override, "section", "unset")
    if pending != "unset":
        t["color"] = copy.deepcopy(pending)
    return t


def _page_section(body):
    """The reference's color section with the page's edits (None if the layer is off)."""
    path, _ = l4._reference(body)
    t = template_cached(path)
    sec = copy.deepcopy(t.get("color"))
    opts = body.get("color") or {}
    if not isinstance(opts, dict):
        raise ValueError("color must be an object")
    if not sec or opts.get("enabled") is False:
        return None, t
    color.set_options(sec, {k: v for k, v in opts.items() if k != "enabled"})
    return sec, t


def render_request(body):
    """Layer 11's render (transitions, layouts, zoom, sfx, cover, voice, text, loop, end card) with the grade."""
    sec, _ = _page_section(body)          # validate before spending time on the render
    _override.section = sec
    try:
        with _Rendering(enabled=sec is not None, section=sec) as r:
            out = l11.render_request(body)
    finally:
        _override.section = "unset"
    out["color_placed"] = r.placed
    out["color_warnings"] = [{"message": w} for w in r.warnings] + (color.check(sec) if sec else [])
    side = os.path.splitext(out["path"])[0] + ".template.json"
    if os.path.isfile(side):
        saved = l4.load_json(side)
        saved["color"] = sec
        tpl.save(saved, side)
    return out


def save_named_template(body):
    res = l11.save_named_template(body)
    sec, _ = _page_section(body)
    saved = l4.load_json(res["path"])
    saved["color"] = sec
    tpl.save(saved, res["path"])
    return res


def install_server_hooks():
    l11.install_server_hooks()
    install_render_hook()
    rc.template_cached = template_cached
    rc.render_request = render_request
    rc.save_named_template = save_named_template
    base = rc.Handler

    class Handler(base):
        server_version = "ReelCopier12/1"

    rc.Handler = Handler   # (a bad colour edit is a ValueError: Layer 1b's /api/render answers 400)


def serve(port, open_browser=False):
    install_server_hooks()
    rc.serve(port, open_browser)


def make_server(port):
    install_server_hooks()
    return rc.make_server(port)


# ---------------------------------------------------------------- CLI

def compare_text(rows):
    out = ["slot  render look                                   reference look                               distance"]
    for r in rows:
        a, b = r["render"], r["reference"]
        out.append(f"{r['slot']:>4}  {a['average_color']} br {a['brightness']:5.1f} ct {a['contrast']:5.1f} "
                   f"sat {a['saturation']:5.1f} wm {a['warmth']:+5.1f}   {b['average_color']} br {b['brightness']:5.1f} "
                   f"ct {b['contrast']:5.1f} sat {b['saturation']:5.1f} wm {b['warmth']:+5.1f}   "
                   f"{color.look_distance(a, b):6.1f}")
    return "\n".join(out)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in OWN and argv[0] not in ("-h", "--help"):
        return l11.main(argv)   # Layer 11 (and earlier) commands, unchanged
    ap = argparse.ArgumentParser(prog="reelcopier12.py", description="Reel Format Copier, Layer 12: colour grade and overlays")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("color", help="measure the look of every slot and the overlays")
    p.add_argument("source", help="reference video, or a template JSON with a reference")
    p.add_argument("--json", action="store_true")
    p.add_argument("-o", "--out")

    p = sub.add_parser("template", help="Layer 11 template + color section")
    p.add_argument("video")
    p.add_argument("-o", "--out", required=True)

    p = sub.add_parser("add", help="add or refresh the color section")
    p.add_argument("template")
    p.add_argument("--reference")

    p = sub.add_parser("color-set", help="change the grade / overlays")
    p.add_argument("template")
    p.add_argument("--mode", choices=color.MODES, help="match each slot's look, or the whole reel's look")
    p.add_argument("--strength", type=float, help="0 = keep my clips' colour, 1 = full match")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--grade", action="store_true", dest="grade_on")
    g.add_argument("--no-grade", action="store_true")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--vignette", type=float, metavar="AMOUNT", help="corner darkening 0..0.8 (turns it on)")
    g.add_argument("--no-vignette", action="store_true")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--grain", type=float, metavar="SIGMA", help="grain in 8-bit levels 0..20 (turns it on)")
    g.add_argument("--no-grain", action="store_true")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--leaks", action="store_true")
    g.add_argument("--no-leaks", action="store_true")
    p.add_argument("--skip-slot", type=int, action="append", default=[], help="leave slot K's colour alone")
    p.add_argument("--copy-slot", type=int, action="append", default=[], help="grade slot K again")

    for name in ("color-off", "color-on"):
        p = sub.add_parser(name)
        p.add_argument("template")

    p = sub.add_parser("render", help="Layer 11 render with the colour grade and overlays")
    p.add_argument("template")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--no-color", action="store_true", help="keep my clips' own colour, no overlays")
    p.add_argument("--result", help="write the render info as JSON here")

    p = sub.add_parser("compare", help="measure a render and compare its look with the reference, slot by slot")
    p.add_argument("template")
    p.add_argument("video")
    p.add_argument("--json", action="store_true")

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
        if args.cmd == "color":
            if args.source.endswith(".json"):
                t = l4.load_json(args.source)
                video = t.get("reference")
            else:
                video = args.source
                t = None
            if not video or not os.path.isfile(video):
                raise CLIError(f"no such video: {video}")
            if t is None:
                sc = l11.scan_cached(video)       # Layer 1's cuts with Layer 11's fixes, like `template`
                t = tpl.build(l11.tr.cuts_json(sc), fps=str(media.probe(video)["fps"]))
                t["transitions"] = l11.tr.analyze(video, t, sc)
            sec = color.analyze(video, t)
            result = {"video": os.path.basename(video), "color": sec}
            if args.out:
                tpl.save(result, args.out)
            print(json.dumps(result, indent=2) if args.json else color.summary_text(sec))
        elif args.cmd == "template":
            if not os.path.isfile(args.video):
                raise CLIError(f"no such video: {args.video}")
            l11.main(["template", args.video, "-o", args.out, *rest])
            t = l4.load_json(args.out)
            add_color(t, args.video)
            tpl.save(t, args.out)
            print(color.summary_text(t["color"]) if t.get("color") else f"color failed: {t.get('color_error')}")
            print(f"wrote {args.out}")
        elif args.cmd == "add":
            t = l4.load_json(args.template)
            video = args.reference or t.get("reference")
            if not video or not os.path.isfile(video):
                raise CLIError("the template has no reference video: pass --reference <video>")
            add_color(t, video)
            if t.get("color") is None:
                raise CLIError(f"color failed: {t.get('color_error')}")
            tpl.save(t, args.template)
            print(color.summary_text(t["color"]))
        elif args.cmd in ("color-set", "color-off", "color-on"):
            t = l4.load_json(args.template)
            sec = section(t)
            if args.cmd == "color-set":
                o = {}
                if args.mode:
                    o["mode"] = args.mode
                if args.strength is not None:
                    o["strength"] = args.strength
                if args.grade_on or args.no_grade:
                    o["grade"] = bool(args.grade_on)
                if args.vignette is not None:
                    o["vignette"] = {"apply": True, "amount": args.vignette}
                elif args.no_vignette:
                    o["vignette"] = {"apply": False}
                if args.grain is not None:
                    o["grain"] = {"apply": True, "amount": args.grain}
                elif args.no_grain:
                    o["grain"] = {"apply": False}
                if args.leaks or args.no_leaks:
                    o["light_leaks"] = {"apply": bool(args.leaks)}
                o["slots"] = ([{"index": k, "apply": False} for k in args.skip_slot]
                              + [{"index": k, "apply": True} for k in args.copy_slot])
                color.set_options(sec, o)
            else:
                sec["enabled"] = args.cmd == "color-on"
            tpl.save(t, args.template)
            print(color.summary_text(sec))
            for w in color.check(sec, t):
                print("  " + w["message"])
        elif args.cmd == "render":
            t = l4.load_json(args.template)
            result = args.result or os.path.splitext(args.out)[0] + "_result.json"
            on = not args.no_color and bool(t.get("color")) and t["color"].get("enabled", True)
            with _Rendering(enabled=on) as r:
                l11.main(["render", args.template, "-o", args.out, "--result", result, *rest])
            info = l4.load_json(result)
            info["color_placed"] = r.placed
            info["color_warnings"] = ([{"message": w} for w in r.warnings] + color.check(t["color"], t)) if on else []
            info["color_layer"] = copy.deepcopy(t["color"]) if on else None
            tpl.save(info, result)
            print(f"color: {len(r.placed)} slot(s) graded/overlaid"
                  + "".join(f"\n  slot {p['slot']}: " + ", ".join(
                      x for x in (("grade" if p["grade"] else ""),
                                  (f"vignette {p['vignette_angle']}" if p["vignette_angle"] else ""),
                                  (f"grain {p['grain_alls']}" if p["grain_alls"] else ""),
                                  (f"leak {p['leaks']}" if p["leaks"] else "")) if x) for p in r.placed))
            for w in info["color_warnings"]:
                print("  " + w["message"])
        elif args.cmd == "compare":
            t = l4.load_json(args.template)
            rows = color.compare(section(t), args.video, t)
            print(json.dumps(rows, indent=2) if args.json else compare_text(rows))
        elif args.cmd == "show":
            print(show(l4.load_json(args.template)))
        elif args.cmd == "serve":
            serve(args.port, args.open)
        elif args.cmd == "snapshot":
            l11.main(["snapshot", args.template, args.out] + (["--render", args.render] if args.render else []))
        return 0
    except media.FFmpegNotFound as e:
        sys.exit(f"error: {e}. Put ffmpeg and ffprobe in ~/bin or on your PATH.")
    except (CLIError, color.ColorError, tpl.TemplateError, ValueError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
