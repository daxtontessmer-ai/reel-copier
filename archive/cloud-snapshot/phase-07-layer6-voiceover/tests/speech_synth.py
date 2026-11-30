"""A small formant speech synthesizer for test ground truth (stdlib only, deterministic).

There is no recorded speech and no TTS in this environment, so the Layer 6 tests talk with this:
a Rosenberg glottal pulse train with a moving pitch (phrase declination, stressed-syllable accents,
jitter), a 4-formant cascade with formant transitions between phonemes, and noise for fricatives,
plosive bursts and aspiration. Syllables are built from consonant/vowel templates at a natural
3.5-6 syllables per second, grouped into words and phrases with pauses. It is not intelligible,
but it has the acoustic structure the detector relies on (and that music lacks): syllable-rate
loudness modulation, short voiced stretches broken by unvoiced consonants, and a gliding pitch.

    speak(seconds, seed, voice="male"|"female", rate=4.5) -> (samples, [(start, end) of each phrase])
"""

import math
import random
import wave
from array import array

RATE = 16000

VOWELS = {  # F1, F2, F3 (adult male; female scales by ~1.17)
    "a": (730, 1090, 2440), "i": (270, 2290, 3010), "u": (300, 870, 2240), "e": (530, 1840, 2480),
    "o": (570, 840, 2410), "ae": (660, 1720, 2410), "er": (490, 1350, 1690), "uh": (640, 1190, 2390),
}
# consonants: kind, duration (s), and for voiced ones a formant locus
CONS = {
    "s": ("fric", 0.10, (5500, 1800, 0.30)), "sh": ("fric", 0.11, (3000, 1400, 0.35)),
    "f": ("fric", 0.09, (6500, 4000, 0.10)), "h": ("asp", 0.07, None),
    "p": ("stop", 0.08, (900, 2000, 0.25)), "t": ("stop", 0.08, (4000, 2500, 0.35)),
    "k": ("stop", 0.09, (2000, 1200, 0.35)),
    "b": ("vstop", 0.07, (900, 2000, 0.2)), "d": ("vstop", 0.07, (3500, 2500, 0.25)),
    "g": ("vstop", 0.08, (2000, 1200, 0.25)),
    "m": ("nasal", 0.08, (250, 1100, 2300)), "n": ("nasal", 0.07, (250, 1500, 2500)),
    "l": ("approx", 0.07, (360, 1100, 2700)), "r": ("approx", 0.07, (420, 1300, 1600)),
    "w": ("approx", 0.06, (300, 700, 2200)), "y": ("approx", 0.06, (280, 2200, 2900)),
}
ONSETS = ["", "s", "t", "k", "p", "b", "d", "g", "m", "n", "l", "r", "w", "h", "f", "sh", "y",
          "st", "tr", "kl", "pr", "sp", "bl", "gr"]
CODAS = ["", "", "", "n", "t", "s", "k", "m", "l", "r", "st", "nd", "ts"]


class Resonator:
    """Klatt-style 2-pole resonator; set() changes centre/bandwidth without a click."""
    __slots__ = ("a", "b", "c", "y1", "y2")

    def __init__(self):
        self.a = self.b = self.c = self.y1 = self.y2 = 0.0

    def set(self, f, bw):
        t = 1.0 / RATE
        self.c = -math.exp(-2 * math.pi * bw * t)
        self.b = 2 * math.exp(-math.pi * bw * t) * math.cos(2 * math.pi * f * t)
        self.a = 1 - self.b - self.c

    def __call__(self, x):
        y = self.a * x + self.b * self.y1 + self.c * self.y2
        self.y2, self.y1 = self.y1, y
        return y


def _phrase_plan(rng, n_syll):
    """Syllables of one phrase: list of (onset, vowel, coda, stressed, word_end)."""
    out, left = [], n_syll
    while left > 0:
        w = min(left, rng.choice([1, 1, 1, 2, 2, 3]))
        stress = rng.randrange(w)
        for i in range(w):
            out.append((rng.choice(ONSETS), rng.choice(list(VOWELS)), rng.choice(CODAS), i == stress, i == w - 1))
        left -= w
    return out


def _segments(rng, plan, rate, f_scale):
    """Phoneme segments: (kind, dur, formants(F1,F2,F3), noise(centre,bw,gain) or None, stressed)."""
    segs = []
    mean_syll = 1.0 / rate
    for onset, v, coda, stressed, word_end in plan:
        for ch in _split(onset):
            kind, d, p = CONS[ch]
            segs.append((kind, d * rng.uniform(0.8, 1.2) * mean_syll / 0.22, p, stressed))
        vd = mean_syll * (0.55 if not stressed else 0.85) * rng.uniform(0.8, 1.25)
        segs.append(("vowel", vd, tuple(f * f_scale for f in VOWELS[v]), stressed))
        for ch in _split(coda):
            kind, d, p = CONS[ch]
            segs.append((kind, d * rng.uniform(0.8, 1.2) * mean_syll / 0.22, p, stressed))
        if word_end and rng.random() < 0.25:
            segs.append(("gap", rng.uniform(0.02, 0.07), None, False))
    return segs


def _split(cluster):
    out, i = [], 0
    while i < len(cluster):
        if cluster[i:i + 2] in CONS:
            out.append(cluster[i:i + 2])
            i += 2
        else:
            out.append(cluster[i])
            i += 1
    return out


def _render_phrase(rng, segs, f0_base, f_scale):
    """Samples (floats, about +-1) for one phrase."""
    total = sum(s[1] for s in segs)
    n_total = int(total * RATE)
    out = [0.0] * n_total
    res = [Resonator() for _ in range(4)]
    fric = Resonator()
    bws = (70, 100, 160, 250)
    cur = list(VOWELS["uh"])
    cur = [f * f_scale for f in cur]
    period_left, period = 0, 1
    open_q = 0.45
    pos = 0
    prev_src = 0.0
    for kind, dur, p, stressed in segs:
        n = int(dur * RATE)
        if kind in ("vowel",):
            target, voiced, amp, noise = p, 1.0, 1.0, None
        elif kind == "nasal":
            target, voiced, amp, noise = tuple(f * f_scale for f in p), 1.0, 0.35, None
        elif kind == "approx":
            target, voiced, amp, noise = tuple(f * f_scale for f in p), 1.0, 0.6, None
        elif kind == "fric":
            target, voiced, amp, noise = tuple(cur[:3]), 0.0, 0.0, p
        elif kind == "asp":
            target, voiced, amp, noise = tuple(cur[:3]), 0.0, 0.0, "asp"
        elif kind in ("stop", "vstop"):
            target, voiced, amp, noise = tuple(cur[:3]), (1.0 if kind == "vstop" else 0.0), 0.06, ("burst", p)
        else:  # gap
            target, voiced, amp, noise = tuple(cur[:3]), 0.0, 0.0, None
        start = list(cur[:3])
        if isinstance(noise, tuple) and noise and noise[0] != "burst":
            fric.set(noise[0], noise[1])
        elif isinstance(noise, tuple) and noise[0] == "burst":
            fric.set(noise[1][0], noise[1][1])
        trans = max(1, int(0.045 * RATE))
        for i in range(n):
            if pos >= n_total:
                break
            if i % 40 == 0:   # formant transition, updated every 2.5 ms
                x = min(1.0, i / trans)
                x = x * x * (3 - 2 * x)
                for j in range(3):
                    cur[j] = start[j] + (target[j] - start[j]) * x
                    res[j].set(cur[j], bws[j] * (1.4 if kind == "nasal" and j == 0 else 1.0))
                res[3].set(3500 * f_scale, bws[3])
            # pitch: declination over the phrase + accent on stressed syllables
            tp = pos / n_total
            f0 = f0_base * (1.12 - 0.28 * tp) * (1.18 if stressed else 1.0) * (1 + 0.04 * math.sin(pos / 900.0))
            src = 0.0
            if voiced > 0:
                if period_left <= 0:
                    period = max(20, int(RATE / (f0 * (1 + rng.uniform(-0.015, 0.015)))))
                    period_left = period
                ph = 1 - period_left / period
                if ph < open_q:
                    g = 0.5 * (1 - math.cos(math.pi * ph / open_q))
                elif ph < open_q + 0.16:
                    g = math.cos(math.pi * (ph - open_q) / (2 * 0.16))
                else:
                    g = 0.0
                period_left -= 1
                src = g * voiced
            # envelope: 12 ms ramps on every segment
            ramp = min(1.0, i / (0.012 * RATE), (n - i) / (0.012 * RATE))
            d = src - prev_src           # lip radiation (+6 dB/oct)
            prev_src = src
            v = d * amp * ramp * 12.0
            if noise == "asp":
                v += rng.gauss(0, 1) * 0.04 * ramp
            y = v
            for r in res:
                y = r(y)
            if isinstance(noise, tuple):
                if noise[0] == "burst":
                    if i < int(0.62 * n):
                        nv = 0.0   # closure
                    elif i < int(0.80 * n):
                        nv = rng.gauss(0, 1) * noise[1][2] * 1.8
                    else:
                        nv = rng.gauss(0, 1) * noise[1][2] * 0.4   # aspiration
                    y = y * (1.0 if i > 0.8 * n else 0.3) + fric(nv) * 0.3
                else:
                    y += fric(rng.gauss(0, 1) * noise[2] * ramp) * 0.22
            out[pos] = y
            pos += 1
    peak = max(1e-9, max(abs(v) for v in out))
    return [v / peak * 0.9 for v in out]


def speak(seconds, seed=1, voice="male", rate=4.5):
    """About `seconds` of talking: phrases separated by short pauses. Returns (samples, phrases)."""
    rng = random.Random(seed)
    f0 = 115 if voice == "male" else 205
    f_scale = 1.0 if voice == "male" else 1.17
    out, phrases, t = [], [], 0.0
    while t < seconds - 0.6:
        n_syll = rng.randint(5, 14)
        segs = _segments(rng, _phrase_plan(rng, n_syll), rate * rng.uniform(0.9, 1.1), f_scale)
        ph = _render_phrase(rng, segs, f0 * rng.uniform(0.92, 1.08), f_scale)
        room = int((seconds - t) * RATE)
        ph = ph[:room]
        if len(ph) < int(0.4 * RATE):
            break
        fade = int(0.03 * RATE)
        for i in range(min(fade, len(ph))):
            ph[-1 - i] *= i / fade
        phrases.append((round(len(out) / RATE, 4), round((len(out) + len(ph)) / RATE, 4)))
        out.extend(ph)
        t = len(out) / RATE
        gap = rng.uniform(0.18, 0.55)
        if t + gap >= seconds - 0.6:
            break
        out.extend([0.0] * int(gap * RATE))
        t = len(out) / RATE
    return out, phrases


def write_wav(path, samples, rate=RATE, gain=0.5):
    data = array("h", (max(-32767, min(32767, int(v * gain * 32767))) for v in samples))
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data.tobytes())
    return path


if __name__ == "__main__":
    import sys
    s, ph = speak(float(sys.argv[2]) if len(sys.argv) > 2 else 5.0, seed=int(sys.argv[3]) if len(sys.argv) > 3 else 1,
                  voice=sys.argv[4] if len(sys.argv) > 4 else "male")
    write_wav(sys.argv[1], s)
    print(ph)
