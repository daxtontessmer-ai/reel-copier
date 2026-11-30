#!/usr/bin/env python3
"""Reel Format Copier, Layer 10: layouts (a clip over a clip, split screens and picture-in-picture).

  python3 reelcopier10.py layouts <video | template.json> [--json] [-o layouts.json]
                              find the layout of each slot of a reel
  python3 reelcopier10.py template <video> -o tpl.json [Layer 9 template options]    + `layout`
  python3 reelcopier10.py add tpl.json [--reference video]       add/refresh `layout`
  python3 reelcopier10.py layout-set tpl.json K --type full|split|pip|clip_over_clip
                              [--panels N] [--orientation stacked|side_by_side|grid] [--border F]
                              [--rect x,y,w,h] [--background clip|blur|color] [--color #rrggbb]
                              [--copy | --skip]                  change (or copy/skip) a slot's layout
  python3 reelcopier10.py layout-fill tpl.json K P clip.mp4 [--in S]   my clip for panel P (P >= 2;
                              panel 1 is the slot's own fill: `fill tpl.json K clip`)
  python3 reelcopier10.py layout-clear tpl.json K P
  python3 reelcopier10.py layout-off tpl.json | layout-on tpl.json
  python3 reelcopier10.py render tpl.json -o out.mp4 [--no-layout] [Layer 9 render options]
  python3 reelcopier10.py show tpl.json
  python3 reelcopier10.py serve [--port 8775] [--open]           local page (127.0.0.1 only)
  python3 reelcopier10.py snapshot tpl.json out.html [--render out.mp4]
  (zoom, sfx, cover, voice, text, fill, types, carousel ...: as in reelcopier9.py)

Rects are [x, y, w, h] as fractions of the frame (0,0 = top left). Panel 1 is always the slot's own
fill: the full-screen clip under a picture-in-picture, the featured clip of a clip over a clip, the
top (or left) panel of a split.

Stdlib only; needs ffmpeg + ffprobe. Layers 1b-9 are verbatim copies in this folder.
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
import reelcopier9 as l9  # noqa: E402  (vendored Layer 9, unchanged)
from layers import layout  # noqa: E402
from layers import media  # noqa: E402
from layers import template as tpl  # noqa: E402

DEFAULT_PORT = 8775
OWN = {"layouts", "template", "add", "layout-set", "layout-fill", "layout-clear", "layout-off", "layout-on",
       "render", "show", "serve", "snapshot"}


class CLIError(Exception):
    pass


def add_layout(t, video):
    try:
        t["layout"] = layout.analyze(video, t)
        t.pop("layout_error", None)
    except Exception as e:  # a broken later layer must never break the earlier ones
        t["layout"], t["layout_error"] = None, str(e)
    return t


def section(t):
    if not t.get("layout"):
        raise CLIError("no layout section yet: run `reelcopier10.py add` first")
    return t["layout"]


def show(t):
    out = [l9.show(t), ""]
    sec = t.get("layout")
    if sec:
        out.append(layout.summary_text(sec))
        out += ["  " + w["message"] for w in layout.check(sec, t)]
    else:
        out.append("no layout section yet: run `reelcopier10.py add`"
                   + (f" (last error: {t['layout_error']})" if t.get("layout_error") else ""))
    return "\n".join(out)


# ---------------------------------------------------------------- the render hook

_state = threading.local()
_real_build_command = l9._orig_build_command      # Layer 1b's own slot render


def _layout_build_command(template, out_path, tmp, **kw):
    """Layer 1b's slot render, with every copied layout composited first.

    Installed *under* Layer 9's hook, so a slot's own fill is zoomed (Layer 9) before it goes into
    its panel."""
    sec = template.get("layout") or getattr(_state, "section", None)
    if getattr(_state, "off", False) or not sec or not sec.get("enabled", True):
        return _real_build_command(template, out_path, tmp, **kw)
    t, warnings, done = layout.prerender(template, sec, tmp)
    _state.placed = getattr(_state, "placed", []) + done
    args, w = _real_build_command(t, out_path, tmp, **kw)
    return args, warnings + w


def install_render_hook():
    l9._orig_build_command = _layout_build_command
    l9.install_render_hook()


class _Rendering:
    """Collect what the hook did during one render (and switch it off for --no-layout)."""

    def __init__(self, enabled=True, section=None):
        self.enabled, self.section = enabled, section

    def __enter__(self):
        install_render_hook()
        _state.placed, _state.off, _state.section = [], not self.enabled, self.section
        return self

    def __exit__(self, *exc):
        placed = list(getattr(_state, "placed", []))
        _state.placed, _state.off, _state.section = [], False, None
        seen, self.placed = set(), []
        for p in placed:          # a loop render may render the base twice: keep each slot once
            if p["slot"] not in seen:
                seen.add(p["slot"])
                self.placed.append(p)
        return False


# ---------------------------------------------------------------- web server (extends Layer 9)

_override = threading.local()


def template_cached(video):
    """Layer 9's template (cached there) plus `layout` (cached here; or the page's edited copy)."""
    t = l9.template_cached(video)
    st = os.stat(video)
    key = hashlib.sha1(f"{os.path.abspath(video)}|{st.st_size}|{st.st_mtime_ns}|layout{layout.VERSION}".encode()).hexdigest()[:16]
    cache_file = os.path.join(rc.CACHE, key + ".layout.json")
    if os.path.exists(cache_file):
        t["layout"] = l4.load_json(cache_file)
    else:
        add_layout(t, video)
        if t.get("layout") is not None:
            os.makedirs(rc.CACHE, exist_ok=True)
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(t["layout"], f)
    pending = getattr(_override, "section", "unset")
    if pending != "unset":
        t["layout"] = copy.deepcopy(pending)
    return t


def _page_slots(entries):
    """The page's edited slot layouts, with each panel's uploaded clip name resolved to its file."""
    if not isinstance(entries, list):
        raise ValueError("layout slots must be a list")
    out = []
    for e in entries:
        if not isinstance(e, dict):
            raise ValueError("a layout must be an object")
        e = copy.deepcopy(e)
        for p in e.get("panels") or []:
            f = p.get("fill") if isinstance(p, dict) else None
            if f:
                if not isinstance(f, dict):
                    raise ValueError("bad panel fill")
                path = rc.resolve("clip", f.get("name"))
                if not path:
                    raise ValueError(f"slot {e.get('slot')}: panel clip {f.get('name')!r} not found")
                p["fill"] = {"path": path, "kind": media.kind_of(path), "in": float(f.get("in") or 0.0)}
        out.append(e)
    return out


def _page_section(body):
    """The reference's layout section with the page's edits (None if the layer is off)."""
    path, _ = l4._reference(body)
    t = template_cached(path)
    sec = copy.deepcopy(t.get("layout"))
    opts = body.get("layout") or {}
    if not sec or opts.get("enabled") is False:
        return None, t
    if opts.get("slots") is not None:
        layout.set_slots(sec, _page_slots(opts["slots"]), t)
    return sec, t


def render_request(body):
    """Layer 9's render (slots, loop, end card, text, voiceover, cover, sfx, zoom) with the layouts."""
    sec, _ = _page_section(body)          # validate before spending time on the render
    _override.section = sec
    try:
        with _Rendering(enabled=sec is not None, section=sec) as r:
            out = l9.render_request(body)
    finally:
        _override.section = "unset"
    out["layout_placed"] = r.placed
    out["layout_warnings"] = layout.check(sec) if sec else []
    side = os.path.splitext(out["path"])[0] + ".template.json"
    if os.path.isfile(side):
        saved = l4.load_json(side)
        saved["layout"] = sec
        tpl.save(saved, side)
    return out


def save_named_template(body):
    res = l9.save_named_template(body)
    sec, _ = _page_section(body)
    saved = l4.load_json(res["path"])
    saved["layout"] = sec
    tpl.save(saved, res["path"])
    return res


def install_server_hooks():
    l9.install_server_hooks()
    install_render_hook()
    rc.template_cached = template_cached
    rc.render_request = render_request
    rc.save_named_template = save_named_template
    base = rc.Handler

    class Handler(base):
        server_version = "ReelCopier10/1"

    rc.Handler = Handler   # (a bad layout edit is a ValueError: Layer 1b's /api/render answers 400)


def serve(port, open_browser=False):
    install_server_hooks()
    rc.serve(port, open_browser)


def make_server(port):
    install_server_hooks()
    return rc.make_server(port)


# ---------------------------------------------------------------- CLI

def _rect(text):
    try:
        v = [float(x) for x in text.split(",")]
    except ValueError:
        raise argparse.ArgumentTypeError("rect is x,y,w,h (fractions of the frame)")
    if len(v) != 4:
        raise argparse.ArgumentTypeError("rect is x,y,w,h (fractions of the frame)")
    return v


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in OWN and argv[0] not in ("-h", "--help"):
        return l9.main(argv)   # Layer 9 (and earlier) commands, unchanged
    ap = argparse.ArgumentParser(prog="reelcopier10.py", description="Reel Format Copier, Layer 10: layouts")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("layouts", help="find the layout of each slot")
    p.add_argument("source", help="reference video, or a template JSON with a reference")
    p.add_argument("--json", action="store_true")
    p.add_argument("-o", "--out")

    p = sub.add_parser("template", help="Layer 9 template + layout section")
    p.add_argument("video")
    p.add_argument("-o", "--out", required=True)

    p = sub.add_parser("add", help="add or refresh the layout section")
    p.add_argument("template")
    p.add_argument("--reference")

    p = sub.add_parser("layout-set", help="change a slot's layout, or copy/skip it")
    p.add_argument("template")
    p.add_argument("slot", type=int)
    p.add_argument("--type", choices=layout.TYPES)
    p.add_argument("--panels", type=int, default=2, help="split: 2-4 panels")
    p.add_argument("--orientation", choices=layout.ORIENTATIONS, default="stacked")
    p.add_argument("--border", type=float, default=0.0, help="split: border, share of the frame (0.01 = 1 %%)")
    p.add_argument("--rect", type=_rect, help="pip / clip over clip: the inset, x,y,w,h fractions")
    p.add_argument("--background", choices=layout.BACKGROUNDS, default="clip")
    p.add_argument("--color", default="#000000")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--copy", action="store_true", help="copy it into the render")
    g.add_argument("--skip", action="store_true", help="leave it out (the slot renders full screen)")

    p = sub.add_parser("layout-fill", help="my clip or photo for panel P (2+) of slot K")
    p.add_argument("template")
    p.add_argument("slot", type=int)
    p.add_argument("panel", type=int)
    p.add_argument("clip")
    p.add_argument("--in", dest="in_point", type=float, default=0.0)

    p = sub.add_parser("layout-clear")
    p.add_argument("template")
    p.add_argument("slot", type=int)
    p.add_argument("panel", type=int)

    for name in ("layout-off", "layout-on"):
        p = sub.add_parser(name)
        p.add_argument("template")

    p = sub.add_parser("render", help="Layer 9 render with the layouts composited")
    p.add_argument("template")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--no-layout", action="store_true", help="render every slot full screen")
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
        if args.cmd == "layouts":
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
            sec = layout.analyze(video, t)
            result = {"video": os.path.basename(video), "layout": sec}
            if args.out:
                tpl.save(result, args.out)
            print(json.dumps(result, indent=2) if args.json else layout.summary_text(sec))
        elif args.cmd == "template":
            l9.main(["template", args.video, "-o", args.out, *rest])
            t = l4.load_json(args.out)
            add_layout(t, args.video)
            tpl.save(t, args.out)
            print(layout.summary_text(t["layout"]) if t.get("layout") else f"layout failed: {t.get('layout_error')}")
            print(f"wrote {args.out}")
        elif args.cmd == "add":
            t = l4.load_json(args.template)
            video = args.reference or t.get("reference")
            if not video or not os.path.isfile(video):
                raise CLIError("the template has no reference video: pass --reference <video>")
            add_layout(t, video)
            if t.get("layout") is None:
                raise CLIError(f"layout failed: {t.get('layout_error')}")
            tpl.save(t, args.template)
            print(layout.summary_text(t["layout"]))
        elif args.cmd in ("layout-set", "layout-fill", "layout-clear", "layout-off", "layout-on"):
            t = l4.load_json(args.template)
            sec = section(t)
            if args.cmd == "layout-set":
                cur = copy.deepcopy(layout.find_slot(sec, args.slot))
                if args.type:
                    new = layout.preset(args.type, panels=args.panels, orientation=args.orientation,
                                        rect=args.rect, background=args.background, color=args.color,
                                        border=args.border)
                    # keep the clips already in panels that still exist
                    old = {p["id"]: p.get("fill") for p in cur["panels"]}
                    for p in new["panels"]:
                        p["fill"] = old.get(p["id"])
                    new.update(slot=args.slot, source="edited", apply=args.type != "full")
                    cur = new
                if args.copy or args.skip:
                    cur["apply"] = bool(args.copy)
                layout.set_slots(sec, [cur], t)
            elif args.cmd in ("layout-fill", "layout-clear"):
                cur = copy.deepcopy(layout.find_slot(sec, args.slot))
                if args.panel == 1:
                    raise CLIError("panel 1 is the slot's own fill: use `fill tpl.json K clip`")
                pan = next((p for p in cur["panels"] if p["id"] == args.panel), None)
                if pan is None:
                    raise CLIError(f"slot {args.slot} has no panel P{args.panel} ({cur['label']})")
                if args.cmd == "layout-fill":
                    if not os.path.isfile(args.clip):
                        raise CLIError(f"no such file: {args.clip}")
                    pan["fill"] = {"path": os.path.abspath(args.clip), "kind": media.kind_of(args.clip),
                                   "in": args.in_point}
                else:
                    pan["fill"] = None
                layout.set_slots(sec, [cur], t)
            else:
                sec["enabled"] = args.cmd == "layout-on"
            tpl.save(t, args.template)
            print(layout.summary_text(sec))
            for w in layout.check(sec, t):
                print("  " + w["message"])
        elif args.cmd == "render":
            t = l4.load_json(args.template)
            result = args.result or os.path.splitext(args.out)[0] + "_result.json"
            on = not args.no_layout and bool(t.get("layout")) and t["layout"].get("enabled", True)
            with _Rendering(enabled=on) as r:
                l9.main(["render", args.template, "-o", args.out, "--result", result, *rest])
            info = l4.load_json(result)
            info["layout_placed"] = r.placed
            info["layout_warnings"] = layout.check(t["layout"], t) if on else []
            info["layout_layer"] = copy.deepcopy(t["layout"]) if on else None
            tpl.save(info, result)
            print(f"layout: composited {len(r.placed)} slot(s)"
                  + "".join(f"\n  slot {p['slot']}: {layout.NAME[p['type']]}, panels filled "
                            f"{', '.join('P' + str(k) for k in p['filled'])} of {p['panels']}" for p in r.placed))
            for w in info["layout_warnings"]:
                print("  " + w["message"])
        elif args.cmd == "show":
            print(show(l4.load_json(args.template)))
        elif args.cmd == "serve":
            serve(args.port, args.open)
        elif args.cmd == "snapshot":
            l9.main(["snapshot", args.template, args.out] + (["--render", args.render] if args.render else []))
        return 0
    except media.FFmpegNotFound as e:
        sys.exit(f"error: {e}. Put ffmpeg and ffprobe in ~/bin or on your PATH.")
    except (CLIError, layout.LayoutError, tpl.TemplateError, ValueError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
