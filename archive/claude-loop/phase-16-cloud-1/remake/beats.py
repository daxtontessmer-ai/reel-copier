"""Snap a template's cuts to the beats of a swapped-in song.

The original reel cuts on its song's beats. With another song the same frames fall between beats, so each cut
that sat on an onset of the original song (within `on_beat` frames) is moved to the nearest onset of the new
song, at most `tol` frames away. The edit moves with it:

* a cut, a whip pan or a matte transition (inset, panels, cut-out) is a rigid block: its frames (and each
  matte frame) shift by the cut's delta, so the transition looks the same, only later or earlier;
* everything between two cuts (slot ends/starts, words, overlay spans and keyframes) is stretched linearly
  between the neighbouring deltas, so nothing inside a slot changes order;
* a slot never gets shorter than `min_len` frames; the first and last frame stay put;
* "on a beat of the original" = within `on_beat` frames of one of its onsets (its own cuts sit within about
  +-1.6 frames); a cut already within `keep` frames of an onset of the new song stays where it is.

Onsets: spectral flux of the song's magnitude spectrum (log-compressed, 1024-sample window, 512 hop at
22.05 kHz, stamped at the window centre), peaks above a moving average and a fraction of the strongest peak.
"""
import copy
import subprocess

import numpy as np

RATE = 22050
HOP = 512
WIN = 1024


def onsets(path, offset=0.0, seconds=None):
    """Onset times (s, on the reel's clock: the song plays from reel time `offset`) and their strengths."""
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(RATE)]
    if seconds:
        cmd += ["-t", f"{seconds - min(0.0, offset) + 1:.3f}"]
    cmd += ["-f", "f32le", "-"]
    x = np.frombuffer(subprocess.run(cmd, capture_output=True, check=True).stdout, np.float32)
    if len(x) < WIN:
        return np.zeros(0), np.zeros(0)
    n = 1 + (len(x) - WIN) // HOP
    idx = np.arange(WIN)[None, :] + HOP * np.arange(n)[:, None]
    mag = np.abs(np.fft.rfft(x[idx] * np.hanning(WIN)[None, :], axis=1))
    lm = np.log1p(100 * mag)
    flux = np.maximum(0, np.diff(lm, axis=0)).sum(axis=1)
    flux = np.concatenate([[0], flux])
    k = 10
    avg = np.convolve(flux, np.ones(2 * k + 1) / (2 * k + 1), mode="same")
    thr = np.maximum(1.3 * avg, 0.1 * flux.max())
    pk = [i for i in range(3, len(flux) - 3)
          if flux[i] >= flux[i - 3:i + 4].max() and flux[i] > thr[i]]
    t = (np.array(pk) * HOP + WIN / 2) / RATE + offset      # the window's centre
    s = flux[pk] / max(1e-9, flux.max()) if pk else np.zeros(0)
    keep = t >= 0
    return t[keep], s[keep]


def anchors(tpl):
    """The template's cut points: (frame, block_start, block_end). A block is the transition around the cut
    (a matte transition starts where the previous slot ends; a whip contains its cut), or just the cut."""
    trans = tpl.get("transitions") or []
    whips = [e for e in tpl.get("fx") or [] if e["type"] == "whip"]
    out = []
    for prev, s in zip(tpl["slots"], tpl["slots"][1:]):
        T = next((T for T in trans if T["start"] == prev["end"]), None)
        if T:
            out.append((T["start"], T["start"], T["end"]))
            continue
        c = s["start"]
        w = next((e for e in whips if e["start"] <= c <= e["end"]), None)
        out.append((c, w["start"], w["end"]) if w else (c, c, c))
    return out


def plan(tpl, song, offset=0.0, original=None, tol=4, on_beat=2, keep=1.0, min_len=3):
    """Per anchor: its new frame. Cuts that were not on a beat of the original song (if given) stay put."""
    fps = tpl["fps_num"] / tpl["fps_den"]
    n = tpl["n_frames"]
    new_t, new_s = onsets(song, offset, n / fps)
    nf = new_t * fps
    orig_f = onsets(original, 0.0, n / fps)[0] * fps if original else None
    rows, prev_end = [], 0
    A = anchors(tpl)
    for i, (c, a, b) in enumerate(A):
        row = {"frame": c, "new": c, "on_beat_original": None, "onset": None}
        if orig_f is not None and len(orig_f):
            row["on_beat_original"] = bool(np.abs(orig_f - c).min() <= on_beat)
        if row["on_beat_original"] is not False and len(nf):
            j = int(np.argmin(np.abs(nf - c)))
            d = int(round(nf[j] - c))
            if abs(nf[j] - c) <= keep:         # already on the new song's beat (within a frame)
                d = 0
            nxt = A[i + 1][1] if i + 1 < len(A) else n
            if abs(d) <= tol and a + d - prev_end >= min_len and nxt - (b + d) >= min_len:
                row["new"] = c + d
                row["onset"] = round(float(nf[j]), 2)
                row["strength"] = round(float(new_s[j]), 3)
        prev_end = b + (row["new"] - c)
        rows.append(row)
    return rows


def _warp(points, n):
    """Frame map from anchor (frame, delta) pairs: deltas interpolated linearly, 0 at both ends."""
    xs = [0] + [p for p, _ in points] + [n]
    ds = [0] + [d for _, d in points] + [0]

    def M(f):
        return int(round(f + np.interp(f, xs, ds)))
    return M


def apply(tpl, rows):
    """A copy of the template with every frame field moved by the snap plan."""
    t = copy.deepcopy(tpl)
    n = t["n_frames"]
    fps = t["fps_num"] / t["fps_den"]
    A = {a[0]: a for a in anchors(tpl)}
    pts = []
    for r in rows:
        c, a, b = A[r["frame"]]
        d = r["new"] - c
        pts += [(a, d)] if a == b else [(a, d), (b, d)]
    pts = sorted(set(pts))
    M = _warp(pts, n)
    for s in t["slots"]:
        s["start"], s["end"] = M(s["start"]), M(s["end"])
        s["t0"], s["t1"] = round(s["start"] / fps, 3), round(s["end"] / fps, 3)
        s["frames"] = s["end"] - s["start"]
        s["duration"] = round(s["frames"] / fps, 3)
    for T in t.get("transitions") or []:
        d = M(T["start"]) - T["start"]
        T["start"], T["end"] = T["start"] + d, T["end"] + d
        for fr in T.get("frames") or []:
            fr["frame"] += d
    for e in t.get("fx") or []:
        if e["type"] in ("whip", "cut", "flash"):
            d = M(e.get("cut", e["start"])) - e.get("cut", e["start"])
            e["start"], e["end"] = e["start"] + d, e["end"] + d
            if "cut" in e:
                e["cut"] += d
        elif e["type"] == "fade":
            a = M(e["start"])
            L = e["end"] - e["start"]
            e["start"], e["end"] = a, min(n, a + L)
            if e.get("gains"):
                e["gains"] = e["gains"][:e["end"] - e["start"]]
    for it in t.get("text") or []:
        it["start"], it["end"] = M(it["start"]), max(M(it["start"]) + 1, M(it["end"]))
        if "shot_end" in it:
            it["shot_end"] = M(it["shot_end"])
    for o in t.get("overlays") or []:
        for k in ("frame0", "frame1"):
            if k in o:
                o[k] = M(o[k])
        if o.get("appear"):
            o["appear"] = [[M(a), M(b)] for a, b in o["appear"]]
        for k in o.get("keys") or []:
            k["frame"] = M(k["frame"])
    # A-roll groups stay in sync with each other: in-points follow the new slot starts
    for g in t.get("groups") or []:
        mem = [t["slots"][i] for i in g["slots"]]
        for x in mem:
            if x.get("fill") and mem[0].get("fill") and x["fill"].get("path") == mem[0]["fill"].get("path"):
                x["fill"]["in"] = round(x["t0"] - mem[0]["t0"], 3)
    t["beat_snap"] = rows
    return t


def snap(tpl, song, offset=0.0, original=None, **kw):
    rows = plan(tpl, song, offset, original, **kw)
    return apply(tpl, rows), rows
