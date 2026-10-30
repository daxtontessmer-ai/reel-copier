#!/usr/bin/env python3
"""Reel Format Copier, Layer 5: on-screen text (wording, position, size, colour, style, timing).

  python3 reelcopier5.py text <video | template.json> [--json] [-o text.json] [--no-ocr]
                              find every on-screen text item of a reel
  python3 reelcopier5.py template <video> -o tpl.json [Layer 4 template options]
                              Layer 4 template (1b + hook + loop + media_type) + `onscreen_text`
  python3 reelcopier5.py add tpl.json [--reference video] [--no-ocr]    add/refresh `onscreen_text`
  python3 reelcopier5.py text-set tpl.json ITEM "your wording"           (\\n = new line, '' = clear)
  python3 reelcopier5.py text-edit tpl.json ITEM [--x --y --size --color --box --weight --align
                              --start --end]                             move/restyle/retime a placeholder
  python3 reelcopier5.py text-add tpl.json "wording" --start S --end E [--x --y --size --color ...]
  python3 reelcopier5.py text-remove tpl.json ITEM
  python3 reelcopier5.py text-check tpl.json
  python3 reelcopier5.py render tpl.json -o out.mp4 [--no-text] [--placeholders] [Layer 4 render options]
  python3 reelcopier5.py show tpl.json
  python3 reelcopier5.py serve [--port 8770] [--open]                    local page (127.0.0.1 only)
  python3 reelcopier5.py snapshot tpl.json out.html
  (types, assume, fill, check, carousel ...: as in reelcopier4.py)

Stdlib only; needs ffmpeg + ffprobe. Optional: a local `tesseract` on PATH reads the wording.
Layers 1b-4 are verbatim copies in this folder; Layer 1 runs read-only from ../phase-01-layer1-cuts.
"""

import argparse
import copy
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import reelcopier1b as rc  # noqa: E402  (vendored Layer 1b, unchanged)
import reelcopier4 as l4  # noqa: E402  (vendored Layer 4, unchanged)
from layers import media  # noqa: E402
from layers import onscreen_text as ot  # noqa: E402
from layers import render as render_1b  # noqa: E402
from layers import template as tpl  # noqa: E402

DEFAULT_PORT = 8770
OWN = {"text", "template", "add", "text-set", "text-edit", "text-add", "text-remove", "text-check",
       "render", "show", "serve", "snapshot"}


class CLIError(Exception):
    pass


def add_text(t, video, ocr=True):
    try:
        t["onscreen_text"] = ot.analyze(video, t, ocr=ocr)
        t.pop("onscreen_text_error", None)
    except Exception as e:  # a broken later layer must never break the earlier ones
        t["onscreen_text"], t["onscreen_text_error"] = None, str(e)
    return t


def show(t):
    out = [l4.show(t), ""]
    sec = t.get("onscreen_text")
    if sec:
        out.append(ot.summary_text(sec))
        ws = ot.check(sec)
        out += ["  " + w["message"] for w in ws]
    else:
        out.append("no onscreen_text section yet: run `reelcopier5.py add`"
                   + (f" (last error: {t['onscreen_text_error']})" if t.get("onscreen_text_error") else ""))
    return "\n".join(out)


def text_section(t):
    if not t.get("onscreen_text"):
        raise CLIError("no onscreen_text section yet: run `reelcopier5.py add` first")
    return t["onscreen_text"]


def render(t, out, *, text=True, placeholders=False, crf=18, preset="medium"):
    """Burn the template's text items into an already rendered MP4 and redo the cover."""
    sec = t.get("onscreen_text")
    if not text or not sec or not sec.get("enabled", True):
        return {"text_items": 0, "text_warnings": []}
    warnings = ot.overlay(out, out, sec, crf=crf, preset=preset, placeholders=placeholders)
    fps = tpl.fps_of(t)
    render_1b.write_cover(out, float(t["template"]["slots"][0]["frames"] / fps) / 2)
    drawn = sum(1 for it in sec["items"] if it.get("wording") or placeholders)
    return {"text_items": drawn, "text_warnings": [{"level": "warn", "message": w} for w in warnings] + ot.check(sec)}


# ---------------------------------------------------------------- web server (extends Layer 4)

def template_cached(video):
    """Layer 4's template (cached there) plus `onscreen_text` (cached here)."""
    t = l4.template_cached(video)
    st = os.stat(video)
    side = ot.sidecar_path(video)
    side_m = os.stat(side).st_mtime_ns if os.path.isfile(side) else 0
    key = hashlib.sha1(f"{os.path.abspath(video)}|{st.st_size}|{st.st_mtime_ns}|{side_m}|text"
                       f"{ot.VERSION}|{bool(ot.tesseract_path())}".encode()).hexdigest()[:16]
    cache_file = os.path.join(rc.CACHE, key + ".text.json")
    if os.path.exists(cache_file):
        t["onscreen_text"] = l4.load_json(cache_file)
        return t
    add_text(t, video)
    if t.get("onscreen_text") is not None:
        os.makedirs(rc.CACHE, exist_ok=True)
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump(t["onscreen_text"], f)
    return t


def _page_section(body):
    """The reference's text section with the page's edits applied (None if the layer is off)."""
    path, _ = l4._reference(body)
    t = template_cached(path)
    sec = copy.deepcopy(t.get("onscreen_text"))
    opts = body.get("onscreen_text") or {}
    if not sec or opts.get("enabled") is False:
        return None, t
    ot.apply_page_items(sec, opts.get("items"), duration=t["template"]["duration"])
    ot.assign_slots(sec, t)
    return sec, t


def render_request(body):
    """Layer 4's render, then the text pass with the page's wording/edits."""
    sec, t = _page_section(body)   # validate the edits before spending time on the render
    out = l4.render_request(body)
    if sec is None:
        out.update(text_items=0, text_warnings=[])
        return out
    t = dict(t, onscreen_text=sec)
    out.update(render(t, out["path"]))
    side = os.path.splitext(out["path"])[0] + ".template.json"
    if os.path.isfile(side):
        saved = l4.load_json(side)
        saved["onscreen_text"] = sec
        tpl.save(saved, side)
    return out


def save_named_template(body):
    """Layer 4's save plus the text items as you edited them."""
    res = l4.save_named_template(body)
    sec, _ = _page_section(body)
    saved = l4.load_json(res["path"])
    saved["onscreen_text"] = sec
    tpl.save(saved, res["path"])
    return res


def install_server_hooks():
    """Layer 4's hooks (and its Handler), then this layer's template/render/save.

    Bad text edits raise TextLayerError (a ValueError), which the vendored handler answers with 400."""
    l4.install_server_hooks()
    rc.template_cached = template_cached
    rc.render_request = render_request
    rc.save_named_template = save_named_template


def serve(port, open_browser=False):
    install_server_hooks()
    rc.serve(port, open_browser)


def make_server(port):
    install_server_hooks()
    return rc.make_server(port)


# ---------------------------------------------------------------- CLI

def _edit_args(p):
    p.add_argument("--x", type=float, help="left edge, share of the width (0-1)")
    p.add_argument("--y", type=float, help="top edge, share of the height (0-1)")
    p.add_argument("--size", type=int, dest="font_size", help="font size in px at 1080x1920")
    p.add_argument("--color", help="#rrggbb")
    p.add_argument("--box", help="label box colour #rrggbb, or none")
    p.add_argument("--weight", choices=["bold", "regular"])
    p.add_argument("--align", choices=["left", "center", "right"])
    p.add_argument("--start", type=float)
    p.add_argument("--end", type=float)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in OWN and argv[0] not in ("-h", "--help"):
        return l4.main(argv)   # Layer 4 commands, unchanged
    ap = argparse.ArgumentParser(prog="reelcopier5.py", description="Reel Format Copier, Layer 5: on-screen text")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("text", help="find every on-screen text item of a reel")
    p.add_argument("source", help="reference video, or a template JSON with a reference")
    p.add_argument("--json", action="store_true")
    p.add_argument("-o", "--out")
    p.add_argument("--no-ocr", action="store_true")

    p = sub.add_parser("template", help="Layer 4 template + onscreen_text section")
    p.add_argument("video")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--no-ocr", action="store_true")

    p = sub.add_parser("add", help="add or refresh the onscreen_text section")
    p.add_argument("template")
    p.add_argument("--reference")
    p.add_argument("--no-ocr", action="store_true")

    p = sub.add_parser("text-set", help="your wording for a text item")
    p.add_argument("template")
    p.add_argument("item", type=int)
    p.add_argument("wording")

    p = sub.add_parser("text-edit", help="move, restyle or retime a text item")
    p.add_argument("template")
    p.add_argument("item", type=int)
    _edit_args(p)

    p = sub.add_parser("text-add", help="add a text item the detector missed")
    p.add_argument("template")
    p.add_argument("wording")
    _edit_args(p)

    p = sub.add_parser("text-remove")
    p.add_argument("template")
    p.add_argument("item", type=int)

    p = sub.add_parser("text-check", help="wording missing or too long")
    p.add_argument("template")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("render", help="Layer 4 render, then the on-screen text pass")
    p.add_argument("template")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--no-text", action="store_true", help="leave the on-screen text out")
    p.add_argument("--placeholders", action="store_true", help="write TEXT n where no wording is set")
    p.add_argument("--result", help="write the render info as JSON here")

    p = sub.add_parser("show")
    p.add_argument("template")

    p = sub.add_parser("serve", help="local web page (127.0.0.1 only)")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--open", action="store_true")

    p = sub.add_parser("snapshot", help="self-contained static page")
    p.add_argument("template")
    p.add_argument("out")

    args, rest = ap.parse_known_args(argv)
    if rest and args.cmd not in ("template", "render"):
        ap.error("unrecognized arguments: " + " ".join(rest))
    try:
        if args.cmd == "text":
            if args.source.endswith(".json"):
                t = l4.load_json(args.source)
                video = t.get("reference")
            else:
                t, video = None, args.source
            if not video or not os.path.isfile(video):
                raise CLIError(f"no such video: {video}")
            sec = ot.analyze(video, t, ocr=not args.no_ocr)
            result = {"video": os.path.basename(video), "onscreen_text": sec}
            if args.out:
                tpl.save(result, args.out)
            print(json.dumps(result, indent=2) if args.json else ot.summary_text(sec))
        elif args.cmd == "template":
            l4.main(["template", args.video, "-o", args.out, *rest])
            t = l4.load_json(args.out)
            add_text(t, args.video, ocr=not args.no_ocr)
            tpl.save(t, args.out)
            print()
            print(ot.summary_text(t["onscreen_text"]) if t.get("onscreen_text")
                  else f"on-screen text failed: {t.get('onscreen_text_error')}")
            print(f"wrote {args.out}")
        elif args.cmd == "add":
            t = l4.load_json(args.template)
            video = args.reference or t.get("reference")
            if not video or not os.path.isfile(video):
                raise CLIError("the template has no reference video: pass --reference <video>")
            add_text(t, video, ocr=not args.no_ocr)
            if t.get("onscreen_text") is None:
                raise CLIError(f"on-screen text failed: {t.get('onscreen_text_error')}")
            tpl.save(t, args.template)
            print(ot.summary_text(t["onscreen_text"]))
        elif args.cmd in ("text-set", "text-edit", "text-add", "text-remove"):
            t = l4.load_json(args.template)
            sec = text_section(t)
            dur = t["template"]["duration"]
            if args.cmd == "text-set":
                ot.set_wording(sec, args.item, args.wording)
            elif args.cmd == "text-edit":
                ot.edit(sec, args.item, duration=dur, x=args.x, y=args.y, font_size=args.font_size,
                        color=args.color, box=args.box, weight=args.weight, align=args.align,
                        start=args.start, end=args.end)
            elif args.cmd == "text-add":
                if args.start is None or args.end is None:
                    raise CLIError("text-add needs --start and --end")
                ot.add_item(sec, args.wording, args.start, args.end,
                            x=args.x if args.x is not None else 0.1, y=args.y if args.y is not None else 0.1,
                            size=args.font_size or 72, color=args.color or "#ffffff",
                            weight=args.weight or "bold", align=args.align or "left", box=args.box)
            else:
                ot.remove_item(sec, args.item)
            ot.assign_slots(sec, t)
            sec["summary"] = ot.summary_line(sec)
            tpl.save(t, args.template)
            print(ot.summary_text(sec))
        elif args.cmd == "text-check":
            ws = ot.check(text_section(l4.load_json(args.template)))
            print(json.dumps(ws, indent=2) if args.json else ("\n".join(w["message"] for w in ws) or "text ok"))
        elif args.cmd == "render":
            t = l4.load_json(args.template)
            result = args.result or os.path.splitext(args.out)[0] + "_result.json"
            l4.main(["render", args.template, "-o", args.out, "--result", result, *rest])
            info = l4.load_json(result)
            crf = int(rest[rest.index("--crf") + 1]) if "--crf" in rest else 18
            info.update(render(t, os.path.abspath(args.out), text=not args.no_text,
                               placeholders=args.placeholders, crf=crf))
            tpl.save(info, result)
            print(f"on-screen text: {info['text_items']} item(s) drawn")
            for w in info["text_warnings"]:
                print("  " + w["message"])
        elif args.cmd == "show":
            print(show(l4.load_json(args.template)))
        elif args.cmd == "serve":
            serve(args.port, args.open)
        elif args.cmd == "snapshot":
            rc.snapshot(l4.load_json(args.template), args.out)
            print(f"wrote {args.out}")
    except media.FFmpegNotFound as e:
        sys.exit(f"error: {e}. Put ffmpeg and ffprobe in ~/bin or on your PATH.")
    except (CLIError, ot.TextLayerError, tpl.TemplateError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
