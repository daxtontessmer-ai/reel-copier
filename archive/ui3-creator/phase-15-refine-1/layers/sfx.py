"""Layer 8: sound effect markers (stdlib + ffmpeg).

Finds where sound effects hit in a reference reel (whooshes, booms, clicks, risers), says which
type each one is, and fills each one with a sound from the built-in CC0 library
(layers/sfx_library.py). Your render gets the library sounds mixed in at the same moments.

There is no audio model (no AI, no source separation). ffmpeg decodes the audio at 24 kHz into five
bands (sub < 150 Hz, low 150-500, mid 500-2k, high 2k-6k, air > 6k) plus the full signal, and the
loudness of each band is measured every 10 ms. Then:

1. **Bed**: per band, the rolling median level over +-1.5 s. A sound effect is something laid
   *on top* of the music bed, so everything below is measured as excess over the bed.
2. **Candidates**: stretches where the total power jumps at least ON dB above the bed's total
   (they extend while it stays OFF dB above it).
3. **Shape** of each candidate: duration, attack (onset to peak), decay, where its extra energy
   sits (band shares), how steadily it rises, and how *noisy* it is: the excess spectrum (a small
   FFT of the event minus the 0.4 s before it) is tonal when its energy sits in sharp harmonic
   peaks (a strummed chord, a sung note) and noise-like when it is spread out (a whoosh).
4. **Type** (rules, in order):
     riser   climbs steadily (100 ms average) for >= 0.5 s by >= 6 dB to >= 8 dB over the bed, then
             stops hard (an 8 dB cliff within 30 ms, soon after the peak); the cliff is its end
     boom    mostly sub/low energy (>= 35 % below 150 Hz), sharp attack (within 3 dB of its sub peak in <= 60 ms), rings >= 0.2 s, sub >= 12 dB over the bed
     click   a core <= 60 ms, sharp attack, >= 8 dB over the bed, across mid/high/air (or >= 12 dB in high and air)
     whoosh  0.15-1.6 s, a swell (attack >= 50 ms), mostly mid/high/air, noise-like
   anything else (a strum, a word, a drum fill) is not a sound effect.
5. **Music filter**: a hit with 3+ look-alikes (same type, same band balance, similar length) is
   the song's own drum pattern, not a sound effect. A rise that does not come back down (the level
   0.2-0.6 s later is > 6 dB over the level before and within 6 dB of the peak: the song getting
   louder or starting) is a level change, not a hit.

    analyze(video, template) -> the `sfx` section of the template JSON
"""

import cmath
import math
import os
import subprocess
from array import array

from layers import media
from layers import sfx_library as lib

VERSION = 2                  # 2: speech filter inside Layer 6's voice regions (phase 15)
# phase 15: while someone talks, plosives ("p", "t", "k") look like clicks and fricatives ("s", "sh")
# like whooshes. Inside a voice region a click/whoosh is kept only when it sits on a cut (where editors
# put sound effects) and is confident, or when it is much louder than anything speech does.
VOICE_CUT_TOL = 0.15         # s from a cut
VOICE_MIN_CONF = 0.7
VOICE_LOUD_DB = 18.0         # dB over the bed that no plosive reaches
RATE = 24000
HOP = 240                    # 10 ms frames
FPS = RATE // HOP
BANDS = (("sub", "lowpass=f=150,lowpass=f=150"),
         ("low", "highpass=f=150,lowpass=f=500"),
         ("mid", "highpass=f=500,highpass=f=500,lowpass=f=2000"),
         ("high", "highpass=f=2000,lowpass=f=6000"),
         ("air", "highpass=f=6000,highpass=f=6000"))
NB = len(BANDS)
GROUPS = {"lo": (0, 1), "hi": (2, 3, 4)}   # booms live in "lo"; whooshes, clicks, risers in "hi"
BED_WIN = 150                # frames each side (1.5 s) for the rolling median
BED_STEP = 5                 # the median is evaluated every 50 ms and held
ON, OFF = 5.0, 2.0           # dB of total power over the bed that starts / continues a candidate
SPLIT_DB = 8.0               # dB rise within 30 ms that starts a new candidate inside one
MERGE = 6                    # frames: gaps shorter than this stay inside one candidate
MAX_LEN = 6.0                # s
REPEAT = 3                   # look-alikes that make a hit part of the music
STEP_MAX = 6.0               # dB the level after a candidate may sit above the level before it
RISER_FALL = 0.5             # s: a riser stops hard (an 8 dB cliff this soon after its peak), a whoosh fades
CLICK_DB = 8.0               # a click must stand this far over the bed, across mid, high and air
TONAL = 0.45                 # excess-spectrum peak share above which a sound is tonal
NFFT = 1024
TYPES = ("whoosh", "boom", "click", "riser")
ANCHOR = {"whoosh": "peak", "boom": "start", "click": "start", "riser": "end"}
ICON = {"whoosh": "〰", "boom": "💥", "click": "•", "riser": "↗"}


class SfxError(ValueError):
    """Bad edit (the server answers 400)."""


# ---------------------------------------------------------------- decoding

def decode(path):
    """(bands: NB int16 arrays, full: int16 array) at 24 kHz mono, or None when there is no audio."""
    n = NB + 1
    split = "".join(f"[i{k}]" for k in range(n))
    graph = (f"[0:a:0]aresample={RATE},aformat=channel_layouts=mono,asplit={n}{split};"
             + ";".join(f"[i{k}]{f}[o{k}]" for k, (_, f) in enumerate(BANDS))
             + f";[i{NB}]anull[o{NB}];" + "".join(f"[o{k}]" for k in range(n)) + f"amerge=inputs={n}[out]")
    res = subprocess.run([media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", path, "-vn",
                          "-filter_complex", graph, "-map", "[out]", "-f", "s16le", "-acodec", "pcm_s16le", "-"],
                         capture_output=True)
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", "replace")
        if "matches no streams" in err or "does not contain any stream" in err or "Stream specifier" in err:
            return None
        raise RuntimeError(f"ffmpeg audio decode failed: {err.strip()[-500:]}")
    a = array("h")
    a.frombytes(res.stdout[: len(res.stdout) // (2 * n) * (2 * n)])
    return [a[k::n] for k in range(NB)], a[NB::n]


def band_levels(bands):
    """Per band, the level (dB) of every 10 ms frame."""
    out = []
    for ch in bands:
        m = len(ch) // HOP
        lv = []
        for i in range(m):
            w = ch[i * HOP:(i + 1) * HOP]
            lv.append(10 * math.log10(sum(x * x for x in w) / HOP + 1.0))
        out.append(lv)
    return out


def bed_levels(levels):
    """Rolling median (+-BED_WIN frames) of each band's level."""
    out = []
    for lv in levels:
        m = len(lv)
        held = []
        for c in range(0, m, BED_STEP):
            s = sorted(lv[max(0, c - BED_WIN):c + BED_WIN + 1])
            held.append(s[len(s) // 2])
        out.append([held[i // BED_STEP] for i in range(m)])
    return out


def _p(db):
    return 10 ** (db / 10)


def jump_curve(levels, beds, group=None):
    """Per frame: dB of the total power of a band group over the bed's total for that group."""
    ks = GROUPS[group] if group else range(NB)
    m = len(levels[0]) if levels else 0
    return [10 * math.log10(sum(_p(levels[k][i]) for k in ks) / sum(_p(beds[k][i]) for k in ks))
            for i in range(m)]


# ---------------------------------------------------------------- candidates and their shape

def candidates(jump):
    """[(start, end)) frame ranges where the jump clears ON, extended while it stays over OFF."""
    m = len(jump)
    sm = [sum(jump[max(0, i - 1):i + 2]) / len(jump[max(0, i - 1):i + 2]) for i in range(m)]
    act = [sm[i] >= OFF or jump[i] >= ON for i in range(m)]   # (a 10 ms click survives the smoothing)
    runs, i = [], 0
    while i < m:
        if not act[i]:
            i += 1
            continue
        j = i
        while j < m and act[j]:
            j += 1
        if max(jump[i:j]) >= ON:
            runs.append([i, j])
        i = j
    merged = []
    for r in runs:
        if merged and r[0] - merged[-1][1] < MERGE:
            merged[-1][1] = r[1]
        else:
            merged.append(r)
    out = []
    for s, e in merged:
        out += split(jump, s, e)
    return [(s, min(e, s + int(MAX_LEN * FPS))) for s, e in out if e - s >= 2 or max(jump[s:e]) >= CLICK_DB]


def split(jump, s, e):
    """Split [s, e) where a sharp new onset lands on a flat or decaying stretch (a click on a strum's tail)."""
    out, a = [], s
    i = s + 4
    while i < e:
        prev = jump[i - 4:i - 1]
        if jump[i] - min(jump[i - 3:i]) >= SPLIT_DB and jump[i] >= ON and prev[0] >= prev[-1] - 1.0:
            out.append((a, i))
            a = i
            i += 4
            continue
        i += 1
    out.append((a, e))
    return out


def _fft(x):
    """Iterative radix-2 FFT of a real list (length a power of two) -> complex list."""
    n = len(x)
    a = [complex(v) for v in x]
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j |= bit
        if i < j:
            a[i], a[j] = a[j], a[i]
    size = 2
    while size <= n:
        w = cmath.exp(-2j * math.pi / size)
        half = size // 2
        tw = [w ** k for k in range(half)]
        for st in range(0, n, size):
            for k in range(half):
                u, v = a[st + k], a[st + k + half] * tw[k]
                a[st + k], a[st + k + half] = u + v, u - v
        size *= 2
    return a


_HANN = [0.5 - 0.5 * math.cos(2 * math.pi * i / NFFT) for i in range(NFFT)]


def _spectrum(full, t0, t1, max_frames=8):
    """Average power spectrum of full[t0:t1] (samples), up to max_frames Hann frames."""
    span = t1 - t0
    if span < NFFT or t0 < 0:
        return None
    k = min(max_frames, 1 + (span - NFFT) // (NFFT // 2))
    starts = [t0 + round(i * (span - NFFT) / max(1, k - 1)) for i in range(k)]
    acc = [0.0] * (NFFT // 2)
    for s in starts:
        sp = _fft([full[s + i] * _HANN[i] for i in range(NFFT)])
        for b in range(NFFT // 2):
            acc[b] += abs(sp[b]) ** 2
    return [v / k for v in acc]


def tonality(full, start, end, peak):
    """(tonality 0-1, centroid Hz) of what the event adds above 500 Hz, or (None, None)."""
    a = max(start * HOP, peak * HOP - NFFT * 2)
    b = min(len(full), max(end * HOP, a + NFFT), a + NFFT * 5)
    ev = _spectrum(full, a, b)
    pre = _spectrum(full, start * HOP - int(0.4 * RATE), start * HOP - int(0.05 * RATE), 6)
    if ev is None:
        return None, None
    lo, hi = int(500 * NFFT / RATE), int(10000 * NFFT / RATE)
    ex = [max(0.0, ev[i] - (pre[i] if pre else 0.0)) for i in range(NFFT // 2)]
    tot = sum(ex[lo:hi])
    if tot <= 0:
        return None, None
    peaky = 0.0
    for i in range(lo, hi):
        nb = sorted(ex[max(lo, i - 8):i + 9])
        if ex[i] > 6.0 * nb[len(nb) // 2] and ex[i] >= max(ex[i - 1], ex[i + 1]):
            peaky += ex[i] + ex[i - 1] + ex[i + 1]
    cen = sum(ex[i] * i for i in range(lo, hi)) / tot * RATE / NFFT
    return min(1.0, peaky / tot), cen


def _corr(ys):
    n = len(ys)
    if n < 3:
        return 0.0
    mx, my = (n - 1) / 2, sum(ys) / n
    sxy = sum((i - mx) * (y - my) for i, y in enumerate(ys))
    sxx = sum((i - mx) ** 2 for i in range(n))
    syy = sum((y - my) ** 2 for y in ys)
    return sxy / math.sqrt(sxx * syy) if syy > 0 else 0.0


def shape(levels, beds, jump, full, s, e, group):
    """Features of one candidate [s, e) frames found on `group`'s jump curve."""
    seg = jump[s:e]
    p = s + max(range(len(seg)), key=seg.__getitem__)
    ex = [sum(max(0.0, _p(levels[k][i]) - _p(beds[k][i])) for i in range(s, e)) for k in range(NB)]
    tot = sum(ex) or 1.0
    gks = GROUPS[group]
    gtot = sum(ex[k] for k in gks) or 1.0
    # the climb, on a 100 ms moving average: how straight (correlation with time) and how far
    sm = [sum(jump[max(0, i - 5):i + 5]) / len(jump[max(0, i - 5):i + 5]) for i in range(s, p + 1)]
    sub_x = [levels[0][i] - beds[0][i] for i in range(len(jump))]
    sp = max(range(s, e), key=sub_x.__getitem__)
    ring = sp
    while ring < len(jump) - 1 and sub_x[ring + 1] >= 6.0 and ring - sp < MAX_LEN * FPS:
        ring += 1
    wide = max(sum(1 for k in gks if levels[k][i] - beds[k][i] >= 6.0) for i in range(s, e))
    # the core: frames around the peak within 10 dB of it (a click's tail is the music, not the click)
    a, b = p, p
    while a > s and jump[a - 1] >= jump[p] - 10:
        a -= 1
    while b < e - 1 and jump[b + 1] >= jump[p] - 10:
        b += 1
    # the climb and the cliff are measured on the group's own level (the bed rises under a long riser):
    # walk back from the loudest 100 ms while the level keeps falling, and look for the first drop of
    # >= 8 dB within 30 ms from within 3 dB of that level (a riser stops hard, a whoosh fades first)
    glv = [10 * math.log10(sum(_p(levels[k][i]) for k in gks)) for i in range(len(jump))]
    avg = [sum(glv[max(0, i - 5):i + 5]) / len(glv[max(0, i - 5):i + 5]) for i in range(len(glv))]
    lp = max(range(s, e), key=avg.__getitem__)
    c0 = lp
    while c0 > 0 and avg[c0 - 1] <= avg[c0] + 0.3 and lp - c0 < MAX_LEN * FPS \
            and glv[c0] >= 10 * math.log10(sum(_p(beds[k][c0]) for k in gks)) + 1.0:
        c0 -= 1
    top = max(glv[s:e])
    cliff = next((i for i in range(lp + 1, min(len(glv), e + 4))
                  if max(glv[max(0, i - 3):i]) >= top - 3.0 and glv[i] <= max(glv[max(0, i - 3):i]) - 8.0), None)
    px = {BANDS[k][0]: max(levels[k][i] - beds[k][i] for i in range(a, b + 1)) for k in range(NB)}

    def total(a, b):
        a, b = max(0, a), min(len(jump), b)
        if b <= a:
            return None
        return 10 * math.log10(sum(sum(_p(levels[k][i]) for k in gks) for i in range(a, b)) / (b - a))

    before, after = total(s - 50, s - 5), total(e + 20, e + 60)
    tone, cen = tonality(full, s, e, p) if group == "hi" else (None, None)
    return {"group": group, "start": s, "end": e, "peak": p, "dur": (e - s) / FPS, "attack": (p - s) / FPS,
            "decay": (e - p) / FPS, "jump": jump[p], "shares": [v / tot for v in ex],
            "gshares": [ex[k] / gtot for k in gks], "trend": _corr(sm), "rise": max(sm) - min(sm) if sm else 0.0,
            "sub_x": sub_x[sp], "sub_ring": (ring - sp) / FPS, "sub_attack": (next(i for i in range(s, sp + 1) if sub_x[i] >= sub_x[sp] - 3.0) - s) / FPS, "wide": wide, "core": (b - a + 1) / FPS,
            "peak_x": px, "climb_start": c0, "climb": (lp - c0) / FPS, "climb_rise": avg[lp] - avg[c0],
            "climb_trend": _corr(avg[c0:lp + 1]),
            "cliff": cliff, "fall": None if cliff is None else (cliff - lp) / FPS,
            "step": (after - before) if before is not None and after is not None else 0.0,
            "after_vs_peak": (after - glv[p]) if after is not None else -99.0,
            "tonal": tone, "centroid": cen}


def classify(f):
    """(type, None) or (None, reason) for one candidate's features."""
    if f["group"] == "hi" and f["climb"] >= 0.5 and f["climb_rise"] >= 6.0 and f["climb_trend"] >= 0.75 \
            and f["fall"] is not None and f["fall"] <= max(RISER_FALL, 0.3 * f["climb"]) and f["jump"] >= ON + 3:
        return "riser", None
    if f["step"] > STEP_MAX and f["after_vs_peak"] >= -STEP_MAX:
        return None, f"level change: the sound stays {f['step']:.0f} dB louder afterwards (the music starts or builds)"
    if f["group"] == "lo":
        sub_share = f["gshares"][0]
        if sub_share < 0.5:
            return None, "low note, not a boom (its energy sits at 150-500 Hz, a boom's below 150 Hz)"
        if f["sub_attack"] <= 0.06 and f["sub_ring"] >= 0.25 and f["sub_x"] >= 12.0:   # (attack of the sub band itself)
            return "boom", None
        if f["sub_ring"] < 0.25:
            return None, f"low thump that rings only {f['sub_ring']:.2f} s (a kick drum; a boom rings >= 0.25 s)"
        return None, (f"low sound that isn't boom-shaped (reaches its peak in {f['sub_attack']:.2f} s, "
                      f"{f['sub_x']:.0f} dB over the bed; a boom hits within 0.06 s and >= 12 dB)")
    tonal = f["tonal"] is not None and f["tonal"] >= TONAL
    if f["core"] <= 0.06 and f["attack"] <= 0.03:
        px = f["peak_x"]
        if f["jump"] >= CLICK_DB and (f["wide"] >= 3 or min(px["high"], px["air"]) >= 12.0):
            return "click", None
        return None, "short tick that is too narrow or too soft for a click (a shaker, hi-hat or pick attack)"
    if 0.15 <= f["dur"] <= 1.6 and f["attack"] >= 0.05:
        if tonal:
            return None, f"tonal (a note or strum, {f['tonal']:.2f} of its energy in harmonic peaks)"
        return "whoosh", None
    return None, "no sound-effect shape (attack, length and spectrum match none of the types)"


def _similar(a, b):
    dot = sum(x * y for x, y in zip(a["gshares"], b["gshares"]))
    na = math.sqrt(sum(x * x for x in a["gshares"])) * math.sqrt(sum(x * x for x in b["gshares"]))
    ratio = max(a["dur"], b["dur"]) / max(0.01, min(a["dur"], b["dur"]))
    return a["group"] == b["group"] and dot / max(1e-9, na) >= 0.95 and ratio <= 1.6


def regular(times):
    """True when onsets sit on one grid (every gap ~ a whole multiple of the smallest): a rhythm."""
    ts = sorted(times)
    gaps = [b - a for a, b in zip(ts, ts[1:]) if b - a >= 0.1]
    if len(gaps) < 2:
        return False
    g0 = min(gaps)
    return sum(1 for g in gaps if abs(g / g0 - round(g / g0)) <= 0.08) >= 0.75 * len(gaps)


def confidence(f, kind, cut_dist):
    """0-1: how far past its thresholds a hit is, plus a little for landing on a cut."""
    c = 0.35 + min(0.3, (f["jump"] - ON) / 20)
    if kind == "boom":
        c += min(0.2, (f["sub_x"] - 12) / 40)
    elif kind == "whoosh":
        c += 0.2 * (1 - min(1.0, (f["tonal"] or 0) / TONAL))
    elif kind == "riser":
        c += min(0.2, (f["rise"] - 6) / 40)
    else:
        c += min(0.2, 0.1 * (f["wide"] - 1))
    if cut_dist is not None and cut_dist <= 0.15:
        c += 0.15
    return round(max(0.05, min(1.0, c)), 2)


# ---------------------------------------------------------------- template glue

def _slots(template):
    return (template or {}).get("template", {}).get("slots") or []


def _cuts(template):
    sl = _slots(template)
    return [s["start"] for s in sl[1:]]


def slot_at(template, t):
    for s in _slots(template):
        if s["start"] <= t < s["end"]:
            return s["index"]
    sl = _slots(template)
    return sl[-1]["index"] if sl and t >= sl[-1]["start"] else None


def anchor_time(hit):
    return hit[ANCHOR[hit["type"]]]


def assign_slots(section, template):
    """Slot, nearest cut and the chosen library sound of every hit (after edits)."""
    cuts = _cuts(template)
    for h in section["hits"]:
        h["anchor"] = ANCHOR[h["type"]]
        t = anchor_time(h)
        near = min(cuts, key=lambda x: abs(x - t)) if cuts else None
        if near is not None and abs(near - t) <= 0.035:   # within a frame of a cut: it lands on the cut
            t = near
        h["slot"] = slot_at(template, t - (0.002 if h["type"] == "riser" else 0.0))  # a riser leads INTO its cut
        if cuts:
            c = min(cuts, key=lambda x: abs(x - anchor_time(h)))
            h["nearest_cut"], h["cut_offset"] = round(c, 3), round(anchor_time(h) - c, 3)
            h["on_cut"] = abs(h["cut_offset"]) <= 0.15
        else:
            h["nearest_cut"] = h["cut_offset"] = None
            h["on_cut"] = False
        if not h.get("sound") or h["sound"].get("auto", True):
            h["sound"] = dict(lib.match(h), auto=True, gain_db=(h.get("sound") or {}).get("gain_db", 0.0))
    section["hits"].sort(key=lambda h: h["start"])
    section["counts"] = {k: sum(1 for h in section["hits"] if h["type"] == k) for k in TYPES}
    section["summary"] = summary_line(section)
    return section


def summary_line(section):
    hits = section["hits"]
    if section.get("has_audio") is False:
        return "no audio track"
    if not hits:
        return "no sound effects found"
    parts = [f"{n} {k}{'es' if k == 'whoosh' and n > 1 else ('s' if n > 1 else '')}"
             for k, n in section["counts"].items() if n]
    return f"{len(hits)} sound effect{'s' if len(hits) != 1 else ''}: " + ", ".join(parts)


def detect(path, template=None):
    """(hits, rejected, info) from a video/audio file."""
    dec = decode(path)
    if dec is None:
        return None, [], {}
    bands, full = dec
    levels = band_levels(bands)
    if not levels or len(levels[0]) < 20:
        return [], [], {"frames": len(levels[0]) if levels else 0}
    beds = bed_levels(levels)
    feats, jumps = [], {}
    for g in GROUPS:
        jumps[g] = jump_curve(levels, beds, g)
        feats += [shape(levels, beds, jumps[g], full, s, e, g) for s, e in candidates(jumps[g])]
    kinds = [list(classify(f)) for f in feats]
    booms = [f["start"] for f, (k, _) in zip(feats, kinds) if k == "boom"]   # (before the music filter)
    for f, kw in zip(feats, kinds):
        if kw[0] in ("boom", "click"):
            twins = [g for g in feats if g is not f and _similar(f, g)]
            if len(twins) >= REPEAT and regular([f["start"]] + [g["start"] for g in twins]):
                kw[:] = [None, f"music pattern: {len(twins)} look-alikes on a regular rhythm (a drum in the song)"]
    # a boom's own click attack (and its overtones up the spectrum) is part of the boom
    for f, kw in zip(feats, kinds):
        if f["group"] == "hi" and kw[0] in ("click", "whoosh") and any(abs(f["start"] - b) <= 4 for b in booms):
            kw[:] = [None, "the attack of a boom"]
    cuts = _cuts(template)
    hits, rejected = [], []
    for f, (kind, why) in zip(feats, kinds):
        start, peak, end = f["start"] / FPS, f["peak"] / FPS, f["end"] / FPS
        if kind == "riser":
            start = min(start, f["climb_start"] / FPS)   # the quiet start of the climb sits under the music
            end = f["cliff"] / FPS
        elif kind == "click":
            end = min(end, start + f["core"] + 0.01)
        if not kind:
            rejected.append({"start": round(start, 2), "end": round(end, 2), "jump_db": round(f["jump"], 1),
                             "reason": why})
            continue
        anchor = {"start": start, "peak": peak, "end": end}[ANCHOR[kind]]
        cd = min((abs(c - anchor) for c in cuts), default=None)
        hits.append({"type": kind, "start": round(start, 3), "peak": round(peak, 3), "end": round(end, 3),
                     "length": round(end - start, 3), "confidence": confidence(f, kind, cd),
                     "level_db": round(f["jump"], 1),
                     "bands": {BANDS[k][0]: round(f["shares"][k], 2) for k in range(NB)},
                     "tonal": None if f["tonal"] is None else round(f["tonal"], 2),
                     "brightness_hz": None if f["centroid"] is None else round(f["centroid"]),
                     "source": "detected"})
    # the same effect seen twice (e.g. a riser on both curves): keep the more confident one
    hits.sort(key=lambda h: -h["confidence"])
    kept = []
    for h in hits:
        if not any(k["type"] == h["type"] and h["start"] < k["end"] and k["start"] < h["end"] for k in kept):
            kept.append(h)
    kept.sort(key=lambda h: h["start"])
    rejected.sort(key=lambda r: r["start"])
    return kept, rejected, {"frames": len(levels[0]), "candidates": len(feats)}


def voice_regions(video, template):
    """Layer 6's talking sections [(start, end)] (from the template, else measured here)."""
    vo = (template or {}).get("voiceover") if isinstance(template, dict) else None
    if vo is None:
        try:
            from layers import voiceover
            vo = voiceover.analyze(video, template)
        except Exception:   # no voice info: no speech filter
            return []
    return [(float(x["start"]), float(x["end"])) for x in (vo or {}).get("sections", [])]


def speech_filter(hits, rejected, voice, cuts):
    """Move clicks/whooshes that are probably speech into `rejected`. Returns the kept hits."""
    kept = []
    for h in hits:
        anchor = {"start": h["start"], "peak": h["peak"], "end": h["end"]}[ANCHOR[h["type"]]]
        talking = any(a - 0.05 <= anchor <= b + 0.05 for a, b in voice)
        if talking and h["type"] in ("click", "whoosh") and h.get("source") == "detected":
            cd = min((abs(c - anchor) for c in cuts), default=None)
            on_cut = cd is not None and cd <= VOICE_CUT_TOL and h["confidence"] >= VOICE_MIN_CONF
            if not on_cut and h["level_db"] < VOICE_LOUD_DB:
                rejected.append({"start": round(h["start"], 2), "end": round(h["end"], 2),
                                 "jump_db": h["level_db"],
                                 "reason": f"speech: a {h['type']} while someone talks, not on a cut "
                                           f"(plosive/fricative)"})
                continue
        kept.append(h)
    rejected.sort(key=lambda r: r["start"])
    return kept


def analyze(video, template=None):
    """The `sfx` section of the template JSON for a reference reel."""
    hits, rejected, info = detect(video, template)
    voice = voice_regions(video, template) if hits else []
    if hits:
        hits = speech_filter(hits, rejected, voice, _cuts(template))
    sec = {"version": VERSION, "enabled": True, "has_audio": hits is not None,
           "library": lib.describe(), "candidates": info.get("candidates", 0),
           "hits": [], "rejected": rejected[:60],
           "method": "band excess over the music bed + shape rules (no audio model)",
           "speech_filtered": sum(1 for r in rejected if r["reason"].startswith("speech:")),
           "voice_regions": [[round(a, 2), round(b, 2)] for a, b in voice]}
    for i, h in enumerate(hits or [], 1):
        h["id"] = i
        sec["hits"].append(h)
    return assign_slots(sec, template)


def summary_text(section):
    lines = [f"sound effects: {section['summary']}"
             + (f" ({section.get('candidates', 0)} candidates checked)" if section.get("has_audio") else "")]
    for h in section["hits"]:
        snd = h.get("sound") or {}
        where = f"slot {h['slot']}" if h.get("slot") else "outside the slots"
        cut = f", {'on' if h.get('on_cut') else 'near'} the cut at {h['nearest_cut']:.2f} s" if h.get("nearest_cut") is not None \
            and abs(h["cut_offset"]) <= 0.5 else ""
        lines.append(f"  FX{h['id']} {ICON[h['type']]} {h['type']:<6} {h['start']:6.2f}-{h['end']:.2f} s "
                     f"(hits at {anchor_time(h):.2f} s, {where}{cut}) "
                     + ("added by you" if h.get("confidence") is None else f"confidence {h['confidence']:.2f}")
                     + f" -> {snd.get('name', '?')}{' (your file)' if snd.get('custom') else ''}"
                     + ("" if not snd.get("gain_db") else " %+.1f dB" % snd["gain_db"]))
    return "\n".join(lines)


# ---------------------------------------------------------------- edits (CLI and page)

def _find(section, hid):
    for h in section["hits"]:
        if h["id"] == hid:
            return h
    raise SfxError(f"no sound effect FX{hid} (have: {', '.join('FX%d' % h['id'] for h in section['hits']) or 'none'})")


def _check_type(kind):
    if kind not in TYPES:
        raise SfxError(f"type must be one of {', '.join(TYPES)}")


def _check_time(t, duration):
    if not isinstance(t, (int, float)) or math.isnan(t) or t < 0 or (duration and t > duration):
        raise SfxError(f"time {t} is outside the reel" + (f" (0-{duration:.2f} s)" if duration else ""))


def move(hit, at):
    """Move a hit so its anchor (start/peak/end) lands at `at`, keeping its shape."""
    d = at - anchor_time(hit)
    for k in ("start", "peak", "end"):
        hit[k] = round(max(0.0, hit[k] + d), 3)


def edit(section, hid, *, kind=None, at=None, sound=None, file=None, gain_db=None, duration=None, library=None):
    h = _find(section, hid)
    if kind is not None:
        _check_type(kind)
        if kind != h["type"]:
            h["type"] = kind
            if (h.get("sound") or {}).get("custom") is None:
                h["sound"] = None     # re-matched from the library for the new type
    if at is not None:
        _check_time(at, duration)
        move(h, at)
    if gain_db is not None:
        if not -30 <= gain_db <= 12:
            raise SfxError("gain must be between -30 and +12 dB")
        h["sound"] = dict(h.get("sound") or {}, gain_db=float(gain_db))
    if sound is not None or file is not None:
        g = (h.get("sound") or {}).get("gain_db", 0.0)
        if file is not None:
            if not os.path.isfile(file):
                raise SfxError(f"no such sound file: {file}")
            h["sound"] = lib.custom_entry(file, h["type"])
        else:
            h["sound"] = lib.entry(sound, library)
            if h["sound"]["type"] != h["type"]:
                h["sound"]["note"] = f"a {h['sound']['type']} sound on a {h['type']} hit"
        h["sound"].update(auto=False, gain_db=g)
    return h


def add_hit(section, kind, at, duration=None):
    _check_type(kind)
    _check_time(at, duration)
    length = lib.default_length(kind)
    h = {"id": max([0] + [x["id"] for x in section["hits"]]) + 1, "type": kind, "start": 0.0, "peak": 0.0, "end": 0.0,
         "length": length, "confidence": None, "source": "added by you", "sound": None}
    h["end"], h["peak"] = length, {"whoosh": length / 2, "riser": length}.get(kind, 0.0)
    move(h, at)
    h["length"] = round(h["end"] - h["start"], 3)
    section["hits"].append(h)
    return h


def remove_hit(section, hid):
    section["hits"].remove(_find(section, hid))


def apply_page_hits(section, edits, duration, resolve_sound=None):
    """The page's edits: [{id, removed} | {id, type, at, sound, gain_db} | {new, type, at, sound, gain_db}]."""
    for e in edits or []:
        if not isinstance(e, dict):
            raise SfxError("bad sound effect edit")
        if e.get("new"):
            h = add_hit(section, e.get("type"), float(e.get("at")), duration)
        elif e.get("removed"):
            remove_hit(section, int(e["id"]))
            continue
        else:
            h = _find(section, int(e["id"]))
            if e.get("type") is not None and e["type"] != h["type"]:
                edit(section, h["id"], kind=e["type"])
            if e.get("at") is not None:
                edit(section, h["id"], at=float(e["at"]), duration=duration)
        if e.get("sound"):
            edit(section, h["id"], sound=e["sound"])
        if e.get("file") and resolve_sound:
            path = resolve_sound(e["file"])
            if not path:
                raise SfxError("your sound file was not found")
            edit(section, h["id"], file=path)
        if e.get("gain_db") is not None:
            edit(section, h["id"], gain_db=float(e["gain_db"]))
    return section


# ---------------------------------------------------------------- render

def placements(section, video_duration, limit=None):
    """Where each hit's sound goes: [{hit, path, at (s), skip (s), length (s), gain_db}]."""
    out = []
    limit = video_duration if limit is None else min(limit, video_duration)
    for h in section["hits"]:
        snd = h.get("sound") or {}
        path = snd.get("path")
        if not path:
            continue
        if not os.path.isfile(path):
            raise SfxError(f"FX{h['id']}: sound {path} is missing")
        at = anchor_time(h) - float(snd.get("anchor", 0.0))      # file time 0 lands here
        skip = max(0.0, -at)
        if h["type"] == "riser":
            skip = max(skip, h["start"] - at)                     # never start before the hit's climb does
        at += skip
        length = min(float(snd.get("duration", 1.0)) - skip, video_duration - at)
        if at >= limit or length <= 0.02:
            continue
        out.append({"hit": h["id"], "path": path, "at": round(at, 4), "skip": round(skip, 4),
                    "length": round(length, 4), "gain_db": float(snd.get("gain_db", 0.0))})
    return out


def mix_filter(places, video_duration, has_base_audio):
    """ffmpeg inputs + filter graph that lays the sounds over the render's own audio."""
    if not places:
        return [], None
    chains = [("[0:a]aresample=48000,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS" if has_base_audio
               else "anullsrc=r=48000:cl=stereo") + f",apad,atrim=duration={video_duration:.3f}[base]"]
    labels = ["[base]"]
    for k, p in enumerate(places, 1):
        fade = f",afade=t=in:d=0.15" if p["skip"] > 0 else ""
        chains.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,"
                      f"atrim=start={p['skip']:.4f}:duration={p['length']:.4f},asetpts=PTS-STARTPTS{fade},"
                      f"volume={p['gain_db']}dB,adelay={int(round(p['at'] * 1000))}:all=1[s{k}]")
        labels.append(f"[s{k}]")
    graph = ";".join(chains + [f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=first,"
                               f"alimiter=limit=0.95:level=disabled,asetpts=N/SR/TB[aout]"])
    return [p["path"] for p in places], graph


def overlay(src, out, section, limit=None):
    """Mix the hits' sounds into a rendered MP4 (video stream copied). Returns the placements."""
    info = media.probe(src)
    places = placements(section, info["duration"], limit)
    inputs, graph = mix_filter(places, info["duration"], info.get("has_audio"))
    if not inputs:
        return []
    part = out + ".sfx.mp4"
    cmd = [media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", src]
    for p in inputs:
        cmd += ["-i", p]
    cmd += ["-filter_complex", graph, "-map", "0:v", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac",
            "-b:a", "192k", "-movflags", "+faststart", part]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        if os.path.exists(part):
            os.remove(part)
        raise RuntimeError(f"ffmpeg sound-effect pass failed: {res.stderr.strip()[-2000:]}")
    os.replace(part, out)
    return places


def check(section):
    """Warnings for the page/CLI."""
    out = []
    for h in section["hits"]:
        snd = h.get("sound") or {}
        if not snd.get("path"):
            out.append({"level": "warn", "message": f"FX{h['id']}: no sound chosen, it stays silent"})
        elif snd.get("note"):
            out.append({"level": "info", "message": f"FX{h['id']}: {snd['note']}"})
        if h.get("confidence") is not None and h["confidence"] < 0.5:
            out.append({"level": "info", "message": f"FX{h['id']} ({h['type']} at {anchor_time(h):.2f} s) is a weak "
                                                    f"match: listen to the original there and remove it if it's music"})
    return out
