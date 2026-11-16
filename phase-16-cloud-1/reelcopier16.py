#!/usr/bin/env python3
"""Reel Format Copier, phase 16 (cloud-1): exact remakes of finished reels, checked frame by frame.

  python3 reelcopier16.py analyze <reel.mp4> <workdir>        # spec.json: slots, transitions, fades, text, audio
  python3 reelcopier16.py plates <workdir>                    # fill clips cut from the reel, text painted out
  python3 reelcopier16.py render <workdir> -o remake.mp4 [--audio-swap song.m4a [--swap-offset S] [--snap-beats]]
  python3 reelcopier16.py verify <reel.mp4> <remake.mp4> [--no-ocr] [-o verify.json]
  python3 reelcopier16.py remake <reel.mp4> <workdir> [-o remake.mp4]   # all of the above
  python3 reelcopier16.py copy <reel.mp4> [--name "X Template"] [--templates DIR] [--no-text]  # -> a pill
  python3 reelcopier16.py fill <workdir> <slot-id | o<overlay-id>> <clip-or-photo> [--in S]
  python3 reelcopier16.py originals <workdir>                 # fill every slot with the reel's own clips (test)
  python3 reelcopier16.py ownclips <workdir> [--video renders/x.mp4] [-o report.json]  # render with unrelated clips, check
  python3 reelcopier16.py assets <workdir>                    # rebuild missing audio/plates/graphics from targets/
  python3 reelcopier16.py auto <template-id-or-dir> <clips-folder> [-o OUTDIR] [--words words.txt] [--song x.m4a]
                              # zero-touch: auto-assign clips, best parts, user words, render, compare, contact sheet
  python3 reelcopier16.py package <workdir>                   # make a template self-contained (audio, fonts, graphics)
  python3 reelcopier16.py serve [--port 8616] [--templates DIR] [--host 127.0.0.1]  # UI 3 at /, classic at /classic
  python3 reelcopier16.py pip <workdir> --path clip.mp4 [--corner top-right] [--size 0.33] [--margin 0.04]
                              [--border 6] [--border-rgb 255,255,255] [--radius 0.08] [--start S] [--end S]

Needs ffmpeg, tesseract, Python 3 with numpy, scipy, Pillow and opencv-python-headless (see README.md).
"""
import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _usable_env():
    """True when this Python has the copier's packages and an OpenCV 4 (OpenCV 5 segfaults on the person model)."""
    try:
        import cv2, numpy, scipy, PIL  # noqa: F401,E401
    except ImportError:
        return False
    return cv2.__version__.startswith("4.") and hasattr(cv2, "CascadeClassifier")


def _reexec_in_own_env():
    """Run under setup_env.sh's Python when this one cannot run the copier (e.g. a pinned venv with OpenCV 5),
    so `<any python> reelcopier16.py auto ...` works without anyone picking the env."""
    if os.environ.get("RC_REEXEC") or _usable_env():
        return
    import subprocess
    here = os.path.dirname(os.path.abspath(__file__))
    py = subprocess.run(["sh", os.path.join(here, "setup_env.sh")], capture_output=True, text=True,
                        env=dict(os.environ, RC_PYTHON=sys.executable)).stdout.strip().splitlines()
    if not py or not os.path.exists(py[-1]):
        sys.exit("reelcopier16: this Python lacks OpenCV 4 / numpy / scipy / Pillow and setup_env.sh failed")
    print(f"note: {sys.executable} cannot run the copier; using {py[-1]} (setup_env.sh)", file=sys.stderr)
    os.environ["RC_REEXEC"] = "1"
    os.execv(py[-1], [py[-1], os.path.abspath(__file__)] + sys.argv[1:])


if __name__ == "__main__":
    _reexec_in_own_env()

from remake import analyze as an  # noqa: E402
from remake import plates as pl  # noqa: E402
from remake import render as rd  # noqa: E402
from remake import template as tp  # noqa: E402
from remake import verify as vf  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATES = os.path.join(HERE, "templates")
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _file(workdir):
    t = os.path.join(workdir, "template.json")
    return t if os.path.isfile(t) else os.path.join(workdir, "spec.json")


def load(workdir):
    with open(_file(workdir)) as f:
        return json.load(f)


def save(spec, workdir):
    with open(_file(workdir), "w") as f:
        json.dump(spec, f, indent=1)


def copy_reel(video, templates=TEMPLATES, name=None, do_text=True):
    tid = os.path.splitext(os.path.basename(video))[0]
    wd = os.path.join(templates, tid)
    tpl = tp.build(video, wd, name=name, do_text=do_text)
    from remake import canvas
    cv = tpl.get("canvas") or canvas.detect(video)      # footage in a box on plain bars / a card
    if cv:
        tpl["canvas"] = cv
        tpl["overlays"] = [o for o in tpl.get("overlays", []) if not canvas.is_canvas(o, cv, tpl["w"], tpl["h"])]
    from remake import insets, cards
    insets.apply(tpl, video)                            # embedded posts over a continuing A-roll
    insets.splits(tpl, video)                           # a new picture taking over part of the frame mid-shot
    pl.make(tpl, wd, key="original_fill")
    from remake import overlays as ov
    from remake import glyphs
    ov.make_originals(tpl, wd)
    cards.make(tpl, video, wd)                          # stat cards / charts / profile cards: rebuilt, not photos
    ov.split_graphic_text(tpl, wd, video=video)          # labels inside graphic layers -> editable text
    glyphs.capture(tpl, video, wd)          # each word's own glyphs (font "original")
    from remake import outline, resplit, auto, package, game
    eff = game.analyze(video, tpl)                      # game HUD: pearls/teleports, nametags, titles, chat
    if game.is_game(eff):
        tpl["effects"] = eff
        game.drop_hud_text(tpl)
    new = resplit.split_captions(tpl, video)            # caption words the segmenter merged
    if new:
        glyphs.capture(dict(tpl, text=new), video, wd, prefix="s")
    outline.measure(tpl, video, wd)                     # caption outlines (white words with a dark rim)
    resplit.normalize_line(tpl)                         # caption boxes on one line / size
    from remake import textroles
    textroles.classify(tpl)                             # main words / labels / footage text / specks
    auto.strip_original_words(tpl)                      # ship without the original's words (hints only)
    tp.save(tpl, wd)
    package.make(wd)                                    # self-contained: audio, fonts, graphics
    return tp.load(wd), wd


VIDEO_EXT = (".mp4", ".mov", ".m4v", ".webm")


def intake(folder, check=False, limit=0):
    """Every reel video in `folder` without a template yet -> `copy` (a shipped template), optionally regress,
    then the hook library re-measured. One reel failing does not stop the rest. Writes intake_report.md there.
    A reel from outside targets/ is copied into targets/ first (templates keep their reference reel there)."""
    import traceback
    targets = os.path.join(os.path.dirname(HERE), "targets")
    os.makedirs(targets, exist_ok=True)
    vids = sorted(f for f in os.listdir(folder) if f.lower().endswith(VIDEO_EXT) and not f.startswith("."))
    new = [f for f in vids if not os.path.exists(os.path.join(TEMPLATES, os.path.splitext(f)[0], "template.json"))]
    if limit:
        new = new[:limit]
    rows = []
    print(f"{len(vids)} reels in {folder}, {len(new)} new")
    for f in new:
        src = os.path.join(folder, f)
        tid = os.path.splitext(f)[0]
        ref = os.path.join(targets, f)
        t0 = time.time()
        try:
            if os.path.abspath(src) != os.path.abspath(ref) and not os.path.exists(ref):
                import shutil
                shutil.copy2(src, ref)
            tpl, wd = copy_reel(ref)
            row = {"reel": tid, "ok": True, "slots": len(tpl["slots"]), "seconds": round(tpl["duration"], 1),
                   "text": len(tpl.get("text", [])), "transitions": len(tpl.get("transitions", [])),
                   "overlays": len(tpl.get("overlays", [])), "took": round(time.time() - t0)}
            if check:
                r = subprocess.run([sys.executable, os.path.join(HERE, "regress.py"), tid], capture_output=True,
                                   text=True)
                row["regress"] = "PASS" if r.returncode == 0 else "FAIL"
                row["regress_tail"] = r.stdout.strip().splitlines()[-3:]
        except Exception as e:                  # noqa: BLE001 (one bad reel must not stop the batch)
            row = {"reel": tid, "ok": False, "error": f"{type(e).__name__}: {e}",
                   "trace": traceback.format_exc().splitlines()[-4:], "took": round(time.time() - t0)}
        rows.append(row)
        print(json.dumps(row))
    from remake import hooks
    idx = hooks.build_video_index()
    lines = [f"# Intake {time.strftime('%Y-%m-%d %H:%M')}", "", f"{len(vids)} reels in the folder, {len(rows)} new.", "",
             "| reel | result | slots | length | words | transitions | overlays | regress | took |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if r["ok"]:
            lines.append(f"| {r['reel']} | template | {r['slots']} | {r['seconds']} s | {r['text']} | {r['transitions']} | "
                         f"{r['overlays']} | {r.get('regress', '-')} | {r['took']} s |")
        else:
            lines.append(f"| {r['reel']} | FAILED: {r['error'][:80]} | | | | | | | {r['took']} s |")
    lines += ["", f"Hook library: {len(idx['hooks'])} video hooks measured (hooks/video/index.json)."]
    with open(os.path.join(folder, "intake_report.md"), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0 if all(r["ok"] for r in rows) else 1


def use_originals(tpl):
    for s in tpl["slots"]:
        if s.get("original_fill"):
            s["fill"] = dict(s["original_fill"])
    for o in tpl.get("overlays", []):
        if o.get("original_fill"):
            o["fill"] = dict(o["original_fill"])
    # the test render (exact remake) draws the original reel's words, restored from `original_text`
    for it in tpl.get("text", []):
        if it.get("original_text") is not None:
            it["text"] = it["original_text"]
            if it.get("original_box"):
                it["box"] = list(it["original_box"])
            it["user_text"] = False
            it["hidden"] = False
            for k, v in (it.get("original_style") or {}).items():
                if v is None:
                    it.pop(k, None)
                else:
                    it[k] = v
            for k in ("auto_contrast", "orig_fit"):
                it.pop(k, None)
            if (it.get("outline") or {}).get("auto"):
                it.pop("outline")
            if (it.get("shadow") or {}).get("auto"):
                it.pop("shadow")
    return tpl


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze"); a.add_argument("video"); a.add_argument("workdir")
    a.add_argument("--no-text", action="store_true")
    p = sub.add_parser("plates"); p.add_argument("workdir")
    r = sub.add_parser("render"); r.add_argument("workdir"); r.add_argument("-o", "--out", required=True)
    r.add_argument("--audio-swap"); r.add_argument("--swap-offset", type=float, default=0.0)
    r.add_argument("--snap-beats", action="store_true", help="move on-beat cuts to the swapped song's beats")
    v = sub.add_parser("verify"); v.add_argument("ref"); v.add_argument("test")
    v.add_argument("--no-ocr", action="store_true"); v.add_argument("-o", "--out")
    m = sub.add_parser("remake"); m.add_argument("video"); m.add_argument("workdir"); m.add_argument("-o", "--out")
    m.add_argument("--no-verify", action="store_true")
    q = sub.add_parser("pip"); q.add_argument("workdir"); q.add_argument("--path", required=True)
    q.add_argument("--corner", default="top-right",
                   choices=["top-left", "top-right", "bottom-left", "bottom-right"])
    q.add_argument("--x", type=float); q.add_argument("--y", type=float)
    q.add_argument("--size", type=float, default=0.33); q.add_argument("--margin", type=float, default=0.04)
    q.add_argument("--border", type=float, default=0); q.add_argument("--border-rgb", default="255,255,255")
    q.add_argument("--radius", type=float, default=0); q.add_argument("--start", type=float, default=0)
    q.add_argument("--end", type=float, default=1e9); q.add_argument("--in", dest="inp", type=float, default=0)
    c = sub.add_parser("copy"); c.add_argument("video"); c.add_argument("--name")
    c.add_argument("--templates", default=TEMPLATES); c.add_argument("--no-text", action="store_true")
    fl = sub.add_parser("fill"); fl.add_argument("workdir"); fl.add_argument("slot"); fl.add_argument("path")
    fl.add_argument("--in", dest="inp", type=float, default=0.0)
    og = sub.add_parser("originals"); og.add_argument("workdir")
    oc = sub.add_parser("ownclips"); oc.add_argument("workdir"); oc.add_argument("--video"); oc.add_argument("-o", "--out")
    oc.add_argument("--song", help="a different song: snap the cuts to its beats, then check")
    oc.add_argument("--sabotage", help="slot id to leave on the original footage (the test must FAIL)")
    asx = sub.add_parser("assets"); asx.add_argument("workdir")
    au = sub.add_parser("auto"); au.add_argument("template"); au.add_argument("clips")
    au.add_argument("-o", "--out"); au.add_argument("--words"); au.add_argument("--song")
    au.add_argument("--no-snap", action="store_true"); au.add_argument("--no-compare", action="store_true")
    au.add_argument("--crf", type=int)
    au.add_argument("--hook", help="hook line, or a word-hook id from hooks/words.json, on screen from frame 0")
    au.add_argument("--hook-video", help="template whose opening is rendered with your clips and put in front")
    au.add_argument("--no-publish", action="store_true", help="do not file the render in ALL VIDEOS")
    ik = sub.add_parser("intake", help="copy every new reel in a folder into a template, then add its hook")
    ik.add_argument("folder", nargs="?", default=os.path.join(os.path.dirname(HERE), "targets"))
    ik.add_argument("--check", action="store_true", help="also run regress.py on each new template")
    ik.add_argument("--limit", type=int, default=0)
    hk = sub.add_parser("hooks", help="the hook library: list / add / remove / build / analyze / extract")
    hk.add_argument("action", choices=["list", "add", "remove", "build", "analyze", "extract"])
    hk.add_argument("arg", nargs="?"); hk.add_argument("--style", default="curiosity"); hk.add_argument("--why", default="")
    hk.add_argument("-o", "--out"); hk.add_argument("--seconds", type=float)
    cc = sub.add_parser("carousel-copy"); cc.add_argument("folder"); cc.add_argument("--name")
    ca = sub.add_parser("carousel"); ca.add_argument("template"); ca.add_argument("clips"); ca.add_argument("-o", "--out")
    ca.add_argument("--words")
    cr_ = sub.add_parser("carousel-regress"); cr_.add_argument("template")
    td = sub.add_parser("tidy"); td.add_argument("workdir")
    rt = sub.add_parser("retext"); rt.add_argument("workdir")
    ug = sub.add_parser("upgrade"); ug.add_argument("workdir")
    pk = sub.add_parser("package"); pk.add_argument("workdir")
    sub.add_parser("layouts", help="list every overlay layout found in the shipped templates")
    ly = sub.add_parser("layout", help="put a layout (from `layouts`) over a template's frames")
    ly.add_argument("workdir"); ly.add_argument("layout"); ly.add_argument("--at", type=float, required=True)
    ly.add_argument("--dur", type=float, required=True); ly.add_argument("--each", action="store_true")
    sv = sub.add_parser("serve"); sv.add_argument("--port", type=int, default=8616)
    sv.add_argument("--templates", default=TEMPLATES)
    sv.add_argument("--host", default="127.0.0.1", help="bind address (0.0.0.0 to reach it from a phone / behind a proxy)")
    args = ap.parse_args(argv)
    if args.cmd == "copy":
        tpl, wd = copy_reel(args.video, args.templates, args.name, not args.no_text)
        print(tp.summary(tpl))
        print(wd)
        return 0
    if args.cmd == "fill":
        tpl = load(args.workdir)
        e = {"path": os.path.abspath(args.path), "in": args.inp}
        if args.slot.startswith("o"):
            next(o for o in tpl["overlays"] if str(o["id"]) == args.slot[1:])["fill"] = e
        else:
            next(s for s in tpl["slots"] if str(s["id"]) == args.slot)["fill"] = e
        save(tpl, args.workdir)
        return 0
    if args.cmd == "originals":
        save(use_originals(load(args.workdir)), args.workdir)
        return 0
    if args.cmd == "ownclips":
        from remake import ownclips
        res = ownclips.run(args.workdir, os.path.join(args.workdir, ".ownclips"), keep_video=args.video,
                           sabotage=args.sabotage, song=args.song)
        print(ownclips.summary(res))
        if args.out:
            with open(args.out, "w") as f:
                json.dump(res, f, indent=1)
        return 0 if res["pass"] else 1
    if args.cmd == "assets":
        from remake import assets
        tpl = load(args.workdir)
        print(assets.ensure(tpl, args.workdir))
        save(tpl, args.workdir)
        return 0
    if args.cmd == "layouts":
        from remake import layouts
        for L in layouts.catalog(TEMPLATES):
            print(f"{L['id']:22s} {L['name']}  ({len(L['windows'])} window{'s' if len(L['windows']) > 1 else ''}, "
                  f"from {layouts.where(L)})")
        return 0
    if args.cmd == "layout":
        from remake import layouts
        wd = args.workdir if os.path.isdir(args.workdir) else os.path.join(TEMPLATES, args.workdir)
        tpl = tp.load(wd)
        L = layouts.get(TEMPLATES, args.layout)
        fps = tpl.get("fps") or tpl["fps_num"] / tpl["fps_den"]
        a = int(round(args.at * fps))
        b = min(tpl["n_frames"], a + int(round(args.dur * fps)))
        new = layouts.apply(tpl, L, a, b, each=args.each)
        tp.save(tpl, wd)
        for o in new:
            print(o["label"])
        return 0
    if args.cmd == "auto":
        from remake import autorun
        wd = args.template if os.path.isdir(args.template) else os.path.join(TEMPLATES, args.template)
        out = args.out or os.path.join("renders", "auto_" + os.path.basename(os.path.normpath(wd)))
        rep = autorun.run(wd, args.clips, out, words=args.words, song=args.song, snap=not args.no_snap,
                          compare=not args.no_compare, crf=args.crf, hook=args.hook, hook_video=args.hook_video,
                          publish=False if args.no_publish else None)
        print(autorun.report_md(rep))
        return 0 if rep["checks"]["pass"] else 1
    if args.cmd == "intake":
        return intake(args.folder, args.check, args.limit)
    if args.cmd == "hooks":
        from remake import hooks
        if args.action == "list":
            print(hooks.summary_text())
        elif args.action == "add":
            print(json.dumps(hooks.add_words(args.arg, args.style, args.why), indent=1))
        elif args.action == "remove":
            print("removed" if hooks.remove_words(args.arg) else "no such hook")
        elif args.action == "build":
            idx = hooks.build_video_index()
            print(f"{len(idx['hooks'])} video hooks measured -> hooks/video/index.json")
        elif args.action == "analyze":
            wd = args.arg if os.path.isdir(args.arg) else os.path.join(TEMPLATES, args.arg)
            print(json.dumps(hooks.analyze(json.load(open(os.path.join(wd, "template.json")))), indent=1))
        elif args.action == "extract":
            wd = args.arg if os.path.isdir(args.arg) else os.path.join(TEMPLATES, args.arg)
            out = args.out or os.path.join("renders", "hook_" + os.path.basename(os.path.normpath(wd)))
            print(hooks.extract(wd, out, args.seconds))
        return 0
    if args.cmd in ("carousel-copy", "carousel", "carousel-regress"):
        from remake import carousel
        if args.cmd == "carousel-copy":
            wd = os.path.join(TEMPLATES, os.path.basename(os.path.normpath(args.folder)))
            t = carousel.analyze(args.folder, wd, args.name)
            for s in t["slides"]:
                print(s["id"], s["layout"], (s.get("label") or {}).get("original_text"))
            print(wd)
            return 0
        wd = args.template if os.path.isdir(args.template) else os.path.join(TEMPLATES, args.template)
        if args.cmd == "carousel":
            rep = carousel.auto(wd, args.clips, args.out or os.path.join("renders", "auto_" + os.path.basename(wd)),
                                words=args.words)
            print("\n".join(rep["decisions"]))
            print(rep["checks"])
            return 0 if rep["checks"]["pass"] else 1
        t = json.load(open(os.path.join(wd, "template.json")))
        from remake import textrender
        textrender.add_font_dir(os.path.join(wd, "fonts"))
        res = carousel.regress(t, wd, os.path.join(wd, ".regress"))
        for r in res["slides"]:
            print(r)
        print("carousel regression", "PASS" if res["pass"] else "FAIL")
        return 0 if res["pass"] else 1
    if args.cmd == "upgrade":
        # the cloud-4 analysis steps on an existing template (a full `copy` reproduces the same): camera pans,
        # embedded posts over the A-roll, rebuilt cards, text roles
        from remake import template as tpm, insets, cards, textroles
        t = tpm.load(args.workdir)
        ref = t["reference"] if os.path.isabs(t["reference"]) else os.path.join(args.workdir, t["reference"])
        if not os.path.isfile(ref):
            ref = os.path.join(REPO, "targets", t["id"] + ".mp4")
        log = []
        for s_ in t["slots"]:
            pc = tpm.pan_curve(t.get("motion") or [], s_["start"], s_["end"], t["fps"]) if t.get("motion") else None
            if pc:
                s_["pan"] = pc
                log.append(f"slot {s_['index']}: camera move {pc['travel']:.2f} of the frame")
        if not any(o.get("inset") for o in t.get("overlays", [])):
            insets.apply(t, ref, log)
        # split screens are re-measured (their end can change: a layer that goes full frame before the cut);
        # a fill the user gave a split layer is kept
        old_sp = {o["frame0"]: o for o in t.get("overlays", []) if o.get("split")}
        t["overlays"] = [o for o in t.get("overlays", []) if not o.get("split")]
        for o in insets.splits(t, ref, log):
            prev = old_sp.get(o["frame0"])
            if prev:
                o["id"] = prev["id"]
                for k_ in ("fill", "original_fill", "label_user"):
                    if prev.get(k_) is not None:
                        o[k_] = prev[k_]
        cards.make(t, ref, args.workdir, log)
        from remake import overlays as ov_
        ov_.cut_label_tails(t, args.workdir, log.append)       # a label's emoji leaves the graphic with it
        ov_.share_label_fonts(t, ref, log.append)                # one graphic's labels: one font
        eff = t.get("effects") or {}
        if eff.get("chat") and "drops" not in eff:
            from remake import game
            eff["drops"] = game.drops(ref, t, eff["chat"])          # items dropped at a death (game reels)
            log.append(f"{len(eff['drops'])} dropped items: " + ", ".join(d["family"] for d in eff["drops"]))
        for it in t.get("text", []):
            it.pop("role", None)
        print(textroles.classify(t))
        tpm.save(t, args.workdir)
        print("\n".join(log))
        return 0
    if args.cmd == "retext":
        # re-run the static / phrase / card text passes of `copy` on an existing template (the rest is kept)
        from remake import template as tpm, glyphs, outline, textroles, auto
        t = tpm.load(args.workdir)
        ref = t["reference"] if os.path.isabs(t["reference"]) else os.path.join(args.workdir, t["reference"])
        if not os.path.isfile(ref):
            ref = os.path.join(REPO, "targets", t["id"] + ".mp4")
        keep = [it for it in t.get("text", []) if it.get("track") != "static"]
        for it in keep:
            it.setdefault("_t", it.get("text"))
            it["text"] = it.get("original_text") or it["text"]
        t["text"] = keep
        tpm.add_static_text(t, ref)
        new = [it for it in t["text"] if it.get("track") == "static"]
        glyphs.capture(dict(t, text=new), ref, args.workdir, prefix="t")
        outline.measure(dict(t, text=new), ref, args.workdir)
        for it in keep:
            it["text"] = it.pop("_t", it["text"])
        for it in new:
            it.pop("role", None)
        textroles.classify(t)
        auto.strip_original_words(t)
        tpm.save(t, args.workdir)
        print(len(new), "static / phrase / card words;", sum(1 for it in new if it.get("animation")), "typed on")
        return 0
    if args.cmd == "tidy":
        # re-run the post-analysis steps of `copy` on an existing template (text cleaning, HUD dedupe)
        from remake import template as tpm, game
        t = tpm.load(args.workdir)
        for it in t.get("text", []):
            it.setdefault("_t", it.get("text"))
            it["text"] = it.get("original_text") or it["text"]
        rej = t.setdefault("text_rejected", [])
        t["text"] = tpm.clean_text(t.get("text", []), t.get("overlays", []), t["w"], t["h"], rej)
        for it in t["text"]:
            it["text"] = it.pop("_t", it["text"])
        eff = t.get("effects") or {}
        if eff.get("hurt"):
            out = []
            for h in eff["hurt"]:
                if not any(o["start"] < h["end"] and h["start"] < o["end"] for o in out):
                    out.append(h)
            eff["hurt"] = out
        tpm.save(t, args.workdir)
        print(len(t["text"]), "text items;", len(eff.get("hurt", [])), "hurt flashes")
        return 0
    if args.cmd == "package":
        from remake import package
        miss = package.make(args.workdir)
        print("self-contained" if not miss else f"still missing: {miss}")
        return 0 if not miss else 1
    if args.cmd == "serve":
        from remake import server
        server.serve(args.port, args.templates, args.host)
        return 0

    if args.cmd == "analyze":
        t0 = time.time()
        spec = an.analyze(args.video, args.workdir, do_text=not args.no_text)
        print(f"{len(spec['slots'])} slots, {len(spec['transitions'])} matte transitions, "
              f"{len(spec['fades'])} fades, {len(spec['text'])} text items ({time.time() - t0:.0f} s)")
    elif args.cmd == "plates":
        spec = pl.make(load(args.workdir), args.workdir)
        save(spec, args.workdir)
    elif args.cmd == "render":
        spec = load(args.workdir)
        if args.audio_swap:
            spec["audio"]["swap"] = os.path.abspath(args.audio_swap)
            spec["audio"]["offset"] = args.swap_offset          # render() plays the song from this reel time
            spec["audio"]["snap_beats"] = args.snap_beats
        rd.render(spec, args.out, base=args.workdir)
        print(args.out)
    elif args.cmd == "verify":
        res = vf.verify(args.ref, args.test, ocr=not args.no_ocr)
        print(vf.summary(res))
        if args.out:
            with open(args.out, "w") as f:
                json.dump(res, f, indent=1)
        return 0 if res["pass"] else 1
    elif args.cmd == "remake":
        out = args.out or os.path.join(args.workdir, "remake.mp4")
        spec = an.analyze(args.video, args.workdir)
        spec = pl.make(spec, args.workdir)
        save(spec, args.workdir)
        rd.render(spec, out, base=args.workdir)
        if not args.no_verify:
            res = vf.verify(args.video, out)
            print(vf.summary(res))
            with open(os.path.join(args.workdir, "verify.json"), "w") as f:
                json.dump(res, f, indent=1)
            return 0 if res["pass"] else 1
    elif args.cmd == "pip":
        spec = load(args.workdir)
        e = {"path": os.path.abspath(args.path), "corner": args.corner, "size": args.size, "margin": args.margin,
             "border": args.border, "border_rgb": [int(c) for c in args.border_rgb.split(",")],
             "radius": args.radius, "start": args.start, "end": args.end, "in": args.inp}
        if args.x is not None and args.y is not None:
            e["x"], e["y"] = args.x, args.y
        spec.setdefault("pip", []).append(e)
        save(spec, args.workdir)
        print(json.dumps(e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
