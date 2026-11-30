#!/usr/bin/env python3
"""Reel Format Copier, Layer 8: sound effect markers (where effects hit, what type, filled from a CC0 library).

  python3 reelcopier8.py sfx <video | template.json> [--json] [-o sfx.json]
                              find the whooshes, booms, clicks and risers in a reel
  python3 reelcopier8.py sfx-library [--json] [--build]       the built-in CC0 sounds
  python3 reelcopier8.py template <video> -o tpl.json [Layer 7 template options]   + `sfx`
  python3 reelcopier8.py add tpl.json [--reference video]     add/refresh `sfx`
  python3 reelcopier8.py sfx-set tpl.json FX [--sound ID | --file my.wav] [--type T] [--at S] [--gain DB]
  python3 reelcopier8.py sfx-add tpl.json --type T --at S     an effect the detector missed
  python3 reelcopier8.py sfx-remove tpl.json FX
  python3 reelcopier8.py sfx-off tpl.json | sfx-on tpl.json   turn the layer off/on for this template
  python3 reelcopier8.py render tpl.json -o out.mp4 [--no-sfx] [Layer 7 render options]
                              Layer 7 render, then the effects' sounds mixed in at the same moments
  python3 reelcopier8.py show tpl.json
  python3 reelcopier8.py serve [--port 8773] [--open]         local page (127.0.0.1 only)
  python3 reelcopier8.py snapshot tpl.json out.html [--render out.mp4]
  (cover, voice, vo-take, text, fill, types, carousel ...: as in reelcopier7.py)

`--at` is when the effect *hits*: a whoosh's loudest point, a boom's or click's onset, a riser's end.

Stdlib only; needs ffmpeg + ffprobe. Layers 1b-7 are verbatim copies in this folder.
"""

import argparse
import copy
import hashlib
import json
import os
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import reelcopier1b as rc  # noqa: E402  (vendored Layer 1b, unchanged)
import reelcopier4 as l4  # noqa: E402  (vendored Layer 4, unchanged)
import reelcopier6 as l6  # noqa: E402  (vendored Layer 6, unchanged)
import reelcopier7 as l7  # noqa: E402  (vendored Layer 7, unchanged)
from layers import media  # noqa: E402
from layers import sfx  # noqa: E402
from layers import sfx_library as lib  # noqa: E402
from layers import template as tpl  # noqa: E402

DEFAULT_PORT = 8773
SFX_UPLOADS = os.path.join(rc.UPLOADS, "sfx")
OWN = {"sfx", "sfx-library", "template", "add", "sfx-set", "sfx-add", "sfx-remove", "sfx-off", "sfx-on",
       "render", "show", "serve", "snapshot"}


class CLIError(Exception):
    pass


def add_sfx(t, video):
    try:
        t["sfx"] = sfx.analyze(video, t)
        t.pop("sfx_error", None)
    except Exception as e:  # a broken later layer must never break the earlier ones
        t["sfx"], t["sfx_error"] = None, str(e)
    return t


def section(t):
    if not t.get("sfx"):
        raise CLIError("no sfx section yet: run `reelcopier8.py add` first")
    return t["sfx"]


def show(t):
    out = [l6.show(t), ""]
    sec = t.get("sfx")
    if sec:
        out.append(("" if sec.get("enabled", True) else "[sfx layer OFF] ") + sfx.summary_text(sec))
        out += ["  " + w["message"] for w in sfx.check(sec)]
    else:
        out.append("no sfx section yet: run `reelcopier8.py add`"
                   + (f" (last error: {t['sfx_error']})" if t.get("sfx_error") else ""))
    return "\n".join(out)


def render(t, out, *, enabled=True):
    """Mix the template's sound effects into an already rendered MP4 (only inside the copied format)."""
    sec = t.get("sfx")
    if not enabled or not sec or not sec.get("enabled", True):
        return {"sfx_placed": [], "sfx_warnings": []}
    places = sfx.overlay(out, out, sec, limit=t["template"]["duration"])
    return {"sfx_placed": places, "sfx_warnings": sfx.check(sec)}


def library_listing(base_url=None):
    out = []
    for s in lib.sounds():
        d = {k: s[k] for k in ("id", "type", "name", "duration", "anchor", "description", "license")}
        if base_url is not None:
            d["url"] = base_url + urllib.parse.quote(s["file"])
        out.append(d)
    return out


# ---------------------------------------------------------------- web server (extends Layer 7)

def template_cached(video):
    """Layer 7's template (cached there) plus `sfx` (cached here) and the library for the page."""
    t = l6.template_cached(video)
    st = os.stat(video)
    key = hashlib.sha1(f"{os.path.abspath(video)}|{st.st_size}|{st.st_mtime_ns}|sfx{sfx.VERSION}".encode()).hexdigest()[:16]
    cache_file = os.path.join(rc.CACHE, key + ".sfx.json")
    if os.path.exists(cache_file):
        t["sfx"] = l4.load_json(cache_file)
        sfx.assign_slots(t["sfx"], t)
    else:
        add_sfx(t, video)
        if t.get("sfx") is not None:
            os.makedirs(rc.CACHE, exist_ok=True)
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(t["sfx"], f)
    t["sfx_library"] = library_listing("/media/sfxlib/")
    return t


def _page_section(body):
    """The reference's sfx section with the page's edits (None if the layer is off)."""
    path, _ = l4._reference(body)
    t = template_cached(path)
    sec = copy.deepcopy(t.get("sfx"))
    opts = body.get("sfx") or {}
    if not sec or opts.get("enabled") is False:
        return None, t
    sfx.apply_page_hits(sec, opts.get("hits"), t["template"]["duration"], lambda name: rc.resolve("sfx", name))
    sfx.assign_slots(sec, t)
    return sec, t


def render_request(body):
    """Layer 7's render (slots, loop, end card, text, voiceover, cover), then the sound effects."""
    sec, t = _page_section(body)   # validate before spending time on the render
    out = l7.render_request(body)
    if sec is None:
        out.update(sfx_placed=[], sfx_warnings=[])
        return out
    out.update(render(dict(t, sfx=sec), out["path"]))
    side = os.path.splitext(out["path"])[0] + ".template.json"
    if os.path.isfile(side):
        saved = l4.load_json(side)
        saved["sfx"] = sec
        tpl.save(saved, side)
    return out


def save_named_template(body):
    res = l6.save_named_template(body)
    sec, _ = _page_section(body)
    saved = l4.load_json(res["path"])
    saved["sfx"] = sec
    tpl.save(saved, res["path"])
    return res


def install_server_hooks():
    """Layer 7's hooks, then this layer's template/render/save, the library and your own sound uploads."""
    l7.install_server_hooks()
    lib.sounds()                                   # build the library before the first request
    rc.SOURCES["sfxlib"] = lib.DIR
    rc.SOURCES["sfx"] = SFX_UPLOADS
    rc.UPLOAD_KINDS["sfx"] = media.AUDIO_EXTS
    rc.template_cached = template_cached
    rc.render_request = render_request
    rc.save_named_template = save_named_template
    base = rc.Handler

    class Handler(base):
        server_version = "ReelCopier8/1"

        def do_GET(self):
            if self.path.split("?", 1)[0] != "/api/sfx/library":
                return super().do_GET()
            if not self._local_only():
                return
            return self._send(200, library_listing("/media/sfxlib/"))

    rc.Handler = Handler   # (a bad sfx edit is a ValueError: Layer 1b's /api/render answers 400)


def serve(port, open_browser=False):
    install_server_hooks()
    rc.serve(port, open_browser)


def make_server(port):
    install_server_hooks()
    return rc.make_server(port)


# ---------------------------------------------------------------- CLI

def _with_library_urls(t, out):
    """Copy of t whose sounds have URLs relative to the snapshot (the page plays them in the preview)."""
    t = copy.deepcopy(t)
    out_dir = os.path.dirname(os.path.abspath(out))

    def rel(p):
        return urllib.parse.quote(os.path.relpath(p, out_dir).replace(os.sep, "/"))
    t["sfx_library"] = [dict(s, url=rel(os.path.join(lib.DIR, s["id"] + ".wav"))) for s in library_listing()]
    for h in (t.get("sfx") or {}).get("hits", []):
        if (h.get("sound") or {}).get("path"):
            h["sound"]["url"] = rel(h["sound"]["path"])
    return t


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in OWN and argv[0] not in ("-h", "--help"):
        return l7.main(argv)   # Layer 7 (and earlier) commands, unchanged
    ap = argparse.ArgumentParser(prog="reelcopier8.py", description="Reel Format Copier, Layer 8: sound effect markers")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("sfx", help="find the sound effects in a reel")
    p.add_argument("source", help="reference video, or a template JSON with a reference")
    p.add_argument("--json", action="store_true")
    p.add_argument("-o", "--out")
    p.add_argument("--rejected", action="store_true", help="also list what was heard but isn't an effect, and why")

    p = sub.add_parser("sfx-library", help="list the built-in CC0 sounds")
    p.add_argument("--json", action="store_true")
    p.add_argument("--build", action="store_true", help="(re)write the sound files")

    p = sub.add_parser("template", help="Layer 7 template + sfx section")
    p.add_argument("video")
    p.add_argument("-o", "--out", required=True)

    p = sub.add_parser("add", help="add or refresh the sfx section")
    p.add_argument("template")
    p.add_argument("--reference")

    p = sub.add_parser("sfx-set", help="change an effect: its sound, type, timing or loudness")
    p.add_argument("template")
    p.add_argument("fx", type=int)
    p.add_argument("--sound", help="library sound id (see sfx-library)")
    p.add_argument("--file", help="your own sound file instead")
    p.add_argument("--auto", action="store_true", help="back to the library's closest match")
    p.add_argument("--type", choices=sfx.TYPES)
    p.add_argument("--at", type=float, help="when it hits (s)")
    p.add_argument("--gain", type=float, help="dB")

    p = sub.add_parser("sfx-add", help="add an effect the detector missed")
    p.add_argument("template")
    p.add_argument("--type", choices=sfx.TYPES, required=True)
    p.add_argument("--at", type=float, required=True, help="when it hits (s)")

    p = sub.add_parser("sfx-remove")
    p.add_argument("template")
    p.add_argument("fx", type=int)

    for name in ("sfx-off", "sfx-on"):
        p = sub.add_parser(name)
        p.add_argument("template")

    p = sub.add_parser("render", help="Layer 7 render, then the sound effects mixed in")
    p.add_argument("template")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--no-sfx", action="store_true", help="leave the sound effects out")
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
        if args.cmd == "sfx":
            if args.source.endswith(".json"):
                t = l4.load_json(args.source)
                video = t.get("reference")
            else:
                t, video = None, args.source
            if not video or not os.path.isfile(video):
                raise CLIError(f"no such video: {video}")
            sec = sfx.analyze(video, t)
            result = {"video": os.path.basename(video), "sfx": sec}
            if args.out:
                tpl.save(result, args.out)
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print(sfx.summary_text(sec))
                if args.rejected:
                    for r in sec["rejected"]:
                        print(f"  not an effect: {r['start']:.2f}-{r['end']:.2f} s ({r['jump_db']:+.1f} dB): {r['reason']}")
        elif args.cmd == "sfx-library":
            if args.build:
                lib.build(force=True)
                lib._cache.clear()
            ls = library_listing()
            if args.json:
                print(json.dumps(ls, indent=2))
            else:
                for s in ls:
                    print(f"{s['id']:<14} {s['type']:<7} {s['duration']:5.2f} s  hits at {s['anchor']:.2f} s  "
                          f"{s['name']}: {s['description']}")
                print(f"{len(ls)} sounds in {lib.DIR} ({lib.LICENSE}, made by layers/sfx_library.py)")
        elif args.cmd == "template":
            l7.main(["template", args.video, "-o", args.out, *rest])
            t = l4.load_json(args.out)
            add_sfx(t, args.video)
            tpl.save(t, args.out)
            print(sfx.summary_text(t["sfx"]) if t.get("sfx") else f"sfx failed: {t.get('sfx_error')}")
            print(f"wrote {args.out}")
        elif args.cmd == "add":
            t = l4.load_json(args.template)
            video = args.reference or t.get("reference")
            if not video or not os.path.isfile(video):
                raise CLIError("the template has no reference video: pass --reference <video>")
            add_sfx(t, video)
            if t.get("sfx") is None:
                raise CLIError(f"sfx failed: {t.get('sfx_error')}")
            tpl.save(t, args.template)
            print(sfx.summary_text(t["sfx"]))
        elif args.cmd in ("sfx-set", "sfx-add", "sfx-remove", "sfx-off", "sfx-on"):
            t = l4.load_json(args.template)
            sec = section(t)
            dur = t["template"]["duration"]
            if args.cmd == "sfx-set":
                if args.sound and args.file:
                    raise CLIError("give --sound or --file, not both")
                sfx.edit(sec, args.fx, kind=args.type, at=args.at, duration=dur)
                if args.auto:
                    h = sfx._find(sec, args.fx)
                    h["sound"] = {"gain_db": (h.get("sound") or {}).get("gain_db", 0.0), "auto": True}
                sfx.edit(sec, args.fx, sound=args.sound, file=args.file, gain_db=args.gain)
            elif args.cmd == "sfx-add":
                h = sfx.add_hit(sec, args.type, args.at, dur)
                print(f"added FX{h['id']}")
            elif args.cmd == "sfx-remove":
                sfx.remove_hit(sec, args.fx)
            else:
                sec["enabled"] = args.cmd == "sfx-on"
            sfx.assign_slots(sec, t)
            tpl.save(t, args.template)
            print(("" if sec.get("enabled", True) else "[sfx layer OFF] ") + sfx.summary_text(sec))
            for w in sfx.check(sec):
                print("  " + w["message"])
        elif args.cmd == "render":
            t = l4.load_json(args.template)
            result = args.result or os.path.splitext(args.out)[0] + "_result.json"
            l7.main(["render", args.template, "-o", args.out, "--result", result, *rest])
            info = l4.load_json(result)
            try:
                info.update(render(t, os.path.abspath(args.out), enabled=not args.no_sfx))
            except (sfx.SfxError, RuntimeError) as e:   # the video is fine; say why it has no effects
                info.update(sfx_placed=[], sfx_warnings=[], sfx_error=str(e))
            info["sfx_layer"] = None if args.no_sfx or not t.get("sfx") else copy.deepcopy(t["sfx"])
            tpl.save(info, result)
            if info.get("sfx_error"):
                print(f"sound effects failed ({info['sfx_error']}); the render has none")
            else:
                print(f"sound effects: {len(info['sfx_placed'])} mixed in")
            for w in info["sfx_warnings"]:
                print("  " + w["message"])
        elif args.cmd == "show":
            print(show(l4.load_json(args.template)))
        elif args.cmd == "serve":
            serve(args.port, args.open)
        elif args.cmd == "snapshot":
            t = _with_library_urls(l4.load_json(args.template), args.out)
            tmp = args.out + ".tpl.json"
            tpl.save(t, tmp)
            try:
                l7.main(["snapshot", tmp, args.out] + (["--render", args.render] if args.render else []))
            finally:
                os.remove(tmp)
        return 0
    except media.FFmpegNotFound as e:
        sys.exit(f"error: {e}. Put ffmpeg and ffprobe in ~/bin or on your PATH.")
    except (CLIError, sfx.SfxError, tpl.TemplateError, ValueError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
