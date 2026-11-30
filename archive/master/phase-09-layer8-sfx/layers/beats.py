"""Layer 1b: beat markers and song start from the reference's audio (stdlib + ffmpeg).

1. ffmpeg decodes the audio to 22.05 kHz mono and splits it into three bands
   (full, < 150 Hz for kicks, > 3 kHz for snares/hats), interleaved s16le.
2. Each band's energy is measured in 512-sample hops (~23 ms). The onset strength is the
   sum over bands of the positive jump in log energy (spectral-flux-like, but per band).
3. Onsets = local maxima of that strength that clear a moving-average threshold.
4. Tempo = the strongest autocorrelation lag of the strength curve in the 70-180 BPM
   range; the beat grid is the phase that lines up best with the strength curve.
5. Song start = the first onset (first clear attack in the audio).

All times are seconds from the start of the reference.
"""

import math
import subprocess
from array import array

from . import media

RATE = 22050
HOP = 512
BANDS = 3
MIN_BPM, MAX_BPM = 70.0, 180.0
PEAK_RADIUS = 3          # hops on each side for a local maximum (~70 ms)
AVG_RADIUS = 10          # hops on each side for the moving-average threshold (~230 ms)
THRESH_K = 1.4           # onset must beat k x local mean ...
MIN_REL = 0.12           # ... and reach this fraction of the strongest onset
MIN_GAP = 0.10           # seconds between two onsets


class NoAudio(RuntimeError):
    pass


def decode_bands(path):
    """Interleaved int16 samples, BANDS channels: full, low (<150 Hz), high (>3 kHz)."""
    fmt = f"aformat=sample_fmts=s16:sample_rates={RATE}:channel_layouts=mono"
    graph = (f"[0:a:0]aresample={RATE},{fmt},asplit=3[a][b][c];"
             f"[a]{fmt}[full];[b]lowpass=f=150,lowpass=f=150,{fmt}[lo];[c]highpass=f=3000,{fmt}[hi];"
             "[full][lo][hi]amerge=inputs=3[out]")
    res = subprocess.run([media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", path,
                          "-filter_complex", graph, "-map", "[out]", "-f", "s16le",
                          "-acodec", "pcm_s16le", "-"], capture_output=True)
    if res.returncode != 0:
        err = res.stderr.decode(errors="replace")
        if "matches no streams" in err or "Stream specifier" in err or "does not contain" in err:
            raise NoAudio(f"{path} has no audio track")
        raise RuntimeError(f"ffmpeg audio decode failed: {err.strip()}")
    samples = array("h")
    samples.frombytes(res.stdout[:len(res.stdout) - len(res.stdout) % (2 * BANDS)])
    return samples


def onset_strength(samples):
    """Per-hop onset strength (list of floats) from interleaved band samples."""
    n_hops = len(samples) // (BANDS * HOP)
    if n_hops < 2:
        return []
    energies = []
    for b in range(BANDS):
        ch = samples[b::BANDS]
        e = [sum(x * x for x in ch[i * HOP:(i + 1) * HOP]) / HOP for i in range(n_hops)]
        floor = max(e) * 1e-4 + 1.0
        energies.append([math.log(v + floor) for v in e])
    strength = [0.0] * n_hops
    for logs in energies:
        for i in range(1, n_hops):
            d = logs[i] - logs[i - 1]
            if d > 0:
                strength[i] += d
    return strength


def pick_onsets(strength):
    """Indices of hops that are clear local peaks of the strength curve."""
    if not strength:
        return []
    top = max(strength)
    if top <= 0:
        return []
    n = len(strength)
    min_gap = max(1, int(round(MIN_GAP * RATE / HOP)))
    picks = []
    for i in range(1, n):
        v = strength[i]
        if v < MIN_REL * top:
            continue
        lo, hi = max(0, i - PEAK_RADIUS), min(n, i + PEAK_RADIUS + 1)
        if v < max(strength[lo:hi]) or (i > 0 and strength[i - 1] == v):
            continue
        a0, a1 = max(0, i - AVG_RADIUS), min(n, i + AVG_RADIUS + 1)
        if v < THRESH_K * (sum(strength[a0:a1]) / (a1 - a0)):
            continue
        if picks and i - picks[-1] < min_gap:
            if v > strength[picks[-1]]:
                picks[-1] = i
            continue
        picks.append(i)
    return picks


def estimate_tempo(strength):
    """(bpm, period_in_hops as float) from the autocorrelation of the strength curve."""
    n = len(strength)
    hop_s = HOP / RATE
    lag_min = int(60.0 / MAX_BPM / hop_s)
    lag_max = min(n - 1, int(math.ceil(60.0 / MIN_BPM / hop_s)))
    if n < 4 or lag_max <= lag_min:
        return 0.0, 0.0
    mean = sum(strength) / n
    x = [v - mean for v in strength]
    best, best_lag = -1e18, 0
    scores = {}
    for lag in range(lag_min, lag_max + 1):
        s = sum(x[i] * x[i + lag] for i in range(n - lag)) / (n - lag)
        bpm = 60.0 / (lag * hop_s)
        s *= math.exp(-0.5 * (math.log2(bpm / 120.0) / 1.0) ** 2)  # mild preference near 120
        scores[lag] = s
        if s > best:
            best, best_lag = s, lag
    if best <= 0:
        return 0.0, 0.0
    # parabolic refinement of the peak for a sub-hop period
    period = float(best_lag)
    if lag_min < best_lag < lag_max:
        a, b, c = scores[best_lag - 1], scores[best_lag], scores[best_lag + 1]
        den = a - 2 * b + c
        if den:
            period += max(-0.5, min(0.5, 0.5 * (a - c) / den))
    return 60.0 / (period * hop_s), period


def beat_grid(strength, period, start_hop):
    """Beat hops: the phase (near start_hop) that lines up best with the strength curve."""
    n = len(strength)
    if period <= 0:
        return []
    best, best_phase = -1.0, 0.0
    steps = max(1, int(period))
    for k in range(steps):
        phase = k
        total, t = 0.0, phase
        while t < n:
            total += strength[int(round(t))] if int(round(t)) < n else 0.0
            t += period
        if total > best:
            best, best_phase = total, phase
    # start the grid at the first grid point at/after the song start (within half a beat)
    t = best_phase
    while t + period / 2 < start_hop:
        t += period
    beats = []
    while t < n:
        beats.append(t)
        t += period
    return beats


def detect(path):
    """Beat section for the template JSON. Raises NoAudio if the file has no audio."""
    if not media.probe(path).get("has_audio"):
        raise NoAudio(f"{path} has no audio track")
    samples = decode_bands(path)
    strength = onset_strength(samples)
    hop_s = HOP / RATE
    onsets = pick_onsets(strength)
    bpm, period = estimate_tempo(strength)
    song_start = onsets[0] * hop_s if onsets else 0.0
    grid = beat_grid(strength, period, onsets[0]) if onsets and period else []
    top = max(strength) if strength else 1.0
    return {
        "song_start": round(song_start, 3),
        "bpm": round(bpm, 1),
        "onsets": [{"time": round(i * hop_s, 3), "strength": round(strength[i] / top, 3)}
                   for i in onsets],
        "beats": [round(h * hop_s, 3) for h in grid],
        "method": "3-band log-energy flux, 512/22050 hops, autocorrelation tempo",
    }
