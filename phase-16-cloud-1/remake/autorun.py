"""One command: a template + a folder of the user's clips/photos -> the finished reel, with nobody in the loop.

  run(template_dir, clips_dir, out_dir, words=None, song=None)

1. the template is checked to be self-contained (its own audio, fonts and graphics; `package.py`);
2. the folder is scanned (`media.py`) and every slot / footage layer gets a clip, its best part and a crop
   around the subject (`auto.plan`);
3. the words: the user's (a words file passed in, or words.txt / script.txt / captions.txt in the folder);
   the original reel's words are never drawn. No words -> the text items stay empty;
4. audio: the template's own copy of the original song, or a song (passed in, or the one audio file in the
   folder), with the cuts snapped to its beats (`beats.py`);
5. render (cut-out transitions get mattes cut from the user's own clip, `segment.py`), then a cover JPG,
   a side-by-side comparison with the original and a contact sheet (`compare.py`), and plan.json / report.md
   saying what went where and why.
"""
import json
import os

import cv2
import numpy as np
import time

from . import auto
from . import media as md
from . import package
from . import render as rd

WORD_FILES = ("words.txt", "script.txt", "captions.txt", "words.json")
MAX_MB = 45


def find_words(clips_dir):
    for n in WORD_FILES:
        p = os.path.join(clips_dir, n)
        if os.path.isfile(p):
            return p
    return None


def run(template_dir, clips_dir, out_dir, words=None, song=None, snap=True, compare=True, crf=None,
        progress=None, log=print, words_text=None, keep_fills=False, save_template=False, hook=None,
        hook_video=None, publish=None):
    """keep_fills: slots / layers the user already filled stay (the UI); save_template: write the chosen
    fills and words back into template.json so they show (and stay editable) in the UI.
    hook: a hook line (or a word-hook id from hooks/words.json) on screen from frame 0 (hooks.add_text_hook);
    hook_video: a template whose opening (hooks.extract) is rendered with the same clips and put in front;
    publish: file the render in ALL VIDEOS (default yes; RC_NO_PUBLISH=1 turns it off for scratch runs)."""
    if publish is None:
        publish = os.environ.get("RC_NO_PUBLISH") != "1"
    t_start = time.time()
    os.makedirs(out_dir, exist_ok=True)
    tpl = json.load(open(os.path.join(template_dir, "template.json")))
    tpl = json.loads(json.dumps(tpl))           # work on a copy; the template on disk is not changed
    missing = package.check(tpl, template_dir)
    if missing:
        log(f"template not self-contained, fixing: {missing}")
        package.make(template_dir)
        tpl = json.load(open(os.path.join(template_dir, "template.json")))
    from . import assets
    if keep_fills:
        for x in tpl["slots"] + tpl.get("overlays", []):
            if x.get("fill") and (assets.is_original(template_dir, x["fill"]) or x["fill"].get("auto")) \
                    and x.get("kind") != "graphic":
                x["fill"] = None
    else:
        assets.clear_fills(tpl)
    if words_text and words_text.strip():
        words = os.path.join(out_dir, "words.txt")
        with open(words, "w", encoding="utf-8") as f:
            f.write(words_text)
    report = {"template": tpl.get("name"), "template_dir": os.path.abspath(template_dir),
              "clips_dir": os.path.abspath(clips_dir), "decisions": []}
    media = md.scan(clips_dir, cache_dir=os.path.join(out_dir, ".cache"))
    log(f"{sum(m['kind'] == 'video' for m in media)} videos, {sum(m['kind'] == 'photo' for m in media)} photos, "
        f"{sum(m['kind'] == 'audio' for m in media)} audio files in {clips_dir}")
    # audio first: a swapped song may move the cuts, and the clip windows depend on slot lengths
    song = song or next((m["path"] for m in media if m["kind"] == "audio"), None)
    if song:
        tpl["audio"]["swap"] = os.path.abspath(song)
        tpl["audio"]["use_original"] = False
        report["decisions"].append(f"audio: {os.path.basename(song)} (the original song is not used)")
        from .skills import enabled
        if snap and enabled(tpl, "music"):
            from . import beatgrid as beats
            moved = beats.snap_template(tpl, song)
            report["beats"] = moved
            report["decisions"].append(f"cuts snapped to the song's beats: {moved['summary']}")
        elif not enabled(tpl, "music"):
            report["decisions"].append("music sync: off (cuts stay on the template's frames)")
    else:
        report["decisions"].append("audio: the template's own copy of the original song")
    report["decisions"] += auto.plan(tpl, media, base=template_dir)
    apply_words_step(tpl, template_dir, words or find_words(clips_dir), words_text, keep_fills, report)
    if hook and not hook_video:          # with a video hook in front, the line goes on that (frame 0 of the result)
        from . import hooks
        e = hooks.find_words(hook)
        line = e["text"] if e else hook
        hooks.add_text_hook(tpl, line)
        h = tpl["hook"]
        report["hook"] = h
        report["decisions"].append(f"hook: \"{line}\" on screen 0-{h['seconds']} s ({h['place']}, {h['rows']} line(s), "
                                   f"{'clear of' if h['clear_of_template_words'] else 'over'} the template's own words)")
    if save_template:
        from . import template as tp
        disk = tp.load(template_dir)
        for a, b in zip(disk["slots"], tpl["slots"]):
            a["fill"] = b.get("fill")
        for a, b in zip(disk.get("overlays", []), tpl.get("overlays", [])):
            a["fill"] = b.get("fill")
        if not song:
            disk["text"] = tpl.get("text", [])
        tp.save(disk, template_dir)
    out = os.path.join(out_dir, "reel.mp4")
    exp = tpl.setdefault("export", {})
    exp["crf"] = crf or exp.get("crf_auto") or 20
    _render_atomic(tpl, out, template_dir, progress)
    mb = os.path.getsize(out) / 1e6
    while mb > MAX_MB and exp["crf"] < 34:
        exp["crf"] += 3
        log(f"{mb:.1f} MB > {MAX_MB} MB: rendering again at crf {exp['crf']}")
        _render_atomic(tpl, out, template_dir, progress)
        mb = os.path.getsize(out) / 1e6
    from .layers import SUBJECT_TYPES
    subj = [t for t in tpl.get("transitions", []) if t.get("type") in SUBJECT_TYPES]
    if subj:
        say = {"segment": "your subject cut out", "none": "no person in your shot -> hard cut (no invented shape)",
               "shape": "the original's subject shape snapped to your shot",
               "object": "your shot's own object cut out"}
        report["decisions"].append("cut-out transitions: " + ", ".join(
            f"#{t['id']} " + say.get(t.get("_user_matte_mode"), str(t.get("_user_matte_mode")))
            + (f" ({t['_matte_why']})" if t.get("_matte_why") else "") for t in subj))
    from . import compare as cp
    from .skills import enabled
    if enabled(tpl, "cover"):
        report["cover"] = cp.cover(out, os.path.join(out_dir, "cover.jpg"))
    else:
        report["decisions"].append("cover frame: off")
    if compare:
        try:
            ref = assets.reference(tpl)
        except FileNotFoundError:
            ref = None
        report["contact"] = cp.contact_sheet(ref, out, os.path.join(out_dir, "contact.jpg"), tpl)
        if ref:
            report["compare"] = cp.side_by_side(ref, out, os.path.join(out_dir, "compare.mp4"))
    report["reel"] = out
    report["size_mb"] = round(mb, 2)
    report["seconds"] = round(time.time() - t_start, 1)
    # Daxton's standing rule: every finished render, side-by-side and original also goes in ALL VIDEOS/
    from . import allvideos
    if hook_video:
        out = _prepend_hook(hook_video, clips_dir, out_dir, out, report, log, crf, hook)
    rid = tpl.get("id") or os.path.basename(os.path.normpath(template_dir))
    if any(o.get("layout") for o in tpl.get("overlays", [])):
        rid += " + layouts"          # overlay layouts added: not a plain remake of the template (LESSONS 45)
    label = f"auto, {os.path.basename(os.path.normpath(clips_dir))}" + (", swapped song" if song else "")
    if hook or hook_video:
        label += ", hook"
    if publish:
        try:
            allvideos.publish("ORIGINAL", rid.replace(" + layouts", ""), assets.reference(tpl), desc="the original reel (target)")
        except FileNotFoundError:
            pass
        allvideos.publish("REMAKE", rid, out, label, f"remake of {rid} with {os.path.basename(os.path.normpath(clips_dir))}",
                          newest=not song)
        if report.get("compare"):
            allvideos.publish("SIDE BY SIDE", rid, report["compare"], label, f"original | remake, {rid}", newest=not song)
    body = report.get("body_reel", out)
    report["checks"] = check(tpl, template_dir, body)
    if hook and not hook_video:
        from . import hooks
        ok, det = hooks.check_text_hook(tpl, body)
        report["checks"]["hook_drawn"] = ok
        report["checks"]["hook_readable"] = bool(det.get("readable"))
        report["hook_check"] = det
    if hook_video:
        report["checks"]["hook_joined"] = report.get("hook_joined", False)
        if hook:
            hc = report["hook_video"]["checks"]
            report["checks"]["hook_drawn"] = bool(hc.get("hook_drawn"))
            report["checks"]["hook_readable"] = bool(hc.get("hook_readable"))
    if publish:
        report["checks"]["in_all_videos"] = allvideos.check([out] + ([report["compare"]] if report.get("compare") else []))[0]
    report["checks"]["pass"] = all(v for k, v in report["checks"].items() if k != "pass")
    report["subject_transitions"] = tpl.pop("_subject_rows", [])
    report["layouts"] = tpl.pop("_layout_rows", [])
    report["trace_ious"] = tpl.pop("_trace_ious", {})   # cut-out matte vs the person model, per transition
    plan = {"slots": [{"id": s["id"], "kind": s["kind"], "t0": s["t0"], "t1": s["t1"], "fill": s.get("fill")}
                      for s in tpl["slots"]],
            "overlays": [{"id": o["id"], "kind": o["kind"], "fill": o.get("fill")} for o in tpl.get("overlays", [])],
            "text": [{"text": t.get("text"), "start": t["start"], "end": t["end"], "box": t["box"],
                      "hidden": t.get("hidden", False)} for t in tpl.get("text", [])],
            "audio": tpl.get("audio"), "transitions": tpl.get("transitions") and
            [{"id": t["id"], "type": t["type"], "matte": t.get("_user_matte_mode")} for t in tpl["transitions"]]}
    with open(os.path.join(out_dir, "plan.json"), "w") as f:
        json.dump(plan, f, indent=1, default=_plain)
    with open(os.path.join(out_dir, "report.json"), "w") as f:
        json.dump(report, f, indent=1, default=_plain)
    with open(os.path.join(out_dir, "report.md"), "w") as f:
        f.write(report_md(report))
    return report


def _prepend_hook(hook_template, clips_dir, out_dir, body, report, log, crf, hook=None):
    """Render another template's opening (hooks.extract) with the same clips and put it in front of the reel."""
    from . import hooks
    from .frames import probe
    src = hook_template if os.path.isdir(hook_template) else os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "templates", hook_template)
    hdir = os.path.join(out_dir, "hook_template")
    hooks.extract(src, hdir)
    hrep = run(hdir, clips_dir, os.path.join(out_dir, "hook"), compare=False, crf=crf, log=log, publish=False, hook=hook)
    joined = os.path.join(out_dir, "reel_with_hook.mp4")
    hooks.join(hrep["reel"], body, joined)
    hp, bp, jp = probe(hrep["reel"]), probe(body), probe(joined)
    report["body_reel"] = body
    report["hook_video"] = {"template": os.path.basename(os.path.normpath(src)), "seconds": round(hp["duration"], 2),
                            "checks_pass": hrep["checks"]["pass"], "checks": hrep["checks"], "reel": hrep["reel"]}
    if hrep.get("hook"):
        report["hook"] = hrep["hook"]
    report["hook_joined"] = abs(jp["duration"] - (hp["duration"] + bp["duration"])) < 0.35 and hrep["checks"]["pass"]
    report["decisions"].append(f"hook video: the first {hp['duration']:.2f} s of {report['hook_video']['template']} "
                               f"rendered with the same clips, then the reel")
    return joined


def apply_words_step(tpl, template_dir, wpath, words_text, keep_fills, report):
    """Step 3 (words), shared by `run` and `assign`: the words typed in the editor, a words file, or none
    (every text item stays empty: the original reel's words are never drawn)."""
    user_edited = keep_fills and any(it.get("user_text") and it.get("text") for it in tpl.get("text", []))
    if user_edited and not (words_text and words_text.strip()):
        report["decisions"].append("words: the ones typed in the editor")
        for it in tpl.get("text", []):
            if not it.get("user_text"):
                it["text"], it["hidden"] = "", True
            it["auto_contrast"] = True
    elif wpath:
        ws, items = auto.read_words(wpath)
        from . import textroles
        if any("role" not in it for it in tpl.get("text", [])):
            textroles.classify(tpl)             # templates made before text roles existed
        used, unused = auto.apply_words(tpl, ws, items, base=template_dir)
        report["decisions"].append(f"words: {used + len(items)} text items from {os.path.basename(wpath)}"
                                   + (f" ({unused} words left over)" if unused else ""))
    else:
        auto.strip_original_words(tpl)
        for it in tpl.get("text", []):
            it["hidden"] = True
        if tpl.get("text"):
            report["decisions"].append(f"words: none given, so the template's {len(tpl['text'])} text items "
                                       "stay empty (add a words.txt to the folder)")


def assign(template_dir, clips_dir, words_text=None, progress=None, keep=False):
    """The simple page's "Auto-assign": every slot / footage layer the user did not pick by hand gets a clip
    from clips_dir (same planner as `run`, steps 1-3), saved into template.json with paths relative to the
    template; nothing is rendered, so the user can look, swap, then Render exactly what they see.
    keep: every clip already on a shot stays (only empty shots are filled), e.g. before a render."""
    from . import template as tp
    from . import assets
    if package.check(tp.load(template_dir), template_dir):
        package.make(template_dir)
    tpl = tp.load(template_dir)
    for x in tpl["slots"] + tpl.get("overlays", []):
        if x.get("fill") and (assets.is_original(template_dir, x["fill"]) or (x["fill"].get("auto") and not keep)) \
                and x.get("kind") != "graphic":
            x["fill"] = None
    progress and progress(0.05)
    media = md.scan(clips_dir, cache_dir=os.path.join(template_dir, ".cache"))
    progress and progress(0.8)
    report = {"decisions": []}
    report["decisions"] += auto.plan(tpl, media, base=template_dir)
    wfile = None
    if words_text and words_text.strip():
        wfile = os.path.join(template_dir, ".cache", "words.txt")
        os.makedirs(os.path.dirname(wfile), exist_ok=True)
        with open(wfile, "w", encoding="utf-8") as f:
            f.write(words_text)
        tpl["words_script"] = words_text
    apply_words_step(tpl, template_dir, wfile, words_text, True, report)
    root = os.path.realpath(template_dir) + os.sep
    for x in tpl["slots"] + tpl.get("overlays", []):
        f = x.get("fill")
        if f and f.get("path") and os.path.realpath(f["path"]).startswith(root):
            f["path"] = os.path.relpath(os.path.realpath(f["path"]), os.path.realpath(template_dir))
    tp.save(tpl, template_dir)
    progress and progress(1.0)
    return report


def _plain(v):
    """numpy scalars in a report -> plain Python (a finished render must not be lost to a json type error)."""
    if isinstance(v, np.generic):
        return v.item()
    raise TypeError(f"{type(v).__name__} is not JSON serializable")


def _render_atomic(tpl, out, base, progress=None):
    """Render to a side file and rename when complete: an interrupted run never leaves a stub reel.mp4."""
    part = out[:-4] + ".part.mp4"
    rd.render(tpl, part, base=base, progress=progress)
    os.replace(part, out)


def check(tpl, wd, out):
    """Self-checks on the finished reel: every slot filled with the user's media, no original words drawn,
    no original footage, size limit, the reel's length."""
    from .frames import probe
    from . import assets
    from .layers import SUBJECT_TYPES
    from .skills import enabled
    res = {}
    res["all_slots_filled"] = all(s.get("fill") for s in tpl["slots"])
    res["all_layers_filled"] = all(o.get("fill") for o in tpl.get("overlays", []))
    res["no_original_footage"] = not any(assets.is_original(wd, x.get("fill")) for x in
                                         tpl["slots"] + [o for o in tpl.get("overlays", []) if o.get("kind") != "graphic"])
    res["no_original_words"] = not any(
        it.get("text") and not it.get("hidden") and not it.get("user_text") for it in tpl.get("text", []))
    if enabled(tpl, "captions"):
        res["captions_filled"] = captions_filled(tpl)["pass"]
    if tpl.get("effects") and enabled(tpl, "hud"):
        from . import game
        g = game.check_render(tpl, out)
        res["hud_drawn"] = bool(g["pass"])
    if enabled(tpl, "captions"):
        td = text_drawn(tpl, out, wd)
        if td is not None:
            res["text_drawn"] = td >= 0.9
    p = probe(out)
    res["frames_ok"] = abs(p["duration"] - tpl["n_frames"] / tpl["fps"]) < 0.2
    # never invent a matte: every cut-out is the user's subject or degrades to a cut, nothing else
    # each cut-out traces the person in the user's frame: the matte used vs the person model on that frame
    track_people = enabled(tpl, "people") and enabled(tpl, "overlays")
    if track_people:
        ious = []
        for t in tpl.get("transitions", []):
            if t.get("type") in SUBJECT_TYPES and t.get("_matte_sample") is not None \
                    and t.get("_user_matte_mode") == "segment":         # a "shape" matte is checked by subject_layers
                from . import persons
                fb, mt = t["_matte_sample"]
                pm = persons.person_mask(fb)
                if pm is not None:
                    a, b = mt > 0.5, pm > 0.5
                    ious.append(float((a & b).sum() / max(1, (a | b).sum())))
                    tpl.setdefault("_trace_ious", {})[t["id"]] = round(ious[-1], 3)
                t.pop("_matte_sample", None)
        res["cutouts_trace_person"] = all(v >= 0.6 for v in ious)
    if enabled(tpl, "layout"):
        from . import layouts
        lc = layouts.check(tpl, out)
        if lc["rows"]:
            res["layouts_drawn"] = lc["pass"]          # every layout window drawn where the layout puts it
            tpl["_layout_rows"] = lc["rows"]
    if track_people:
        sj = subject_transitions(tpl, out)
        if sj["rows"]:
            res["subject_layers"] = sj["pass"]
            tpl["_subject_rows"] = sj["rows"]
        res["no_invented_mattes"] = all(t.get("_user_matte_mode") in (None, "segment", "shape", "object", "none")
                                        for t in tpl.get("transitions", []) if t.get("type") in SUBJECT_TYPES)
    # layer count per frame of every pane / box transition is the template's (the render draws all of them)
    res["layers_as_template"] = all(len(f.get("polys", [1])) == n for t in tpl.get("transitions", [])
                                    if t.get("type") not in SUBJECT_TYPES
                                    for f, n in zip(t["frames"], t.get("layers") or [len(f.get("polys", [1])) for f in t["frames"]]))
    if enabled(tpl, "overlays") and enabled(tpl, "cards") and enabled(tpl, "social"):
        lt = layer_types(tpl, out)
        if lt["layers"]:
            res["layer_types"] = lt["pass"]          # ChatGPT round 2: geometry alone let photos stand in for cards
    res["under_45mb"] = os.path.getsize(out) < MAX_MB * 1e6
    if enabled(tpl, "layout") and enabled(tpl, "overlays"):
        from .verify import pane_report
        panes = pane_report(tpl, out)
        if panes:
            res["panels_pane_count"] = all(x["pass"] for x in panes)   # e.g. DboT's three panes at 12.4 s
    res["pass"] = all(res.values())
    return res


def text_drawn(tpl, video, base):
    """Every text item that has words is on screen in the render (ChatGPT DZ0du round 1: captions were missing
    at 2-3 s, 12.5-15 s and 31-38.9 s while every "filled" check passed). At each item's middle frame (a typed or
    zooming line: its last frames), the render's pixels under the item's own drawn ink must be its colour (within 60) in
    >= 50 % of them. Returns the share of items that pass (None: no words)."""
    from . import textrender as tr
    from .frames import read_frames
    want = {}
    for it in tpl.get("text", []):
        if not it.get("text") or it.get("hidden") or it["end"] <= it["start"]:
            continue
        # a typed or zooming line is checked where it is whole and at full size (its last frames)
        grows = (it.get("animation") or {}).get("type") in ("type-on", "zoom")
        k = it["end"] - 2 if grows else (it["start"] + it["end"]) // 2
        want.setdefault(max(it["start"], k), []).append(it)
    if not want:
        return None
    ok = []
    last = max(want)
    for k, f in enumerate(read_frames(video)):
        if k > last:
            break
        for it in want.get(k, []):
            try:
                spr, (x, y) = tr.sprite(it, base=base)
            except Exception:  # noqa: BLE001
                ok.append(False)
                continue
            a = spr[..., 3]
            core = a > 0.8
            if (it.get("animation") or {}).get("type") == "type-on":
                pass
            H, W = f.shape[:2]
            ys, xs = np.nonzero(core)
            ys, xs = ys + y, xs + x
            inb = (ys >= 0) & (ys < H) & (xs >= 0) & (xs < W)
            if inb.sum() < 10:
                ok.append(False)
                continue
            px = f[ys[inb], xs[inb]].astype(np.int16)
            col = spr[..., :3][core][inb].astype(np.int16)
            ok.append(float((np.abs(px - col).max(axis=1) < 60).mean()) >= 0.5)
    return float(np.mean(ok)) if ok else None


def frame_at(video, k):
    """Frame k of a video (RGB, full size), or None."""
    from .frames import read_frames
    for i, f in enumerate(read_frames(video)):
        if i == k:
            return f
    return None


def _template_subject(t, f, shape):
    """The original's subject silhouette of transition t on frame f (bool, `shape`), or None."""
    fr = next((x for x in t["frames"] if x["frame"] == f), {})
    p = fr.get("subject")
    base = t.get("_base")
    if not p or not base or not os.path.exists(os.path.join(base, p)):
        return None
    im = cv2.imread(os.path.join(base, p), cv2.IMREAD_GRAYSCALE)
    return cv2.resize(im, (shape[1], shape[0]), interpolation=cv2.INTER_NEAREST) > 127


def subject_transitions(tpl, video, soft_max=0.04, band_min=0.97, handoff_min=0.5):
    """Subject transitions drawn from the user's clips (cut-out / layered / carry, LESSONS 40-42), per
    transition, from what the render drew (`T["_drawn"]`) and the finished video:
    - hard: the subject is opaque with a 1 px edge, not a see-through ghost: pixels with 0.1 < alpha < 0.9 inside
      the subject (3 px in from its edge) are <= soft_max of it (DboT 13.67 s: the model's soft edge made a half-transparent hand);
    - band: a layered reveal draws the template's band on every frame (>= band_min of the band shows the
      next shot; DboT 10.27 / 18.53 s were drawn as a lone subject or nothing);
    - hand-off: the subject does not jump at the cut: the last drawn subject vs the person traced on the first
      frame after the transition in the video, IoU >= handoff_min;
    - fit (information): IoU of the drawn subject's box with the original's subject box;
    - type / size / shape (LESSON 50): an object reveal is never a traced person; in a layered reveal a traced person
      covers at most 3x the original's subject outside the band; a "shape" matte keeps IoU >= 0.6 with the original's silhouette.
    - own object (LESSON 58): an object reveal traced from the user's own object ("object" mode) covers
      OBJECT_AREA x the original's object and hands off to the same object on the frame after (handoff_iou).
    A transition whose shot had no person (hard cut, nothing drawn) is reported, not failed (never invent)."""
    from .layers import SUBJECT_TYPES, rect_mask, subject_box
    rows = []
    for t in tpl.get("transitions", []):
        if t.get("type") not in SUBJECT_TYPES or not t.get("_drawn"):
            continue
        dr = t["_drawn"]
        ks = sorted(dr)
        drawn = [k for k in ks if dr[k]["subject"].any()]
        r = {"id": t["id"], "type": t["type"], "frames": [t["start"], t["end"]], "subject_frames": len(drawn)}
        from .layouts import covers
        cov = covers(tpl, t["start"], t["end"] + 1)
        if cov:          # a layout on a plain background hides the whole transition (and the frame after it)
            r.update({"hidden_by_layer": cov, "pass": True})
            rows.append(r)
            continue
        r["kind"] = t.get("_subject_kind")
        r["mode"] = t.get("_user_matte_mode")
        if drawn:
            soft = []
            for k in drawn:
                # half-transparent pixels INSIDE the subject (3 px in from its edge; the 1 px anti-aliased edge
                # is not a ghost at any resolution)
                inner = cv2.erode(dr[k]["subject"].astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
                sm = dr[k]["soft"]
                soft.append(float(((sm > 0.1) & (sm < 0.9) & inner).sum() / max(1, inner.sum())))
            r["soft_share"] = round(max(soft), 4)
            r["hard"] = r["soft_share"] <= soft_max
            fits = []
            for k in drawn:
                fr = next((x for x in t["frames"] if x["frame"] == k), {})
                if fr.get("subject_box"):
                    from .auto import box_iou
                    fits.append(box_iou(subject_box(dr[k]["subject"]), fr["subject_box"]))
            r["box_fit"] = round(float(np.mean(fits)), 3) if fits else None
            if r["mode"] == "segment" and t["type"] != "carry":
                # the size of the original's subject (ChatGPT DboT 2026-11-05, 18.53 s: a car-interior close-up
                # flooding the band): outside the band, the traced person covers at most 3x the original's subject
                # on every frame of a layered reveal; on a plain cut-out the ratio is reported (a real person,
                # even oversized, reads better than a silhouette cut from the wrong footage)
                ratios = []
                for k in drawn:
                    tm = _template_subject(t, k, dr[k]["subject"].shape)
                    fr = next((x for x in t["frames"] if x["frame"] == k), {})
                    if tm is None:
                        continue
                    bm = rect_mask(fr["band"], *tm.shape) if fr.get("band") else np.zeros_like(tm)
                    ratios.append(float((dr[k]["subject"] & ~bm).mean()) / max(0.003, float((tm & ~bm).mean())))
                r["area_ratio"] = round(max(ratios), 2) if ratios else None
                if t["type"] == "layered":
                    from .segment import LAYERED_AREA_MAX
                    r["size_fit"] = r["area_ratio"] is None or r["area_ratio"] <= LAYERED_AREA_MAX + 1e-6
            if r["kind"] == "object":
                r["type_fit"] = r["mode"] != "segment"        # an object reveal is never a traced person
            if r["mode"] == "object":
                from .segment import OBJECT_AREA
                ratios = []
                for k in drawn:
                    tm = _template_subject(t, k, dr[k]["subject"].shape)
                    fr = next((x for x in t["frames"] if x["frame"] == k), {})
                    bm = rect_mask(fr["band"], *tm.shape) if tm is not None and fr.get("band") else None
                    if bm is not None:      # a layered reveal: only the breakout, as segment.own_object measures it
                        pa, ta = float((dr[k]["subject"] & ~bm).mean()), float((tm & ~bm).mean())
                        ratios.append((pa - 0.01) / max(1e-4, ta) if pa > 2.5 * ta + 0.01 else pa / max(1e-4, ta))
                    elif tm is not None and tm.any():
                        ratios.append(float(dr[k]["subject"].mean()) / float(tm.mean()))
                r["area_ratio"] = round(float(np.median(ratios)), 2) if ratios else None
                lim = (OBJECT_AREA[0], 2.5) if t["type"] == "layered" else OBJECT_AREA
                r["size_fit"] = r["area_ratio"] is None or lim[0] <= r["area_ratio"] <= lim[1] + 1e-6
            hid = covers(tpl, t["end"], t["end"] + 1)
            if hid:          # the frame after the transition is under a layout on a plain background
                r["handoff_hidden_by_layer"] = hid
            elif r["mode"] == "shape":
                # the original's silhouette snapped to the user's frame: it keeps the original's shape and size
                # (it is the B plate seen through it, so nothing jumps at the cut either)
                ious = []
                for k in drawn:
                    tm = _template_subject(t, k, dr[k]["subject"].shape)
                    if tm is not None:
                        ious.append(float((tm & dr[k]["subject"]).sum() / max(1, (tm | dr[k]["subject"]).sum())))
                r["shape_iou"] = round(min(ious), 3) if ious else None
                r["shape_fit"] = r["shape_iou"] is None or r["shape_iou"] >= 0.6
            elif t["type"] != "carry" and video:
                from . import persons
                f1 = frame_at(video, t["end"])
                # the hand-off: the drawn subject vs what the frame after shows; an object reveal's own object is
                # any of the model's things (his bison), not a person (LESSON 58)
                if f1 is None:
                    pm = None
                elif r["mode"] == "object":
                    pm = persons.thing_mask(f1)
                    pm = None if pm is None else pm.astype(np.float32)
                else:
                    pm = persons.person_mask(f1)
                last = dr[drawn[-1]]["subject"]
                if pm is not None:
                    pb = cv2.resize((pm > 0.5).astype(np.uint8), (last.shape[1], last.shape[0])) > 0
                    r["handoff_iou"] = round(float((pb & last).sum() / max(1, (pb | last).sum())), 3)
                else:
                    r["handoff_iou"] = None
                r["handoff"] = r["handoff_iou"] is None or r["handoff_iou"] >= handoff_min
        if t["type"] == "layered":
            cov = []
            for k in ks:
                fr = next((x for x in t["frames"] if x["frame"] == k), {})
                if fr.get("band"):
                    soft = dr[k]["soft"]
                    bm = rect_mask(fr["band"], *soft.shape)
                    cov.append(float((soft[bm] > 0.5).mean()) if bm.any() else 0.0)
            r["band_cover"] = round(min(cov), 3) if cov else 0.0
            r["band"] = bool(cov) and min(cov) >= band_min
        # once a subject is traced it is drawn on most of the transition, not flashed on its last frame
        r["steady"] = not drawn or len(drawn) >= 0.5 * len(ks)
        r["pass"] = all(r.get(k, True) for k in ("hard", "handoff", "band", "steady", "shape_fit", "size_fit", "type_fit"))
        rows.append(r)
    for t in tpl.get("transitions", []):
        t.pop("_drawn", None)
        t.pop("_base", None)
    return {"rows": rows, "pass": all(r["pass"] for r in rows)}


def captions_filled(tpl, need=0.95):
    """Every caption the original shows has the user's words on screen at that time and row (ChatGPT DZ0du round
    1: whole caption runs were empty while every check passed). Caption frames = frames of the template's main
    text items (they carry the original's words as `original_text`); covered = a visible item with text overlaps
    it in time and row. Returns {"share", "empty": [(start, end)], "pass"}."""
    from .textroles import role_of
    txt = tpl.get("text", [])
    main = [it for it in txt if it.get("original_text") and role_of(it) == "main"]
    shown = [it for it in txt if it.get("text") and not it.get("hidden")]
    tot = cov = 0
    empty = []
    for it in main:
        b = it.get("original_box") or it["box"]
        n = it["end"] - it["start"]
        frames = np.zeros(max(0, n), bool)
        for o in shown:
            ob = o["box"]
            if min(ob[3], b[3]) - max(ob[1], b[1]) <= 0.3 * (b[3] - b[1]) and o is not it:
                continue
            frames[max(0, o["start"] - it["start"]):max(0, o["end"] - it["start"])] = True
        tot += n
        cov += int(frames.sum())
        if n and frames.mean() < 0.5:
            empty.append((it["start"], it["end"]))
    share = cov / tot if tot else 1.0
    return {"share": round(share, 3), "empty": sorted(set(empty)), "pass": share >= need}


def layer_types(tpl, video):
    """Each layer renders as its TYPE, not just in its box: a card looks like a card (mostly one flat colour, its
    words drawn), an embedded post keeps the A-roll around it (its slots are A-roll slots) and shows its app
    chrome (white marks in its right-hand icon column), a photo/video layer is filled."""
    from . import cards
    from .frames import read_frames
    from .render import _box_at
    want = {}
    for o in tpl.get("overlays", []):
        if o.get("hidden"):
            continue
        a, b = (o.get("appear") or [[o.get("frame0", 0), o.get("frame1", 0)]])[0]
        want.setdefault((a + b) // 2, []).append(o)
    rows = []
    group = {i for g in tpl.get("groups", []) for i in g["slots"]}
    for k, f in enumerate(read_frames(video)):
        for o in want.get(k, []):
            x, y, w, h, _ = _box_at(o, k, tpl["w"], tpl["h"])
            crop = f[y:y + h, x:x + w]
            r = {"id": o["id"], "kind": o.get("kind")}
            if o.get("kind") == "card":
                r["flat_share"] = round(cards.flat_share(crop), 3)
                r["ok"] = r["flat_share"] >= cards.FLAT_SHARE
            elif o.get("inset"):
                under = [s["index"] for s in tpl["slots"] if s["start"] < o["frame1"] and o["frame0"] < s["end"]]
                r["aroll_under"] = all(i in group for i in under)
                ok = r["aroll_under"] and bool(o.get("fill"))
                if o.get("chrome"):
                    col = crop[int(0.5 * h):int(0.9 * h), int(0.86 * w):int(0.97 * w)].astype(np.int16)
                    white = (col.min(axis=2) > 225).mean()
                    r["chrome_marks"] = round(float(white), 4)
                    ok = ok and white > 0.004
                r["ok"] = ok
            else:
                r["ok"] = bool(o.get("fill"))
            rows.append(r)
        if want and k > max(want):
            break
    return {"layers": rows, "pass": all(r["ok"] for r in rows)}


def report_md(r):
    lines = [f"# Auto render: {r['template']}", "",
             f"Clips: `{r['clips_dir']}`  ", f"Reel: `{os.path.basename(r['reel'])}` ({r['size_mb']} MB, "
             f"made in {r['seconds']} s, no one touched it)", "", "## What went where", ""]
    lines += [f"- {d}" for d in r["decisions"]]
    lines += ["", "## Checks", ""]
    lines += [f"- {k}: {'PASS' if v else 'FAIL'}" for k, v in r["checks"].items() if k != "pass"]
    if r.get("trace_ious"):
        lines.append("  (cut-out matte vs person model IoU, needs 0.6: "
                     + ", ".join(f"#{k} {v}" for k, v in r["trace_ious"].items()) + ")")
    if r.get("layouts"):
        lines += ["", "## Layouts (overlay windows)", ""]
        lines += [f"- layer {x['id']} {x['layout']}: edge contrast {x['edge_contrast_min']}"
                  + (f", before reveal {x['before_reveal_max']}" if "before_reveal_max" in x else "")
                  + f" -> {'PASS' if x['pass'] else 'FAIL'}" for x in r["layouts"]]
    if r.get("subject_transitions"):
        lines += ["", "## Subject transitions (cut-out / layered / carry)", ""]
        for x in r["subject_transitions"]:
            lines.append(f"- #{x['id']} {x['type']} frames {x['frames']}: subject on {x['subject_frames']} frames"
                         + (f", edge soft share {x['soft_share']}" if "soft_share" in x else "")
                         + (f", band cover {x['band_cover']}" if "band_cover" in x else "")
                         + (f", hand-off IoU {x['handoff_iou']}" if x.get("handoff_iou") is not None else "")
                         + (f", box match {x['box_fit']}" if x.get("box_fit") is not None else "")
                         + (f", hidden under layout layer {x['hidden_by_layer']}" if x.get("hidden_by_layer") else "")
                         + (f", hand-off frame under layout layer {x['handoff_hidden_by_layer']}"
                            if x.get("handoff_hidden_by_layer") else "")
                         + f" -> {'PASS' if x['pass'] else 'FAIL'}")
    lines += ["", "Files: reel.mp4" + (", cover.jpg" if r.get("cover") else "")
              + (", compare.mp4 (original | this)" if r.get("compare") else "")
              + (", contact.jpg" if r.get("contact") else "") + ", plan.json, report.json", ""]
    return "\n".join(lines)
