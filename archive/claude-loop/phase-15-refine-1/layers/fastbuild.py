"""Phase 15: a faster template build.

1. **Analysis cache by file hash.** Every layer's `analyze()` is wrapped: its result is stored in
   `outputs/cache/analysis/` under a key made of the layer, its VERSION, the SHA-1 of the video's bytes,
   the slot timing it was given, the template sections it reads (color <- transitions, textanim <-
   onscreen_text) and its other arguments. A rename or touch of the file still hits; a different slot
   list or a new layer version misses. (Results are JSON; nothing is pickled.)
2. **Independent layers in parallel.** `prefetch()` builds the base template (Layer 1b slots with
   Layer 11's fixed cuts, exactly as the template chain does) and runs hook, loop, L4, L5, L6, L8, L9,
   L10, L11 in a process pool (`concurrent.futures`), then L12 once L11 is in and L13 once L5 is in.
   The normal sequential chain (`reelcopier13.py template`) then runs and every analysis is a cache hit,
   so the template JSON is exactly what the chain builds.
3. **Shared decode.** Layer 13 decodes the reel once per analysis size (see `textanim.Frames`).

Stdlib only.
"""

import copy
import hashlib
import inspect
import json
import multiprocessing
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor

SCHEMA = 1
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.environ.get("REELCOPIER_CACHE") or os.path.join(ROOT, "outputs", "cache", "analysis")
_hashes = {}
_installed = {}
stats = {"hits": 0, "misses": 0}


def file_hash(path):
    """SHA-1 of the file's bytes (memoised per path/size/mtime for this process)."""
    st = os.stat(path)
    key = (os.path.abspath(path), st.st_size, st.st_mtime_ns)
    if key not in _hashes:
        h = hashlib.sha1()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        _hashes[key] = h.hexdigest()
    return _hashes[key]


def slot_digest(template):
    """The part of a template every analysis depends on: frame rate, length and slot timing."""
    if not isinstance(template, dict):
        return None
    t = template.get("template") or {}
    return {"fps": str(t.get("fps")), "frames": t.get("frames"),
            "slots": [[s.get("index"), s.get("start_frame"), s.get("frames")] for s in t.get("slots", [])]}


def _jsonable(v):
    try:
        json.dumps(v, sort_keys=True)
        return True
    except (TypeError, ValueError):
        return False


def cache_key(name, version, video, template, deps=(), extra=None):
    parts = {"schema": SCHEMA, "layer": name, "version": version, "video": file_hash(video),
             "slots": slot_digest(template),
             "deps": {d: (template or {}).get(d) for d in deps} if isinstance(template, dict) else None,
             "extra": extra}
    return name + "-" + hashlib.sha1(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:20]


def load(key):
    p = os.path.join(CACHE_DIR, key + ".json")
    if os.path.isfile(p):
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None
    return None


def store(key, value):
    os.makedirs(CACHE_DIR, exist_ok=True)
    p = os.path.join(CACHE_DIR, key + ".json")
    tmp = f"{p}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f)
    os.replace(tmp, p)          # atomic: parallel workers never see half a file


def cached(name, version, fn, deps=(), template_arg=1):
    """Wrap fn(video, template, *args, **kw) with the disk cache. Non-JSON arguments (e.g. Layer 11's
    in-memory scan) are left out of the key: they are derived from the same video."""
    sig = inspect.signature(fn)
    names = list(sig.parameters)

    def wrapper(video, *args, **kw):
        try:
            b = sig.bind(video, *args, **kw)
            b.apply_defaults()
            bound = dict(b.arguments)
        except TypeError:
            return fn(video, *args, **kw)
        template = bound.get(names[template_arg]) if len(names) > template_arg else None
        extra = {k: v for k, v in bound.items() if k not in names[:template_arg + 1] and _jsonable(v)}
        if not os.path.isfile(str(video)):
            return fn(video, *args, **kw)
        key = cache_key(name, version, video, template, deps, extra)
        hit = load(key)
        if hit is not None:
            stats["hits"] += 1
            return hit
        stats["misses"] += 1
        res = fn(video, *args, **kw)
        if _jsonable(res):
            store(key, res)
        return copy.deepcopy(res)
    wrapper.__wrapped__ = fn
    wrapper.cached_layer = name

    def prime(video, *args, result, **kw):
        """Store `result` as this layer's analysis for these arguments."""
        if not os.path.isfile(str(video)):
            return
        b = sig.bind(video, *args, **kw)
        b.apply_defaults()
        bound = dict(b.arguments)
        template = bound.get(names[template_arg]) if len(names) > template_arg else None
        extra = {k: v for k, v in bound.items() if k not in names[:template_arg + 1] and _jsonable(v)}
        store(cache_key(name, version, video, template, deps, extra), result)
    wrapper.prime = prime
    return wrapper


def _targets():
    from layers import (color, hook, layout, loop, media_type, onscreen_text, sfx, textanim, transition,
                        voiceover, zoom)
    ocr_extra = (lambda: bool(onscreen_text.tesseract_path()))
    return [
        (hook, "analyze", "hook", hook.VERSION, ()),
        (loop, "analyze", "loop", loop.VERSION, ()),
        (media_type, "analyze", "media_type", media_type.VERSION, ("media_type",)),
        (onscreen_text, "analyze", "onscreen_text", (onscreen_text.VERSION, ocr_extra), ()),
        (voiceover, "analyze", "voiceover", voiceover.VERSION, ()),
        (sfx, "analyze", "sfx", sfx.VERSION, ("voiceover",)),
        (zoom, "analyze", "zoom", zoom.VERSION, ()),
        (layout, "analyze", "layout", layout.VERSION, ()),
        (transition, "analyze", "transitions", transition.VERSION, ()),
        (color, "analyze", "color", color.VERSION, ("transitions",)),
        (textanim, "analyze", "textanim", textanim.VERSION, ()),
    ]


def install():
    """Wrap every layer's analyze() with the cache (idempotent). Callers look the function up on the
    module at call time (`mt.analyze(...)`), so the whole template chain uses the cache."""
    if _installed:
        return
    from layers import transition
    for mod, attr, name, version, deps in _targets():
        fn = getattr(mod, attr)
        if isinstance(version, tuple):
            v, probe = version
            version = (v, probe())
        _installed[(mod.__name__, attr)] = fn
        setattr(mod, attr, cached(name, version, fn, deps))
    # the cut list (Layer 1 + Layer 11's fixes) every build starts from
    import reelcopier11 as l11
    real_patched = l11._patched_cuts

    def patched_cuts(video):
        key = cache_key("cuts", transition.VERSION, video, None)
        hit = load(key)
        if hit is None:
            hit = real_patched(video)
            store(key, hit)
        return hit
    l11._patched_cuts = patched_cuts
    _installed[("reelcopier11", "_patched_cuts")] = real_patched
    # Layer 11's scan is only computed if something actually reads it (a cache miss)
    real_scan_cached = l11.scan_cached
    l11.scan_cached = lambda video: _LazyScan(real_scan_cached, video)
    _installed[("reelcopier11", "scan_cached")] = real_scan_cached


class _LazyScan:
    """Stands in for Layer 11's scan dict; runs the scan on first use."""

    def __init__(self, fn, video):
        self._fn, self._video, self._v = fn, video, None

    def _get(self):
        if self._v is None:
            self._v = self._fn(self._video)
        return self._v

    def __bool__(self):
        return True

    def __getitem__(self, k):
        return self._get()[k]

    def __contains__(self, k):
        return k in self._get()

    def __iter__(self):
        return iter(self._get())

    def __len__(self):
        return len(self._get())

    def __getattr__(self, k):
        if k.startswith("_"):
            raise AttributeError(k)
        return getattr(self._get(), k)


def uninstall():
    import importlib
    for (modname, attr), fn in list(_installed.items()):
        setattr(importlib.import_module(modname), attr, fn)
    _installed.clear()


# ---------------------------------------------------------------- parallel prefetch

def base_template(video, with_beats=False, end_text=None):
    """Layer 1b's template on Layer 11's fixed cuts: the `template` every later layer is given."""
    import reelcopier1b as rc
    import reelcopier11 as l11
    from layers import template as tpl
    install()
    with l11._FixedSlots():
        return rc.make_template(video, None, with_beats, end_text if end_text is not None else tpl.DEFAULT_END_TEXT)


def _job(layer, video, template):
    """Run one layer's (cached) analysis in a worker process; returns (layer, seconds, error)."""
    sys.path.insert(0, ROOT)
    install()
    t0 = time.time()
    try:
        from layers import (color, hook, layout, loop, media_type, onscreen_text, sfx, textanim,
                            transition, voiceover, zoom)
        t = template
        if layer == "hook":
            import reelcopier2 as l2
            l2.add_hook(copy.deepcopy(t), video)
        elif layer == "loop":
            import reelcopier3 as l3
            l3.add_loop(copy.deepcopy(t), video)
        elif layer == "media_type":
            media_type.analyze(video, t)
        elif layer == "onscreen_text":
            onscreen_text.analyze(video, t, ocr=True)
        elif layer == "voiceover":
            voiceover.analyze(video, t)
        elif layer == "sfx":
            sfx.analyze(video, t)
        elif layer == "zoom":
            zoom.analyze(video, t)
        elif layer == "layout":
            layout.analyze(video, t)
        elif layer == "transitions":
            transition.analyze(video, t)
        elif layer == "color":
            color.analyze(video, t)
        elif layer == "textanim":
            textanim.analyze(video, t, t.get("onscreen_text") or {"items": []})
        return layer, round(time.time() - t0, 1), None
    except Exception as e:  # a failing layer is recorded by the chain itself (layer_error), never fatal
        return layer, round(time.time() - t0, 1), f"{type(e).__name__}: {e}"


def prefetch(video, workers=None, with_beats=False, end_text=None, log=None):
    """Fill the analysis cache for `video` with independent layers running in parallel.

    Returns {layer: seconds} (wall time of each job inside its worker)."""
    t = base_template(video, with_beats, end_text)
    workers = workers or min(8, os.cpu_count() or 2)
    # L6 before L8 (sfx reads the voice regions); L11 before L12; L5 before L13
    first = ["onscreen_text", "zoom", "layout", "voiceover", "transitions", "media_type", "hook", "loop"]
    times, done = {}, {}
    ctx = multiprocessing.get_context("spawn")          # macOS default; safe with threads
    with ProcessPoolExecutor(max_workers=workers, mp_context=ctx) as ex:
        futs = {ex.submit(_job, k, video, t): k for k in first}
        while futs:
            fut = next(iter(_wait_any(futs)))
            k = futs.pop(fut)
            layer, secs, err = fut.result()
            times[layer] = secs
            done[layer] = err
            if log:
                log(f"  {layer:<14} {secs:6.1f} s" + (f"  ({err})" if err else ""))
            nxt = []
            if layer == "voiceover":
                t2 = dict(t, voiceover=_peek("voiceover", video, t))
                nxt.append(("sfx", t2))
            if layer == "transitions":
                t2 = dict(t, transitions=_peek("transitions", video, t))
                nxt.append(("color", t2))
            if layer == "onscreen_text":
                t2 = dict(t, onscreen_text=_peek("onscreen_text", video, t))
                nxt.append(("textanim", t2))
            for name, tt in nxt:
                futs[ex.submit(_job, name, video, tt)] = name
    return times


def _wait_any(futs):
    from concurrent.futures import FIRST_COMPLETED, wait
    done, _ = wait(list(futs), return_when=FIRST_COMPLETED)
    return done


def _peek(name, video, template):
    """The (cached) section a dependent layer needs, computed in this process if a worker failed."""
    from layers import onscreen_text, transition, voiceover
    try:
        if name == "voiceover":
            return voiceover.analyze(video, template)
        if name == "transitions":
            return transition.analyze(video, template)
        if name == "onscreen_text":
            return onscreen_text.analyze(video, template, ocr=True)
    except Exception:
        return None
