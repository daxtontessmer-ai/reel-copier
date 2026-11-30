#!/usr/bin/env python3
"""Reel Format Copier, phase 15 (refine 1): Layer 13 fixed and faster, faster template builds, tuning.

  python3 reelcopier15.py textanim <video | template.json> [--json] [-o textanim.json]
  python3 reelcopier15.py template <video> -o tpl.json [--workers N] [--serial] [Layer 13 template options]
  python3 reelcopier15.py render tpl.json -o out.mp4 [Layer 13 render options]
  python3 reelcopier15.py cache-info | cache-clear
  (every other command: as in reelcopier13.py)

What is new (see README.md): Layer 13 decodes each reel once per analysis size at <= 30 fps (no more
ffmpeg `select` crash, r5 in ~30 s); every layer's analysis is cached by the video's SHA-1 and
`template` runs the independent layers in parallel; L4 black/screen labels, L6 speech under music,
L8 drops speech plosives, L10 needs persistent panel borders; Layer 5 reads the wording with
`tesseract` automatically when it is on PATH.
Stdlib only; needs ffmpeg + ffprobe.
"""

import argparse
import json
import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import reelcopier13 as l13  # noqa: E402
from layers import fastbuild  # noqa: E402
from layers import fullframe  # noqa: E402
from layers import media  # noqa: E402
from layers import onscreen_text as ot  # noqa: E402
from layers import template as tpl  # noqa: E402
from layers import textanim as ta  # noqa: E402

OWN = {"textanim", "template", "cache-info", "cache-clear", "serve"}


def textanim_command(source, as_json=False, out=None):
    if source.endswith(".json"):
        with open(source, encoding="utf-8") as f:
            t = json.load(f)
        video = t.get("reference")
    else:
        video, t = source, None
    if not video or not os.path.isfile(video):
        sys.exit(f"error: no such video: {video}")
    if t is None:
        # Layer 11's cut scan (for the slots) runs in another process while Layer 5 finds the text
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn")) as ex:
            fut = ex.submit(fastbuild.base_template, video)
            text = ot.analyze(video, None, ocr=True)
            fut.result()
        t = fastbuild.base_template(video)          # cached cuts: instant
        ot.assign_slots(text, t)
        ot.analyze.prime(video, t, ocr=True, result=text)   # the template build reuses it
    text = t.get("onscreen_text") or ot.analyze(video, t, ocr=True)
    sec = ta.analyze(video, t, text)
    result = {"video": os.path.basename(video), "onscreen_text": text, "textanim": sec}
    if out:
        tpl.save(result, out)
    print(json.dumps(result, indent=2) if as_json else ta.summary_text(sec))
    return 0


def _pop_flag(argv, name, has_value=False):
    if name not in argv:
        return None
    i = argv.index(name)
    val = argv[i + 1] if has_value and i + 1 < len(argv) else True
    del argv[i:i + (2 if has_value else 1)]
    return val


def render_command(argv):
    """Layer 13's render with the reference's own audio (the song, from frame 0) on by default and the
    synthetic sound effects off by default; plus what fell back to full frame, in the result JSON.

    Extra flags: --no-source-audio, --source-gain DB, --sfx (opt in to Layer 8's sound effects)."""
    argv = list(argv)
    no_src = _pop_flag(argv, "--no-source-audio")
    gain = _pop_flag(argv, "--source-gain", has_value=True)
    sfx_on = bool(_pop_flag(argv, "--sfx"))
    if not sfx_on and "--no-sfx" not in argv:
        argv.append("--no-sfx")
    fullframe.set_audio(source=not no_src, gain_db=float(gain) if gain not in (None, True) else 0.0, sfx=sfx_on)
    try:
        rc = l13.main(argv)
    finally:
        fullframe.reset_audio()
    out = argv[argv.index("-o") + 1] if "-o" in argv else (argv[argv.index("--out") + 1] if "--out" in argv else None)
    res = argv[argv.index("--result") + 1] if "--result" in argv else (os.path.splitext(out)[0] + "_result.json"
                                                                       if out else None)
    if res and os.path.isfile(res):
        with open(res, encoding="utf-8") as f:
            info = json.load(f)
        info["layout_fullframe"] = fullframe._last["fullframe"]
        info["output_size"] = [fullframe.OUT_W, fullframe.OUT_H]
        info["photos_prescaled"] = fullframe._last.get("prescaled", 0)
        info["source_audio"] = fullframe._last.get("source_audio")
        info["sfx_on"] = sfx_on
        tpl.save(info, res)
        sa = info["source_audio"] or {}
        print("audio: " + (f"the reference's own track from frame 0 (offset {sa.get('offset', 0):+.3f} s)"
                           if sa.get("enabled") else "no original audio")
              + ("; sound effects mixed in" if sfx_on else "; synthetic sound effects off (--sfx to add them)"))
        for n in fullframe._last["fullframe"]:
            print(f"  slot {n['slot']} ({n['type']}): {n['reason']}")
    return rc


def template_command(video, out, rest, workers=None, serial=False):
    if not os.path.isfile(video):
        sys.exit(f"error: no such video: {video}")
    t0 = time.time()
    if not serial:
        print(f"analysing in parallel ({workers or min(8, os.cpu_count() or 2)} workers)...", flush=True)
        times = fastbuild.prefetch(video, workers, with_beats="--beats" in rest,
                                   log=lambda s: print(s, flush=True))
        print(f"parallel analysis: {time.time() - t0:.1f} s (sum of layers {sum(times.values()):.1f} s)", flush=True)
    l13.main(["template", video, "-o", out, *rest])
    print(f"template built in {time.time() - t0:.1f} s (cache hits {fastbuild.stats['hits']}, "
          f"misses {fastbuild.stats['misses']})")
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    fastbuild.install()
    fullframe.install()          # 1080x1920 output; your clip full frame unless the layout is really copied
    if argv and argv[0] == "render":
        return render_command(argv)
    if argv and argv[0] not in OWN and argv[0] not in ("-h", "--help"):
        return l13.main(argv)
    ap = argparse.ArgumentParser(prog="reelcopier15.py", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("textanim")
    p.add_argument("source")
    p.add_argument("--json", action="store_true")
    p.add_argument("-o", "--out")
    p = sub.add_parser("serve", help="the local page (127.0.0.1 only), with the phase-15 render rules")
    p.add_argument("--port", type=int, default=l13.DEFAULT_PORT)
    p.add_argument("--open", action="store_true")
    p = sub.add_parser("template")
    p.add_argument("video")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--workers", type=int)
    p.add_argument("--serial", action="store_true", help="no parallel prefetch (still cached)")
    sub.add_parser("cache-info")
    sub.add_parser("cache-clear")
    args, rest = ap.parse_known_args(argv)
    if rest and args.cmd != "template":
        ap.error("unrecognized arguments: " + " ".join(rest))
    try:
        if args.cmd == "textanim":
            return textanim_command(args.source, args.json, args.out)
        if args.cmd == "serve":
            l13.install_server_hooks()
            fullframe.install_server_hooks()
            import reelcopier1b as rc
            rc.serve(args.port, args.open)
            return 0
        if args.cmd == "template":
            return template_command(args.video, args.out, rest, args.workers, args.serial)
        d = fastbuild.CACHE_DIR
        files = [f for f in os.listdir(d)] if os.path.isdir(d) else []
        if args.cmd == "cache-info":
            size = sum(os.path.getsize(os.path.join(d, f)) for f in files)
            print(f"{d}: {len(files)} cached analyses, {size / 1e6:.1f} MB")
        else:
            shutil.rmtree(d, ignore_errors=True)
            print(f"cleared {len(files)} cached analyses")
        return 0
    except media.FFmpegNotFound as e:
        sys.exit(f"error: {e}. Put ffmpeg and ffprobe in ~/bin or on your PATH.")
    except (ta.TextAnimError, tpl.TemplateError, ValueError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
