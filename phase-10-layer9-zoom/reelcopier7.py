#!/usr/bin/env python3
"""Reel Format Copier, Layer 7: cover frame (pick the best cover from your render, suggest the top 3).

  python3 reelcopier7.py cover <video | render_result.json> [--template tpl.json] [--json] [-o cover.json]
                              score the frames of a render (or any reel) and write the top 3 covers
  python3 reelcopier7.py cover-choose <video | render_result.json> RANK      use suggestion 1, 2 or 3
  python3 reelcopier7.py cover-choose <video | render_result.json> --at S    use the frame at S seconds
  python3 reelcopier7.py template <video> -o tpl.json [Layer 6 template options]   + `cover` settings
  python3 reelcopier7.py render tpl.json -o out.mp4 [--no-cover-pick] [Layer 6 render options]
                              Layer 6 render, then out_cover.jpg = the best frame, out_cover_1..3.jpg
  python3 reelcopier7.py serve [--port 8772] [--open]                 local page (127.0.0.1 only)
  python3 reelcopier7.py snapshot tpl.json out.html [--render out.mp4]
  (voice, vo-take, text, fill, types, carousel ...: as in reelcopier6.py)

Files next to a video: <video>_cover.jpg (the cover you use), <video>_cover_1..3.jpg (the suggestions)
and <video>_cover.json (the scores, and which one is chosen).

Stdlib only; needs ffmpeg + ffprobe. Layers 1b-6 are verbatim copies in this folder.
"""

import argparse
import json
import os
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import reelcopier1b as rc  # noqa: E402  (vendored Layer 1b, unchanged)
import reelcopier4 as l4  # noqa: E402  (vendored Layer 4, unchanged)
import reelcopier6 as l6  # noqa: E402  (vendored Layer 6, unchanged)
from layers import cover as cv  # noqa: E402
from layers import media  # noqa: E402
from layers import template as tpl  # noqa: E402

DEFAULT_PORT = 8772
OWN = {"cover", "cover-choose", "template", "render", "serve", "snapshot"}


class CLIError(Exception):
    pass


def settings_section():
    """The template's `cover` section: the layer's settings (the picks belong to each render)."""
    return {"version": cv.VERSION, "enabled": True, "weights": dict(cv.WEIGHTS), "per_second": cv.PER_SECOND,
            "criteria": ["sharp", "well lit", "face or clear subject", "readable text", "nothing cut off"],
            "note": "suggestions are made from each render: see <render>_cover.json"}


def sidecar(video, folder=None):
    return cv.cover_paths(video, folder=folder)[0][:-len(".jpg")] + ".json"


def pick(video, template=None, *, mode=None, blend=0.0, images=True, folder=None):
    """Analyse a video, write the cover images and <video>_cover.json (next to it, or in `folder`)."""
    sec = cv.analyze(video, template, mode=mode, blend=blend)
    if images:
        cv.write_images(sec, video, folder)
    if folder:
        os.makedirs(folder, exist_ok=True)
    tpl.save(sec, sidecar(video, folder))
    return sec


def _source(path):
    """(video, render info or None) from a video path or a render's _result.json."""
    if path.endswith(".json"):
        info = l4.load_json(path)
        video = info.get("path")
        if not video or not os.path.isfile(video):
            raise CLIError(f"{path} names no existing video (expected a render _result.json)")
        return video, info
    if not os.path.isfile(path):
        raise CLIError(f"no such video: {path}")
    return path, None


def render(t, out, info):
    """Pick the cover of a finished render (CLI and page). Adds `cover`/`cover_layer` to info."""
    if (t.get("cover") or {}).get("enabled") is False:
        info["cover_layer"] = None
        return info
    try:
        sec = pick(out, t, mode=info.get("mode"), blend=info.get("blend") or 0.0)
        info["cover"] = sec["cover"]
        info["cover_layer"] = sec
    except cv.CoverError as e:   # keep Layer 1b's cover; a broken later layer never breaks the render
        info["cover_layer"], info["cover_error"] = None, str(e)
    return info


# ---------------------------------------------------------------- web server (extends Layer 6)

def _brief(sec, base_url):
    keep = ("rank", "frame", "time", "slot", "score", "scores", "reasons", "problems", "face", "subject")
    return {"summary": sec["summary"], "chosen": sec.get("chosen"), "custom": sec.get("custom"),
            "weights": sec["weights"], "fps": sec["fps"],
            "top": [dict({k: c.get(k) for k in keep},
                         url=base_url + urllib.parse.quote(os.path.basename(c["image"])))
                    for c in sec["top"]],
            "scores": sec["scores"]}


def render_request(body):
    """Layer 6's render (slots, loop, end card, text, voiceover), then the cover pick."""
    out = l6.render_request(body)
    if (body.get("cover") or {}).get("enabled") is False:
        out["cover_layer"] = None
        return out
    side = os.path.splitext(out["path"])[0] + ".template.json"
    t = l4.load_json(side) if os.path.isfile(side) else l6.template_cached(l4._reference(body)[0])
    render(t, out["path"], out)
    if out.get("cover_layer"):
        sec = out["cover_layer"]
        out["cover_layer"] = _brief(sec, "/media/render/")
        out["cover"] = f"/media/render/{urllib.parse.quote(os.path.basename(sec['cover']))}?v={sec['chosen']}"
        out["render_name"] = os.path.basename(out["path"])
    return out


def choose_request(body):
    """The page's "use this cover" button: {render: <mp4 name>, rank: 1-3} or {render, at: seconds}."""
    video = rc.resolve("render", body.get("render"))
    if not video or not os.path.isfile(sidecar(video)):
        raise cv.CoverError("render not found")
    sec = l4.load_json(sidecar(video))
    if body.get("at") is not None:
        cv.choose(sec, video=video, at=float(body["at"]))
    else:
        cv.choose(sec, rank=int(body.get("rank") or 0), video=video)
    tpl.save(sec, sidecar(video))
    tag = sec.get("chosen") or f"t{sec['custom']['frame']}"
    return {"cover": f"/media/render/{urllib.parse.quote(os.path.basename(sec['cover']))}?v={tag}",
            "chosen": sec.get("chosen"), "custom": sec.get("custom")}


def install_server_hooks():
    """Layer 6's hooks, then this layer's render and /api/cover/choose."""
    l6.install_server_hooks()
    rc.render_request = render_request
    base = rc.Handler

    class Handler(base):
        server_version = "ReelCopier7/1"

        def do_POST(self):
            if self.path.split("?", 1)[0] != "/api/cover/choose":
                return super().do_POST()
            if not self._local_only():
                return
            try:
                return self._send(200, choose_request(self._read_json()))
            except (cv.CoverError, ValueError, KeyError, TypeError) as e:
                return self._send(400, {"error": str(e)})
            except Exception as e:
                return self._send(500, {"error": str(e)})

    rc.Handler = Handler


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
        return l6.main(argv)   # Layer 6 (and earlier) commands, unchanged
    ap = argparse.ArgumentParser(prog="reelcopier7.py", description="Reel Format Copier, Layer 7: cover frame")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("cover", help="score a render's frames and suggest the top 3 covers")
    p.add_argument("source", help="video (your render, or any reel), or a render's _result.json")
    p.add_argument("--template", help="the template that was rendered (slot timing, end card, text)")
    p.add_argument("--json", action="store_true")
    p.add_argument("-o", "--out", help="also write the cover section here")
    p.add_argument("--no-images", action="store_true", help="scores only, no JPGs")
    p.add_argument("--dir", help="write the JPGs and _cover.json here instead of next to the video")

    p = sub.add_parser("cover-choose", help="use suggestion RANK, or the frame at --at seconds, as the cover")
    p.add_argument("source", help="video or render _result.json (after `cover` or `render`)")
    p.add_argument("rank", type=int, nargs="?")
    p.add_argument("--at", type=float)
    p.add_argument("--dir", help="where `cover --dir` wrote them")

    p = sub.add_parser("template", help="Layer 6 template + cover settings")
    p.add_argument("video")
    p.add_argument("-o", "--out", required=True)

    p = sub.add_parser("render", help="Layer 6 render, then pick the best cover and the top 3")
    p.add_argument("template")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--no-cover-pick", action="store_true", help="keep Layer 1b's cover (middle of slot 1)")
    p.add_argument("--result", help="write the render info as JSON here")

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
        if args.cmd == "cover":
            video, info = _source(args.source)
            t = l4.load_json(args.template) if args.template else None
            if t is None and info:
                side = os.path.splitext(video)[0] + ".template.json"
                t = l4.load_json(side) if os.path.isfile(side) else None
            info = info or {}
            sec = pick(video, t, mode=info.get("mode"), blend=info.get("blend") or 0.0, images=not args.no_images, folder=args.dir)
            if args.out:
                tpl.save(sec, args.out)
            print(json.dumps(sec, indent=2) if args.json else cv.summary_text(sec))
            if not args.json and not args.no_images:
                print(f"wrote {sec['cover']} (+ _cover_1..{len(sec['top'])}.jpg, "
                      f"{os.path.basename(sidecar(video, args.dir))})")
        elif args.cmd == "cover-choose":
            video, _ = _source(args.source)
            side = sidecar(video, args.dir)
            if not os.path.isfile(side):
                raise CLIError(f"no cover suggestions for {os.path.basename(video)} yet: run `reelcopier7.py cover` first")
            if (args.rank is None) == (args.at is None):
                raise CLIError("give a suggestion number (1-3) or --at SECONDS")
            sec = l4.load_json(side)
            cv.choose(sec, rank=args.rank, video=video, at=args.at)
            tpl.save(sec, side)
            print(cv.summary_text(sec))
            print(f"wrote {sec['cover']}")
        elif args.cmd == "template":
            l6.main(["template", args.video, "-o", args.out, *rest])
            t = l4.load_json(args.out)
            t["cover"] = settings_section()
            tpl.save(t, args.out)
            print("cover: on (the best frame of each render becomes its cover; top 3 suggested)")
        elif args.cmd == "render":
            t = l4.load_json(args.template)
            result = args.result or os.path.splitext(args.out)[0] + "_result.json"
            l6.main(["render", args.template, "-o", args.out, "--result", result, *rest])
            info = l4.load_json(result)
            if args.no_cover_pick:
                info["cover_layer"] = None
            else:
                render(t, os.path.abspath(args.out), info)
            tpl.save(info, result)
            if info.get("cover_layer"):
                print(cv.summary_text(info["cover_layer"]))
                print(f"cover {info['cover']}")
            elif info.get("cover_error"):
                print(f"cover pick failed ({info['cover_error']}); kept the middle of slot 1")
        elif args.cmd == "serve":
            serve(args.port, args.open)
        elif args.cmd == "snapshot":
            t = l4.load_json(args.template)
            if args.render:
                video, _ = _source(args.render)
                if not os.path.isfile(sidecar(video)):
                    raise CLIError(f"no cover suggestions for {os.path.basename(video)}: run `cover` first")
                out_dir = os.path.dirname(os.path.abspath(args.out))
                rel = urllib.parse.quote(os.path.relpath(os.path.dirname(os.path.abspath(video)), out_dir)
                                         .replace(os.sep, "/")) + "/"
                sec = l4.load_json(sidecar(video))
                t["cover_render"] = dict(_brief(sec, rel), video=rel + urllib.parse.quote(os.path.basename(video)),
                                         cover=rel + urllib.parse.quote(os.path.basename(sec["cover"])))
            l6.main(["snapshot", args.template, args.out]) if not args.render else _snapshot(t, args.out)
        return 0
    except media.FFmpegNotFound as e:
        sys.exit(f"error: {e}. Put ffmpeg and ffprobe in ~/bin or on your PATH.")
    except (CLIError, cv.CoverError, tpl.TemplateError) as e:
        sys.exit(f"error: {e}")


def _snapshot(t, out):
    for v in (t.get("voiceover") or {}).get("sections", []):   # as in Layer 6's snapshot
        if v.get("take"):
            v["take"]["url"] = urllib.parse.quote(os.path.relpath(v["take"]["path"], os.path.dirname(os.path.abspath(out)))
                                                  .replace(os.sep, "/"))
    rc.snapshot(t, out)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
