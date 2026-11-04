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
        progress=None, log=print, words_text=None, keep_fills=False, save_template=False):
    """keep_fills: slots / layers the user already filled stay (the UI); save_template: write the chosen
    fills and words back into template.json so they show (and stay editable) in the UI."""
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
        if snap:
            from . import beatgrid as beats
            moved = beats.snap_template(tpl, song)
            report["beats"] = moved
            report["decisions"].append(f"cuts snapped to the song's beats: {moved['summary']}")
    else:
        report["decisions"].append("audio: the template's own copy of the original song")
    report["decisions"] += auto.plan(tpl, media)
    wpath = words or find_words(clips_dir)
    user_edited = keep_fills and any(it.get("user_text") and it.get("text") for it in tpl.get("text", []))
    if user_edited and not (words_text and words_text.strip()):
        report["decisions"].append("words: the ones typed in the editor")
        for it in tpl.get("text", []):
            if not it.get("user_text"):
                it["text"], it["hidden"] = "", True
            it["auto_contrast"] = True
    elif wpath:
        ws, items = auto.read_words(wpath)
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
    mattes = {t["id"]: t.get("_user_matte_mode") for t in tpl.get("transitions", []) if t.get("type") == "cutout"}
    if mattes:
        report["decisions"].append("cut-out transitions: " + ", ".join(
            f"#{k} " + {"segment": "your subject cut out", "none": "no person in your shot -> hard cut (no invented shape)"}.get(v, str(v))
            for k, v in mattes.items()))
    from . import compare as cp
    report["cover"] = cp.cover(out, os.path.join(out_dir, "cover.jpg"))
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
    rid = tpl.get("id") or os.path.basename(os.path.normpath(template_dir))
    label = f"auto, {os.path.basename(os.path.normpath(clips_dir))}" + (", swapped song" if song else "")
    try:
        allvideos.publish("ORIGINAL", rid, assets.reference(tpl), desc="the original reel (target)")
    except FileNotFoundError:
        pass
    allvideos.publish("REMAKE", rid, out, label, f"remake of {rid} with {os.path.basename(os.path.normpath(clips_dir))}",
                      newest=not song)
    if report.get("compare"):
        allvideos.publish("SIDE BY SIDE", rid, report["compare"], label, f"original | remake, {rid}", newest=not song)
    report["checks"] = check(tpl, template_dir, out)
    report["checks"]["in_all_videos"] = allvideos.check([out] + ([report["compare"]] if report.get("compare") else []))[0]
    report["checks"]["pass"] = all(v for k, v in report["checks"].items() if k != "pass")
    plan = {"slots": [{"id": s["id"], "kind": s["kind"], "t0": s["t0"], "t1": s["t1"], "fill": s.get("fill")}
                      for s in tpl["slots"]],
            "overlays": [{"id": o["id"], "kind": o["kind"], "fill": o.get("fill")} for o in tpl.get("overlays", [])],
            "text": [{"text": t.get("text"), "start": t["start"], "end": t["end"], "box": t["box"],
                      "hidden": t.get("hidden", False)} for t in tpl.get("text", [])],
            "audio": tpl.get("audio"), "transitions": tpl.get("transitions") and
            [{"id": t["id"], "type": t["type"], "matte": t.get("_user_matte_mode")} for t in tpl["transitions"]]}
    with open(os.path.join(out_dir, "plan.json"), "w") as f:
        json.dump(plan, f, indent=1)
    with open(os.path.join(out_dir, "report.json"), "w") as f:
        json.dump(report, f, indent=1)
    with open(os.path.join(out_dir, "report.md"), "w") as f:
        f.write(report_md(report))
    return report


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
    res = {}
    res["all_slots_filled"] = all(s.get("fill") for s in tpl["slots"])
    res["all_layers_filled"] = all(o.get("fill") for o in tpl.get("overlays", []))
    res["no_original_footage"] = not any(assets.is_original(wd, x.get("fill")) for x in
                                         tpl["slots"] + [o for o in tpl.get("overlays", []) if o.get("kind") != "graphic"])
    res["no_original_words"] = not any(
        it.get("text") and not it.get("hidden") and not it.get("user_text") for it in tpl.get("text", []))
    if tpl.get("effects"):
        from . import game
        g = game.check_render(tpl, out)
        res["hud_drawn"] = bool(g["pass"])
    p = probe(out)
    res["frames_ok"] = abs(p["duration"] - tpl["n_frames"] / tpl["fps"]) < 0.2
    # never invent a matte: every cut-out is the user's subject or degrades to a cut, nothing else
    # each cut-out traces the person in the user's frame: the matte used vs the person model on that frame
    ious = []
    for t in tpl.get("transitions", []):
        if t.get("type") == "cutout" and t.get("_matte_sample") is not None:
            from . import persons
            fb, mt = t["_matte_sample"]
            pm = persons.person_mask(fb)
            if pm is not None:
                a, b = mt > 0.5, pm > 0.5
                ious.append(float((a & b).sum() / max(1, (a | b).sum())))
            t.pop("_matte_sample", None)
    res["cutouts_trace_person"] = all(v >= 0.6 for v in ious)
    res["no_invented_mattes"] = all(t.get("_user_matte_mode") in (None, "segment", "none")
                                    for t in tpl.get("transitions", []) if t.get("type") == "cutout")
    # layer count per frame of every pane / box transition is the template's (the render draws all of them)
    res["layers_as_template"] = all(len(f.get("polys", [1])) == n for t in tpl.get("transitions", [])
                                    for f, n in zip(t["frames"], t.get("layers") or [len(f.get("polys", [1])) for f in t["frames"]]))
    res["under_45mb"] = os.path.getsize(out) < MAX_MB * 1e6
    from .verify import pane_report
    panes = pane_report(tpl, out)
    if panes:
        res["panels_pane_count"] = all(x["pass"] for x in panes)   # e.g. DboT's three panes at 12.4 s
    res["pass"] = all(res.values())
    return res


def report_md(r):
    lines = [f"# Auto render: {r['template']}", "",
             f"Clips: `{r['clips_dir']}`  ", f"Reel: `{os.path.basename(r['reel'])}` ({r['size_mb']} MB, "
             f"made in {r['seconds']} s, no one touched it)", "", "## What went where", ""]
    lines += [f"- {d}" for d in r["decisions"]]
    lines += ["", "## Checks", ""]
    lines += [f"- {k}: {'PASS' if v else 'FAIL'}" for k, v in r["checks"].items() if k != "pass"]
    lines += ["", "Files: reel.mp4, cover.jpg" + (", compare.mp4 (original | this)" if r.get("compare") else "")
              + (", contact.jpg" if r.get("contact") else "") + ", plan.json, report.json", ""]
    return "\n".join(lines)
