#!/usr/bin/env python3
"""Score one benchmark render the same way every time (see iterations/SCORING.md).

  python iterations/score.py --ref targets/DboTvwWBLWT.mp4 --render OUT/reel.mp4 \
      --template phase-16-cloud-1/templates/DboTvwWBLWT --report OUT/report.json \
      [--regress OUT/regress.json] [--out scores.json]

Everything here is measured from the two videos (the original reel and the render made from Daxton's own
clips) plus the app's own report.json. Nothing is typed in by hand. The "Judge score" is NOT made here:
it is written separately into notes.md and scores.json["judge"] and is labelled as AI judgment.
"""
import argparse
import json
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "phase-16-cloud-1")
sys.path.insert(0, APP)
from remake.frames import probe, read_frames  # noqa: E402
from remake import verify as vf  # noqa: E402
from remake import structure  # noqa: E402

AW, AH = 96, 54          # analysis size (the reel is 1916x1078, 16:9)

WEIGHTS = {"cuts": 0.20, "events": 0.10, "audio": 0.10, "layout": 0.15, "colour": 0.15,
           "motion": 0.10, "clean": 0.05, "checks": 0.10, "variety": 0.05}


def clamp(x, a=0.0, b=1.0):
    return float(min(b, max(a, x)))


def ssim_small(a, b):
    """SSIM of two small grey frames (Gaussian window), the standard formula."""
    a, b = a.astype(np.float64), b.astype(np.float64)
    C1, C2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    g = lambda x: cv2.GaussianBlur(x, (7, 7), 1.5)
    ma, mb = g(a), g(b)
    va, vb, cab = g(a * a) - ma * ma, g(b * b) - mb * mb, g(a * b) - ma * mb
    m = ((2 * ma * mb + C1) * (2 * cab + C2)) / ((ma * ma + mb * mb + C1) * (va + vb + C2))
    return float(m.mean())


def f1(m, na, nb):
    return 0.0 if na + nb == 0 else 2.0 * m / (na + nb)


def match(a, b, tol):
    pairs, miss, extra = vf.match_cuts(a, b, tol)
    return pairs, miss, extra


def spearman(x, y):
    x, y = np.asarray(x, float), np.asarray(y, float)
    if len(x) < 3 or x.std() == 0 or y.std() == 0:
        return 0.0
    rx, ry = np.argsort(np.argsort(x)), np.argsort(np.argsort(y))
    return float(np.corrcoef(rx, ry)[0, 1])


def reuse_fraction(plan):
    """Share of filled video-slot seconds that repeat a part of a clip another slot already used."""
    used, rep, tot = {}, 0.0, 0.0
    for s in plan.get("slots", []):
        f = s.get("fill") or {}
        p = f.get("path")
        if not p or s.get("kind") != "video":
            continue
        a = float(f.get("in", 0))
        d = float(s["t1"]) - float(s["t0"])
        # the clip span played by the slot, at the slot's own average speed if given
        span = d * float(f.get("speed_avg", 1.0) or 1.0)
        b = a + span
        tot += span
        for (x, y) in used.get(p, []):
            rep += max(0.0, min(b, y) - max(a, x))
        used.setdefault(p, []).append((a, b))
    return (rep / tot) if tot else 0.0, round(tot, 2)


def score(ref, render, tdir, report, regress=None):
    tpl = json.load(open(os.path.join(tdir, "template.json")))
    rep = json.load(open(report))
    plan_p = os.path.join(os.path.dirname(report), "plan.json")
    plan = json.load(open(plan_p)) if os.path.isfile(plan_p) else {"slots": []}
    out = {"ref": os.path.relpath(ref), "render_file": os.path.basename(render)}
    pr, pt = probe(ref), probe(render)
    out["format"] = {"ref": [pr["w"], pr["h"], round(pr["fps"], 3)], "render": [pt["w"], pt["h"], round(pt["fps"], 3)]}

    # 1. hard cuts: ffmpeg scene score > 0.3 on both, matched within 1 frame
    rc, tc = vf.scene_cuts(ref), vf.scene_cuts(render)
    pairs, miss, extra = match(rc, tc, 1)
    pairs2, _, _ = match(rc, tc, 3)
    out["cuts"] = {"ref": rc, "render": tc, "matched_1fr": len(pairs), "missing": miss, "extra": extra,
                   "f1": round(f1(len(pairs), len(rc), len(tc)), 4),
                   "mean_err_frames": round(float(np.mean([abs(a - b) for a, b in pairs2])) if pairs2 else 0.0, 3)}

    # 2. edit events (cuts + soft cuts + reveals), the repo's own structure measure, matched within 2 frames
    re_ = structure.reference_events(ref)
    te_ = structure.reference_events(render)
    rev, tev = re_["all"], te_["all"]
    ep, emiss, eextra = match(rev, tev, 2)
    out["events"] = {"ref": rev, "render": tev, "matched": len(ep), "missing": emiss, "extra": eextra,
                     "recall": round(len(ep) / max(1, len(rev)), 4), "precision": round(len(ep) / max(1, len(tev)), 4),
                     "f1": round(f1(len(ep), len(rev), len(tev)), 4)}

    # 3. audio: the reel keeps the original song, in sync
    lag, corr = vf.audio_offset(ref, render)
    out["audio"] = {"lag_ms": round(lag, 3), "corr": round(corr, 4)}

    # 4-6. frame measures at 96x54: layout SSIM, per-shot colour, per-shot motion, black / frozen frames
    R = np.stack(list(read_frames(ref, AW, AH)))
    T = np.stack(list(read_frames(render, AW, AH)))
    n = min(len(R), len(T))
    out["frames"] = {"ref": int(len(R)), "render": int(len(T))}
    R, T = R[:n], T[:n]
    Rg = np.array([cv2.cvtColor(f, cv2.COLOR_RGB2GRAY) for f in R])
    Tg = np.array([cv2.cvtColor(f, cv2.COLOR_RGB2GRAY) for f in T])
    ss = np.array([ssim_small(cv2.GaussianBlur(a, (5, 5), 0), cv2.GaussianBlur(b, (5, 5), 0)) for a, b in zip(Rg, Tg)])
    out["layout_ssim"] = {"mean": round(float(ss.mean()), 4), "p5": round(float(np.percentile(ss, 5)), 4)}
    full = vf.ssim_per_frame(ref, render)
    out["ssim_full"] = {"mean": round(float(full.mean()), 4), "p5": round(float(np.percentile(full, 5)), 4),
                        "note": "ffmpeg SSIM at full size; low by nature, the footage is different"}
    Rl = np.array([cv2.cvtColor(f, cv2.COLOR_RGB2LAB).reshape(-1, 3).mean(0) for f in R]) * [100 / 255, 1, 1] - [0, 128, 128]
    Tl = np.array([cv2.cvtColor(f, cv2.COLOR_RGB2LAB).reshape(-1, 3).mean(0) for f in T]) * [100 / 255, 1, 1] - [0, 128, 128]
    Rm = np.r_[0, np.abs(np.diff(Rg.astype(np.float32), axis=0)).mean(axis=(1, 2))]
    Tm = np.r_[0, np.abs(np.diff(Tg.astype(np.float32), axis=0)).mean(axis=(1, 2))]
    cut_set = set(rc) | set(tc)
    shots = []
    for s in tpl["slots"]:
        a, b = int(s["start"]), min(int(s["end"]), n)
        if b - a < 2:
            continue
        de = float(np.linalg.norm(Rl[a:b].mean(0) - Tl[a:b].mean(0)))
        inner = [k for k in range(a + 1, b) if k not in cut_set and k - 1 not in cut_set]
        mr = float(np.mean(Rm[inner])) if inner else 0.0
        mt = float(np.mean(Tm[inner])) if inner else 0.0
        shots.append({"id": s["id"], "frames": [a, b], "deltaE": round(de, 2),
                      "L_ref": round(float(Rl[a:b, 0].mean()), 1), "L_render": round(float(Tl[a:b, 0].mean()), 1),
                      "motion_ref": round(mr, 2), "motion_render": round(mt, 2)})
    w = np.array([s["frames"][1] - s["frames"][0] for s in shots], float)
    dE = float(np.average([s["deltaE"] for s in shots], weights=w))
    out["colour"] = {"mean_deltaE": round(dE, 2), "note": "CIELAB distance of each shot's average colour, frame-weighted"}
    mr = [s["motion_ref"] for s in shots]
    mt = [s["motion_render"] for s in shots]
    rho = spearman(mr, mt)
    lr = float(np.mean([abs(np.log2((b + 0.3) / (a + 0.3))) for a, b in zip(mr, mt)]))
    out["motion"] = {"spearman": round(rho, 4), "mean_abs_log2_ratio": round(lr, 4)}
    out["shots"] = shots
    black = [k for k in range(n) if Tg[k].mean() < 8 and Rg[k].mean() >= 8]
    frozen = []
    run = 0
    for k in range(1, n):
        if Tm[k] < 0.15 and Rm[k] > 1.5:
            run += 1
            if run >= 4:
                frozen.append(k)
        else:
            run = 0
    out["clean"] = {"black_frames": len(black), "frozen_frames": len(frozen),
                    "black_at": black[:20], "frozen_at": frozen[:20]}

    # 7. the app's own self-checks, render time, clip variety
    ch = {k: bool(v) for k, v in rep.get("checks", {}).items() if k not in ("pass", "in_all_videos")}
    out["checks"] = {"passed": sum(ch.values()), "total": len(ch), "failed": [k for k, v in ch.items() if not v]}
    out["render_seconds"] = rep.get("seconds")
    rf, tot = reuse_fraction(plan)
    out["variety"] = {"reused_fraction": round(rf, 4), "video_seconds": tot}
    if regress and os.path.isfile(regress):
        g = json.load(open(regress))
        out["originals_gate"] = {"pass": bool(g.get("pass")), "ssim_mean": g["ssim"]["mean"], "ssim_p5": g["ssim"]["p5"],
                                 "cuts_matched": g["cuts"]["matched"], "cuts_ref": len(g["cuts"]["ref"]),
                                 "audio_corr": g["audio"]["corr"],
                                 "note": "same template rendered with the reel's own footage; must stay PASS"}

    # the score
    sub = {
        "cuts": out["cuts"]["f1"],
        "events": out["events"]["f1"],
        "audio": clamp(corr / 0.9) * (1.0 if abs(lag) <= 1.0 else clamp(1 - abs(lag) / 50.0)),
        "layout": clamp((out["layout_ssim"]["mean"] - 0.10) / (0.60 - 0.10)),
        "colour": clamp(1 - dE / 30.0),
        "motion": 0.5 * clamp(rho) + 0.5 * clamp(1 - lr / 2.0),
        "clean": clamp(1 - (len(black) + len(frozen)) / (0.05 * n)),
        "checks": out["checks"]["passed"] / max(1, out["checks"]["total"]),
        "variety": clamp(1 - rf),
    }
    out["subscores"] = {k: round(v, 4) for k, v in sub.items()}
    out["weights"] = WEIGHTS
    out["copy_fidelity"] = round(10 * sum(WEIGHTS[k] * sub[k] for k in WEIGHTS), 2)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", required=True)
    ap.add_argument("--render", required=True)
    ap.add_argument("--template", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--regress")
    ap.add_argument("--out")
    a = ap.parse_args()
    res = score(a.ref, a.render, a.template, a.report, a.regress)
    s = json.dumps(res, indent=1)
    if a.out:
        open(a.out, "w").write(s)
    print(json.dumps({k: res[k] for k in ("copy_fidelity", "subscores")}, indent=1))


if __name__ == "__main__":
    main()
