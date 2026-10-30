"""Layer 8: the built-in sound-effect library (CC0, made by this code; stdlib only).

Every sound here is synthesised from scratch by the recipes below (filtered noise, swept sines,
envelopes), with a fixed random seed, so the files are byte-for-byte reproducible and contain no
one else's recording. They are dedicated to the public domain under CC0 1.0 (see
sfx_library/LICENSE.txt), so they are free and royalty-free for your page and for client work.

The files are written to <this folder>/../sfx_library/ the first time they are needed
(`reelcopier8.py sfx-library --build` does it on purpose). library.json lists each sound's type,
length, brightness and its *anchor*: the moment in the file that lines up with the hit in the
reference (a boom's or click's onset, a whoosh's loudest point, a riser's end).

    describe()          {"name", "license", "sounds": n}
    sounds(kind=None)   the library entries
    match(hit)          the closest sound for a detected hit (same type, nearest length/brightness)
"""

import json
import math
import os
import random
import struct
import subprocess
import wave

from layers import media

VERSION = 1
SR = 48000
PEAK = 0.5                   # -6 dBFS: leaves headroom when mixed over the end card / voiceover
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR = os.path.join(ROOT, "sfx_library")
LICENSE = "CC0-1.0"
LICENSE_TEXT = """Reel Copier built-in sound effects (sfx_library/*.wav)

These sounds were synthesised from scratch by layers/sfx_library.py (filtered noise, swept sine
waves and envelopes; no samples or recordings of any kind went into them).

To the extent possible under law, the author has waived all copyright and related or neighboring
rights to these sound files, dedicating them to the public domain under the Creative Commons CC0 1.0
Universal Public Domain Dedication (https://creativecommons.org/publicdomain/zero/1.0/).
You can copy, modify and use them, including commercially, without asking permission or giving credit.
"""


# ---------------------------------------------------------------- synthesis helpers

def _svf(x, fc, q=0.7, mode="band"):
    """Chamberlin state-variable filter with a per-sample cutoff list `fc` (Hz)."""
    low = band = 0.0
    out = []
    damp = 1.0 / q
    for i, v in enumerate(x):
        f = 2 * math.sin(math.pi * min(fc[i], SR / 6) / SR)
        low += f * band
        high = v - low - damp * band
        band += f * high
        out.append(band if mode == "band" else high if mode == "high" else low)
    return out


def _sweep(n, a, b, curve=1.0):
    """n values from a to b on a log scale (curve > 1 lingers near a)."""
    return [a * (b / a) ** ((i / max(1, n - 1)) ** curve) for i in range(n)]


def _noise(n, seed):
    r = random.Random(seed)
    return [r.uniform(-1, 1) for _ in range(n)]


def _norm(x):
    top = max(abs(v) for v in x) or 1.0
    return [v * PEAK / top for v in x]


def _whoosh(dur, f0, f1, f2, peak_at, seed, q=1.2):
    n = int(dur * SR)
    p = int(peak_at * n)
    fc = _sweep(p, f0, f1) + _sweep(n - p, f1, f2)
    env = [(i / p) ** 2 if i < p else ((n - i) / (n - p)) ** 1.5 for i in range(n)]
    x = _svf(_noise(n, seed), fc, q)
    return _norm([v * e for v, e in zip(x, env)]), peak_at * dur


def _boom(dur, f0, f1, decay, seed, click=0.3):
    n = int(dur * SR)
    out, ph = [], 0.0
    nz = _svf(_noise(n, seed), [180.0] * n, 0.7, "low")
    for i in range(n):
        t = i / SR
        f = f1 + (f0 - f1) * math.exp(-t * 18)
        ph += 2 * math.pi * f / SR
        env = math.exp(-t / decay) * min(1.0, t / 0.002)
        thump = click * nz[i] * math.exp(-t / 0.03) * 4
        out.append((math.sin(ph) + 0.25 * math.sin(2 * ph)) * env + thump)
    return _norm(out), 0.0


def _click(dur, freq, seed, decay=0.004, taps=(0.0,)):
    n = int(dur * SR)
    nz = _svf(_noise(n, seed), [freq] * n, 1.5)
    out = [0.0] * n
    for tap in taps:
        s = int(tap * SR)
        for i in range(s, n):
            t = (i - s) / SR
            out[i] += (nz[i] * 3 + math.sin(2 * math.pi * freq * 0.5 * t)) * math.exp(-t / decay)
    return _norm(out), 0.0


def _riser(dur, f0, f1, seed, tone=0.0, noise=1.0):
    n = int(dur * SR)
    fc = _sweep(n, f0, f1, 1.6)
    x = _svf(_noise(n, seed), fc, 2.0) if noise else [0.0] * n
    out, ph = [], 0.0
    for i in range(n):
        u = i / n
        ph += 2 * math.pi * fc[i] * 0.5 / SR
        saw = (ph / math.pi) % 2 - 1
        env = u ** 2.2 * min(1.0, (n - i) / (0.01 * SR))
        out.append((noise * x[i] * 3 + tone * (0.6 * math.sin(ph) + 0.4 * saw)) * env)
    return _norm(out), dur


# id: (type, name, recipe, brightness Hz (nominal), description)
RECIPES = {
    "whoosh_soft":   ("whoosh", "Soft whoosh", lambda: _whoosh(0.9, 500, 2200, 700, 0.55, 11), 1500,
                      "slow airy pass, for gentle transitions"),
    "whoosh_fast":   ("whoosh", "Fast whoosh", lambda: _whoosh(0.4, 1200, 5500, 1800, 0.5, 12, 1.6), 3500,
                      "quick bright swipe, for whip pans and fast cuts"),
    "whoosh_air":    ("whoosh", "Air swish", lambda: _whoosh(0.6, 3000, 8000, 4000, 0.45, 13, 0.9), 5500,
                      "thin high swish, for text pops and slides"),
    "whoosh_deep":   ("whoosh", "Deep swoosh", lambda: _whoosh(1.2, 250, 1200, 300, 0.6, 14, 1.0), 700,
                      "heavy low pass, for big reveals"),
    "boom_deep":     ("boom", "Deep boom", lambda: _boom(1.8, 75, 38, 0.55, 21), 60,
                      "cinematic sub drop for a title or reveal"),
    "boom_punch":    ("boom", "Punch hit", lambda: _boom(0.8, 120, 52, 0.18, 22, 0.6), 110,
                      "short punchy impact on a cut"),
    "boom_thud":     ("boom", "Soft thud", lambda: _boom(0.6, 90, 60, 0.12, 23, 0.15), 80,
                      "low soft thud, like something landing"),
    "click_tick":    ("click", "Tick", lambda: _click(0.03, 4000, 31, 0.003), 4000,
                      "tiny UI tick"),
    "click_pop":     ("click", "Pop", lambda: _click(0.08, 1200, 32, 0.012), 1200,
                      "mouth-pop style pop for text appearing"),
    "click_shutter": ("click", "Shutter", lambda: _click(0.12, 2500, 33, 0.006, (0.0, 0.055)), 2500,
                      "camera-shutter double click for photo moments"),
    "riser_noise":   ("riser", "Noise riser", lambda: _riser(2.5, 300, 7000, 41), 3000,
                      "airy build that ends on the drop"),
    "riser_tone":    ("riser", "Tone riser", lambda: _riser(2.0, 180, 1500, 42, tone=1.0, noise=0.4), 900,
                      "pitched sweep up, tense build"),
    "riser_short":   ("riser", "Short riser", lambda: _riser(1.0, 600, 6000, 43), 2500,
                      "one-second lift into a cut"),
}


def _write_wav(path, samples):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1.0, min(1.0, v)) * 32767)) for v in samples))


def manifest_path():
    return os.path.join(DIR, "library.json")


def build(force=False):
    """Write every sound + library.json + LICENSE.txt (only what's missing, unless force)."""
    os.makedirs(DIR, exist_ok=True)
    entries = []
    for sid, (kind, name, recipe, bright, desc) in RECIPES.items():
        path = os.path.join(DIR, sid + ".wav")
        anchor = None
        if force or not os.path.isfile(path):
            samples, anchor = recipe()
            _write_wav(path, samples)
            dur = len(samples) / SR
        else:
            with wave.open(path) as w:
                dur = w.getnframes() / w.getframerate()
        if anchor is None:
            anchor = {"whoosh": None, "riser": dur}.get(kind, 0.0)
            if kind == "whoosh":
                anchor = _peak_time(path)
        entries.append({"id": sid, "type": kind, "name": name, "file": sid + ".wav", "duration": round(dur, 4),
                        "anchor": round(anchor, 4), "brightness_hz": bright, "description": desc,
                        "license": LICENSE})
    with open(os.path.join(DIR, "LICENSE.txt"), "w", encoding="utf-8") as f:
        f.write(LICENSE_TEXT)
    with open(manifest_path(), "w", encoding="utf-8") as f:
        json.dump({"version": VERSION, "license": LICENSE, "sounds": entries}, f, indent=2)
    return entries


_cache = {}


def sounds(kind=None):
    key = manifest_path()
    if key not in _cache:
        try:
            with open(key, encoding="utf-8") as f:
                data = json.load(f)
            ok = data.get("version") == VERSION and all(os.path.isfile(os.path.join(DIR, s["file"]))
                                                         for s in data["sounds"]) \
                and {s["id"] for s in data["sounds"]} == set(RECIPES)
        except (OSError, ValueError, KeyError):
            ok = False
        _cache[key] = data["sounds"] if ok else build()
    return [dict(s, path=os.path.join(DIR, s["file"])) for s in _cache[key] if kind in (None, s["type"])]


def describe():
    return {"name": "Reel Copier built-in", "version": VERSION, "license": LICENSE, "sounds": len(RECIPES),
            "folder": "sfx_library"}


def entry(sid, library=None):
    for s in library or sounds():
        if s["id"] == sid:
            return {k: s[k] for k in ("id", "name", "type", "file", "path", "duration", "anchor", "license")}
    raise ValueError(f"no library sound {sid!r} (see `reelcopier8.py sfx-library`)")


def default_length(kind):
    return {"whoosh": 0.6, "boom": 0.8, "click": 0.05, "riser": 2.0}[kind]


def match(hit):
    """The library sound closest to a hit: same type, nearest length (log), then brightness."""
    best, best_d = None, None
    length = max(0.02, float(hit.get("length") or default_length(hit["type"])))
    for s in sounds(hit["type"]):
        d = abs(math.log(s["duration"] / length))
        if hit["type"] == "boom":
            d *= 0.3                       # a boom's tail length matters less than its weight
        if hit.get("brightness_hz") and s.get("brightness_hz"):
            d += 0.5 * abs(math.log(s["brightness_hz"] / hit["brightness_hz"]))
        if best_d is None or d < best_d:
            best, best_d = s, d
    return entry(best["id"])


def _peak_time(path):
    """Time (s) of the loudest 10 ms of a sound file."""
    res = subprocess.run([media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", path, "-vn", "-ac", "1",
                          "-ar", "8000", "-f", "s16le", "-acodec", "pcm_s16le", "-"], capture_output=True)
    if res.returncode != 0:
        raise ValueError(f"can't read sound {path}: {res.stderr.decode(errors='replace')[-300:]}")
    n = len(res.stdout) // 2
    x = struct.unpack(f"<{n}h", res.stdout[:2 * n])
    hop = 80
    e = [sum(v * v for v in x[i:i + hop]) for i in range(0, max(1, n - hop), hop)]
    return (max(range(len(e)), key=e.__getitem__) * hop) / 8000 if e else 0.0


def custom_entry(path, kind):
    """Your own sound file for a hit (its anchor measured the same way as the library's)."""
    dur = media.probe(path)["duration"]
    if dur <= 0:
        raise ValueError(f"{path} has no length")
    anchor = {"riser": dur, "whoosh": None}.get(kind, None)
    if anchor is None:
        anchor = _peak_time(path) if kind == "whoosh" else _onset(path)
    return {"id": "custom", "name": os.path.basename(path), "type": kind, "file": os.path.basename(path),
            "path": os.path.abspath(path), "duration": round(dur, 4), "anchor": round(anchor, 4),
            "license": "yours", "custom": True}


def _onset(path):
    """Where the sound starts: the first 10 ms within 20 dB of its loudest (skips leading silence)."""
    res = subprocess.run([media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", path, "-vn", "-ac", "1",
                          "-ar", "8000", "-f", "s16le", "-acodec", "pcm_s16le", "-"], capture_output=True)
    n = len(res.stdout) // 2
    x = struct.unpack(f"<{n}h", res.stdout[:2 * n])
    e = [sum(v * v for v in x[i:i + 80]) for i in range(0, max(1, n - 80), 80)]
    if not e:
        return 0.0
    top = max(e)
    return next(i for i, v in enumerate(e) if v >= top / 100) * 80 / 8000
