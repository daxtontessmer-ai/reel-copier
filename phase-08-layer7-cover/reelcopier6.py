#!/usr/bin/env python3
"""Reel Format Copier, Layer 6: voiceover sections (where someone talks, and your own takes).

  python3 reelcopier6.py voice <video | template.json> [--json] [-o vo.json]
                              find every stretch of talking in a reel
  python3 reelcopier6.py template <video> -o tpl.json [Layer 5 template options]
                              Layer 5 template + `voiceover`
  python3 reelcopier6.py add tpl.json [--reference video]          add/refresh `voiceover`
  python3 reelcopier6.py vo-take tpl.json SECTION take.m4a [--trim-in S|auto] [--offset S] [--gain DB]
  python3 reelcopier6.py vo-clear tpl.json SECTION                    drop your take
  python3 reelcopier6.py vo-edit tpl.json SECTION [--start S] [--end S]
  python3 reelcopier6.py vo-add tpl.json --start S --end S            a section the detector missed
  python3 reelcopier6.py vo-remove tpl.json SECTION
  python3 reelcopier6.py vo-check tpl.json
  python3 reelcopier6.py render tpl.json -o out.mp4 [--no-voiceover] [Layer 5 render options]
  python3 reelcopier6.py show tpl.json
  python3 reelcopier6.py serve [--port 8771] [--open]                 local page (127.0.0.1 only)
  python3 reelcopier6.py snapshot tpl.json out.html
  (text, text-set, fill, types, carousel ...: as in reelcopier5.py)

Stdlib only; needs ffmpeg + ffprobe. Layers 1b-5 are verbatim copies in this folder.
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
import reelcopier5 as l5  # noqa: E402  (vendored Layer 5, unchanged)
from layers import media  # noqa: E402
from layers import template as tpl  # noqa: E402
from layers import voiceover as vo  # noqa: E402

DEFAULT_PORT = 8771
VOICE_UPLOADS = os.path.join(rc.UPLOADS, "voice")
OWN = {"voice", "template", "add", "vo-take", "vo-clear", "vo-edit", "vo-add", "vo-remove", "vo-check",
       "render", "show", "serve", "snapshot"}


class CLIError(Exception):
    pass


def add_voiceover(t, video):
    try:
        t["voiceover"] = vo.analyze(video, t)
        t.pop("voiceover_error", None)
    except Exception as e:  # a broken later layer must never break the earlier ones
        t["voiceover"], t["voiceover_error"] = None, str(e)
    return t


def show(t):
    out = [l5.show(t), ""]
    sec = t.get("voiceover")
    if sec:
        out.append(vo.summary_text(sec))
        out += ["  " + w["message"] for w in vo.check(sec)]
    else:
        out.append("no voiceover section yet: run `reelcopier6.py add`"
                   + (f" (last error: {t['voiceover_error']})" if t.get("voiceover_error") else ""))
    return "\n".join(out)


def vo_section(t):
    if not t.get("voiceover"):
        raise CLIError("no voiceover section yet: run `reelcopier6.py add` first")
    return t["voiceover"]


def render(t, out, *, voiceover=True):
    """Mix the template's takes into an already rendered MP4."""
    sec = t.get("voiceover")
    if not voiceover or not sec or not sec.get("enabled", True):
        return {"voiceover_takes": 0, "voiceover_warnings": []}
    n = vo.overlay(out, out, sec)
    return {"voiceover_takes": n, "voiceover_warnings": vo.check(sec)}


# ---------------------------------------------------------------- web server (extends Layer 5)

def template_cached(video):
    """Layer 5's template (cached there) plus `voiceover` (cached here)."""
    t = l5.template_cached(video)
    st = os.stat(video)
    key = hashlib.sha1(f"{os.path.abspath(video)}|{st.st_size}|{st.st_mtime_ns}|voice{vo.VERSION}".encode()).hexdigest()[:16]
    cache_file = os.path.join(rc.CACHE, key + ".voice.json")
    if os.path.exists(cache_file):
        t["voiceover"] = l4.load_json(cache_file)
        vo.assign_slots(t["voiceover"], t)
        return t
    add_voiceover(t, video)
    if t.get("voiceover") is not None:
        os.makedirs(rc.CACHE, exist_ok=True)
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump(t["voiceover"], f)
    return t


def _page_section(body):
    """The reference's voiceover section with the page's edits and takes (None if the layer is off)."""
    path, _ = l4._reference(body)
    t = template_cached(path)
    sec = copy.deepcopy(t.get("voiceover"))
    opts = body.get("voiceover") or {}
    if not sec or opts.get("enabled") is False:
        return None, t
    vo.apply_page_sections(sec, opts.get("sections"), t["template"]["duration"],
                           lambda name: rc.resolve("voice", name))
    vo.assign_slots(sec, t)
    return sec, t


def render_request(body):
    """Layer 5's render (slots, loop, end card, text), then your takes."""
    sec, t = _page_section(body)   # validate before spending time on the render
    out = l5.render_request(body)
    if sec is None:
        out.update(voiceover_takes=0, voiceover_warnings=[])
        return out
    out.update(render(dict(t, voiceover=sec), out["path"]))
    side = os.path.splitext(out["path"])[0] + ".template.json"
    if os.path.isfile(side):
        saved = l4.load_json(side)
        saved["voiceover"] = sec
        tpl.save(saved, side)
    return out


def save_named_template(body):
    res = l5.save_named_template(body)
    sec, _ = _page_section(body)
    saved = l4.load_json(res["path"])
    saved["voiceover"] = sec
    tpl.save(saved, res["path"])
    return res


def take_request(body):
    """Length of an uploaded/recorded take and where the talking in it starts (for the page)."""
    path = rc.resolve("voice", body.get("name"))
    if not path:
        raise vo.VoiceoverError("take not found")
    info = vo.take_info(path)
    info["url"] = f"/media/voice/{urllib.parse.quote(os.path.basename(path))}"
    return info


def install_server_hooks():
    """Layer 5's hooks, then this layer's template/render/save, the voice uploads and /api/voiceover/take."""
    l5.install_server_hooks()
    rc.SOURCES["voice"] = VOICE_UPLOADS
    rc.UPLOAD_KINDS["voice"] = vo.TAKE_EXTS
    rc.template_cached = template_cached
    rc.render_request = render_request
    rc.save_named_template = save_named_template
    base = rc.Handler

    class Handler(base):
        server_version = "ReelCopier6/1"

        def do_POST(self):
            if self.path.split("?", 1)[0] != "/api/voiceover/take":
                return super().do_POST()
            if not self._local_only():
                return
            try:
                body = self._read_json()
                return self._send(200, take_request(body))
            except (vo.VoiceoverError, ValueError, KeyError, TypeError) as e:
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
        return l5.main(argv)   # Layer 5 (and earlier) commands, unchanged
    ap = argparse.ArgumentParser(prog="reelcopier6.py", description="Reel Format Copier, Layer 6: voiceover sections")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("voice", help="find every stretch of talking in a reel")
    p.add_argument("source", help="reference video, or a template JSON with a reference")
    p.add_argument("--json", action="store_true")
    p.add_argument("-o", "--out")

    p = sub.add_parser("template", help="Layer 5 template + voiceover section")
    p.add_argument("video")
    p.add_argument("-o", "--out", required=True)

    p = sub.add_parser("add", help="add or refresh the voiceover section")
    p.add_argument("template")
    p.add_argument("--reference")

    p = sub.add_parser("vo-take", help="use your recording for a section")
    p.add_argument("template")
    p.add_argument("section", type=int)
    p.add_argument("take")
    p.add_argument("--trim-in", default="auto", help="seconds to skip at the start of the take (default: auto, "
                                                       "skips the silence before you talk)")
    p.add_argument("--offset", type=float, default=0.0, help="start this long after the section starts")
    p.add_argument("--gain", type=float, default=0.0, help="dB")

    p = sub.add_parser("vo-clear")
    p.add_argument("template")
    p.add_argument("section", type=int)

    p = sub.add_parser("vo-edit", help="retime a section")
    p.add_argument("template")
    p.add_argument("section", type=int)
    p.add_argument("--start", type=float)
    p.add_argument("--end", type=float)

    p = sub.add_parser("vo-add", help="add a section the detector missed")
    p.add_argument("template")
    p.add_argument("--start", type=float, required=True)
    p.add_argument("--end", type=float, required=True)

    p = sub.add_parser("vo-remove")
    p.add_argument("template")
    p.add_argument("section", type=int)

    p = sub.add_parser("vo-check", help="sections without a take, takes too long")
    p.add_argument("template")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("render", help="Layer 5 render, then your voiceover takes mixed in")
    p.add_argument("template")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--no-voiceover", action="store_true", help="leave your takes out")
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
        if args.cmd == "voice":
            if args.source.endswith(".json"):
                t = l4.load_json(args.source)
                video = t.get("reference")
            else:
                t, video = None, args.source
            if not video or not os.path.isfile(video):
                raise CLIError(f"no such video: {video}")
            sec = vo.analyze(video, t)
            result = {"video": os.path.basename(video), "voiceover": sec}
            if args.out:
                tpl.save(result, args.out)
            print(json.dumps(result, indent=2) if args.json else vo.summary_text(sec))
        elif args.cmd == "template":
            l5.main(["template", args.video, "-o", args.out, *rest])
            t = l4.load_json(args.out)
            add_voiceover(t, args.video)
            tpl.save(t, args.out)
            print()
            print(vo.summary_text(t["voiceover"]) if t.get("voiceover")
                  else f"voiceover failed: {t.get('voiceover_error')}")
            print(f"wrote {args.out}")
        elif args.cmd == "add":
            t = l4.load_json(args.template)
            video = args.reference or t.get("reference")
            if not video or not os.path.isfile(video):
                raise CLIError("the template has no reference video: pass --reference <video>")
            add_voiceover(t, video)
            if t.get("voiceover") is None:
                raise CLIError(f"voiceover failed: {t.get('voiceover_error')}")
            tpl.save(t, args.template)
            print(vo.summary_text(t["voiceover"]))
        elif args.cmd in ("vo-take", "vo-clear", "vo-edit", "vo-add", "vo-remove"):
            t = l4.load_json(args.template)
            sec = vo_section(t)
            dur = t["template"]["duration"]
            if args.cmd == "vo-take":
                vo.set_take(sec, args.section, args.take, args.trim_in, args.offset, args.gain)
            elif args.cmd == "vo-clear":
                vo.clear_take(sec, args.section)
            elif args.cmd == "vo-edit":
                vo.edit(sec, args.section, args.start, args.end, duration=dur)
            elif args.cmd == "vo-add":
                vo.add_section(sec, args.start, args.end, duration=dur)
            else:
                vo.remove_section(sec, args.section)
            vo.assign_slots(sec, t)
            tpl.save(t, args.template)
            print(vo.summary_text(sec))
            for w in vo.check(sec):
                print("  " + w["message"])
        elif args.cmd == "vo-check":
            ws = vo.check(vo_section(l4.load_json(args.template)))
            print(json.dumps(ws, indent=2) if args.json else ("\n".join(w["message"] for w in ws) or "voiceover ok"))
        elif args.cmd == "render":
            t = l4.load_json(args.template)
            result = args.result or os.path.splitext(args.out)[0] + "_result.json"
            l5.main(["render", args.template, "-o", args.out, "--result", result, *rest])
            info = l4.load_json(result)
            info.update(render(t, os.path.abspath(args.out), voiceover=not args.no_voiceover))
            tpl.save(info, result)
            print(f"voiceover: {info['voiceover_takes']} take(s) mixed in")
            for w in info["voiceover_warnings"]:
                print("  " + w["message"])
        elif args.cmd == "show":
            print(show(l4.load_json(args.template)))
        elif args.cmd == "serve":
            serve(args.port, args.open)
        elif args.cmd == "snapshot":
            t = l4.load_json(args.template)
            out_dir = os.path.dirname(os.path.abspath(args.out))
            for v in (t.get("voiceover") or {}).get("sections", []):
                if v.get("take"):   # the page plays your take next to the snapshot
                    v["take"]["url"] = urllib.parse.quote(os.path.relpath(v["take"]["path"], out_dir).replace(os.sep, "/"))
            rc.snapshot(t, args.out)
            print(f"wrote {args.out}")
    except media.FFmpegNotFound as e:
        sys.exit(f"error: {e}. Put ffmpeg and ffprobe in ~/bin or on your PATH.")
    except (CLIError, vo.VoiceoverError, tpl.TemplateError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
