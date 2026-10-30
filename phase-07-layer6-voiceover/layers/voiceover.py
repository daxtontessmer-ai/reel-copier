"""Layer 6: voiceover sections (stdlib + ffmpeg).

Finds where someone is *talking* in a reference reel, as opposed to music (including sung vocals),
ambience or sound effects. Each stretch of talking becomes a section the template marks
"record voiceover here" with its length, per slot. Your own takes (uploaded or recorded on the page)
are placed at the section start and mixed into the render.

There is no speech recognition (no AI, no models): it is a weighted score of classic speech/music
cues, computed from audio ffmpeg decodes at 16 kHz into three bands:

  * speech band (250-3500 Hz) of the mid signal (L+R), and of the side signal (L-R)
  * a pitch band (180-1000 Hz) of the mid signal, for a 60-400 Hz autocorrelation pitch tracker

Per 10 ms frame: speech-band loudness of mid and side, and (every 20 ms) pitch + periodicity.
Per 1 s window (every 0.1 s):

  peaks    syllable-like loudness peaks per second (>= 4 dB above the dips either side)
  dyn      loudness range (90th - 10th percentile): talking has gaps between syllables and words
  mod      share of the loudness envelope's modulation at 3-8 Hz (the syllable rate)
  vfrac    share of the window that is voiced (periodic, 70-400 Hz)
  short    share of voiced time in short runs (<= 0.34 s): spoken vowels are short, sung notes long
  center   (stereo tracks only) how much more centre-panned the speech band is than the track's
           music-only baseline: voiceovers are mono in the middle, music is usually wide
  glide    pitch movement inside voiced runs (semitones per 20 ms)

The weights were fitted offline (logistic regression, see NOTES.md) on synthetic formant speech
mixed over the reference reel's own song; they are plain constants here. Windows scoring above
ENTER start a section, which continues while the smoothed score stays above EXIT; nearby sections
merge, short ones are dropped, then the start/end are refined to 10 ms on the speech-band loudness.

    analyze(video, template) -> the `voiceover` section of the template JSON
"""

import math
import os
import subprocess
from array import array
from operator import mul

from layers import media

VERSION = 1
RATE = 16000
HOP = 160                 # 10 ms frames
FPS = 100
WIN = 100                 # 1 s windows
STEP = 10                 # every 0.1 s
PITCH_W, PITCH_LAG = 320, 134   # 40 ms at 8 kHz; lags 20..133 = 60-400 Hz
VOICED_R = 0.7
SHORT_RUN = 17            # 20 ms pitch frames (0.34 s)

# score = sum(W[k] * feature[k]) + BIAS   (features unscaled; see NOTES.md for the fit)
W = {"dyn": 0.0, "mod": 0.0, "center": 0.0, "short": 0.0, "glide": 0.0, "peaks": 0.0, "vfrac": 0.0}
BIAS = 0.0
ENTER = 0.6               # smoothed score that starts a section
EXIT = -0.2               # ... and that it has to stay above
SMOOTH = 2                # +- windows (0.2 s) averaged
MERGE_GAP = 0.7           # s: pauses shorter than this stay inside one section
MIN_SECTION = 0.8         # s
HIGH_SCORE = 1.5          # mean score of a confident section
SYLLABLES_PER_WORD = 1.4  # English average, for the word estimate


class VoiceoverError(ValueError):
    """Bad edit or take (the server answers 400)."""


# ---------------------------------------------------------------- decoding and frame features

def decode(path):
    """(mid speech band, side speech band, mid pitch band) as int16 arrays at 16 kHz.

    Returns None when the file has no audio track."""
    graph = ("[0:a]aresample=16000,aformat=channel_layouts=stereo,asplit=3[a][b][c];"
             "[a]pan=mono|c0=0.5*c0+0.5*c1,highpass=f=250,highpass=f=250,lowpass=f=3500[m];"
             "[b]pan=mono|c0=0.5*c0-0.5*c1,highpass=f=250,highpass=f=250,lowpass=f=3500[s];"
             "[c]pan=mono|c0=0.5*c0+0.5*c1,highpass=f=180,highpass=f=180,lowpass=f=1000,lowpass=f=1000[p];"
             "[m][s][p]amerge=inputs=3[out]")
    res = subprocess.run([media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", path, "-vn",
                          "-filter_complex", graph, "-map", "[out]", "-f", "s16le", "-acodec", "pcm_s16le", "-"],
                         capture_output=True)
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", "replace")
        if "matches no streams" in err or "does not contain any stream" in err or "Stream specifier" in err:
            return None
        raise RuntimeError(f"ffmpeg audio decode failed: {err.strip()[-500:]}")
    a = array("h")
    a.frombytes(res.stdout[: len(res.stdout) // 6 * 6])
    return a[0::3], a[1::3], a[2::3]


def _db(w):
    return 10 * math.log10(sum(map(mul, w, w)) / max(1, len(w)) + 1.0)


def frame_features(mid, side, pitch):
    """Per 10 ms: mid and side speech-band dB. Per 20 ms: periodicity r and pitch f0 (Hz)."""
    n = max(0, len(mid) // HOP - 1)
    em = [_db(mid[i * HOP:i * HOP + 2 * HOP]) for i in range(n)]
    es = [_db(side[i * HOP:i * HOP + 2 * HOP]) for i in range(n)]
    p8 = pitch[0::2]
    span = PITCH_W - PITCH_LAG
    pr, pf = [], []
    for i in range(0, n, 2):
        c = i * HOP // 2
        x = p8[c:c + PITCH_W]
        if len(x) < PITCH_W:
            pr.append(0.0)
            pf.append(0.0)
            continue
        a = x[:span]
        e0 = sum(map(mul, a, a)) + 1.0
        best, lag_best = 0.0, 0
        for lag in range(20, PITCH_LAG):
            b = x[lag:lag + span]
            r = sum(map(mul, a, b)) / math.sqrt(e0 * (sum(map(mul, b, b)) + 1.0))
            if r > best:
                best, lag_best = r, lag
        pr.append(best)
        pf.append(8000.0 / lag_best if lag_best else 0.0)
    return em, es, pr, pf


_TRIG = [[(math.cos(2 * math.pi * k * i / WIN), math.sin(2 * math.pi * k * i / WIN)) for i in range(WIN)]
         for k in range(20)]


def window_features(em, es, pr, pf, c, side_base):
    """Features of the 1 s window starting at frame c."""
    win = em[c:c + WIN]
    srt = sorted(win)
    dyn = srt[90] - srt[10]
    env = [10 ** (v / 20) for v in win]
    mean = sum(env) / WIN
    dev = [v - mean for v in env]
    tot = band = 0.0
    for k in range(1, 20):
        re = sum(d * t[0] for d, t in zip(dev, _TRIG[k]))
        im = sum(d * t[1] for d, t in zip(dev, _TRIG[k]))
        pw = re * re + im * im
        tot += pw
        if 3 <= k <= 8:
            band += pw
    mod = band / tot if tot else 0.0
    center = ((sum(win) - sum(es[c:c + WIN])) / WIN - side_base) if side_base is not None else 0.0
    vr, vf = pr[c // 2:c // 2 + WIN // 2], pf[c // 2:c // 2 + WIN // 2]
    voiced = [r > VOICED_R and 70 <= f <= 400 for r, f in zip(vr, vf)]
    nv = max(1, len(voiced))
    runs, cur = [], 0
    for v in voiced + [False]:
        if v:
            cur += 1
        elif cur:
            runs.append(cur)
            cur = 0
    short = sum(r for r in runs if r <= SHORT_RUN) / max(1, sum(runs))
    steps = [abs(12 * math.log2(vf[i] / vf[i - 1])) for i in range(1, len(voiced)) if voiced[i] and voiced[i - 1]]
    steps = [d for d in steps if d < 3]
    glide = sum(steps) / len(steps) if steps else 0.0
    sm = [sum(win[max(0, i - 2):i + 3]) / len(win[max(0, i - 2):i + 3]) for i in range(WIN)]
    peaks = 0
    for i in range(3, WIN - 3):
        if sm[i] == max(sm[max(0, i - 8):i + 9]):
            if sm[i] - min(sm[max(0, i - 15):i]) >= 4 and sm[i] - min(sm[i + 1:i + 16]) >= 4:
                peaks += 1
    return {"dyn": dyn, "mod": mod, "center": max(-20.0, min(40.0, center)), "short": short,
            "glide": glide, "peaks": peaks, "vfrac": sum(voiced) / nv}


def side_baseline(em, es):
    """Mid-minus-side dB of the track's least centred quarter (its music-only look), or None if mono."""
    diffs = sorted(a - b for a, b in zip(em, es) if a > 20)
    if not diffs:
        return None
    if diffs[len(diffs) // 2] > 30:   # side is (nearly) silent: a mono track tells us nothing
        return None
    return diffs[len(diffs) // 4]


def score(f):
    return sum(W[k] * f[k] for k in W) + BIAS


def features(path):
    """(window centre times, window features, frame features) or None without audio."""
    dec = decode(path)
    if dec is None:
        return None
    em, es, pr, pf = frame_features(*dec)
    base = side_baseline(em, es)
    times, feats = [], []
    for c in range(0, len(em) - WIN + 1, STEP):
        times.append((c + WIN / 2) / FPS)
        feats.append(window_features(em, es, pr, pf, c, base))
    return times, feats, {"em": em, "es": es, "pr": pr, "pf": pf, "stereo": base is not None}
