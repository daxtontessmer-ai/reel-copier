"""Beats of a song, and a template's cuts moved onto them when the user swaps the song.

Onset strength = positive spectral flux of a log-magnitude STFT (mono, 22.05 kHz, 512-sample hop). Tempo =
the autocorrelation peak of the onset curve between 70 and 180 BPM (weighted toward ~115). Beats = dynamic
programming (Ellis 2007): each beat is an onset peak about one period after the previous one. numpy only.

snap_template() moves every cut (and the transition / effect frames riding on it) to the nearest beat or half
beat (at most a quarter beat away), keeping every slot at least MIN_SLOT frames long. Words and layers keep their times.
"""
import subprocess

import numpy as np

SR = 22050
HOP = 512
MIN_SLOT = 6


def load_mono(path, sr=SR):
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(sr),
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def onset_env(y):
    n = 2048
    if len(y) < n:
        return np.zeros(1)
    win = np.hanning(n).astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(y, n)[::HOP]
    S = np.abs(np.fft.rfft(frames * win, axis=1))
    L = np.log1p(100 * S)
    flux = np.maximum(0, np.diff(L, axis=0)).sum(axis=1)
    flux = np.concatenate([[0], flux])
    flux -= np.convolve(flux, np.ones(16) / 16, mode="same")       # local mean removed
    flux = np.maximum(flux, 0)
    return flux / (flux.std() + 1e-9)


def tempo(env):
    fps = SR / HOP
    ac = np.correlate(env, env, mode="full")[len(env) - 1:]
    lags = np.arange(len(ac))
    bpm = 60 * fps / np.maximum(lags, 1)
    ok = (bpm >= 70) & (bpm <= 180)
    w = np.exp(-0.5 * (np.log2(np.maximum(bpm, 1) / 115) / 0.9) ** 2)
    sc = np.where(ok, ac * w, -np.inf)
    lag = int(np.argmax(sc))
    return 60 * fps / lag, lag


def beat_track(env, period, tightness=100):
    n = len(env)
    score = env.astype(np.float64).copy()
    back = -np.ones(n, int)
    lo, hi = int(round(period / 2)), int(round(2 * period))
    for i in range(n):
        if i - lo < 0:
            continue
        ps = np.arange(max(0, i - hi), i - lo + 1)
        if not len(ps):
            continue
        pen = -tightness * np.log((i - ps) / period) ** 2
        c = score[ps] + pen
        k = int(np.argmax(c))
        if c[k] > 0:
            score[i] += c[k]
            back[i] = ps[k]
    # end on a strong beat near the end
    tail = np.arange(max(0, n - int(period) - 1), n)
    i = int(tail[np.argmax(score[tail])])
    out = []
    while i >= 0:
        out.append(i)
        i = back[i]
    return np.array(out[::-1]) * HOP / SR


def beats(path, offset=0.0):
    """Beat times (s) of a song, relative to the reel's t=0 when the song starts `offset` s in."""
    y = load_mono(path)
    env = onset_env(y)
    bpm, lag = tempo(env)
    b = beat_track(env, lag)
    return {"bpm": round(float(bpm), 1), "duration": round(len(y) / SR, 3),
            "beats": [round(float(t - offset), 4) for t in b if t - offset >= 0]}


def snap_template(tpl, song, offset=None):
    """Move tpl's cuts onto `song`'s beats in place. Returns a summary dict."""
    au = tpl.get("audio") or {}
    off = float(au.get("swap_offset", 0.0) if offset is None else offset)
    bt = beats(song, off)
    fps = tpl["fps_num"] / tpl["fps_den"]
    B = np.array(bt["beats"]) * fps                     # beat positions in frames
    n_fr = tpl["n_frames"]
    dur = bt["duration"] - off
    if len(B) and dur > 1 and dur * fps < n_fr:         # a short song loops (the render loops it too)
        reps = int(np.ceil(n_fr / (dur * fps)))
        B = np.concatenate([B + k * dur * fps for k in range(reps)])
    if len(B) < 2:
        return {"bpm": bt["bpm"], "moved": 0, "summary": "no beats found"}
    period = float(np.median(np.diff(B)))
    # cuts go on the beat or, where that is nearer, on the half beat (the "and"): the grid every editor
    # cuts to. A cut never moves more than a quarter beat.
    half = (B[:-1] + B[1:]) / 2
    G = np.sort(np.concatenate([B, half]))
    slots = tpl["slots"]
    n = tpl["n_frames"]
    moves = []
    for i in range(len(slots) - 1):
        a, b = slots[i], slots[i + 1]
        c = b["start"]                                   # the cut (the next shot's first clean frame)
        k = int(np.argmin(np.abs(G - c)))
        d = int(round(G[k] - c))
        # keep both neighbours long enough
        lo = (a["start"] + MIN_SLOT) - min(a["end"], c)
        hi = (b["end"] - MIN_SLOT) - c
        d = int(np.clip(d, lo, hi))
        moves.append((i, c, d))
    before = _on_beat([s["start"] for s in slots[1:]], G)
    for i, c, d in moves:
        if not d:
            continue
        a, b = slots[i], slots[i + 1]
        a["end"] += d
        b["start"] += d
        for t in tpl.get("transitions", []):
            if t.get("from_slot") == a["index"] and t.get("to_slot") == b["index"]:
                t["start"] += d
                t["end"] += d
                for f in t["frames"]:
                    f["frame"] += d
        for t in tpl.get("fx", []):
            if t.get("cut") == c:
                t["start"] += d
                t["end"] += d
                t["cut"] += d
    slots[-1]["end"] = min(slots[-1]["end"], n)
    for s in slots:
        s["t0"], s["t1"] = round(s["start"] / fps, 3), round(s["end"] / fps, 3)
        s["frames"] = s["end"] - s["start"]
        dur = s["frames"] / fps
        if s.get("duration"):
            s["needs_seconds"] = round(s.get("needs_seconds", s["duration"]) * dur / s["duration"], 2)
        s["duration"] = round(dur, 3)
    after = _on_beat([s["start"] for s in slots[1:]], G)
    moved = sum(1 for _, _, d in moves if d)
    return {"bpm": bt["bpm"], "moved": moved, "cuts": len(moves), "on_beat_before": before, "on_beat_after": after,
            "summary": f"{bt['bpm']} BPM; {moved}/{len(moves)} cuts moved; cuts within 1 frame of a beat "
                       f"{before}/{len(moves)} -> {after}/{len(moves)} (beats and half beats)",
            "on_full_beat_after": _on_beat([s["start"] for s in slots[1:]], B)}


def _on_beat(cuts, B):
    return int(sum(1 for c in cuts if np.min(np.abs(B - c)) <= 1.01))
