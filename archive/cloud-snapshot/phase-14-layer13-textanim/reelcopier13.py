#!/usr/bin/env python3
"""Reel Format Copier, Layer 13: text animation (pop, typewriter, slide, word-by-word highlights,
outlines and boxes).

  python3 reelcopier13.py textanim <video | template.json> [--json] [-o textanim.json]
                              find how every on-screen text item (Layer 5) comes in, goes out and is styled
  python3 reelcopier13.py template <video> -o tpl.json [Layer 12 template options]
                              Layers 1b-12 + `textanim`
  python3 reelcopier13.py add tpl.json [--reference video]        add/refresh `textanim`
  python3 reelcopier13.py textanim-set tpl.json --item N [--in TYPE] [--in-duration S] [--in-direction D]
                              [--out TYPE] [--out-duration S] [--out-direction D] [--no-highlight | --highlight]
                              [--highlight-color #rrggbb] [--outline #rrggbb:W | --no-outline]
                              [--shadow #rrggbb:OFFSET | --no-shadow] [--skip | --copy]
  python3 reelcopier13.py textanim-off tpl.json | textanim-on tpl.json
  python3 reelcopier13.py render tpl.json -o out.mp4 [--no-textanim] [Layer 12 render options]
  python3 reelcopier13.py show tpl.json
  python3 reelcopier13.py serve [--port 8778] [--open]            local page (127.0.0.1 only)
  python3 reelcopier13.py snapshot tpl.json out.html [--render out.mp4]
  (color, transitions, layouts, zoom, sfx, cover, voice, text, fill, ...: as in reelcopier12.py)

TYPE is cut, pop, slide, fade, typewriter or word_by_word; D is left, right, up or down.
Stdlib only; needs ffmpeg + ffprobe. Layers 1b-12 are verbatim copies in this folder.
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
import reelcopier12 as l12  # noqa: E402  (vendored Layer 12, unchanged)
from layers import media  # noqa: E402
from layers import onscreen_text as ot  # noqa: E402
from layers import template as tpl  # noqa: E402
from layers import textanim as ta  # noqa: E402

DEFAULT_PORT = 8778
OWN = {"textanim", "template", "add", "textanim-set", "textanim-off", "textanim-on", "render", "show",
       "serve", "snapshot"}


class CLIError(Exception):
    pass


# ---------------------------------------------------------------- template building

def add_textanim(t, video):
    try:
        t["textanim"] = ta.analyze(video, t, t.get("onscreen_text") or {"items": []})
        t.pop("textanim_error", None)
    except Exception as e:  # a broken later layer must never break the earlier ones
        t["textanim"], t["textanim_error"] = None, str(e)
    return t


def section(t):
    if not t.get("textanim"):
        raise CLIError("no textanim section yet: run `reelcopier13.py add` first")
    return t["textanim"]


def show(t):
    out = [l12.show(t), ""]
    sec = t.get("textanim")
    if sec:
        out.append(ta.summary_text(sec))
        out += ["  " + w["message"] for w in ta.check(sec, t.get("onscreen_text"))]
    else:
        out.append("no textanim section yet: run `reelcopier13.py add`"
                   + (f" (last error: {t['textanim_error']})" if t.get("textanim_error") else ""))
    return "\n".join(out)


# ---------------------------------------------------------------- the render hook

_state = threading.local()
_base_drawtext_filters = ot.drawtext_filters        # Layer 5's static text


def _anim_drawtext_filters(section5, tmp, placeholders=False):
    """Layer 5's text pass, animated (installed in place of `onscreen_text.drawtext_filters`)."""
    sec = getattr(_state, "section", None)
    if getattr(_state, "off", True) or not sec or not sec.get("enabled", True):
        return _base_drawtext_filters(section5, tmp, placeholders=placeholders)
    chains, warnings = ta.drawtext_filters(section5, sec, tmp, placeholders=placeholders)
    _state.placed = ta.placed(section5, sec)
    return chains, warnings


def install_render_hook():
    ot.drawtext_filters = _anim_drawtext_filters


class _Rendering:
    def __init__(self, enabled=True, section=None):
        self.enabled, self.section = enabled, section

    def __enter__(self):
        install_render_hook()
        _state.placed, _state.off, _state.section = [], not self.enabled, self.section
        return self

    def __exit__(self, *exc):
        self.placed = list(getattr(_state, "placed", []))
        _state.placed, _state.off, _state.section = [], True, None
        return False


# ---------------------------------------------------------------- web server (extends Layer 12)

_override = threading.local()


def template_cached(video):
    """Layer 12's template (cached there) plus `textanim` (cached here; or the page's edited copy)."""
    t = l12.template_cached(video)
    st = os.stat(video)
    items = ",".join(f"{i['id']}:{i.get('start_frame')}:{i.get('end_frame')}"
                     for i in (t.get("onscreen_text") or {}).get("items", []))
    key = hashlib.sha1(f"{os.path.abspath(video)}|{st.st_size}|{st.st_mtime_ns}|{items}|textanim{ta.VERSION}"
                       .encode()).hexdigest()[:16]
    cache_file = os.path.join(rc.CACHE, key + ".textanim.json")
    if os.path.exists(cache_file):
        t["textanim"] = l4.load_json(cache_file)
    else:
        add_textanim(t, video)
        if t.get("textanim") is not None:
            os.makedirs(rc.CACHE, exist_ok=True)
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(t["textanim"], f)
    pending = getattr(_override, "section", "unset")
    if pending != "unset":
        t["textanim"] = copy.deepcopy(pending)
    return t


def _page_section(body):
    """The reference's textanim section with the page's edits (None if the layer is off)."""
    path, _ = l4._reference(body)
    t = template_cached(path)
    sec = copy.deepcopy(t.get("textanim"))
    opts = body.get("textanim") or {}
    if not isinstance(opts, dict):
        raise ValueError("textanim must be an object")
    if not sec or opts.get("enabled") is False:
        return None, t
    ta.set_options(sec, {k: v for k, v in opts.items() if k != "enabled"})
    return sec, t


def render_request(body):
    """Layer 12's render (colour, transitions, layouts, ... text) with the text animated."""
    sec, _ = _page_section(body)          # validate before spending time on the render
    _override.section = sec
    try:
        with _Rendering(enabled=sec is not None, section=sec) as r:
            out = l12.render_request(body)
    finally:
        _override.section = "unset"
    out["textanim_placed"] = r.placed
    side = os.path.splitext(out["path"])[0] + ".template.json"
    if os.path.isfile(side):
        saved = l4.load_json(side)
        saved["textanim"] = sec
        tpl.save(saved, side)
    return out


def save_named_template(body):
    res = l12.save_named_template(body)
    sec, _ = _page_section(body)
    saved = l4.load_json(res["path"])
    saved["textanim"] = sec
    tpl.save(saved, res["path"])
    return res


def install_server_hooks():
    l12.install_server_hooks()
    install_render_hook()
    rc.template_cached = template_cached
    rc.render_request = render_request
    rc.save_named_template = save_named_template
    base = rc.Handler

    class Handler(base):
        server_version = "ReelCopier13/1"

    rc.Handler = Handler   # (a bad edit is a ValueError: Layer 1b's /api/render answers 400)


def serve(port, open_browser=False):
    install_server_hooks()
    rc.serve(port, open_browser)


def make_server(port):
    install_server_hooks()
    return rc.make_server(port)


# ---------------------------------------------------------------- CLI

def _style_arg(v, size_key):
    try:
        col, size = v.split(":")
        return {"apply": True, "color": col, size_key: int(size)}
    except ValueError:
        raise CLIError(f"use #rrggbb:{size_key.upper()}, e.g. #000000:6")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in OWN and argv[0] not in ("-h", "--help"):
        return l12.main(argv)   # Layer 12 (and earlier) commands, unchanged
    ap = argparse.ArgumentParser(prog="reelcopier13.py", description="Reel Format Copier, Layer 13: text animation")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("textanim", help="find each text item's entrance, exit, highlight, outline, shadow and box")
    p.add_argument("source", help="reference video, or a template JSON with a reference")
    p.add_argument("--json", action="store_true")
    p.add_argument("-o", "--out")

    p = sub.add_parser("template", help="Layer 12 template + textanim section")
    p.add_argument("video")
    p.add_argument("-o", "--out", required=True)

    p = sub.add_parser("add", help="add or refresh the textanim section")
    p.add_argument("template")
    p.add_argument("--reference")

    p = sub.add_parser("textanim-set", help="change one item's animation")
    p.add_argument("template")
    p.add_argument("--item", type=int, required=True)
    for side in ("in", "out"):
        p.add_argument(f"--{side}", dest=f"{side}_type", choices=ta.ENTRANCES)
        p.add_argument(f"--{side}-duration", type=float)
        p.add_argument(f"--{side}-direction", choices=ta.DIRECTIONS)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--highlight", action="store_true")
    g.add_argument("--no-highlight", action="store_true")
    p.add_argument("--highlight-color")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--outline", metavar="#RRGGBB:WIDTH")
    g.add_argument("--no-outline", action="store_true")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--shadow", metavar="#RRGGBB:OFFSET")
    g.add_argument("--no-shadow", action="store_true")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--skip", action="store_true", help="draw this item static (Layer 5 only)")
    g.add_argument("--copy", action="store_true", help="animate this item again")

    for name in ("textanim-off", "textanim-on"):
        p = sub.add_parser(name)
        p.add_argument("template")

    p = sub.add_parser("render", help="Layer 12 render with the text animated")
    p.add_argument("template")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--no-textanim", action="store_true", help="static text (Layer 5)")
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
        if args.cmd == "textanim":
            if args.source.endswith(".json"):
                t = l4.load_json(args.source)
                video = t.get("reference")
            else:
                video, t = args.source, None
            if not video or not os.path.isfile(video):
                raise CLIError(f"no such video: {video}")
            if t is None:
                sc = l11.scan_cached(video)
                t = tpl.build(l11.tr.cuts_json(sc), fps=str(media.probe(video)["fps"]))
            text = t.get("onscreen_text") or ot.analyze(video, t)
            sec = ta.analyze(video, t, text)
            result = {"video": os.path.basename(video), "onscreen_text": text, "textanim": sec}
            if args.out:
                tpl.save(result, args.out)
            print(json.dumps(result, indent=2) if args.json else ta.summary_text(sec))
        elif args.cmd == "template":
            if not os.path.isfile(args.video):
                raise CLIError(f"no such video: {args.video}")
            l12.main(["template", args.video, "-o", args.out, *rest])
            t = l4.load_json(args.out)
            add_textanim(t, args.video)
            tpl.save(t, args.out)
            print(ta.summary_text(t["textanim"]) if t.get("textanim") else f"textanim failed: {t.get('textanim_error')}")
            print(f"wrote {args.out}")
        elif args.cmd == "add":
            t = l4.load_json(args.template)
            video = args.reference or t.get("reference")
            if not video or not os.path.isfile(video):
                raise CLIError("the template has no reference video: pass --reference <video>")
            add_textanim(t, video)
            if t.get("textanim") is None:
                raise CLIError(f"textanim failed: {t.get('textanim_error')}")
            tpl.save(t, args.template)
            print(ta.summary_text(t["textanim"]))
        elif args.cmd in ("textanim-set", "textanim-off", "textanim-on"):
            t = l4.load_json(args.template)
            sec = section(t)
            if args.cmd == "textanim-set":
                o = {"id": args.item}
                for side, key in (("in", "entrance"), ("out", "exit")):
                    ph = {k: v for k, v in (("type", getattr(args, f"{side}_type")),
                                            ("duration", getattr(args, f"{side}_duration")),
                                            ("direction", getattr(args, f"{side}_direction"))) if v is not None}
                    if ph:
                        o[key] = ph
                if args.highlight or args.no_highlight or args.highlight_color:
                    o["highlight"] = {"apply": not args.no_highlight}
                    if args.highlight_color:
                        o["highlight"]["color"] = args.highlight_color
                if args.outline:
                    o["outline"] = _style_arg(args.outline, "width")
                elif args.no_outline:
                    o["outline"] = {"apply": False}
                if args.shadow:
                    o["shadow"] = _style_arg(args.shadow, "offset")
                elif args.no_shadow:
                    o["shadow"] = {"apply": False}
                if args.skip or args.copy:
                    o["apply"] = bool(args.copy)
                ta.set_options(sec, {"items": [o]})
            else:
                sec["enabled"] = args.cmd == "textanim-on"
            tpl.save(t, args.template)
            print(ta.summary_text(sec))
            for w in ta.check(sec, t.get("onscreen_text")):
                print("  " + w["message"])
        elif args.cmd == "render":
            t = l4.load_json(args.template)
            result = args.result or os.path.splitext(args.out)[0] + "_result.json"
            on = not args.no_textanim and bool(t.get("textanim")) and t["textanim"].get("enabled", True)
            with _Rendering(enabled=on, section=t.get("textanim")) as r:
                l12.main(["render", args.template, "-o", args.out, "--result", result, *rest])
            info = l4.load_json(result)
            info["textanim_placed"] = r.placed
            info["textanim_warnings"] = ta.check(t["textanim"], t.get("onscreen_text")) if on else []
            info["textanim_layer"] = copy.deepcopy(t["textanim"]) if on else None
            tpl.save(info, result)
            print(f"textanim: {len(r.placed)} text item(s) animated"
                  + "".join(f"\n  T{p['item']}: " + "; ".join(p["labels"]) for p in r.placed))
            for w in info["textanim_warnings"]:
                print("  " + w["message"])
        elif args.cmd == "show":
            print(show(l4.load_json(args.template)))
        elif args.cmd == "serve":
            serve(args.port, args.open)
        elif args.cmd == "snapshot":
            l12.main(["snapshot", args.template, args.out] + (["--render", args.render] if args.render else []))
        return 0
    except media.FFmpegNotFound as e:
        sys.exit(f"error: {e}. Put ffmpeg and ffprobe in ~/bin or on your PATH.")
    except (CLIError, ta.TextAnimError, tpl.TemplateError, ValueError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
