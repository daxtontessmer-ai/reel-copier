#!/usr/bin/env python3
"""Reel Format Copier, Layer 11: transitions (cut, crossfade, dip, flash, whip, zoom, glitch).

  python3 reelcopier11.py transitions <video | template.json> [--json] [-o transitions.json]
                              find the transition at every boundary of a reel
  python3 reelcopier11.py template <video> -o tpl.json [--layer1-slots] [Layer 10 template options]
                              Layers 1b-10 + `transitions`. The slots follow Layer 1's cuts, fixed by
                              Layer 11: a crossfade Layer 1 missed becomes a boundary, and Layer 1's
                              2-3 cuts inside one flash/dip/whip become one (--layer1-slots: keep Layer 1's)
  python3 reelcopier11.py add tpl.json [--reference video]     add/refresh `transitions`
  python3 reelcopier11.py transition-set tpl.json B [--type cut|crossfade|dip|flash|whip|zoom|glitch]
                              [--duration S] [--direction left|right|up|down|in|out] [--color #rrggbb]
                              [--copy | --skip]                  change boundary B (1 = slot 1 -> 2)
  python3 reelcopier11.py transitions-off tpl.json | transitions-on tpl.json
  python3 reelcopier11.py render tpl.json -o out.mp4 [--no-transitions] [Layer 10 render options]
  python3 reelcopier11.py show tpl.json
  python3 reelcopier11.py serve [--port 8776] [--open]           local page (127.0.0.1 only)
  python3 reelcopier11.py snapshot tpl.json out.html [--render out.mp4]
  (layouts, zoom, sfx, cover, voice, text, fill, types, carousel ...: as in reelcopier10.py)

Every transition is centred on its boundary, so no slot moves: the song still lines up.
Stdlib only; needs ffmpeg + ffprobe. Layers 1b-10 are verbatim copies in this folder.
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
import reelcopier10 as l10  # noqa: E402  (vendored Layer 10, unchanged)
from layers import media  # noqa: E402
from layers import template as tpl  # noqa: E402
from layers import transition as tr  # noqa: E402

DEFAULT_PORT = 8776
OWN = {"transitions", "template", "add", "transition-set", "transitions-off", "transitions-on",
       "render", "show", "serve", "snapshot"}


class CLIError(Exception):
    pass


# ---------------------------------------------------------------- template building

_scans = {}


def scan_cached(video):
    key = os.path.abspath(video)
    if key not in _scans:
        _scans[key] = tr.scan(video)
    return _scans[key]


def _patched_cuts(video):
    """Layer 1's cuts with Layer 11's fixes (used while building a template)."""
    return tr.cuts_json(scan_cached(video))


class _FixedSlots:
    """While active, every layer that asks for Layer 1's cuts gets the fixed cut list."""

    def __enter__(self):
        self.orig = tpl.cuts_from_video
        tpl.cuts_from_video = _patched_cuts
        return self

    def __exit__(self, *exc):
        tpl.cuts_from_video = self.orig
        return False


def add_transitions(t, video):
    try:
        t["transitions"] = tr.analyze(video, t, scan_cached(video))
        t.pop("transitions_error", None)
    except Exception as e:  # a broken later layer must never break the earlier ones
        t["transitions"], t["transitions_error"] = None, str(e)
    return t


def section(t):
    if not t.get("transitions"):
        raise CLIError("no transitions section yet: run `reelcopier11.py add` first")
    return t["transitions"]


def show(t):
    out = [l10.show(t), ""]
    sec = t.get("transitions")
    if sec:
        out.append(tr.summary_text(sec))
        out += ["  " + w["message"] for w in tr.check(sec, t)]
    else:
        out.append("no transitions section yet: run `reelcopier11.py add`"
                   + (f" (last error: {t['transitions_error']})" if t.get("transitions_error") else ""))
    return "\n".join(out)


# ---------------------------------------------------------------- the render hook

_state = threading.local()
_real_build_command = l10._real_build_command       # Layer 1b's own slot render


def _transition_build_command(template, out_path, tmp, **kw):
    """Layer 1b's render with the transitions between the slots.

    Installed *under* Layer 10's hook (and so under Layer 9's): slots are zoomed and laid out first,
    then joined with their transitions."""
    sec = template.get("transitions") or getattr(_state, "section", None)
    if getattr(_state, "off", False) or not sec or not sec.get("enabled", True):
        return _real_build_command(template, out_path, tmp, **kw)
    _state.placed = getattr(_state, "placed", []) + tr.placed(template, sec)
    return tr.build_command(_real_build_command, template, out_path, tmp, sec, **kw)


def install_render_hook():
    l10._real_build_command = _transition_build_command
    l10.install_render_hook()


class _Rendering:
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
        for p in placed:          # a loop render may render the base twice: keep each boundary once
            if p["index"] not in seen:
                seen.add(p["index"])
                self.placed.append(p)
        return False


# ---------------------------------------------------------------- web server (extends Layer 10)

_override = threading.local()


def template_cached(video):
    """Layer 10's template (cached there) plus `transitions` (cached here; or the page's edited copy)."""
    with _FixedSlots():
        t = l10.template_cached(video)
    st = os.stat(video)
    key = hashlib.sha1(f"{os.path.abspath(video)}|{st.st_size}|{st.st_mtime_ns}|transitions{tr.VERSION}".encode()).hexdigest()[:16]
    cache_file = os.path.join(rc.CACHE, key + ".transitions.json")
    if os.path.exists(cache_file):
        t["transitions"] = l4.load_json(cache_file)
    else:
        add_transitions(t, video)
        if t.get("transitions") is not None:
            os.makedirs(rc.CACHE, exist_ok=True)
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(t["transitions"], f)
    pending = getattr(_override, "section", "unset")
    if pending != "unset":
        t["transitions"] = copy.deepcopy(pending)
    return t


def _page_section(body):
    """The reference's transitions with the page's edits (None if the layer is off)."""
    path, _ = l4._reference(body)
    t = template_cached(path)
    sec = copy.deepcopy(t.get("transitions"))
    opts = body.get("transitions") or {}
    if not sec or opts.get("enabled") is False:
        return None, t
    if opts.get("boundaries") is not None:
        if not isinstance(opts["boundaries"], list):
            raise ValueError("transitions boundaries must be a list")
        tr.set_boundaries(sec, opts["boundaries"])
    return sec, t


def render_request(body):
    """Layer 10's render (layouts, zoom, sfx, cover, voice, text, loop, end card) with the transitions."""
    sec, _ = _page_section(body)          # validate before spending time on the render
    _override.section = sec
    try:
        with _Rendering(enabled=sec is not None, section=sec) as r:
            out = l10.render_request(body)
    finally:
        _override.section = "unset"
    out["transitions_placed"] = r.placed
    out["transitions_warnings"] = tr.check(sec) if sec else []
    side = os.path.splitext(out["path"])[0] + ".template.json"
    if os.path.isfile(side):
        saved = l4.load_json(side)
        saved["transitions"] = sec
        tpl.save(saved, side)
    return out


def save_named_template(body):
    res = l10.save_named_template(body)
    sec, _ = _page_section(body)
    saved = l4.load_json(res["path"])
    saved["transitions"] = sec
    tpl.save(saved, res["path"])
    return res


def install_server_hooks():
    l10.install_server_hooks()
    install_render_hook()
    rc.template_cached = template_cached
    rc.render_request = render_request
    rc.save_named_template = save_named_template
    base = rc.Handler

    class Handler(base):
        server_version = "ReelCopier11/1"

    rc.Handler = Handler   # (a bad transition edit is a ValueError: Layer 1b's /api/render answers 400)


def serve(port, open_browser=False):
    install_server_hooks()
    rc.serve(port, open_browser)


def make_server(port):
    install_server_hooks()
    return rc.make_server(port)


# ---------------------------------------------------------------- CLI

def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in OWN and argv[0] not in ("-h", "--help"):
        return l10.main(argv)   # Layer 10 (and earlier) commands, unchanged
    ap = argparse.ArgumentParser(prog="reelcopier11.py", description="Reel Format Copier, Layer 11: transitions")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("transitions", help="find the transition at every boundary")
    p.add_argument("source", help="reference video, or a template JSON with a reference")
    p.add_argument("--json", action="store_true")
    p.add_argument("-o", "--out")
    p.add_argument("--layer1-slots", action="store_true", help="use Layer 1's cuts as they are")

    p = sub.add_parser("template", help="Layer 10 template + transitions section")
    p.add_argument("video")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--layer1-slots", action="store_true", help="keep Layer 1's slots (no merged/added cuts)")

    p = sub.add_parser("add", help="add or refresh the transitions section")
    p.add_argument("template")
    p.add_argument("--reference")

    p = sub.add_parser("transition-set", help="change boundary B's transition, or copy/skip it")
    p.add_argument("template")
    p.add_argument("boundary", type=int)
    p.add_argument("--type", choices=tr.TYPES)
    p.add_argument("--duration", type=float, help="seconds, centred on the boundary")
    p.add_argument("--direction", choices=sorted({d for v in tr.DIRECTIONS.values() for d in v}))
    p.add_argument("--color", help="flash / dip colour, #rrggbb")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--copy", action="store_true", help="copy it into the render")
    g.add_argument("--skip", action="store_true", help="leave it out (a hard cut in the render)")

    for name in ("transitions-off", "transitions-on"):
        p = sub.add_parser(name)
        p.add_argument("template")

    p = sub.add_parser("render", help="Layer 10 render with the transitions")
    p.add_argument("template")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--no-transitions", action="store_true", help="hard cuts everywhere")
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
        if args.cmd == "transitions":
            if args.source.endswith(".json"):
                t = l4.load_json(args.source)
                video = t.get("reference")
            else:
                video = args.source
                t = None
            if not video or not os.path.isfile(video):
                raise CLIError(f"no such video: {video}")
            sc = scan_cached(video)
            if t is None:
                cuts = sc["layer1"] if args.layer1_slots else tr.cuts_json(sc)
                t = tpl.build(cuts, fps=str(media.probe(video)["fps"]))
            sec = tr.analyze(video, t, sc)
            result = {"video": os.path.basename(video), "transitions": sec}
            if args.out:
                tpl.save(result, args.out)
            print(json.dumps(result, indent=2) if args.json else tr.summary_text(sec))
        elif args.cmd == "template":
            if not os.path.isfile(args.video):
                raise CLIError(f"no such video: {args.video}")
            if args.layer1_slots:
                l10.main(["template", args.video, "-o", args.out, *rest])
            else:
                with _FixedSlots():
                    l10.main(["template", args.video, "-o", args.out, *rest])
            t = l4.load_json(args.out)
            add_transitions(t, args.video)
            tpl.save(t, args.out)
            print(tr.summary_text(t["transitions"]) if t.get("transitions")
                  else f"transitions failed: {t.get('transitions_error')}")
            print(f"wrote {args.out}")
        elif args.cmd == "add":
            t = l4.load_json(args.template)
            video = args.reference or t.get("reference")
            if not video or not os.path.isfile(video):
                raise CLIError("the template has no reference video: pass --reference <video>")
            add_transitions(t, video)
            if t.get("transitions") is None:
                raise CLIError(f"transitions failed: {t.get('transitions_error')}")
            tpl.save(t, args.template)
            print(tr.summary_text(t["transitions"]))
        elif args.cmd in ("transition-set", "transitions-off", "transitions-on"):
            t = l4.load_json(args.template)
            sec = section(t)
            if args.cmd == "transition-set":
                e = {"index": args.boundary}
                tr.find(sec, args.boundary)
                for k in ("type", "duration", "direction", "color"):
                    if getattr(args, k) is not None:
                        e[k] = getattr(args, k)
                if args.copy or args.skip:
                    e["apply"] = bool(args.copy)
                tr.set_boundaries(sec, [e])
            else:
                sec["enabled"] = args.cmd == "transitions-on"
            tpl.save(t, args.template)
            print(tr.summary_text(sec))
            for w in tr.check(sec, t):
                print("  " + w["message"])
        elif args.cmd == "render":
            t = l4.load_json(args.template)
            result = args.result or os.path.splitext(args.out)[0] + "_result.json"
            on = not args.no_transitions and bool(t.get("transitions")) and t["transitions"].get("enabled", True)
            with _Rendering(enabled=on) as r:
                l10.main(["render", args.template, "-o", args.out, "--result", result, *rest])
            info = l4.load_json(result)
            info["transitions_placed"] = r.placed
            info["transitions_warnings"] = tr.check(t["transitions"], t) if on else []
            info["transitions_layer"] = copy.deepcopy(t["transitions"]) if on else None
            tpl.save(info, result)
            print(f"transitions: {len(r.placed)} rendered"
                  + "".join(f"\n  boundary {p['index']} at {p['time']:.2f} s: {p['type']}"
                            f" ({p['pre']}+{p['post']} frames)" for p in r.placed))
            for w in info["transitions_warnings"]:
                print("  " + w["message"])
        elif args.cmd == "show":
            print(show(l4.load_json(args.template)))
        elif args.cmd == "serve":
            serve(args.port, args.open)
        elif args.cmd == "snapshot":
            l10.main(["snapshot", args.template, args.out] + (["--render", args.render] if args.render else []))
        return 0
    except media.FFmpegNotFound as e:
        sys.exit(f"error: {e}. Put ffmpeg and ffprobe in ~/bin or on your PATH.")
    except (CLIError, tr.TransitionError, tpl.TemplateError, ValueError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
