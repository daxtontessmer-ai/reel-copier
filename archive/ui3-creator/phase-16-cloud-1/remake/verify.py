"""Check a remake against the original reel, independently of the analysis that made it.

1. cut timing: ffmpeg's own scene detector on both videos; every cut must have a partner within 1 frame;
2. SSIM per frame (ffmpeg `ssim`, luma+chroma "All");
3. OCR: tesseract on colour-binarised frames (white text, black text) of both, every few frames; word F1;
4. audio: cross-correlation of the two tracks (mono, 8 kHz): best lag and the correlation there.
"""
import json
import os
import re
import subprocess
import tempfile

# tesseract is multi-threaded (OpenMP) by default; we run one per core in parallel
os.environ.setdefault("OMP_THREAD_LIMIT", "1")
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from .frames import probe, read_frames

PASS = {"cut_tol_frames": 1, "ssim_mean": 0.95, "ssim_p5": 0.85, "ocr_f1": 0.90,
        "audio_lag_ms": 1.0, "audio_corr": 0.90}


def _crop_vf(box):
    """ffmpeg crop filter for a canvas box (fractions): scene scores of footage on bars / a card are measured
    inside the box (static bars dilute a real cut below the threshold, DeDAu frame 229)."""
    if not box:
        return ""
    x0, y0, x1, y1 = box
    return f"crop=iw*{x1 - x0:.4f}:ih*{y1 - y0:.4f}:iw*{x0:.4f}:ih*{y0:.4f},"


def scene_scores(path, box=None):
    """ffmpeg's scene score for every frame (index = frame number); `box`: only inside this canvas box."""
    out = subprocess.run(["ffmpeg", "-nostdin", "-i", path, "-an", "-vf",
                          _crop_vf(box) + "select='gte(scene,0)',metadata=print:key=lavfi.scene_score",
                          "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    return [0.0] + [float(m) for m in re.findall(r"scene_score=([0-9.]+)", out)]


def scene_cuts(path, thr=0.3, box=None):
    return [k for k, v in enumerate(scene_scores(path, box)) if v > thr]


def match_cuts(a, b, tol):
    """Greedy matching; returns (matched pairs, unmatched in a, unmatched in b)."""
    b_left = list(b)
    pairs, miss = [], []
    for x in a:
        best = min(b_left, key=lambda y: abs(y - x), default=None)
        if best is not None and abs(best - x) <= tol:
            pairs.append((x, best))
            b_left.remove(best)
        else:
            miss.append(x)
    return pairs, miss, b_left


def ssim_per_frame(ref, test):
    with tempfile.TemporaryDirectory() as td:
        st = os.path.join(td, "ssim.log")
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", test, "-i", ref, "-lavfi",
                        f"[0:v]setpts=PTS-STARTPTS[a];[1:v]setpts=PTS-STARTPTS[b];[a][b]ssim=stats_file={st}",
                        "-f", "null", "-"], check=True)
        vals = [float(m) for m in re.findall(r"All:([0-9.]+)", open(st).read())]
    return np.array(vals)


# --- OCR ---------------------------------------------------------------------------------------------

def _ocr_words(img_bool):
    from PIL import Image
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "f.png")
        Image.fromarray(np.where(img_bool, 0, 255).astype(np.uint8)).save(p)
        out = subprocess.run(["tesseract", p, "-", "--psm", "11", "tsv"], capture_output=True, text=True).stdout
    words = []
    for line in out.splitlines()[1:]:
        c = line.split("\t")
        if len(c) >= 12 and float(c[10]) >= 60:
            w = re.sub(r"[^a-z0-9']", "", c[11].lower())
            if len(w) >= 2:
                words.append(w)
    return words


def _frame_words(frame):
    """Words on a frame: white text brighter than its surroundings (top-hat) and black text, split into
    word-sized blobs, each read by tesseract as one line with thinned strokes (heavy fonts)."""
    import cv2
    from .text import ocr_crop
    f = frame
    if max(f.shape[:2]) > 2000:        # 1080x1920 stays full size: its captions are ~60 px tall with a thin outline
        f = f[::2, ::2]
    g = cv2.cvtColor(np.ascontiguousarray(f), cv2.COLOR_RGB2GRAY)
    k = max(21, (f.shape[0] // 25) | 1)
    th = cv2.morphologyEx(g, cv2.MORPH_TOPHAT, np.ones((k, k), np.uint8))
    white = (f.min(axis=2) > 180) & (th > 18)
    black = f.max(axis=2) < 52
    H, W = g.shape
    words = []
    from .text import _outlined_white
    outl = _outlined_white(f)          # white glyphs with a dark rim (captions over a white shirt)
    for mi, m in enumerate((white, black, outl)):
        m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
        if not (0.0005 < m.mean() < 0.35):
            continue
        grp = cv2.dilate(m, np.ones((3, max(3, W // 60)), np.uint8))
        n, lab, st, _ = cv2.connectedComponentsWithStats(grp)
        blobs = []
        for i in range(1, n):
            x, y, w, h, a = st[i]
            if h < 10 or h > 0.3 * H or w < 8 or w > 0.95 * W:
                continue
            sub = m[y:y + h, x:x + w] > 0
            if 0.15 < sub.mean() < 0.8:
                blobs.append((int(sub.sum()), x, y, w, h, sub))
        for _, x, y, w, h, sub in sorted(blobs, key=lambda b: -b[0])[:10]:
            thin = cv2.erode(sub.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0 if h > 14 else sub
            txt, conf = ocr_crop(thin, psm=7)
            if conf < 60:
                continue
            for wd in txt.split():
                wd = re.sub(r"[^a-z0-9']", "", wd.lower())
                if len(wd) >= 2 and not (mi == 2 and wd in words):    # outlined words also in the white mask
                    words.append(wd)
    return words


_RAPID = None


def reader():
    """"tesseract" if it is installed, else "rapidocr" (rapidocr-onnxruntime); OCR_READER overrides."""
    import shutil
    return os.environ.get("OCR_READER") or ("tesseract" if shutil.which("tesseract") else "rapidocr")


def _frame_words_rapid(frame, min_score=0.6):
    """Words on a frame read by RapidOCR (text detection + recognition on the whole frame, no masks)."""
    global _RAPID
    if _RAPID is None:
        from rapidocr_onnxruntime import RapidOCR
        _RAPID = RapidOCR()
    res, _ = _RAPID(np.ascontiguousarray(frame[..., ::-1]))      # BGR, as OpenCV would give it
    words = []
    for _box, txt, score in res or []:
        if float(score) < min_score:
            continue
        for wd in txt.split():
            wd = re.sub(r"[^a-z0-9']", "", wd.lower())
            if len(wd) >= 2:
                words.append(wd)
    return words


def ocr_track(path, step):
    idx, frames = [], []
    for k, f in enumerate(read_frames(path)):
        if k % step == 0:
            idx.append(k)
            frames.append(f)
    if reader() == "rapidocr":          # onnxruntime uses every core on its own
        return dict(zip(idx, [_frame_words_rapid(f) for f in frames]))
    with ProcessPoolExecutor(os.cpu_count() or 2) as ex:
        words = list(ex.map(_frame_words, frames, chunksize=4))
    return dict(zip(idx, words))


def _close(a, b):
    """Same word, allowing one OCR letter slip in words of 4+ letters (tram/train)."""
    if a == b:
        return True
    if min(len(a), len(b)) < 4 or abs(len(a) - len(b)) > 1:
        return False
    # Levenshtein distance <= 1
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    if len(a) > len(b):
        a, b = b, a
    return any(b[:i] + b[i + 1:] == a for i in range(len(b)))


TWO = {"if", "of", "to", "in", "on", "at", "it", "is", "be", "we", "me", "my", "no", "so", "do", "go", "he",
       "up", "us", "an", "or", "as", "by", "am", "oh", "ok", "hi"}


def plausible(w):
    """A token that could be a word (filters OCR noise read off textures, the same way on both videos)."""
    if len(w) == 2:
        return w in TWO
    return len(w) >= 3 and any(c in "aeiouy0123456789" for c in w)


def transcript(words_by_frame, min_runs=2):
    """The on-screen words in order of appearance: a word counts once per appearance (consecutive samples
    that read it are one appearance); appearances seen in fewer than `min_runs` samples are OCR noise."""
    runs = {}
    seq = []
    last = {}
    for k in sorted(words_by_frame):
        cur = list(dict.fromkeys(w for w in words_by_frame[k] if plausible(w)))     # reading order
        for w in cur:
            if w in last and last[w][1] == prev_k:
                last[w][1] = k
                last[w][2] += 1
            else:
                last[w] = [k, k, 1]
                seq.append((w, last[w]))
        prev_k = k
    return [(w, r[0]) for w, r in seq if r[2] >= min_runs]


def transcript_f1(ref_words, test_words, tol_frames=12):
    """Match the two transcripts in order (difflib on equal words, apostrophes ignored: "dont" = "don't"),
    a match also needing its first sighting within `tol_frames`; then a fuzzy pass pairs the words left
    over that differ by one OCR letter slip (_close), nearest in time; then words split differently
    (one side's word inside the other side's nearby text, spaces removed) count on their own side."""
    import difflib
    norm = lambda w: w.replace("'", "")  # noqa: E731
    a = [(norm(w), k) for w, k in transcript(ref_words)]
    b = [(norm(w), k) for w, k in transcript(test_words)]
    used_a, used_b = set(), set()
    sm = difflib.SequenceMatcher(None, [w for w, _ in a], [w for w, _ in b], autojunk=False)
    for blk in sm.get_matching_blocks():
        for i in range(blk.size):
            ra, rb = a[blk.a + i], b[blk.b + i]
            if abs(ra[1] - rb[1]) <= tol_frames:
                used_a.add(blk.a + i)
                used_b.add(blk.b + i)
    for i, (w, k) in enumerate(a):
        if i in used_a:
            continue
        c = [j for j, (x, kk) in enumerate(b) if j not in used_b and abs(kk - k) <= tol_frames and
             (x == w or _close(w, x))]
        if c:
            j = min(c, key=lambda j: abs(b[j][1] - k))
            used_a.add(i)
            used_b.add(j)
    # word splitting differs between reads ("notyouraverage" / "not your average"): a word left over on one
    # side still counts if it is inside the other side's text near that time with the spaces taken out
    def near_text(seq, k):
        return "".join(x for x, kk in seq if abs(kk - k) <= tol_frames)
    ma = len(used_a) + sum(1 for i, (w, k) in enumerate(a) if i not in used_a and len(w) >= 3 and w in near_text(b, k))
    mb = len(used_b) + sum(1 for j, (w, k) in enumerate(b) if j not in used_b and len(w) >= 3 and w in near_text(a, k))
    p = mb / len(b) if b else 1.0
    r = ma / len(a) if a else 1.0
    return (2 * p * r / (p + r) if p + r else 0.0), p, r, len(a), len(b)


_LEX = None


def _spell(w):
    """An OCR token that is not a dictionary word but is one letter from exactly one dictionary word of
    4+ letters -> that word (tran -> train, tred -> tired). Applied to both videos' readings alike."""
    global _LEX
    if _LEX is None:
        from .captions import lexicon
        _LEX = {x.replace("'", "") for x in lexicon()} or set()
    if not _LEX or len(w) < 4 or w.replace("'", "") in _LEX:
        return w
    import string
    c = w.replace("'", "")
    cands = set()
    for i in range(len(c) + 1):
        for ch in string.ascii_lowercase:
            cands.add(c[:i] + ch + c[i:])                         # one letter missing
            if i < len(c):
                cands.add(c[:i] + ch + c[i + 1:])                 # one letter misread
        if i < len(c):
            cands.add(c[:i] + c[i + 1:])                          # one letter too many
    hit = sorted(x for x in cands if len(x) >= 4 and x in _LEX)
    return hit[0] if len(hit) == 1 else w


def transcript_f1_robust(ref_words, test_words, tol_frames=12):
    """Like transcript_f1, but a word counted on one side (seen in >= 2 samples, the noise filter) is found
    on the other side if that side reads it (or a one-letter slip of it) in ANY sample within `tol_frames`
    of its first sighting: a single sample the reader fumbles on near-identical pixels no longer makes a
    word "missing". Both readings are spell-normalised the same way first. Symmetric: recall counts the
    original's words found in the remake, precision the remake's words found in the original."""
    norm = lambda ws: {k: [_spell(w) for w in v] for k, v in ws.items()}  # noqa: E731
    R, T = norm(ref_words), norm(test_words)

    def found(trans, other):
        ks = sorted(other)
        hit = 0
        for w, k0 in trans:
            w = w.replace("'", "")
            ok = False
            for k in ks:
                if abs(k - k0) <= tol_frames:
                    if any(x.replace("'", "") == w or _close(w, x.replace("'", "")) for x in other[k]):
                        ok = True
                        break
            hit += ok
        return hit
    a, b = transcript(R), transcript(T)
    r = found(a, T) / len(a) if a else 1.0
    p = found(b, R) / len(b) if b else 1.0
    return (2 * p * r / (p + r) if p + r else 0.0), p, r, len(a), len(b)


def ocr_f1(ref_words, test_words):
    tp = fp = fn = 0
    for k in ref_words:
        a = list(ref_words[k])
        b = list(test_words.get(k, []))
        for w in a:
            m = next((x for x in b if x == w), None) or next((x for x in b if _close(w, x)), None)
            if m is not None:
                tp += 1
                b.remove(m)
            else:
                fn += 1
        fp += len(b)
    p = tp / (tp + fp) if tp + fp else 1.0
    r = tp / (tp + fn) if tp + fn else 1.0
    return (2 * p * r / (p + r) if p + r else 0.0), p, r, tp + fn


# --- audio -------------------------------------------------------------------------------------------

def audio_mono(path, rate=8000, seconds=None):
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(rate)]
    if seconds:
        cmd += ["-t", str(seconds)]
    cmd += ["-f", "f32le", "-"]
    return np.frombuffer(subprocess.run(cmd, capture_output=True, check=True).stdout, np.float32)


def audio_offset(ref, test, rate=8000, max_lag_s=2.0):
    a = audio_mono(ref, rate)
    b = audio_mono(test, rate)
    n = min(len(a), len(b))
    a, b = a[:n] - a[:n].mean(), b[:n] - b[:n].mean()
    N = 1 << int(np.ceil(np.log2(2 * n)))
    c = np.fft.irfft(np.fft.rfft(b, N) * np.conj(np.fft.rfft(a, N)), N)
    L = int(max_lag_s * rate)
    lags = np.concatenate([np.arange(0, L), np.arange(-L, 0)])
    vals = np.concatenate([c[:L], c[-L:]])
    i = int(np.argmax(vals))
    lag = int(lags[i])
    # refine to sub-sample with a parabola
    corr = vals[i] / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-9)
    return lag / rate * 1000.0, float(corr)


def verify(ref, test, ocr_step=6, ocr=True, soft_cuts=(), box=None):
    """soft_cuts: cuts the template knows are hidden in motion blur in the original (ffmpeg's scene score
    cannot see them there; a remake may cut a little more cleanly): a cut within 4 frames of one is matched."""
    ri, ti = probe(ref), probe(test)
    res = {"ref": ref, "test": test, "thresholds": PASS,
           "format": {"ref": [ri["w"], ri["h"], round(ri["fps"], 3), ri["nb_frames"]],
                      "test": [ti["w"], ti["h"], round(ti["fps"], 3), ti["nb_frames"]]}}
    rs, ts = scene_scores(ref, box), scene_scores(test, box)
    thr = 0.3
    rc = [k for k, v in enumerate(rs) if v > thr]
    tc = [k for k, v in enumerate(ts) if v > thr]
    pairs, miss, extra = match_cuts(rc, tc, PASS["cut_tol_frames"])
    # a cut is only missing/extra if the other video's score near that frame is clearly below the threshold
    # (a 0.29 vs 0.31 pair around 0.3 is the same frame change, not a timing error)
    near = lambda sc, k: max(sc[max(0, k - 1):k + 2] or [0])
    miss = [k for k in miss if near(ts, k) < 0.8 * thr and not any(abs(k - c) <= 4 for c in soft_cuts)]
    extra = [k for k in extra if near(rs, k) < 0.8 * thr and not any(abs(k - c) <= 4 for c in soft_cuts)]
    res["cuts"] = {"ref": rc, "test": tc, "matched": len(pairs), "missing": miss, "extra": extra,
                   "max_err": max([abs(a - b) for a, b in pairs], default=0),
                   "pass": not miss and not extra}
    s = ssim_per_frame(ref, test)
    res["ssim"] = {"mean": round(float(s.mean()), 4), "p5": round(float(np.percentile(s, 5)), 4),
                   "min": round(float(s.min()), 4), "frames": len(s),
                   "worst": [[int(i), round(float(s[i]), 3)] for i in np.argsort(s)[:12]],
                   "pass": bool(s.mean() >= PASS["ssim_mean"] and np.percentile(s, 5) >= PASS["ssim_p5"])}
    res["_ssim_all"] = [round(float(v), 4) for v in s]
    if ocr:
        rw, tw = ocr_track(ref, ocr_step), ocr_track(test, ocr_step)
        f1, p, r, n = ocr_f1(rw, tw)
        bad = []
        for k in sorted(rw):
            if sorted(rw[k]) != sorted(tw.get(k, [])):
                bad.append([k, rw[k], tw.get(k, [])])
        tf1_strict, _, _, _, _ = transcript_f1(rw, tw)
        tf1, tp_, tr_, na, nb = transcript_f1_robust(rw, tw)
        res["ocr"] = {"f1": round(f1, 4), "precision": round(p, 4), "recall": round(r, 4), "ref_words": n,
                      "transcript_f1": round(tf1, 4), "transcript_f1_strict": round(tf1_strict, 4), "transcript_precision": round(tp_, 4),
                      "transcript_recall": round(tr_, 4), "ref_transcript": na, "test_transcript": nb,
                      "step": ocr_step, "reader": reader(), "mismatched_frames": bad[:25], "n_mismatched": len(bad),
                      "pass": tf1 >= PASS["ocr_f1"]}
    lag, corr = audio_offset(ref, test)
    res["audio"] = {"lag_ms": round(lag, 3), "corr": round(corr, 4),
                    "pass": abs(lag) <= PASS["audio_lag_ms"] and corr >= PASS["audio_corr"]}
    res["pass"] = all(res[k]["pass"] for k in ("cuts", "ssim", "audio") ) and (not ocr or res["ocr"]["pass"])
    return res


def summary(res):
    c, s, a = res["cuts"], res["ssim"], res["audio"]
    out = [f"cuts  {'PASS' if c['pass'] else 'FAIL'}  ref {len(c['ref'])}, test {len(c['test'])}, "
           f"matched {c['matched']} (max err {c['max_err']} fr), missing {c['missing']}, extra {c['extra']}",
           f"ssim  {'PASS' if s['pass'] else 'FAIL'}  mean {s['mean']}, p5 {s['p5']}, min {s['min']}; "
           f"worst {s['worst'][:6]}"]
    if "ocr" in res:
        o = res["ocr"]
        out.append(f"ocr   {'PASS' if o['pass'] else 'FAIL'}  transcript F1 {o.get('transcript_f1')} "
                   f"(P {o.get('transcript_precision')}, R {o.get('transcript_recall')}, "
                   f"{o.get('ref_transcript')} ref / {o.get('test_transcript')} remake words); per-frame F1 "
                   f"{o['f1']} (P {o['precision']}, R {o['recall']}, {o['ref_words']} ref words)")
    out.append(f"audio {'PASS' if a['pass'] else 'FAIL'}  lag {a['lag_ms']} ms, corr {a['corr']}")
    out.append("OVERALL " + ("PASS" if res["pass"] else "FAIL"))
    return "\n".join(out)


def layer_report(tpl, test, base="."):
    """Re-analyse the render and compare its timeline with the template's, event by event:
    slot boundaries, matte transitions (span and matte IoU per frame), overlay boxes per frame."""
    from . import analyze as an
    from . import cuts as cm
    from . import overlays as ov
    from .frames import load_all
    W, H = tpl["w"], tpl["h"]
    sh = int(round(an.SMALL_W * H / W / 2)) * 2
    small = load_all(test, an.SMALL_W, sh)
    got = cm.detect(small, tpl.get("fps", 24))
    want_cuts = [s["start"] for s in tpl["slots"][1:]]
    pairs, miss, extra = match_cuts(want_cuts, got["cuts"], 1)
    rows = {"slot_boundaries": {"template": want_cuts, "render": got["cuts"], "missing": miss, "extra": extra,
                                "pass": not miss and not extra}}
    tr = []
    for t in tpl.get("transitions", []):
        g = min(got["transitions"], key=lambda x: abs(x["start"] - t["start"]) + abs(x["end"] - t["end"]),
                default=None)
        ok = g is not None and abs(g["start"] - t["start"]) <= 1 and abs(g["end"] - t["end"]) <= 1
        ious = []
        if g is not None:
            mh = g["mattes"][0].shape
            for f in range(max(t["start"], g["start"]), min(t["end"], g["end"])):
                from .render import _matte
                a = _matte(t, f, mh[1], mh[0], base) > 0.5
                b = g["mattes"][f - g["start"]] > 0.5
                ious.append(round(float((a & b).sum() / max(1, (a | b).sum())), 3))
        tr.append({"id": t.get("id"), "type": t.get("type"), "template": [t["start"], t["end"]],
                   "render": [g["start"], g["end"]] if g else None, "matte_iou": ious, "pass": ok})
    rows["transitions"] = tr
    rows["overlays"] = ov.compare(tpl, test, base) if hasattr(ov, "compare") else []
    rows["panes"] = pane_report(tpl, test)
    rows["pass"] = rows["slot_boundaries"]["pass"] and all(t["pass"] for t in tr) and \
        all(o.get("pass", True) for o in rows["overlays"]) and all(p["pass"] for p in rows["panes"])
    return rows


def count_panes(m):
    """Separate panels in a matte (0 = none, 1 = one shape, n = n panes with gaps between them)."""
    from . import cuts as cm
    sp = cm._split_panes(m)
    if sp is not None:
        return len(sp[0]["polys"])
    return int((m > 0.5).mean() >= 0.005)


def _edge_step(g, p0, p1, inward, d=3, k=40):
    """Median |inside - outside| across the segment p0-p1 (pixels) vs |inside - further inside|: > 1 = an edge."""
    H, W = g.shape
    t = np.linspace(0.1, 0.9, k)[:, None]
    pts = p0 + (p1 - p0) * t
    def at(q):
        x = np.clip(np.round(q[:, 0]).astype(int), 0, W - 1)
        y = np.clip(np.round(q[:, 1]).astype(int), 0, H - 1)
        return g[y, x]
    inn, out, deep = at(pts + inward * d), at(pts - inward * d), at(pts + inward * 3 * d)
    ok = (pts[:, 0] > d) & (pts[:, 0] < W - d) & (pts[:, 1] > d) & (pts[:, 1] < H - d)
    if ok.sum() < k // 3:
        return None                               # edge on the frame border: nothing to see
    step = np.median(np.abs(inn - out)[ok])
    base = np.median(np.abs(inn - deep)[ok])
    return float(step / (base + 4.0))


def visible_panes(g, polys):
    """How many of the template's panes show in a frame: a pane counts when its two long sides (the
    tilted ones) show a picture edge (inside differs from just outside more than inside from deeper inside)."""
    H, W = g.shape
    n = 0
    for poly in polys:
        q = np.array(poly, np.float64) * [W, H]
        c = q.mean(axis=0)
        sides = sorted(range(4), key=lambda i: -np.linalg.norm(q[(i + 1) % 4] - q[i]))[:2]
        r = []
        for i in sides:
            p0, p1 = q[i], q[(i + 1) % 4]
            m = (p0 + p1) / 2
            v = c - m
            r.append(_edge_step(g, p0, p1, v / (np.linalg.norm(v) + 1e-9)))
        r = [x for x in r if x is not None]
        if r and min(r) >= 1.3:
            n += 1
    return n


def pane_report(tpl, test):
    """Panels transitions (several tilted panes of the next clip over the previous one, e.g. DboT 12.35-12.85
    s): per frame, how many of the template's panes show in the render (an edge along each pane's tilted
    sides). Works on any footage, so it checks the user's renders too."""
    import cv2
    from .frames import read_frames
    panels = [t for t in tpl.get("transitions", []) if any("polys" in f for f in t["frames"])]
    if not panels:
        return []
    want_f = {fr["frame"]: fr["polys"] for t in panels for fr in t["frames"] if "polys" in fr}
    seen = {}
    for i, fr in enumerate(read_frames(test, 960, int(round(960 * tpl["h"] / tpl["w"] / 2)) * 2)):
        if i in want_f:
            g = cv2.GaussianBlur(cv2.cvtColor(np.ascontiguousarray(fr), cv2.COLOR_RGB2GRAY), (3, 3), 0)
            seen[i] = visible_panes(g.astype(np.float32), want_f[i])
    out = []
    for t in panels:
        fs = [fr["frame"] for fr in t["frames"] if "polys" in fr]
        want = [len(want_f[f]) for f in fs]
        got = [seen.get(f, 0) for f in fs]
        out.append({"id": t.get("id"), "frames": [t["start"], t["end"]], "template_panes": want,
                    "render_panes": got, "max_panes": max(want),
                    "pass": max(got) == max(want) and sum(a == b for a, b in zip(want, got)) >= 0.75 * len(want)})
    return out
