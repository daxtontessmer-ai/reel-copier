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

VERSION = 2               # 2: second pass for speech under music (phase 15)
# phase 15: speech under a loud music bed. The bed fills the gaps between syllables, so `dyn` and `mod`
# collapse and the score stays below ENTER. What survives is the voice's own pitch: spoken intonation
# moves (glide), syllable peaks keep coming at ~3/s and a good share of the window is voiced. Over a
# 2 s span the medians of all three, with the score not far below the threshold, mark talking.
UM_SPAN = 20              # windows (2 s) whose medians are taken
UM_GLIDE = 0.15           # median pitch movement (semitones per 20 ms) ...
UM_PEAKS = 3              # ... median syllable peaks per second ...
UM_VFRAC = 0.3            # ... median voiced share ...
UM_SCORE = -0.6           # ... and median score at least this
UM_MIN = 1.5              # s: shortest under-music section
RATE = 16000
HOP = 160                 # 10 ms frames
FPS = 100
WIN = 100                 # 1 s windows
STEP = 10                 # every 0.1 s
PITCH_W, PITCH_LAG = 320, 134   # 40 ms at 8 kHz; lags 20..133 = 60-400 Hz
VOICED_R = 0.7
SHORT_RUN = 17            # 20 ms pitch frames (0.34 s)

# score = sum(W[k] * feature[k]) + BIAS   (features unscaled; see NOTES.md for the fit)
W = {"dyn": 0.0992, "mod": 1.7573, "center": 0.6501, "short": 2.8225, "glide": -0.388, "peaks": 0.7399,
     "vfrac": 2.9492}
BIAS = -8.0242
ENTER = 0.6               # smoothed score that starts a section
EXIT = 0.3                # ... and that it has to stay above
EDGE = 1.0                # section edges: where the smoothed score crosses this
SMOOTH = 2                # +- windows (0.2 s) averaged
MERGE_GAP = 1.0           # s: pauses shorter than this stay inside one section
MIN_FRAGMENT = 0.6        # s: shorter bursts never start or join a section
MIN_SECTION = 0.8         # s
MIN_MEAN = 1.2            # mean score a section needs (the reference song's sung parts peak at ~0.9)
HIGH_SCORE = 2.5          # mean score of a confident section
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


# ---------------------------------------------------------------- sections

def _smooth(scores):
    out = []
    for i in range(len(scores)):
        w = scores[max(0, i - SMOOTH):i + SMOOTH + 1]
        out.append(sum(w) / len(w))
    return out


def _cross(times, sm, i, j, level):
    """Time where the smoothed score crosses `level` between windows i and j (linear)."""
    if not (0 <= i < len(sm) and 0 <= j < len(sm)) or sm[i] == sm[j]:
        return times[max(0, min(len(times) - 1, j))]
    x = (level - sm[i]) / (sm[j] - sm[i])
    return times[i] + max(0.0, min(1.0, x)) * (times[j] - times[i])


def find_sections(times, scores):
    """Coarse (start, end, mean score) runs of talking from the window scores."""
    sm = _smooth(scores)
    runs, i, n = [], 0, len(sm)
    while i < n:
        if sm[i] >= EXIT:
            a = i
            while i + 1 < n and sm[i + 1] >= EXIT:
                i += 1
            b = i
            mean = sum(scores[a:b + 1]) / (b - a + 1)
            s0, e0 = _cross(times, sm, a - 1, a, EDGE), _cross(times, sm, b, b + 1, EDGE)
            if max(sm[a:b + 1]) >= ENTER and mean >= MIN_MEAN and e0 - s0 >= MIN_FRAGMENT:
                runs.append([s0, e0, scores[a:b + 1]])   # weak or short fragments never join a section
        i += 1
    secs = []
    for start, end, sc in runs:
        if secs and start - secs[-1][1] < MERGE_GAP:
            secs[-1][1] = end
            secs[-1][2] = secs[-1][2] + sc
        else:
            secs.append([start, end, list(sc)])
    return [(max(0.0, s), e, sum(sc) / len(sc)) for s, e, sc in secs if e - s >= MIN_SECTION]


def under_music_sections(times, feats, scores, taken=()):
    """[(start, end, mean score)] of talking under music that the main pass missed."""
    n = len(feats)
    if n < UM_SPAN:
        return []
    med = lambda v: sorted(v)[len(v) // 2]
    mark = [False] * n
    for i in range(0, n - UM_SPAN + 1):
        w = feats[i:i + UM_SPAN]
        if (med([f["glide"] for f in w]) >= UM_GLIDE and med([f["peaks"] for f in w]) >= UM_PEAKS
                and med([f["vfrac"] for f in w]) >= UM_VFRAC and med(scores[i:i + UM_SPAN]) >= UM_SCORE):
            mark[i + UM_SPAN // 2] = True         # the span's centre: edges stay where talking is
    out, i = [], 0
    half = WIN / FPS / 2
    while i < n:
        if mark[i]:
            a = i
            while i + 1 < n and mark[i + 1]:
                i += 1
            s0, e0 = max(0.0, times[a] - half), times[i] + half
            mean = sum(scores[a:i + 1]) / (i + 1 - a)
            if out and s0 - out[-1][1] < MERGE_GAP:
                out[-1] = (out[-1][0], e0, (out[-1][2] + mean) / 2)
            else:
                out.append((s0, e0, mean))
        i += 1
    return [x for x in out if x[1] - x[0] >= UM_MIN and not any(x[0] < b and a2 < x[1] for a2, b in taken)]


def _pct(vals, q):
    v = sorted(vals)
    return v[min(len(v) - 1, max(0, int(q * (len(v) - 1))))] if v else 0.0


def refine(em, start, end, reach=0.4):
    """Move a coarse start/end to the first/last syllable (10 ms) on the speech-band loudness."""
    n = len(em)
    sm = [sum(em[max(0, i - 1):i + 2]) / len(em[max(0, i - 1):i + 2]) for i in range(n)]

    def fr(t):
        return max(0, min(n - 1, int(round(t * FPS))))

    s0, e0 = fr(start), fr(end)
    inner = sm[s0:e0 + 1] or [0.0]
    talk = _pct(inner, 0.7)
    before = sm[max(0, s0 - 150):max(0, s0 - 30)]
    after = sm[min(n, e0 + 30):min(n, e0 + 150)]
    floor_in = _pct(inner, 0.1)
    new_s, new_e = start, end
    for side, ctx in (("s", before), ("e", after)):
        floor = _pct(ctx, 0.3) if len(ctx) >= 30 else floor_in
        if talk - floor < 3.0:
            continue
        th = floor + 0.5 * (talk - floor)
        if side == "s":
            lo, hi = fr(start - reach), fr(start + reach)
            for i in range(lo, hi):
                if sm[i] >= th and sum(1 for v in sm[i:i + 10] if v >= floor + 0.3 * (talk - floor)) >= 7:
                    j = i
                    while j > lo and sm[j - 1] >= floor + 0.25 * (talk - floor):
                        j -= 1
                    new_s = j / FPS
                    break
        else:
            lo, hi = fr(end - reach), fr(end + reach)
            for i in range(hi, lo, -1):
                if sm[i] >= th and sum(1 for v in sm[max(0, i - 9):i + 1] if v >= floor + 0.3 * (talk - floor)) >= 7:
                    j = i
                    while j < hi and sm[j + 1] >= floor + 0.25 * (talk - floor):
                        j += 1
                    new_e = (j + 1) / FPS
                    break
    return round(new_s, 2), round(max(new_s + 0.1, new_e), 2)


def syllables(em, start, end):
    """Syllable-like loudness peaks between start and end (for the word estimate)."""
    a, b = int(start * FPS), int(end * FPS)
    w = em[a:b]
    sm = [sum(w[max(0, i - 2):i + 3]) / len(w[max(0, i - 2):i + 3]) for i in range(len(w))]
    count = 0
    for i in range(len(sm)):
        if sm[i] == max(sm[max(0, i - 8):i + 9]):
            if sm[i] - min(sm[max(0, i - 15):i] or [sm[i]]) >= 4 and sm[i] - min(sm[i + 1:i + 16] or [sm[i]]) >= 4:
                count += 1
    return count


def _slots(template):
    return template["template"]["slots"] if template and "template" in template else []


def slot_marks(section, template):
    """Per slot: which sections talk over it and for how long ("record voiceover here")."""
    marks = []
    for s in _slots(template):
        over = []
        for sec in section["sections"]:
            ov = min(s["end"], sec["end"]) - max(s["start"], sec["start"])
            if ov > 0.05:
                over.append((sec["id"], ov))
        if over:
            secs = sum(o for _, o in over)
            marks.append({"slot": s["index"], "sections": [i for i, _ in over], "seconds": round(secs, 2),
                          "slot_length": round(s["end"] - s["start"], 2),
                          "label": f"record voiceover here: {secs:.1f} s of this {s['end'] - s['start']:.1f} s slot"
                                   f" (VO{', VO'.join(str(i) for i, _ in over)})"})
    return marks


def describe(sec):
    sec["length"] = round(sec["end"] - sec["start"], 2)
    sec["label"] = f"record voiceover here: {sec['length']:.1f} s"
    if sec.get("syllables"):
        sec["words_estimate"] = max(1, round(sec["syllables"] / SYLLABLES_PER_WORD))
        sec["pace"] = round(sec["syllables"] / max(0.1, sec["length"]), 1)
    return sec


def assign_slots(section, template):
    for sec in section["sections"]:
        sec["slots"] = [s["index"] for s in _slots(template)
                        if min(s["end"], sec["end"]) - max(s["start"], sec["start"]) > 0.05]
        describe(sec)
    section["slot_marks"] = slot_marks(section, template)
    section["summary"] = summary_line(section)


def summary_line(section):
    if not section.get("has_audio", True):
        return "no audio track: no voiceover to find"
    secs = [s for s in section["sections"]]
    if not secs:
        return "no talking found (music/sound only): no voiceover sections"
    total = sum(s["end"] - s["start"] for s in secs)
    return (f"{len(secs)} voiceover section{'s' if len(secs) != 1 else ''}, {total:.1f} s of talking"
            f" ({sum(1 for s in secs if s.get('take'))} with your take)")


def analyze(video, template=None):
    """The `voiceover` section for a reference reel."""
    if not media.probe(video).get("has_audio"):
        sec = {"version": VERSION, "enabled": True, "has_audio": False, "stereo": False, "sections": []}
        assign_slots(sec, template)
        return sec
    res = features(video)
    if res is None:
        sec = {"version": VERSION, "enabled": True, "has_audio": False, "stereo": False, "sections": []}
        assign_slots(sec, template)
        return sec
    times, feats, fr = res
    scores = [score(f) for f in feats]
    dur = len(fr["em"]) / FPS
    if template and "template" in template:
        dur = min(dur, template["template"]["duration"])
    out = []
    for k, (s, e, mean) in enumerate(find_sections(times, scores), 1):
        if not fr["stereo"]:
            # no wide music bed to hide in: snap to the first/last syllable. Over stereo music the
            # loudness edge is masked, so the score crossing (about +-0.3 s) is kept.
            s, e = refine(fr["em"], s, min(e, dur))
        e = min(e, dur)
        if e - s < MIN_SECTION:
            continue
        # how much louder than what's under it: over music, or talking on its own?
        a, b = int(s * FPS), int(e * FPS)
        inside = fr["em"][a:b]
        out.append({"id": len(out) + 1, "start": round(s, 2), "end": round(e, 2), "score": round(mean, 2),
                    "confidence": "high" if mean >= HIGH_SCORE else "medium",
                    "syllables": syllables(fr["em"], s, e),
                    "over_music": _pct(inside, 0.9) - _pct(inside, 0.1) < 20,
                    "take": None})
    for s, e, mean in under_music_sections(times, feats, scores, [(x["start"], x["end"]) for x in out]):
        e = min(e, dur)
        if e - s < UM_MIN:
            continue
        out.append({"id": 0, "start": round(s, 2), "end": round(e, 2), "score": round(mean, 2),
                    "confidence": "low", "syllables": syllables(fr["em"], s, e), "over_music": True,
                    "under_music": True, "take": None})
    out.sort(key=lambda x: x["start"])
    for k, x in enumerate(out, 1):
        x["id"] = k
    sec = {"version": VERSION, "enabled": True, "has_audio": True, "stereo": fr["stereo"], "sections": out,
           "scores": {"times_step": STEP / FPS, "first": round(times[0], 2) if times else 0.5,
                      "values": [round(v, 2) for v in scores]}}
    assign_slots(sec, template)
    return sec


def summary_text(section):
    lines = [section["summary"]]
    for s in section["sections"]:
        bits = [f"VO{s['id']}: {s['start']:.2f}-{s['end']:.2f} s ({s['length']:.1f} s)"]
        if s.get("words_estimate"):
            bits.append(f"roughly {s['words_estimate']}+ words (undercounts over music)")
        if s.get("slots"):
            bits.append("slot" + ("s " if len(s["slots"]) > 1 else " ") + ", ".join(map(str, s["slots"])))
        if s.get("confidence") and not s.get("user_added"):
            bits.append(f"{s['confidence']} confidence")
        if s.get("take"):
            bits.append(f"take: {os.path.basename(s['take']['path'])}")
        lines.append("  " + " · ".join(bits))
    for m in section.get("slot_marks", []):
        lines.append(f"  slot {m['slot']}: {m['label']}")
    return "\n".join(lines)


# ---------------------------------------------------------------- your takes

TAKE_EXTS = media.AUDIO_EXTS + (".webm", ".ogg", ".opus", ".mp4", ".mov", ".m4v", ".flac")
FADE_IN, FADE_OUT = 0.02, 0.12
TAIL = 0.25               # a take may run this far past its section before it is cut


def take_info(path):
    """Length of a take and where the talking in it starts/ends (to skip the silence before you speak)."""
    if not os.path.isfile(path):
        raise VoiceoverError(f"no such file: {path}")
    res = subprocess.run([media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", path, "-vn", "-ac", "1",
                          "-ar", str(RATE), "-af", "highpass=f=120", "-f", "s16le", "-"], capture_output=True)
    if res.returncode != 0 or len(res.stdout) < 2 * RATE // 10:
        raise VoiceoverError(f"{os.path.basename(path)}: no readable audio in it")
    a = array("h")
    a.frombytes(res.stdout[: len(res.stdout) // 2 * 2])
    em = [_db(a[i:i + HOP]) for i in range(0, len(a) - HOP + 1, HOP)]
    dur = len(a) / RATE
    peak = _pct(em, 0.95)
    floor = _pct(em, 0.05)
    th = max(floor + 0.35 * (peak - floor), peak - 30)
    on = [i for i, v in enumerate(em) if v >= th]
    if not on or peak - floor < 6:
        return {"duration": round(dur, 2), "speech_start": 0.0, "speech_end": round(dur, 2), "silent": peak < 30}
    return {"duration": round(dur, 2), "speech_start": round(max(0, on[0] - 5) / FPS, 2),
            "speech_end": round(min(len(em), on[-1] + 8) / FPS, 2), "silent": False}


def _find(section, sid):
    for s in section["sections"]:
        if s["id"] == sid:
            return s
    raise VoiceoverError(f"no voiceover section VO{sid} (have: {', '.join('VO%d' % s['id'] for s in section['sections']) or 'none'})")


def set_take(section, sid, path, trim_in="auto", offset=0.0, gain_db=0.0):
    """Attach your take to a section. trim_in='auto' skips the silence before you start talking."""
    sec = _find(section, sid)
    if not path.lower().endswith(TAKE_EXTS):
        raise VoiceoverError(f"unsupported take type: {os.path.basename(path)}")
    info = take_info(path)
    if trim_in == "auto":
        trim_in = info["speech_start"]
    trim_in, offset, gain_db = float(trim_in), float(offset), float(gain_db)
    if not 0 <= trim_in < info["duration"]:
        raise VoiceoverError(f"trim-in {trim_in} s is outside the take (0-{info['duration']} s)")
    if not -2.0 <= offset <= sec["end"] - sec["start"]:
        raise VoiceoverError("offset must be between -2 s and the section length")
    if not -30 <= gain_db <= 20:
        raise VoiceoverError("gain must be between -30 and +20 dB")
    sec["take"] = {"path": os.path.abspath(path), "trim_in": round(trim_in, 3), "offset": round(offset, 3),
                   "gain_db": round(gain_db, 1), **info}
    return sec


def clear_take(section, sid):
    _find(section, sid)["take"] = None


def _check_times(start, end, duration):
    if not (0 <= start < end):
        raise VoiceoverError("a section needs 0 <= start < end")
    if duration is not None and end > duration + 1e-6:
        raise VoiceoverError(f"end {end} s is past the end of the reel ({duration} s)")
    if end - start < 0.2:
        raise VoiceoverError("a section must be at least 0.2 s long")


def edit(section, sid, start=None, end=None, duration=None):
    sec = _find(section, sid)
    s = sec["start"] if start is None else round(float(start), 2)
    e = sec["end"] if end is None else round(float(end), 2)
    _check_times(s, e, duration)
    sec["start"], sec["end"] = s, e
    sec.pop("syllables", None), sec.pop("words_estimate", None), sec.pop("pace", None)
    return sec


def add_section(section, start, end, duration=None):
    start, end = round(float(start), 2), round(float(end), 2)
    _check_times(start, end, duration)
    sid = max([s["id"] for s in section["sections"]] + [0]) + 1
    sec = {"id": sid, "start": start, "end": end, "user_added": True, "take": None}
    section["sections"].append(sec)
    section["sections"].sort(key=lambda s: s["start"])
    return sec


def remove_section(section, sid):
    section["sections"].remove(_find(section, sid))


def apply_page_sections(section, edits, duration, resolve_take):
    """The page's edits: [{id, start, end, removed, new, take: {name, trim_in, offset, gain_db} | null}]."""
    if not edits:
        return section
    if not isinstance(edits, list):
        raise VoiceoverError("voiceover sections must be a list")
    for e in edits:
        if not isinstance(e, dict):
            raise VoiceoverError("bad voiceover edit")
        if e.get("new"):
            sec = add_section(section, e.get("start"), e.get("end"), duration)
        else:
            sid = int(e.get("id"))
            if e.get("removed"):
                remove_section(section, sid)
                continue
            sec = edit(section, sid, e.get("start"), e.get("end"), duration) \
                if ("start" in e or "end" in e) else _find(section, sid)
        if "take" in e:
            tk = e["take"]
            if not tk:
                sec["take"] = None
            else:
                path = resolve_take(tk.get("name"))
                if not path:
                    raise VoiceoverError(f"VO{sec['id']}: take {tk.get('name')!r} not found")
                set_take(section, sec["id"], path, tk.get("trim_in", "auto"), tk.get("offset", 0.0),
                         tk.get("gain_db", 0.0))
    return section


def check(section):
    """Warnings: sections without a take, takes too long or much too short for their section."""
    out = []
    for s in section["sections"]:
        length = s["end"] - s["start"]
        tk = s.get("take")
        if not tk:
            out.append({"section": s["id"], "level": "info",
                        "message": f"VO{s['id']}: no take yet ({length:.1f} s to fill): left silent in the render"})
            continue
        talk = tk["speech_end"] - max(tk["trim_in"], tk["speech_start"])
        room = length - tk["offset"] + TAIL
        if tk.get("silent"):
            out.append({"section": s["id"], "level": "warn", "message": f"VO{s['id']}: the take sounds silent"})
        elif talk > room + 1e-6:
            out.append({"section": s["id"], "level": "warn",
                        "message": f"VO{s['id']}: your talking is {talk:.1f} s but the section is {length:.1f} s: "
                                   f"the last {talk - room:.1f} s gets cut (fades out)"})
        elif talk < 0.6 * length:
            out.append({"section": s["id"], "level": "info",
                        "message": f"VO{s['id']}: your talking is {talk:.1f} s, the original talks for {length:.1f} s"})
    return out


def mix_filter(section, video_duration, has_base_audio):
    """ffmpeg inputs + filter graph that lays the takes over the render's own audio."""
    inputs, chains, labels = [], [], ["[base]"]
    # always mix over a real base track (the render's own audio, or silence of the video's length):
    # delayed takes mixed on their own come out with broken timestamps in some ffmpeg builds
    chains.append(("[0:a]aresample=48000,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS" if has_base_audio
                   else "anullsrc=r=48000:cl=stereo") + f",apad,atrim=duration={video_duration:.3f}[base]")
    for s in section["sections"]:
        tk = s.get("take")
        if not tk:
            continue
        if not os.path.isfile(tk["path"]):
            raise VoiceoverError(f"VO{s['id']}: take {tk['path']} is missing")
        k = len(inputs) + 1
        inputs.append(tk["path"])
        at = max(0.0, s["start"] + tk["offset"])
        skip = tk["trim_in"] + max(0.0, -(s["start"] + tk["offset"]))
        length = max(0.05, min(s["end"] + TAIL, video_duration) - at)
        fo = min(FADE_OUT, length / 2)
        chains.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,"
                      f"atrim=start={skip:.3f}:duration={length:.3f},asetpts=PTS-STARTPTS,"
                      f"afade=t=in:d={FADE_IN},afade=t=out:st={length - fo:.3f}:d={fo:.3f},"
                      f"volume={tk['gain_db']}dB,adelay={int(round(at * 1000))}:all=1[v{k}]")
        labels.append(f"[v{k}]")
    if not inputs:
        return [], None
    graph = ";".join(chains + [f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=first,"
                               f"asetpts=N/SR/TB[aout]"])
    return inputs, graph


def overlay(src, out, section):
    """Mix the takes into a rendered MP4 (video stream copied). Returns how many takes went in."""
    info = media.probe(src)
    inputs, graph = mix_filter(section, info["duration"], info.get("has_audio"))
    if not inputs:
        return 0
    part = out + ".vo.mp4"
    cmd = [media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", src]
    for p in inputs:
        cmd += ["-i", p]
    cmd += ["-filter_complex", graph, "-map", "0:v", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac",
            "-b:a", "192k", "-movflags", "+faststart", part]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        if os.path.exists(part):
            os.remove(part)
        raise RuntimeError(f"ffmpeg voiceover pass failed: {res.stderr.strip()[-2000:]}")
    os.replace(part, out)
    return len(inputs)
