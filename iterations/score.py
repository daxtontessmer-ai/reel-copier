#!/usr/bin/env python3
"""Reel Copier benchmark: run the same four jobs every iteration and score them the same way every time.

  python3 iterations/score.py run NNN        # run the 4 benchmark jobs, then score them -> iterations/NNN/scores.json
  python3 iterations/score.py score NNN      # score outputs that are already there (no new renders)
  python3 iterations/score.py judge NNN 7.0 "why"   # store the AI judge score (an opinion, not a measurement)

The jobs (inputs never change between iterations, see SCORING.md):
  own_DeDAuufgn2C      Auto-make from user_clips/ + words "me and the boys before finals week hit" (portfolio Test 1)
  own_DdttsZCqYA5      Auto-make from user_clips/ + auto-proof/words_DdttsZCqYA5.txt
  rebuild_DeDAuufgn2C  regress.py: rebuild from the reel's own clips, then verify against the original
  rebuild_DdttsZCqYA5  same (portfolio Test 2's template)

Big files (renders) go to .scratch/bench/NNN/ (git-ignored). Only small files go into iterations/NNN/.
Run it with the app's Python: PY=$(sh phase-16-cloud-1/setup_env.sh); $PY iterations/score.py run 001
"""
import calendar
import json
import os
import re
import shutil
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
APP = os.path.join(REPO, "phase-16-cloud-1")
sys.path.insert(0, APP)
SCRATCH = os.environ.get("RC_BENCH_DIR") or os.path.join(REPO, ".scratch", "bench")

TEMPLATES = ["DeDAuufgn2C", "DdttsZCqYA5"]
WORDS = {"DeDAuufgn2C": os.path.join(HERE, "bench_inputs", "words_DeDAuufgn2C.txt"),
         "DdttsZCqYA5": os.path.join(HERE, "bench_inputs", "words_DdttsZCqYA5.txt")}
CLIPS = os.path.join(REPO, "user_clips")

# Copy Fidelity weights (points out of 100; the score is the sum / 10). Written out in SCORING.md.
WEIGHTS = {
    "rebuild_cuts": 7, "rebuild_ssim": 8, "rebuild_text": 5, "rebuild_audio": 5,
    "own_cuts": 15, "own_motion": 15, "own_look": 10, "own_caption_place": 10, "own_words": 10,
    "own_audio": 5, "own_checks": 5, "own_ssim": 5,
}


def clamp01(x):
    return float(min(1.0, max(0.0, x)))


# ------------------------------------------------------------------------------------------------ running

def jobs(n):
    out = os.path.join(SCRATCH, n)
    py = sys.executable
    js = {}
    for t in TEMPLATES:
        d = os.path.join(out, f"own_{t}")
        js[f"own_{t}"] = [py, os.path.join(APP, "reelcopier16.py"), "auto", t, CLIPS, "-o", d,
                         "--words", WORDS[t], "--no-publish"]
        code = ("import sys, json, shutil, os; sys.path.insert(0, %r); import regress; "
                "r = regress.run(%r, %r); w = os.path.join(%r, %r); "
                "json.dump(r, open(os.path.join(%r, 'regress.json'), 'w'), indent=1, default=str); "
                "shutil.copyfile(os.path.join(w, 'regress.mp4'), os.path.join(%r, 'regress.mp4'))") % (
            APP, t, os.path.join(out, "_work"), os.path.join(out, "_work"), t,
            os.path.join(out, f"rebuild_{t}"), os.path.join(out, f"rebuild_{t}"))
        js[f"rebuild_{t}"] = [py, "-c", code]
    return js


def _commit():
    """The app code being measured: HEAD, plus "+uncommitted" if phase-16-cloud-1 has changes not committed."""
    c = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "phase-16-cloud-1"], cwd=REPO, capture_output=True,
                           text=True).stdout.strip()
    return c + ("+uncommitted" if dirty else "")


def run(n):
    out = os.path.join(SCRATCH, n)
    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(out)
    procs = {}
    t0 = {}
    env = dict(os.environ, RC_NO_PUBLISH="1")
    json.dump(_commit(), open(os.path.join(out, "commit.json"), "w"))
    for name, cmd in jobs(n).items():
        os.makedirs(os.path.join(out, name), exist_ok=True)
        log = open(os.path.join(out, name, "log.txt"), "w")
        t0[name] = time.time()
        procs[name] = (subprocess.Popen(cmd, cwd=APP, stdout=log, stderr=subprocess.STDOUT, env=env), log)
    took = {}
    while procs:
        for name in list(procs):
            p, log = procs[name]
            if p.poll() is not None:
                took[name] = {"seconds": round(time.time() - t0[name], 1), "exit": p.returncode}
                log.close()
                del procs[name]
                print(f"{name}: exit {took[name]['exit']} in {took[name]['seconds']} s", flush=True)
        time.sleep(2)
    json.dump(took, open(os.path.join(out, "jobs.json"), "w"), indent=1)
    return score(n)


# ------------------------------------------------------------------------------------------------ measuring

def _frames_small(path, w=135, h=240):
    from remake.frames import read_frames
    return np.stack(list(read_frames(path, w, h)))


def _lab(rgb):
    import cv2
    lab = cv2.cvtColor(np.ascontiguousarray(rgb), cv2.COLOR_RGB2LAB).astype(np.float32)
    lab[..., 0] *= 100.0 / 255.0
    lab[..., 1:] -= 128.0
    return lab


def per_shot(ref, test, tpl):
    """Per shot: motion (mean |frame difference| over the moving pixels), colour (mean Lab), from both videos."""
    A, B = _frames_small(ref), _frames_small(test)
    n = min(len(A), len(B))
    A, B = A[:n], B[:n]
    ga, gb = A.mean(axis=3), B.mean(axis=3)
    # footage = pixels that change over the video (bars, cards and static captions do not)
    ma, mb = ga.std(axis=0) > 3.0, gb.std(axis=0) > 3.0
    rows = []
    for s in tpl["slots"]:
        a, b = s["start"] + 2, min(s["end"], n)
        if b - a < 2:
            continue
        da = np.abs(np.diff(ga[a - 1:b], axis=0))[:, ma].mean() if ma.any() else 0.0
        db = np.abs(np.diff(gb[a - 1:b], axis=0))[:, mb].mean() if mb.any() else 0.0
        ks = range(a, b, max(1, (b - a) // 6))
        la = np.mean([_lab(A[k])[ma].mean(axis=0) for k in ks], axis=0)
        lb = np.mean([_lab(B[k])[mb].mean(axis=0) for k in ks], axis=0)
        ca = np.mean([_lab(A[k])[ma][:, 0].std() for k in ks])
        cb = np.mean([_lab(B[k])[mb][:, 0].std() for k in ks])
        rows.append({"slot": s["id"], "motion_orig": round(float(da), 3), "motion_copy": round(float(db), 3),
                     "lab_orig": [round(float(x), 1) for x in la], "lab_copy": [round(float(x), 1) for x in lb],
                     "contrast_orig": round(float(ca), 1), "contrast_copy": round(float(cb), 1),
                     "dE": round(float(np.linalg.norm(la - lb)), 1)})
    return rows


def motion_score(rows):
    """0-1: half how well the copy keeps the original's calm-vs-busy order between shots (Spearman rank
    correlation, -1..1 mapped to 0..1), half how close each shot's motion level is (exp(-|ln ratio|))."""
    from scipy.stats import spearmanr
    a = np.array([r["motion_orig"] for r in rows]) + 0.05
    b = np.array([r["motion_copy"] for r in rows]) + 0.05
    rho = spearmanr(a, b).correlation if len(rows) > 2 else 0.0
    rho = 0.0 if rho is None or np.isnan(rho) else float(rho)
    level = float(np.mean(np.exp(-np.abs(np.log(b / a)))))
    return 0.5 * (rho + 1) / 2 + 0.5 * level, rho, level


def look_score(rows):
    """0-1: per shot, 1 - colour distance / 40 (CIE76 delta-E over the footage), contrast gap counted too."""
    v = [clamp01(1 - (r["dE"] + 0.5 * abs(r["contrast_orig"] - r["contrast_copy"])) / 40.0) for r in rows]
    return float(np.mean(v)) if v else 0.0


def cut_match(ref, test, tpl):
    """The app's own shot detector (cuts.detect) on the copy vs the original's cuts (the template's slot
    starts), within 1 frame. Extra cuts (a camera swing that reads as a cut) count against it."""
    from remake import analyze as an, cuts as cm
    from remake.frames import load_all
    from remake.verify import match_cuts
    W, H = tpl["w"], tpl["h"]
    sh = int(round(an.SMALL_W * H / W / 2)) * 2
    want = [s["start"] for s in tpl["slots"][1:]]
    got = cm.detect(load_all(test, an.SMALL_W, sh), tpl.get("fps", 24))["cuts"]
    pairs, miss, extra = match_cuts(want, got, 1)
    f1 = 2 * len(pairs) / max(1, len(want) + len(got))
    return {"original_cuts": len(want), "copy_cuts": len(got), "matched": len(pairs), "missing": miss,
            "extra": extra, "mean_err_frames": round(float(np.mean([abs(a - b) for a, b in pairs])), 2) if pairs else None,
            "f1": round(f1, 4)}


_OCR = None


def ocr_boxes(path, step_s=0.5):
    """RapidOCR on a frame every step_s seconds: [(t, [(box x0,y0,x1,y1, text, conf)])]."""
    global _OCR
    from remake.frames import probe, read_frames
    if _OCR is None:
        from rapidocr_onnxruntime import RapidOCR
        _OCR = RapidOCR()
    fps = probe(path)["fps"]
    step = max(1, int(round(step_s * fps)))
    out = []
    for k, f in enumerate(read_frames(path)):
        if k % step:
            continue
        res, _ = _OCR(np.ascontiguousarray(f[..., ::-1]))
        bs = []
        for box, txt, conf in res or []:
            if float(conf) < 0.6:
                continue
            xs, ys = [p[0] for p in box], [p[1] for p in box]
            if max(ys) - min(ys) < 18:
                continue
            bs.append((min(xs), min(ys), max(xs), max(ys), txt, round(float(conf), 3)))
        out.append((round(k / fps, 2), bs))
    return out


def caption_place(ref_ocr, test_ocr, W, H):
    """0-1: mean over sampled frames (where either video shows text) of the IoU of the two text masks
    (the union of the OCR text boxes, at 1/4 size)."""
    def mask(bs):
        m = np.zeros((H // 4, W // 4), bool)
        for x0, y0, x1, y1, *_ in bs:
            m[int(y0) // 4:int(y1) // 4 + 1, int(x0) // 4:int(x1) // 4 + 1] = True
        return m
    ious = []
    for (t, a), (_, b) in zip(ref_ocr, test_ocr):
        if not a and not b:
            continue
        ma, mb = mask(a), mask(b)
        ious.append(float((ma & mb).sum() / max(1, (ma | mb).sum())))
    return (float(np.mean(ious)) if ious else 1.0), len(ious)


def _norm(w):
    return re.sub(r"[^a-z0-9]", "", w.lower())


def words_readable(words_file, test_ocr):
    """Share of the typed words that can be read on screen in the copy (OCR, a one-letter slip allowed)."""
    from remake.verify import _close
    typed = [_norm(w) for line in open(words_file, encoding="utf-8") if not line.lstrip().startswith("//")
             for w in line.split()]
    typed = [w for w in typed if w]
    seen = set()
    for _, bs in test_ocr:
        for b in bs:
            for w in b[4].split():
                seen.add(_norm(w))
            seen.add(_norm(b[4]))
    joined = " ".join(seen)
    found = [w for w in typed if w in seen or any(_close(w, s) for s in seen) or (len(w) >= 4 and w in joined)]
    missing = [w for w in typed if w not in found]
    return len(found) / max(1, len(typed)), typed, missing


def _crash(d):
    """The last error line of a job that made no output."""
    lines = [x for x in open(os.path.join(d, "log.txt"), errors="replace").read().splitlines()
             if x.strip() and "libncursesw" not in x]
    return lines[-1] if lines else "no output"


def own_metrics(n, t):
    from remake import verify as vf
    d = os.path.join(SCRATCH, n, f"own_{t}")
    ref = os.path.join(REPO, "targets", t + ".mp4")
    reel = os.path.join(d, "reel.mp4")
    if not os.path.isfile(os.path.join(d, "report.json")) or not os.path.isfile(reel):
        return {"failed": True, "error": _crash(d)}
    rep = json.load(open(os.path.join(d, "report.json")))
    tpl = json.load(open(os.path.join(APP, "templates", t, "template.json")))
    m = {"render_seconds": rep.get("seconds"), "size_mb": rep.get("size_mb")}
    checks = {k: bool(v) for k, v in rep["checks"].items() if k != "pass"}
    m["checks_passed"], m["checks_total"] = sum(checks.values()), len(checks)
    m["checks_failed"] = [k for k, v in checks.items() if not v]
    left = [int(x) for d_ in rep["decisions"] for x in re.findall(r"\((\d+) words left over\)", d_)]
    m["words_left_over"] = left[0] if left else 0
    m["cuts"] = cut_match(ref, reel, tpl)
    rows = per_shot(ref, reel, tpl)
    m["shots"] = rows
    ms, rho, lvl = motion_score(rows)
    m["motion"] = {"score": round(ms, 4), "rank_corr": round(rho, 3), "level_match": round(lvl, 3)}
    m["look"] = {"score": round(look_score(rows), 4), "mean_dE": round(float(np.mean([r["dE"] for r in rows])), 1)}
    s = vf.ssim_per_frame(ref, reel)
    m["ssim"] = {"mean": round(float(s.mean()), 4), "p5": round(float(np.percentile(s, 5)), 4)}
    lag, corr = vf.audio_offset(ref, reel)
    m["audio"] = {"lag_ms": round(lag, 2), "corr": round(corr, 4)}
    ro, to = ocr_boxes(ref), ocr_boxes(reel)
    cp, nfr = caption_place(ro, to, tpl["w"], tpl["h"])
    m["caption_place"] = {"iou": round(cp, 4), "frames": nfr}
    wr, typed, missing = words_readable(WORDS[t], to)
    m["words"] = {"readable_share": round(wr, 4), "typed": len(typed), "missing": missing}
    json.dump({"ref": ro, "copy": to}, open(os.path.join(d, "ocr.json"), "w"))
    return m


def rebuild_metrics(n, t):
    d = os.path.join(SCRATCH, n, f"rebuild_{t}")
    if not os.path.isfile(os.path.join(d, "regress.json")):
        return {"failed": True, "error": _crash(d)}
    r = json.load(open(os.path.join(d, "regress.json")))
    c = r["cuts"]
    m = {"pass": r["pass"], "cuts": {"ref": len(c["ref"]), "test": len(c["test"]), "matched": c["matched"],
                                     "missing": c["missing"], "extra": c["extra"], "max_err": c["max_err"]},
         "ssim": {"mean": r["ssim"]["mean"], "p5": r["ssim"]["p5"], "min": r["ssim"]["min"]},
         "audio": {"lag_ms": r["audio"]["lag_ms"], "corr": r["audio"]["corr"]},
         "text_f1": (r.get("ocr") or {}).get("transcript_f1"),
         "layers_pass": (r.get("layers") or {}).get("pass")}
    return m


# ------------------------------------------------------------------------------------------------ scoring

def parts_for(own, reb):
    """Each part 0-1 (averaged over the two templates)."""
    P = {k: [] for k in WEIGHTS}
    for t in TEMPLATES:
        # a job that crashed scores 0 on every part it would have measured
        if reb[t].get("failed"):
            for k in WEIGHTS:
                if k.startswith("rebuild_"):
                    P[k].append(0.0)
        if own[t].get("failed"):
            for k in WEIGHTS:
                if k.startswith("own_"):
                    P[k].append(0.0)
        if not reb[t].get("failed"):
            _rebuild_parts(P, reb[t])
        if not own[t].get("failed"):
            _own_parts(P, own[t])
    return {k: round(float(np.mean(v)), 4) for k, v in P.items()}


def _rebuild_parts(P, r):
    c = r["cuts"]
    P["rebuild_cuts"].append(clamp01(c["matched"] / max(1, c["ref"] + len(c["extra"])) - 0.1 * c["max_err"]))
    P["rebuild_ssim"].append(0.5 * clamp01((r["ssim"]["mean"] - 0.90) / 0.10) + 0.5 * clamp01((r["ssim"]["p5"] - 0.85) / 0.15))
    P["rebuild_text"].append(r["text_f1"] if r["text_f1"] is not None else 1.0)
    P["rebuild_audio"].append(clamp01(r["audio"]["corr"]) * clamp01(1 - max(0.0, abs(r["audio"]["lag_ms"]) - 1) / 40))


def _own_parts(P, o):
    P["own_cuts"].append(o["cuts"]["f1"])
    P["own_motion"].append(o["motion"]["score"])
    P["own_look"].append(o["look"]["score"])
    P["own_caption_place"].append(o["caption_place"]["iou"])
    P["own_words"].append(o["words"]["readable_share"])
    P["own_audio"].append(clamp01(o["audio"]["corr"]) * clamp01(1 - max(0.0, abs(o["audio"]["lag_ms"]) - 1) / 40))
    P["own_checks"].append(o["checks_passed"] / max(1, o["checks_total"]))
    P["own_ssim"].append(clamp01((o["ssim"]["mean"] - 0.2) / 0.6))


def fidelity(parts):
    return round(sum(WEIGHTS[k] * parts[k] for k in WEIGHTS) / 10.0, 2)


def score(n):
    own = {t: own_metrics(n, t) for t in TEMPLATES}
    reb = {t: rebuild_metrics(n, t) for t in TEMPLATES}
    parts = parts_for(own, reb)
    jobs_ = json.load(open(os.path.join(SCRATCH, n, "jobs.json"))) if os.path.isfile(os.path.join(SCRATCH, n, "jobs.json")) else {}
    cpath = os.path.join(SCRATCH, n, "commit.json")
    commit = json.load(open(cpath)) if os.path.isfile(cpath) else _commit()
    out_dir = os.path.join(HERE, n)
    os.makedirs(out_dir, exist_ok=True)
    prev = os.path.join(out_dir, "scores.json")
    judge = json.load(open(prev)).get("judge") if os.path.isfile(prev) else None
    res = {"iteration": n, "scored_at_utc": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()),
           "code_commit": commit,
           "copy_fidelity": fidelity(parts), "parts": parts, "weights": WEIGHTS,
           "own": own, "rebuild": reb, "jobs": jobs_, "judge": judge}
    json.dump(res, open(prev, "w"), indent=1)
    comparison(n)
    print(json.dumps({"copy_fidelity": res["copy_fidelity"], "parts": parts}, indent=1))
    return res


def comparison(n):
    """iterations/NNN/compare.jpg: the app's own contact sheets (original over copy, one frame per shot) of both
    own-clip renders, stacked and shrunk."""
    from PIL import Image
    ims = []
    for t in TEMPLATES:
        p = os.path.join(SCRATCH, n, f"own_{t}", "contact.jpg")
        if os.path.isfile(p):
            ims.append(Image.open(p).convert("RGB"))
    if not ims:
        return
    W = max(i.width for i in ims)
    sheet = Image.new("RGB", (W, sum(i.height for i in ims)), (18, 18, 22))
    y = 0
    for i in ims:
        sheet.paste(i, (0, y))
        y += i.height
    if sheet.width > 1800:
        sheet = sheet.resize((1800, int(sheet.height * 1800 / sheet.width)))
    sheet.save(os.path.join(HERE, n, "compare.jpg"), quality=78, optimize=True)


def judge(n, val, why):
    p = os.path.join(HERE, n, "scores.json")
    d = json.load(open(p))
    d["judge"] = {"score": float(val), "reason": why,
                  "note": "AI judgment (Claude looking at original vs copy frames side by side). Not a measurement."}
    json.dump(d, open(p, "w"), indent=1)


def ct_now():
    """Central Time (CST, UTC-6, in effect on Dec 4 2026)."""
    return time.strftime("%Y-%m-%d %H:%M CT", time.gmtime(time.time() - 6 * 3600))


def key_metrics(d):
    bits = []
    for t in TEMPLATES:
        o = d["own"][t]
        short = t[:4]
        if o.get("failed"):
            bits.append(f"{short} own: crashed")
            continue
        bits.append(f"{short} own: cuts {o['cuts']['matched']}/{o['cuts']['original_cuts']} (+{len(o['cuts']['extra'])} extra), "
                    f"motion {o['motion']['score']:.2f}, dE {o['look']['mean_dE']}, caption IoU {o['caption_place']['iou']:.2f}, "
                    f"words {o['words']['readable_share']:.2f}, checks {o['checks_passed']}/{o['checks_total']}")
    for t in TEMPLATES:
        r = d["rebuild"][t]
        if r.get("failed"):
            bits.append(f"{t[:4]} rebuild: crashed")
            continue
        bits.append(f"{t[:4]} rebuild: SSIM {r['ssim']['mean']}/{r['ssim']['p5']}, text F1 {r['text_f1']}")
    return "; ".join(bits)


def row(n, change, kept):
    """Append this iteration's line to PROGRESS.md (numbers read from scores.json)."""
    d = json.load(open(os.path.join(HERE, n, "scores.json")))
    j = d.get("judge") or {}
    p = os.path.join(HERE, "PROGRESS.md")
    if not os.path.isfile(p):
        with open(p, "w") as f:
            f.write("# Progress: every iteration of the Dec 4 run\n\n"
                    "Copy Fidelity is measured (`score.py`, formula in `SCORING.md`). Judge is Claude's own visual opinion, "
                    "not a measurement. Times are Central Time.\n\n"
                    "| Iter | Time | Change | Copy Fidelity /10 | Judge /10 | Key metrics | Kept? |\n"
                    "|---|---|---|---|---|---|---|\n")
    with open(p, "a") as f:
        f.write(f"| [{n}]({n}/notes.md) | {ct_now()[11:16]} | {change} | {d['copy_fidelity']:.2f} | "
                f"{j.get('score', '–')} | {key_metrics(d)} | {kept} |\n")


PART_NAMES = {
    "rebuild_cuts": "Rebuild: cuts", "rebuild_ssim": "Rebuild: SSIM", "rebuild_text": "Rebuild: text (OCR)",
    "rebuild_audio": "Rebuild: audio", "own_cuts": "Own clips: cuts", "own_motion": "Own clips: motion",
    "own_look": "Own clips: look (colour)", "own_caption_place": "Own clips: caption place",
    "own_words": "Own clips: words readable", "own_audio": "Own clips: audio", "own_checks": "Own clips: self-checks",
    "own_ssim": "Own clips: SSIM"}


def notes(n, prev, title, what, why, kept):
    """iterations/NNN/notes.md: the change in plain words, then the measured numbers next to iteration `prev`."""
    d = json.load(open(os.path.join(HERE, n, "scores.json")))
    p = json.load(open(os.path.join(HERE, prev, "scores.json")))
    j, pj = d.get("judge") or {}, p.get("judge") or {}
    L = [f"# Iteration {n}: {title}", "",
         f"- **Code commit measured:** `{d['code_commit']}` (scored {d['scored_at_utc']} UTC = "
         f"{time.strftime('%H:%M', time.gmtime(calendar.timegm(time.strptime(d['scored_at_utc'], '%Y-%m-%d %H:%M:%S')) - 6 * 3600))} CT, Dec 4 2026)",
         f"- **Copy Fidelity:** {p['copy_fidelity']:.2f} (iteration {prev}) → **{d['copy_fidelity']:.2f}**",
         f"- **Judge (AI opinion, not measured):** {pj.get('score', '–')} → **{j.get('score', '–')}**. {j.get('reason', '')}",
         f"- **Kept or reverted:** {kept}", "", "## What changed", "", what, "", "## Why", "", why, "",
         "## Measured parts (0 to 1)", "", f"| Part | Weight | {prev} | {n} |", "|---|---|---|---|"]
    for k in WEIGHTS:
        a, b = p["parts"][k], d["parts"][k]
        mark = " ▲" if b > a + 0.005 else " ▼" if b < a - 0.005 else ""
        L.append(f"| {PART_NAMES[k]} | {WEIGHTS[k]} | {a:.3f} | {b:.3f}{mark} |")
    L += ["", "## Key numbers", "", key_metrics(d).replace("; ", "  \n"), "",
          "Job times (s): " + ", ".join(f"{k} {v['seconds']}" for k, v in (d.get("jobs") or {}).items()), "",
          "## Files", "", "- `scores.json`: every measured number.",
          "- `compare.jpg`: the app's contact sheets for both own-clip reels (original on top, copy below, one frame per shot)."]
    open(os.path.join(HERE, n, "notes.md"), "w").write("\n".join(L) + "\n")


if __name__ == "__main__":
    cmd, n = sys.argv[1], sys.argv[2]
    if cmd == "notes":
        notes(n, *sys.argv[3:8])
        sys.exit(0)
    if cmd == "row":
        row(n, sys.argv[3], sys.argv[4])
        sys.exit(0)
    if cmd == "run":
        run(n)
    elif cmd == "score":
        score(n)
    elif cmd == "judge":
        judge(n, sys.argv[3], sys.argv[4])
