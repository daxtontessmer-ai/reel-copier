#!/usr/bin/env python3
"""Reel Format Copier, Layer 4: photo or video (+ the carousel add-on).

Reels:
  python3 reelcopier4.py types <video | template.json | cuts.json> [--reference video]
                              [--json] [-o types.json]              PHOTO / VIDEO per slot
  python3 reelcopier4.py template <video> -o tpl.json [--beats] [--end-text T] [--no-hook] [--no-loop]
                              Layer 1b template + hook (L2) + loop (L3) + `media_type` (L4)
  python3 reelcopier4.py add tpl.json [--reference video]          add/refresh `media_type`
  python3 reelcopier4.py assume tpl.json SLOT photo|video|auto     override one slot's label
  python3 reelcopier4.py fill tpl.json SLOT FILE [--in S]          fill + wrong-type/too-short check
  python3 reelcopier4.py check tpl.json [--json] [--quick]         check every filled slot
  python3 reelcopier4.py show tpl.json
  python3 reelcopier4.py render tpl.json -o out.mp4 [--strict] [--result r.json]
                              [Layer 3 --mode/--blend, end card options]
  python3 reelcopier4.py serve [--port 8769] [--open]               local page (127.0.0.1 only)
  python3 reelcopier4.py snapshot tpl.json out.html

Carousels (swipe-left photo posts):
  python3 reelcopier4.py carousel make SLIDE... -o c.json [--crop X,Y,W,H] [--name N]
  python3 reelcopier4.py carousel show c.json
  python3 reelcopier4.py carousel text c.json SLIDE BLOCK "your wording"   (\\n = new line)
  python3 reelcopier4.py carousel add-text c.json SLIDE "wording" [--x --y --size --color]
  python3 reelcopier4.py carousel fill c.json SLIDE photo.jpg
  python3 reelcopier4.py carousel clear c.json SLIDE
  python3 reelcopier4.py carousel export c.json -o DIR [--png] [--placeholders] [--sheet compare.jpg]
  python3 reelcopier4.py carousel snapshot c.json out.html

Stdlib only; needs ffmpeg + ffprobe. Layer 1 runs read-only from ../phase-01-layer1-cuts;
Layers 1b, 2 and 3 are verbatim copies in this folder. No network calls, no OCR.
"""

import argparse
import hashlib
import html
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
import reelcopier3 as l3  # noqa: E402  (vendored Layer 3, unchanged)
from layers import carousel as car  # noqa: E402
from layers import loop as loop_layer  # noqa: E402
from layers import loop_render  # noqa: E402
from layers import media  # noqa: E402
from layers import media_type as mt  # noqa: E402
from layers import template as tpl  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
SLIDE_UPLOADS = os.path.join(rc.UPLOADS, "slides")
CAROUSELS = os.path.join(rc.OUTPUTS, "carousels")


class CLIError(Exception):
    pass


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def add_media_type(t, video):
    t["media_type"] = mt.analyze(video, t)
    return t


def assume_value(v):
    return None if v in (None, "", "auto") else v


def show(t):
    out = [l3.show(t)] if (t.get("loop") or t.get("hook")) else ([tpl.summary(t)] if "template" in t else [])
    out.append("")
    if t.get("media_type"):
        out.append(mt.summary_text(t["media_type"]))
        if any(s.get("fill") for s in t["template"]["slots"]):
            out.append(mt.warnings_text(mt.check_template(t, deep=False)))
    else:
        out.append("no media_type section yet: run `reelcopier4.py add`")
    return "\n".join(out).strip("\n")


def warnings_for_render(t, deep=True):
    try:
        return mt.check_template(t, deep=deep)
    except Exception as e:  # Layer 4 failing must not stop a render
        return [{"slot": 0, "code": "check_failed", "level": "info", "message": f"photo/video check failed: {e}"}]


# ---------------------------------------------------------------- web server (extends Layer 3)

def template_cached(video):
    """Layer 3's template (1b + hook + loop, cached there) plus `media_type` (cached here)."""
    t = l3.template_cached(video)
    st = os.stat(video)
    key = hashlib.sha1(f"{os.path.abspath(video)}|{st.st_size}|{st.st_mtime_ns}|media"
                       f"{mt.VERSION}".encode()).hexdigest()[:16]
    cache_file = os.path.join(rc.CACHE, key + ".media.json")
    if os.path.exists(cache_file):
        t["media_type"] = load_json(cache_file)
    else:
        try:
            t["media_type"] = mt.analyze(video, t, overrides={})
        except Exception as e:  # a broken later layer must never break the earlier ones
            t["media_type"] = None
            t["media_type_error"] = str(e)
            return t
        os.makedirs(rc.CACHE, exist_ok=True)
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump(t["media_type"], f)
    return t


def _apply_assume(t, body):
    for k, v in ((body or {}).get("media_assume") or {}).items():
        if t.get("media_type"):
            mt.set_override(t["media_type"], int(k), assume_value(v))


def _reference(body):
    ref = body.get("reference") or {}
    path = rc.resolve(ref.get("src"), ref.get("name"))
    if not path:
        raise tpl.TemplateError("reference video not found")
    return path, ref


def media_assume_request(body):
    path, _ = _reference(body)
    t = template_cached(path)
    if not t.get("media_type"):
        raise tpl.TemplateError("no photo/video analysis for this reel")
    _apply_assume(t, body)
    return t["media_type"]


def media_check_request(body):
    """Fill warnings for the page's current fills (including the 'looks still' check)."""
    path, _ = _reference(body)
    t = template_cached(path)
    if not t.get("media_type"):
        return {"warnings": []}
    _apply_assume(t, body)
    for key, f in (body.get("fills") or {}).items():
        clip = rc.resolve("clip", f.get("name"))
        if not clip:
            raise tpl.TemplateError(f"slot {key}: clip not found")
        tpl.fill(t, int(key), clip, float(f.get("in") or 0.0))
    return {"warnings": mt.check_template(t, deep=bool(body.get("deep", True)))}


def render_request(body):
    """Layer 3's render, plus the Layer 4 fill check in the result."""
    warnings = []
    if (body.get("media") or {}).get("enabled", True):
        try:
            warnings = media_check_request(dict(body, deep=False))["warnings"]
        except tpl.TemplateError:
            raise
        except Exception as e:
            warnings = [{"slot": 0, "code": "check_failed", "level": "info", "message": str(e)}]
    out = l3.render_request(body)
    out["media_warnings"] = warnings
    return out


def save_named_template(body):
    """Layer 3's save (hook wording, loop plan) plus the photo/video overrides."""
    res = l3.save_named_template(body)
    t = load_json(res["path"])
    path, _ = _reference(body)
    t["media_type"] = template_cached(path).get("media_type")
    if t["media_type"]:
        _apply_assume(t, body)
    tpl.save(t, res["path"])
    return res


# ---- carousel endpoints

def list_slides():
    if not os.path.isdir(SLIDE_UPLOADS):
        return []
    return [{"src": "slide", "name": n, "url": f"/media/slide/{urllib.parse.quote(n)}"}
            for n in sorted(os.listdir(SLIDE_UPLOADS))
            if n.lower().endswith(media.IMAGE_EXTS) and not n.startswith(".")]


def _with_urls(c):
    for s in c["carousel"]["slides"]:
        s["url"] = f"/media/slide/{urllib.parse.quote(os.path.basename(s['source']))}"
        if s.get("fill"):
            s["fill"]["url"] = f"/media/clip/{urllib.parse.quote(os.path.basename(s['fill']['path']))}"
    return c


def carousel_analyze_request(body):
    names = body.get("slides") or []
    paths = []
    for n in names:
        p = rc.resolve("slide", n)
        if not p:
            raise car.CarouselError(f"slide not found: {n}")
        paths.append(p)
    crop = car.parse_crop(body["crop"]) if body.get("crop") else None
    return _with_urls(car.build(paths, crop=crop, name=str(body.get("name") or "")[:80]))


def _carousel_from_body(body):
    """The page sends back the analysed carousel with its edits (wording, fills)."""
    c = body.get("carousel") or {}
    if "carousel" not in c:
        raise car.CarouselError("no carousel in the request")
    for s in c["carousel"]["slides"]:
        src = rc.resolve("slide", os.path.basename(s.get("source", "")))
        if not src:
            raise car.CarouselError(f"slide {s.get('index')}: source not found")
        s["source"] = src
        f = s.get("fill")
        if f:
            p = rc.resolve("clip", f.get("name") or os.path.basename(f.get("path", "")))
            if not p:
                raise car.CarouselError(f"slide {s['index']}: photo not found")
            s["fill"] = {"path": p, "kind": "photo"}
        for b in s.get("text", []):
            if b.get("wording") is not None:
                b["wording"] = str(b["wording"])[:500]
    return c


def carousel_export_request(body):
    c = _carousel_from_body(body)
    stem = rc.safe_filename(c["carousel"].get("name") or "carousel", "carousel").replace(" ", "_")
    prefix = f"{stem}_{time.strftime('%Y%m%d-%H%M%S')}_"
    fmt = "png" if body.get("format") == "png" else "jpg"
    res = car.export(c, CAROUSELS, fmt=fmt, placeholders=bool(body.get("placeholders")), prefix=prefix)
    car.save(c, os.path.join(CAROUSELS, prefix + "carousel.json"))
    res["urls"] = [f"/media/carousel/{urllib.parse.quote(os.path.basename(f))}" for f in res["files"]]
    return res


def carousel_save_request(body):
    name = rc.safe_filename(body.get("name"), "")
    if not name:
        raise car.CarouselError("template needs a name")
    c = _carousel_from_body(body)
    c["carousel"]["name"] = name
    out = os.path.join(rc.TEMPLATES, name + ".carousel.json")
    car.save(c, out)
    return {"path": out}


class Handler(l3.Handler):
    server_version = "ReelCopier4/1"
    posts = {"/api/media-assume": media_assume_request, "/api/media-check": media_check_request,
             "/api/carousel/analyze": carousel_analyze_request,
             "/api/carousel/export": carousel_export_request,
             "/api/carousel/save": carousel_save_request}

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/carousel", "/carousel.html"):
            if not self._local_only():
                return
            with open(os.path.join(rc.WEB_DIR, "carousel.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if path == "/api/slides":
            if not self._local_only():
                return
            return self._send(200, list_slides())
        return super().do_GET()

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path not in self.posts:
            return super().do_POST()
        if not self._local_only():
            return
        try:
            body = self._read_json(limit=8 << 20)
            with self.work_lock:
                return self._send(200, self.posts[path](body))
        except (tpl.TemplateError, mt.MediaTypeError, car.CarouselError, ValueError, KeyError, TypeError) as e:
            return self._send(400, {"error": str(e)})
        except Exception as e:
            return self._send(500, {"error": str(e)})


def install_server_hooks():
    """Layer 3's hooks first, then point the vendored 1b server at this layer's functions."""
    l3.install_server_hooks()
    rc.SOURCES["slide"] = SLIDE_UPLOADS
    rc.SOURCES["carousel"] = CAROUSELS
    rc.UPLOAD_KINDS["slide"] = media.IMAGE_EXTS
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


def carousel_snapshot(c, out_path):
    """Self-contained carousel page with the template baked in (slides by relative path)."""
    with open(os.path.join(rc.WEB_DIR, "carousel.html"), encoding="utf-8") as f:
        page = f.read()
    out_dir = os.path.dirname(os.path.abspath(out_path))
    data = json.loads(json.dumps(c))
    for s in data["carousel"]["slides"]:
        s["url"] = urllib.parse.quote(os.path.relpath(s["source"], out_dir).replace(os.sep, "/"))
        if s.get("fill"):
            s["fill"]["url"] = urllib.parse.quote(os.path.relpath(s["fill"]["path"], out_dir).replace(os.sep, "/"))
    payload = json.dumps(data).replace("</", "<\\/")
    page = page.replace("<!--SNAPSHOT-->", f"<script>window.CAROUSEL_SNAPSHOT = {payload};</script>", 1)
    page = page.replace("<title>Reel Copier · Carousel</title>",
                        f"<title>Reel Copier · Carousel · {html.escape(c['carousel'].get('name') or '')}</title>", 1)
    os.makedirs(out_dir, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(page)


# ---------------------------------------------------------------- CLI

def carousel_main(args):
    a = args.action
    if a == "make":
        paths = []
        for p in args.slides:
            if os.path.isdir(p):
                paths += sorted(os.path.join(p, n) for n in os.listdir(p)
                                if n.lower().endswith(media.IMAGE_EXTS) and not n.startswith("."))
            elif os.path.isfile(p):
                paths.append(p)
            else:
                raise CLIError(f"no such file: {p}")
        c = car.build(paths, crop=car.parse_crop(args.crop) if args.crop else None, name=args.name)
        car.save(c, args.out)
        print(car.summary_text(c))
        print(f"\nwrote {args.out}")
        return
    c = car.load(args.carousel)
    cc = c["carousel"]
    if a == "show":
        print(car.summary_text(c))
    elif a == "text":
        car.set_text(cc, args.slide, args.block, args.wording)
        car.save(c, args.carousel)
        print(car.summary_text(c))
    elif a == "add-text":
        car.add_text(cc, args.slide, args.wording, args.x, args.y, args.size, args.color)
        car.save(c, args.carousel)
        print(car.summary_text(c))
    elif a == "fill":
        for w in car.fill(cc, args.slide, args.photo):
            print("warning: " + w)
        car.save(c, args.carousel)
        print(car.summary_text(c))
    elif a == "clear":
        car.get_slide(cc, args.slide)["fill"] = None
        car.save(c, args.carousel)
        print(car.summary_text(c))
    elif a == "export":
        res = car.export(c, args.out, fmt="png" if args.png else "jpg", placeholders=args.placeholders)
        if args.sheet:
            res["sheet"] = car.compare_sheet(c, res["files"], args.sheet)
        if args.result:
            with open(args.result, "w", encoding="utf-8") as f:
                json.dump(res, f, indent=2)
        for f in res["files"]:
            print(f"wrote {f}")
        for w in res["warnings"]:
            print("warning: " + w)
        print(("READY: " if res["ready"] else "") + res["check"])
        if res.get("sheet"):
            print(f"side-by-side: {res['sheet']}")
    elif a == "snapshot":
        carousel_snapshot(c, args.out)
        print(f"wrote {args.out}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="reelcopier4.py", description="Reel Format Copier, Layer 4: photo or video")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("types", help="label every slot of a reel PHOTO or VIDEO")
    p.add_argument("source", help="reference video, or a Layer 1 cuts / template JSON")
    p.add_argument("--reference", help="reference video when SOURCE is a JSON without one")
    p.add_argument("--json", action="store_true")
    p.add_argument("-o", "--out", help="also write the result JSON here")

    p = sub.add_parser("template", help="template with hook + loop + media_type sections from a video")
    p.add_argument("video")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--beats", action="store_true")
    p.add_argument("--end-text", default=tpl.DEFAULT_END_TEXT)
    p.add_argument("--no-hook", action="store_true")
    p.add_argument("--no-loop", action="store_true")

    p = sub.add_parser("add", help="add or refresh the media_type section of a template")
    p.add_argument("template")
    p.add_argument("--reference")

    p = sub.add_parser("assume", help="override one slot's label (auto = as detected)")
    p.add_argument("template")
    p.add_argument("slot", type=int)
    p.add_argument("value", choices=["photo", "video", "auto"])

    p = sub.add_parser("fill", help="put a clip/photo in a slot and check it against the label")
    p.add_argument("template")
    p.add_argument("slot", type=int)
    p.add_argument("file")
    p.add_argument("--in", dest="in_point", type=float, default=0.0)
    p.add_argument("--quick", action="store_true", help="skip the 'looks like a still' check")

    p = sub.add_parser("check", help="check every filled slot: wrong type, too short")
    p.add_argument("template")
    p.add_argument("--json", action="store_true")
    p.add_argument("--quick", action="store_true", help="skip the 'looks like a still' check")

    p = sub.add_parser("show", help="slots, hook, loop and photo/video labels")
    p.add_argument("template")

    p = sub.add_parser("render", help="check the fills, then render MP4 + cover (Layer 3 render)")
    p.add_argument("template")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--strict", action="store_true", help="refuse to render if any slot has a warning")
    p.add_argument("--mode", choices=loop_layer.MODES, default="auto")
    p.add_argument("--blend", type=float, default=loop_layer.DEFAULT_BLEND)
    p.add_argument("--result", help="write the render info (incl. the fill check) as JSON here")
    rc.add_end_card_args(p)
    p.add_argument("--beat-guide", action="store_true")
    p.add_argument("--no-labels", action="store_true")
    p.add_argument("--crf", type=int, default=18)
    p.add_argument("--preset", default="medium")

    p = sub.add_parser("serve", help="local web page (127.0.0.1 only), with the carousel page at /carousel")
    p.add_argument("--port", type=int, default=8769)
    p.add_argument("--open", action="store_true")

    p = sub.add_parser("snapshot", help="self-contained static page")
    p.add_argument("template")
    p.add_argument("out")

    p = sub.add_parser("carousel", help="carousel (swipe-left post) copier")
    cs = p.add_subparsers(dest="action", required=True)
    q = cs.add_parser("make", help="analyse slides/screenshots (files or a folder) into a template")
    q.add_argument("slides", nargs="+")
    q.add_argument("-o", "--out", required=True)
    q.add_argument("--crop", help="post area X,Y,W,H in source pixels (for screenshots)")
    q.add_argument("--name", default="")
    q = cs.add_parser("show")
    q.add_argument("carousel")
    q = cs.add_parser("text", help="set the wording of a text block (\\n = new line, '' = clear)")
    q.add_argument("carousel")
    q.add_argument("slide", type=int)
    q.add_argument("block", type=int)
    q.add_argument("wording")
    q = cs.add_parser("add-text", help="add a text block the detector missed")
    q.add_argument("carousel")
    q.add_argument("slide", type=int)
    q.add_argument("wording")
    q.add_argument("--x", type=float, default=0.08, help="left edge, share of the width")
    q.add_argument("--y", type=float, default=0.08, help="top edge, share of the height")
    q.add_argument("--size", type=int, default=64)
    q.add_argument("--color", default="#ffffff")
    q = cs.add_parser("fill", help="drop your photo into a slide")
    q.add_argument("carousel")
    q.add_argument("slide", type=int)
    q.add_argument("photo")
    q = cs.add_parser("clear")
    q.add_argument("carousel")
    q.add_argument("slide", type=int)
    q = cs.add_parser("export", help="numbered JPGs/PNGs ready to post")
    q.add_argument("carousel")
    q.add_argument("-o", "--out", required=True, help="output folder")
    q.add_argument("--png", action="store_true")
    q.add_argument("--placeholders", action="store_true", help="write TEXT n where no wording is set")
    q.add_argument("--sheet", help="also write an originals-vs-yours comparison JPG here")
    q.add_argument("--result", help="write the export info as JSON here")
    q = cs.add_parser("snapshot", help="self-contained carousel page")
    q.add_argument("carousel")
    q.add_argument("out")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "types":
            try:
                video, data = l2.source_and_timing(args.source, args.reference)
            except l2.CLIError as e:
                raise CLIError(str(e))
            t = data
            if "template" not in data:  # Layer 1 cuts -> slots (frame-exact, the 1b way)
                info = media.probe(video)
                t = tpl.build(data, fps=f"{info['fps'].numerator}/{info['fps'].denominator}")
            section = mt.analyze(video, t)
            result = {"video": os.path.basename(video), "media_type": section}
            if args.out:
                tpl.save(result, args.out)
            print(json.dumps(result, indent=2) if args.json else mt.summary_text(section))
            if args.out and not args.json:
                print(f"\nwrote {args.out}")
        elif args.cmd == "template":
            if not os.path.isfile(args.video):
                raise CLIError(f"no such file: {args.video}")
            t = rc.make_template(args.video, None, args.beats, args.end_text)
            if not args.no_hook:
                try:
                    l2.add_hook(t, args.video)
                except Exception as e:  # earlier layers failing must not stop Layer 4
                    t["hook"], t["hook_error"] = None, str(e)
            if not args.no_loop:
                try:
                    l3.add_loop(t, args.video)
                except Exception as e:
                    t["loop"], t["loop_error"] = None, str(e)
            add_media_type(t, args.video)
            tpl.save(t, args.out)
            print(show(t))
            print(f"\nwrote {args.out}")
        elif args.cmd == "add":
            t = load_json(args.template)
            video = args.reference or t.get("reference")
            if not video or not os.path.isfile(video):
                raise CLIError("the template has no reference video: pass --reference <video>")
            add_media_type(t, video)
            tpl.save(t, args.template)
            print(show(t))
        elif args.cmd == "assume":
            t = load_json(args.template)
            if not t.get("media_type"):
                raise CLIError("no media_type section yet: run `reelcopier4.py add` first")
            e = mt.set_override(t["media_type"], args.slot, assume_value(args.value))
            tpl.save(t, args.template)
            print(mt.slot_line(e))
        elif args.cmd == "fill":
            t = load_json(args.template)
            for w in tpl.fill(t, args.slot, args.file, args.in_point):
                print("note (1b): " + w)
            tpl.save(t, args.template)
            if t.get("media_type"):
                slot = tpl.get_slot(t, args.slot)
                e = next(x for x in t["media_type"]["slots"] if x["index"] == args.slot)
                ws = mt.check_fill(e, slot, slot["fill"], deep=not args.quick)
                print(mt.slot_line(e))
                print(mt.warnings_text(ws) if ws else f"  ok: {slot['fill']['kind']} fits slot {args.slot}")
            else:
                print("(no media_type section: run `reelcopier4.py add` to get photo/video checks)")
        elif args.cmd == "check":
            t = load_json(args.template)
            if not t.get("media_type"):
                raise CLIError("no media_type section yet: run `reelcopier4.py add` first")
            ws = mt.check_template(t, deep=not args.quick)
            filled = sum(bool(s.get("fill")) for s in t["template"]["slots"])
            if args.json:
                print(json.dumps({"filled": filled, "warnings": ws}, indent=2))
            else:
                print(f"{filled} of {len(t['template']['slots'])} slots filled")
                print(mt.warnings_text(ws))
        elif args.cmd == "show":
            print(show(load_json(args.template)))
        elif args.cmd == "render":
            t = load_json(args.template)
            rc.apply_end_card(t, args)
            ws = warnings_for_render(t)
            if ws:
                print(mt.warnings_text(ws))
            if args.strict and any(w["level"] in ("warn", "error") for w in ws):
                raise CLIError("not rendering (--strict): fix the slots above, or use `assume` if the label is wrong")
            info = loop_render.render(t, args.out, mode=args.mode, blend=args.blend,
                                      labels=not args.no_labels, beat_guide=args.beat_guide,
                                      crf=args.crf, preset=args.preset)
            info["media_warnings"] = ws
            if args.result:
                tpl.save(info, args.result)
            print(l3.render_text(info))
        elif args.cmd == "serve":
            serve(args.port, args.open)
        elif args.cmd == "snapshot":
            rc.snapshot(load_json(args.template), args.out)
            print(f"wrote {args.out}")
        elif args.cmd == "carousel":
            carousel_main(args)
    except media.FFmpegNotFound as e:
        sys.exit(f"error: {e}. Put ffmpeg and ffprobe in ~/bin or on your PATH.")
    except (CLIError, mt.MediaTypeError, car.CarouselError, loop_layer.LoopError,
            l2.hook_layer.HookError, tpl.TemplateError) as e:
        sys.exit(f"error: {e}")
    except subprocess.CalledProcessError as e:
        sys.exit(f"error: {os.path.basename(e.cmd[0])} failed: {(e.stderr or '').strip()}")


if __name__ == "__main__":
    main()
