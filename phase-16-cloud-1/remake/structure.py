"""Permanent structure checks, run on every target (regress.py): does the template have the original's edit?

These measure the ORIGINAL independently of the analysis that built the template (different signals,
different resolution) and compare:

1. cut list (recall / precision, short beats included): reference events = ffmpeg's scene score > 0.3,
   plus "window" changes (colour histogram and coarse picture 3 frames before vs 3 after jump, a local
   peak: cuts hidden in motion blur, dissolves), plus partial changes that a cut completes within 12 frames
   (reveals). Template events = slot starts and transition starts/ends. Matched within 2 frames.
2. per transition, on every frame: the layer count (separate windows of the next shot), the mask geometry
   (IoU of the template's matte with the measured one) and the transition type (dissolve / panels / inset /
   cutout-or-wipe), measured at half size with A = the frame before, B = the first frame after.
3. invented mattes: every template transition must show a real partial picture of the next shot in the
   original (2-95 % of the frame); a matte where the original has none is a failure.
`same_on(render)`: the same measurement on a render (layer count and mask IoU render vs original).
"""
import cv2
import numpy as np

from .frames import probe, read_frames

TOL = 2


def _frames(video, keep, w, h):
    out = {}
    last = max(keep) if keep else -1
    for k, f in enumerate(read_frames(video, w=w, h=h)):
        if k in keep:
            out[k] = f
        if k >= last:
            break
    return out


def _hist(x):
    hs = cv2.calcHist([np.ascontiguousarray(x)], [0, 1, 2], None, [8, 8, 8], [0, 256] * 3)
    return cv2.normalize(hs, hs).flatten()


def reference_events(video, box=None):
    """`box`: a canvas box (fractions; footage on bars / a card): events are measured inside it."""
    from .verify import scene_scores
    sc = scene_scores(video, box)
    info = probe(video)
    w = 96
    h = max(2, int(round(w * info["h"] / info["w"] / 2)) * 2)
    fr = [f for f in read_frames(video, w=w, h=h)]
    if box:
        fr = [f[int(box[1] * h):max(int(box[1] * h) + 2, int(round(box[3] * h))),
                int(box[0] * w):max(int(box[0] * w) + 2, int(round(box[2] * w)))] for f in fr]
    n = len(fr)
    hard = [k for k in range(1, min(n, len(sc))) if sc[k] > 0.3]
    hists = [_hist(f) for f in fr]
    coarse = [cv2.resize(cv2.cvtColor(f, cv2.COLOR_RGB2GRAY), (8, 8), interpolation=cv2.INTER_AREA).astype(np.float32)
              for f in fr]
    win = np.zeros(n)
    for k in range(3, n - 3):
        hj = cv2.compareHist(hists[k - 3], hists[k + 3], cv2.HISTCMP_BHATTACHARYYA)
        cd = np.abs(coarse[k - 3] - coarse[k + 3]).mean()
        win[k] = hj if cd > 22 else 0
    soft = [k for k in range(3, n - 3) if win[k] >= 0.4 and win[k] == win[k - 3:k + 4].max()
            and not any(abs(k - c) <= 4 for c in hard)]
    # reveals: before a cut c, part of the frame already shows the next shot. Per 64x36 cell: closer to the
    # first frame after the cut than to the last frame after the previous cut. A reveal is a STEP in that
    # share (it jumps up and stays until the cut); camera drift ramps instead
    g = np.array([cv2.resize(f, (64, 36), interpolation=cv2.INTER_AREA) for f in fr], np.float32)
    cand = [k for k in range(2, min(n, len(sc)) - 1) if sc[k] > 0.15 and sc[k] == max(sc[k - 2:k + 3])]
    part = []
    prev = 0
    for c in cand:
        c0 = c - 1                                          # scene score k = change into frame k-1 -> k
        B = g[min(n - 1, c0 + 1)]
        A = g[max(prev, c0 - 14, 0)]
        dAB = np.abs(B - A).mean(axis=2) > 25
        ks = list(range(max(prev + 1, c0 - 12, 1), c0))
        r = [float(((np.abs(g[k] - B).mean(axis=2) < 0.4 * np.abs(g[k] - A).mean(axis=2)) & dAB).mean()) for k in ks]
        for i in range(1, len(r) - 1):
            after, before = np.mean(r[i:]), np.mean(r[:i])
            jump = r[i] - r[i - 1]
            if (jump >= 0.03 or (jump >= 0.015 and before <= 0.01)) and after >= 0.02 and after >= 1.6 * before + 0.005 and min(r[i:]) >= 0.6 * max(r[i:]):
                part.append(ks[i])
                break
        prev = c0
    # a window peak 3 frames from a hard cut or a reveal is that same event seen through the window
    soft = [k for k in soft if not any(abs(k - c) <= 6 for c in hard + part)]
    ev = sorted(set(hard) | set(soft) | set(part))
    return {"hard": hard, "soft": soft, "partial": part, "all": ev}


def template_units(tpl):
    """Plain cuts (frames) and spans (matte transitions, whips, fades, flashes): a span answers for any
    reference event inside it."""
    spans = [(t["start"], t["end"]) for t in tpl.get("transitions", [])]
    spans += [(t["start"], t["end"]) for t in tpl.get("fx", []) if t.get("type") in ("whip", "fade", "flash")]
    ends = {t["end"] for t in tpl.get("transitions", [])}
    cuts = [s["start"] for s in tpl["slots"][1:] if s["start"] not in ends]
    # overlay layers appearing / leaving and text changes are picture changes the template accounts for
    for o in tpl.get("overlays", []):
        for a, b in (o.get("appear") or [[o.get("frame0", 0), o.get("frame1", 0)]]):
            spans += [(a - 1, a + 1), (b - 1, b + 1)]
    # HUD effects (hurt flashes) change the picture where the template draws them
    for h in (tpl.get("effects") or {}).get("hurt", []):
        spans.append((h["start"] - 1, h["end"] + 1))
    return cuts, spans


def cut_check(tpl, video, ref=None):
    ref = ref or reference_events(video, (tpl.get("canvas") or {}).get("box"))
    cuts, spans = template_units(tpl)
    soft = set(ref["soft"])
    tol = lambda k: 6 if k in soft else TOL  # noqa: E731  (a cut inside motion blur has no exact frame)
    near = lambda k, L: any(abs(k - x) <= tol(k) for x in L)  # noqa: E731
    inside = lambda k: any(a - tol(k) <= k <= b + tol(k) for a, b in spans)  # noqa: E731
    missed = [k for k in ref["all"] if not near(k, cuts) and not inside(k)]
    extra = [c for c in cuts if not any(abs(c - k) <= tol(k) for k in ref["all"])]
    extra += [list(sp) for sp in spans if not any(sp[0] - tol(k) <= k <= sp[1] + tol(k) for k in ref["all"])
              and sp in [(t["start"], t["end"]) for t in tpl.get("transitions", [])]]
    units = len(cuts) + len(tpl.get("transitions", []))
    rec = 1 - len(missed) / max(1, len(ref["all"]))
    prec = 1 - len(extra) / max(1, units)
    return {"recall": round(rec, 3), "precision": round(prec, 3), "missed": missed, "extra": extra,
            "ref": ref["all"], "pass": rec >= 0.95 and prec >= 0.9}


def _camera(fr, a):
    """The old shot's own camera move per frame (2x3 affine, ECC on frames a-2 -> a), or None. A zooming /
    panning old shot is not a reveal of the next one (DboT 177: the mountain shot zooms while the people come
    in; without this its moving rock read as "next shot")."""
    if a - 2 not in fr or a not in fr:
        return None
    g0, g1 = (cv2.cvtColor(fr[x], cv2.COLOR_RGB2GRAY).astype(np.float32) for x in (a - 2, a))
    M = np.eye(2, 3, dtype=np.float32)
    try:
        _, M = cv2.findTransformECC(g0, g1, M, cv2.MOTION_AFFINE,
                                    (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-5), None, 5)
    except cv2.error:
        return None
    half = np.eye(2, 3, dtype=np.float32) + (M - np.eye(2, 3, dtype=np.float32)) / 2
    return half


def _predict(img, step, n):
    """img moved on by n frames of the per-frame affine `step`."""
    if step is None or n <= 0:
        return img
    M = np.vstack([step, [0, 0, 1]]).astype(np.float64)
    P = np.linalg.matrix_power(M, n)[:2]
    return cv2.warpAffine(img, P, (img.shape[1], img.shape[0]), borderMode=cv2.BORDER_REPLICATE)


def _measure(fr, k, a, b, cam=None):
    """Mask of the next shot in frame k (A = frame a moved on by the old shot's camera move `cam`, B = frame b),
    layer count, dissolve alpha fit."""
    F, A, B = (cv2.GaussianBlur(fr[x].astype(np.float32), (0, 0), 1.5) for x in (k, a, b))
    if cam is not None:
        A = _predict(A, cam, k - a)
    return _measure_fab(F, A, B)


def _residual(fr, k, a, b, cam=None):
    """How well "old shot (moved by cam) or next shot" explains frame k: mean of min(|F-A|, |F-B|)."""
    F, A, B = (cv2.GaussianBlur(fr[x].astype(np.float32), (0, 0), 1.5) for x in (k, a, b))
    if cam is not None:
        A = _predict(A, cam, k - a)
    return float(np.minimum(np.abs(F - A).mean(axis=2), np.abs(F - B).mean(axis=2)).mean())


def _best_camera(fr, T, a, b):
    """The old shot's camera move if it explains the transition frames better than a still old frame."""
    cam = _camera(fr, a)
    if cam is None:
        return None
    ks = range(T["start"], T["end"])
    r0 = np.mean([_residual(fr, k, a, b) for k in ks])
    r1 = np.mean([_residual(fr, k, a, b, cam) for k in ks])
    return cam if r1 < 0.95 * r0 else None


def _measure_fab(F, A, B):
    da, db = np.abs(F - A).mean(axis=2), np.abs(F - B).mean(axis=2)
    m = ((db + 10) < da).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    comps = [i for i in range(1, n) if st[i, cv2.CC_STAT_AREA] >= 0.01 * m.size]
    clean = np.isin(lab, comps)
    # a layer is a piece of real size: next to a big window, slivers under 15 % of it are the old shot's moving
    # edges that happen to look more like the next frame (DZ-In 3.47 s: the man above the band moves)
    if comps:
        big = max(st[i, cv2.CC_STAT_AREA] for i in comps)
        comps = [i for i in comps if st[i, cv2.CC_STAT_AREA] >= 0.15 * big]
    # dissolve: one global alpha explains the frame better than any binary mask
    D = B - A
    wv = np.abs(D).mean(axis=2) > 20
    alpha, dis = None, False
    if wv.mean() > 0.05:
        alpha = float((((F - A) * D).sum(axis=2))[wv].sum() / max(1e-6, (D * D).sum(axis=2)[wv].sum()))
        r_dis = np.abs(F - (A + alpha * D)).mean(axis=2)[wv].mean()
        r_mat = np.abs(F - np.where((db < da)[..., None], B, A)).mean(axis=2)[wv].mean()
        dis = 0.08 <= alpha <= 0.92 and r_dis < 0.75 * r_mat
    tilted, quads = False, 0
    for i in comps:
        pts = np.column_stack(np.nonzero(lab == i)[::-1]).astype(np.float32)
        rr = cv2.minAreaRect(pts)
        ang = abs(rr[2]) % 90
        fill = len(pts) / max(1.0, rr[1][0] * rr[1][1])
        if fill >= 0.85:                       # a window (quad), not a silhouette
            quads += 1
            tilted |= min(ang, 90 - ang) > 3
    boxy = False
    if len(comps) == 1:
        one = lab == comps[0]
        ys, xs = np.nonzero(one)
        bb = (xs.max() - xs.min() + 1) * (ys.max() - ys.min() + 1)
        boxy = one.sum() / max(1, bb) > 0.85
        if not boxy:
            boxy = _band(clean, db)
    from .cuts import fit_quad
    qs = []
    for i in comps:
        pts = np.column_stack(np.nonzero(lab == i)[::-1])
        qs.append(fit_quad(pts).astype(np.float32))
    qs.sort(key=lambda q: q[:, 0].mean())
    # a layered reveal: a straight band of the next shot AND that shot's subject breaking out of it (pixels
    # outside the band that really match the next shot: DboT 246 legs below the sunset band, 444 the hiker)
    from .layers import find_band, find_box, rect_mask
    layered = False
    if not boxy and comps:
        # the band's own picture moves (a panning sky), so "unlike the old shot" finds it where "like the next
        # frame" does not (DboT 444), as in the analysis; an inset box with a breakout is a band too (DboT 278)
        band = find_band(clean) or find_band(clean | cv2.morphologyEx(((da > 28) & (db < da)).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)).astype(bool)) \
            or find_box(clean)
        if band:
            bm = rect_mask(band, *clean.shape)
            strip = clean & bm
            out = clean & ~bm
            if strip.any():
                thr = 4 * float(np.median(db[strip])) + 6
                layered = (out & (db < thr)).sum() >= 0.003 * clean.size
    # a moving subject of the next shot is not where it is in the frame after the cut: "like the next frame"
    # catches part of it. For silhouettes the mask also takes the connected pixels clearly unlike the old shot
    # (capped: a moving old shot is not let in, 1.6x like the analysis; DboT 228, the jumping hiker)
    from .layers import grow
    g = grow(clean, (da > 28) & (db < da + 15))
    sil = g if g.sum() <= 1.6 * max(1, clean.sum()) else clean
    return {"mask": clean, "silhouette": sil, "layers": len(comps), "quads": quads, "quad_pts": qs, "dissolve": dis, "alpha": alpha, "tilted": tilted, "boxy": boxy,
            "layered": layered, "area": float(clean.mean())}


def _band(m, db, cover=0.5, inside=0.65):
    """A band / half-screen strip of the next shot whose own moving subjects punch holes in it (DZ-In 3.47 s:
    runners in the band) next to an old shot that keeps moving (the man above it, whose moving edges look less
    unlike the next frame than the frame before did). Rows (or columns) where the mask covers >= half the
    frame form one run >= 10 % of the frame, the mask fills >= 65 % of that strip, and outside the strip almost
    nothing really MATCHES the next shot (|F - B| within 4x the strip's own median + 6): a subject stepping out of
    a band (DboT 246: legs below the sunset band match B) is a cut-out, not a band."""
    for ax in (1, 0):
        cov = m.mean(axis=ax)
        on = np.nonzero(cov >= cover)[0]
        if len(on) < 0.1 * len(cov):
            continue
        runs, a = [], on[0]
        for p_, q_ in zip(on[:-1], on[1:]):
            if q_ - p_ > 3:
                runs.append((a, p_))
                a = q_
        runs.append((a, on[-1]))
        a, b = max(runs, key=lambda r: r[1] - r[0])
        if b - a + 1 < 0.1 * len(cov):
            continue
        ins = np.zeros_like(m)
        if ax == 1:
            ins[a:b + 1] = True
        else:
            ins[:, a:b + 1] = True
        strip = m & ins
        if strip.sum() < inside * ins.sum() or strip.sum() < 0.5 * m.sum():
            continue
        out = m & ~ins
        thr = 4 * float(np.median(db[strip])) + 6
        if (out & (db < thr)).sum() < 0.01 * m.sum():       # DZ-In <= 0.005; DboT cut-outs >= 0.014
            return True
    return False


def measured_type(ms):
    if sum(m["dissolve"] for m in ms) >= 0.7 * len(ms):
        return "dissolve"
    if sum(m["quads"] >= 2 and m["quads"] == m["layers"] for m in ms) >= max(1, 0.3 * len(ms)):
        return "panels"
    if sum(m["boxy"] for m in ms) >= 0.7 * len(ms):
        return "inset"
    if sum(m.get("layered", False) for m in ms) >= 0.5 * len(ms):
        return "layered"
    return "cutout"


def quad_error(qa, qb, w):
    """Mean corner distance between two lists of panes (corners in px), as a fraction of the frame width;
    None if the pane counts differ."""
    if len(qa) != len(qb) or not qa:
        return None
    errs = []
    for a, b in zip(sorted(qa, key=lambda q: q[:, 0].mean()), sorted(qb, key=lambda q: q[:, 0].mean())):
        d = np.sqrt(((a[:, None, :] - b[None, :, :]) ** 2).sum(axis=2))
        errs.append(float(d.min(axis=1).mean()))
    return float(np.mean(errs)) / w


def _template_quads(T, f, w, h):
    fr = next(x for x in T["frames"] if x["frame"] == f)
    return [np.array(p, np.float32) * [w, h] for p in fr.get("polys", [])]


def _template_mask(T, f, w, h, base):
    from .render import _matte
    return _matte(T, f, w, h, base) > 0.5


def transition_check(tpl, video, base, render=None):
    """Per transition: type, layers per frame, mask IoU per frame (template vs original; and, with `render`,
    render vs original)."""
    info = probe(video)
    w = 480
    h = int(round(w * info["h"] / info["w"] / 2)) * 2
    keep = set()
    for T in tpl.get("transitions", []):
        keep |= set(range(T["start"] - 3, T["end"] + 2))
    fr = _frames(video, keep, w, h)
    rf = _frames(render, keep, w, h) if render else None
    rows = []
    for T in tpl.get("transitions", []):
        a, b = T["start"] - 1, T["end"]
        cam = _best_camera(fr, T, a, b)
        ms = [_measure(fr, k, a, b, cam) for k in range(T["start"], T["end"])]
        mt = measured_type(ms)
        tt = T.get("type")
        ious, lay_ok = [], []
        for k, m in zip(range(T["start"], T["end"]), ms):
            if mt == "dissolve" or tt == "dissolve":
                continue
            tm = _template_mask(T, k, w, h, base)
            ref = m["silhouette"] if tt in ("cutout", "layered", "carry") else m["mask"]
            ious.append(float((tm & ref).sum() / max(1, (tm | ref).sum())))
            fr_t = next(x for x in T["frames"] if x["frame"] == k)
            tl = len(fr_t["polys"]) if "polys" in fr_t else 1
            lay_ok.append(tl == m["layers"] or (mt in ("cutout", "layered", "carry") and m["layers"] >= 1))
        real = sum(0.02 <= m["area"] <= 0.95 for m in ms) >= 0.5 * len(ms) or mt == "dissolve"
        # the label follows the geometry: a box/band whose subject breaks out of it measures as a cut-out, but
        # if the masks agree closely the edit is the same; cut-out and shape wipe are both "the next shot's
        # shape"; panes and dissolves must match exactly
        geo = float(np.mean(ious)) if ious else 0.0
        type_ok = mt == tt or {mt, tt} <= {"cutout", "carry", "wipe"} or \
            ({mt, tt} <= {"inset", "cutout", "wipe"} and geo >= 0.85)
        need = 0.5 if tt in ("cutout", "layered", "carry", "wipe") else 0.7     # a moving subject's silhouette is measured loosely
        qerr = None
        if tt == "panels":
            # pane geometry: every pane's corners, template vs the original (size, tilt, position, spacing)
            es = [quad_error(_template_quads(T, k, w, h), m["quad_pts"], w) for k, m in zip(range(T["start"], T["end"]), ms)]
            qerr = round(max(e if e is not None else 1.0 for e in es), 4) if es else None
        r = {"id": T.get("id"), "frames": [T["start"], T["end"]], "template_type": tt, "measured_type": mt,
             "pane_corner_error": qerr,
             "type_ok": type_ok, "layers_template": [len(x["polys"]) if "polys" in x else 1 for x in T["frames"]],
             "layers_measured": [m["layers"] for m in ms],
             "layers_ok": all(lay_ok) if lay_ok else True,
             "iou": [round(x, 3) for x in ious], "iou_mean": round(float(np.mean(ious)), 3) if ious else None,
             "real_in_original": real}
        r["pass"] = type_ok and r["layers_ok"] and real and (not ious or r["iou_mean"] >= need) and \
            (qerr is None or qerr <= 0.02)
        if rf is not None:
            rcam = _best_camera(rf, T, a, b)
            rm = [_measure(rf, k, a, b, rcam) for k in range(T["start"], T["end"])]
            ri = [float((x["mask"] & m["mask"]).sum() / max(1, (x["mask"] | m["mask"]).sum())) for x, m in zip(rm, ms)]
            r["render_layers"] = [x["layers"] for x in rm]
            r["render_iou_mean"] = round(float(np.mean(ri)), 3) if ri and mt != "dissolve" else None
            r["render_type"] = rt = measured_type(rm)
            rgeo = r["render_iou_mean"] or 0.0
            rtype_ok = rt == mt or {rt, mt} <= {"cutout", "carry", "wipe"} or ({rt, mt} <= {"inset", "cutout", "wipe"} and rgeo >= 0.85)
            # window counts must match for panes/boxes; a silhouette's pieces are not a count
            rlay = mt in ("cutout", "layered", "carry", "wipe", "dissolve") or [x["layers"] for x in rm] == [m["layers"] for m in ms]
            if tt == "panels":
                es = [quad_error(x["quad_pts"], m["quad_pts"], w) for x, m in zip(rm, ms)]
                r["render_pane_corner_error"] = round(max(e if e is not None else 1.0 for e in es), 4)
            r["render_pass"] = rtype_ok and rlay and (r["render_iou_mean"] is None or r["render_iou_mean"] >= need) \
                and r.get("render_pane_corner_error", 0) <= 0.02
            r["pass"] = r["pass"] and r["render_pass"]
        rows.append(r)
    return {"transitions": rows, "pass": all(r["pass"] for r in rows)}


def check(tpl, video, base, render=None):
    c = cut_check(tpl, video)
    t = transition_check(tpl, video, base, render)
    return {"cuts": c, "transitions": t, "pass": c["pass"] and t["pass"]}


def summary(res):
    c = res["cuts"]
    L = [f"structure {'PASS' if res['pass'] else 'FAIL'}: cut events recall {c['recall']} precision {c['precision']}"
         + (f", missed {c['missed']}" if c["missed"] else "") + (f", extra {c['extra']}" if c["extra"] else "")]
    for r in res["transitions"]["transitions"]:
        L.append(f"  #{r['id']} {r['frames']}: {r['template_type']} vs original {r['measured_type']}, layers "
                 f"{r['layers_template']} vs {r['layers_measured']}, IoU {r['iou_mean']}"
                 + (f", pane corners off {r['pane_corner_error']:.3f} of width" if r.get("pane_corner_error") is not None else "")
                 + (f" (render {r['render_pane_corner_error']:.3f})" if r.get("render_pane_corner_error") is not None else "")
                 + (f", render {r.get('render_type')} IoU {r.get('render_iou_mean')} layers {r.get('render_layers')}"
                    if "render_type" in r else "") + f" -> {'PASS' if r['pass'] else 'FAIL'}")
    return "\n".join(L)
