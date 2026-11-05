"""Phase 15: your footage fills the frame.

Two render-time rules, installed by `reelcopier15.py` for every render (CLI and page):

1. **Always 1080x1920** (SPEC §5). A template copied from a smaller reel (r1 is 720x1280) used to
   render at the reference's size; the text pass places text in 1080-wide coordinates, so captions
   overflowed there too. `normalize_size()` renders a copy at 1080x1920; layout panels are re-placed
   from their fractions. Every fill is scaled to cover and center-cropped (Layer 1b's `fit`), so a
   16:9 clip or a landscape photo fills the 9:16 frame with no bars.
2. **Full frame unless the layout really is copied.** Layer 10 used to composite your one clip into the
   original's detected box: a 16:9 clip became a small inset over a blurred copy, a grey placeholder
   or a colour. Now a slot gets its layout only when all of these hold:
     - the layout is applied (`apply`), and
     - you chose it (an edited layout: `layout-set` or the page), or Layer 10 is confident
       (`confidence` >= APPLY_CONF) and it is not a single clip in a box (clip over a blur or colour
       background: your clip full screen looks better than a small inset of it), and
     - every panel that shows a clip has one of yours (no grey boxes).
   Otherwise the slot renders full frame and the render result says why (`layout_fullframe`).
3. **Big photos are pre-scaled.** A camera JPEG (e.g. 6000x3376) is first scaled down once to just cover
   PHOTO_COVER (1.5x the output) in the render's temp folder. Many 20 MP stills in one filter graph used
   to exhaust memory (r4 filled with 27 photos: ffmpeg killed). Small photos are used as they are.
4. **The reference's own audio.** Every render carries the reference reel's audio track (the song) from
   its first video frame, trimmed to the copied format (`with_source_audio`; mixed in by
   layers/render.py), so your cuts land on the same beats. The synthetic Layer 8 sound effects are OFF
   unless you opt in (`--sfx`, or the page's SFX toggle). `--no-source-audio` / the page toggle turn the
   song off. (SPEC §2 says renders are silent apart from the end card; Daxton asked for the original
   audio by default, Nov 2, 2026. Keep it for private previews and lining up: post with the song from
   Instagram's library.)
"""

import copy
import os
import subprocess
import threading

from . import layout
from . import media

OUT_W, OUT_H = 1080, 1920
APPLY_CONF = 0.9
PHOTO_COVER = (1620, 2880)          # big photos are scaled down (never up) to just cover this: 1.5x the
                                    # output, so a zoom/punch-in up to 1.5x stays sharp


def normalize_size(template):
    """A copy of the template that renders at 1080x1920 (the same object if it already does)."""
    tt = template.get("template") or {}
    if (int(tt.get("width", OUT_W)), int(tt.get("height", OUT_H))) == (OUT_W, OUT_H):
        return template
    t = copy.deepcopy(template)
    tt = t["template"]
    tt["reference_size"] = [int(tt["width"]), int(tt["height"])]
    tt["width"], tt["height"] = OUT_W, OUT_H
    for s in (t.get("layout") or {}).get("slots", []):
        for p in s.get("panels", []):
            if p.get("rect"):
                p["px"] = layout._px(p["rect"], OUT_W, OUT_H)
        if s.get("border") and s["border"].get("size") is not None:
            side = OUT_W if s.get("orientation") == "side_by_side" else OUT_H
            s["border"]["px"] = max(2, int(round(s["border"]["size"] * side / 2)) * 2)
    return t


def _prescale(path, tmp, done, crop916=False):
    """A copy of a big photo, scaled down (never up) to just cover PHOTO_COVER; with crop916, also cut to
    its 9:16 centre (all a full-frame slot ever shows). The same file if nothing needs doing."""
    key = (path, crop916)
    if key in done:
        return done[key]
    out = path
    try:
        info = media.probe(path)
        w, h = int(info.get("width") or 0), int(info.get("height") or 0)
    except (subprocess.CalledProcessError, KeyError, ValueError, OSError):
        w = h = 0
    if w and h:
        k = min(1.0, max(PHOTO_COVER[0] / w, PHOTO_COVER[1] / h))
        nw, nh = max(2, int(round(w * k / 2)) * 2), max(2, int(round(h * k / 2)) * 2)
        vf = f"scale={nw}:{nh}:flags=lanczos"
        if crop916:
            cw = min(nw, int(nh * 9 / 16) // 2 * 2)
            ch = min(nh, int(nw * 16 / 9) // 2 * 2)
            if (cw, ch) != (nw, nh):
                vf += f",crop={cw}:{ch}"
                nw, nh = cw, ch
        if k < 0.9 or (nw, nh) != (w, h):
            cand = os.path.join(tmp, f"photo{len(done)}.jpg")
            res = subprocess.run([media.find_tool("ffmpeg"), "-v", "error", "-y", "-nostdin", "-i", path,
                                  "-frames:v", "1", "-vf", vf, "-q:v", "2", cand], capture_output=True)
            if res.returncode == 0 and os.path.isfile(cand):
                out = cand
    done[key] = out
    return out


def prescale_photos(template, tmp):
    """A copy of the template whose photo fills point at pre-scaled copies: a slot that renders full frame
    gets the 9:16 centre at up to 1620x2880; photos in a copied layout's panels keep their whole frame.
    (Each photo input holds dozens of decoded frames in ffmpeg: 26 full-size JPEGs took a 43-slot render to
    11 GB.) Returns (template, number of photos replaced)."""
    t = copy.deepcopy(template)
    done = {}
    lay = t.get("layout") or {}
    by = {ls["slot"]: ls for ls in lay.get("slots", [])} if lay.get("enabled", True) else {}
    for s in t["template"].get("slots", []):
        f = s.get("fill")
        if f and f.get("kind") == "photo" and os.path.isfile(f.get("path", "")):
            full = decide(by.get(s["index"]), f)[0] == "full"
            f["path"] = _prescale(f["path"], tmp, done, crop916=full)
    for ls in by.values():
        for p in ls.get("panels", []):
            f = p.get("fill")
            if f and f.get("kind") == "photo" and os.path.isfile(f.get("path", "")):
                f["path"] = _prescale(f["path"], tmp, done)
    return t, sum(1 for (src, _), out in done.items() if src != out)


def single_clip_inset(ls):
    """A clip in a box over a blurred copy of itself or a plain colour: only one clip to fill."""
    return ls.get("type") == "clip_over_clip" and (ls.get("background") or {}).get("kind") in ("blur", "color")


def needed_panels(ls):
    """Panel ids that show a clip (and so need one of yours)."""
    t = ls.get("type")
    if t == "split":
        return [p["id"] for p in ls["panels"]]
    if t == "pip":
        return [p["id"] for p in ls["panels"]]
    if t == "clip_over_clip":
        if single_clip_inset(ls):
            return [p["id"] for p in ls["panels"] if p.get("role") == "overlay"]
        return [p["id"] for p in ls["panels"]]
    return []


def decide(ls, main_fill):
    """('layout', None) or ('full', reason) for one slot's layout and your main fill."""
    if not ls or ls.get("type") == "full":
        return "full", None
    if not ls.get("apply", True):
        return "full", "layout not copied (low confidence or switched off): your clip full frame"
    explicit = ls.get("source") not in (None, "detected")
    if not explicit:
        if ls.get("confidence", 0) < APPLY_CONF:
            return "full", f"layout confidence {ls.get('confidence', 0):.2f} < {APPLY_CONF}: your clip full frame"
        if single_clip_inset(ls):
            return "full", "a single clip in a box: your clip full frame (choose the layout on the page to keep it)"
    have = {1} if main_fill else set()
    have |= {p["id"] for p in ls["panels"] if p["id"] > 1 and p.get("fill")}
    empty = [k for k in needed_panels(ls) if k not in have]
    if empty:
        return "full", (f"panel{'s' if len(empty) > 1 else ''} {', '.join('P' + str(k) for k in empty)} "
                        f"empty: your clip full frame instead of grey boxes")
    return "layout", None


def default_apply(res):
    """Layer 10's default for a detected slot: copy the layout only if confident and not a single-clip box."""
    return res.get("type") != "full" and res.get("confidence", 0) >= APPLY_CONF and not single_clip_inset(res)


# ---------------------------------------------------------------- the reference's own audio

_settings = threading.local()       # per render: source audio on/off + gain, sfx on/off (CLI flag / page toggle)
_offsets = {}


def set_audio(source=None, gain_db=None, sfx=None):
    """Choose this thread's render audio: the reference's song (default on) and Layer 8's sound effects
    (default off). None leaves a setting as it is."""
    if source is not None:
        _settings.source = bool(source)
    if gain_db is not None:
        _settings.gain_db = float(gain_db)
    if sfx is not None:
        _settings.sfx = bool(sfx)


def audio_settings():
    return {"source": getattr(_settings, "source", True), "gain_db": getattr(_settings, "gain_db", 0.0),
            "sfx": getattr(_settings, "sfx", False)}


def reset_audio():
    for k in ("source", "gain_db", "sfx"):
        if hasattr(_settings, k):
            delattr(_settings, k)


def audio_offset(path):
    """(has audio, audio start minus video start in seconds) of a reference video."""
    if path not in _offsets:
        try:
            out = subprocess.run([media.find_tool("ffprobe"), "-v", "error", "-show_entries",
                                  "stream=codec_type,start_time", "-of", "json", path],
                                 capture_output=True, text=True, timeout=60).stdout
            import json
            st = json.loads(out).get("streams", [])
            v = next((float(x.get("start_time") or 0) for x in st if x.get("codec_type") == "video"), 0.0)
            a = next((float(x.get("start_time") or 0) for x in st if x.get("codec_type") == "audio"), None)
            _offsets[path] = (a is not None, (a - v) if a is not None else 0.0)
        except (subprocess.SubprocessError, OSError, ValueError):
            _offsets[path] = (False, 0.0)
    return _offsets[path]


def with_source_audio(template):
    """A copy of the template with `source_audio` set from this thread's settings (or as it already is),
    plus warnings. The template's own `source_audio.enabled` wins unless the CLI/page chose."""
    warnings = []
    cfg = audio_settings()
    own = template.get("source_audio") or {}
    on = cfg["source"] if hasattr(_settings, "source") else own.get("enabled", True)
    ref = template.get("reference")
    t = copy.deepcopy(template)
    if not on:
        t["source_audio"] = {"enabled": False}
        return t, warnings
    if not ref or not os.path.isfile(ref):
        t["source_audio"] = {"enabled": False}
        warnings.append("original audio: the reference video is missing, so the render has no song")
        return t, warnings
    has, off = audio_offset(ref)
    if not has:
        t["source_audio"] = {"enabled": False}
        warnings.append("original audio: the reference has no audio track")
        return t, warnings
    gain = cfg["gain_db"] if hasattr(_settings, "gain_db") else float(own.get("gain_db", 0.0))
    t["source_audio"] = {"enabled": True, "path": ref, "offset": round(off, 4), "gain_db": gain}
    return t, warnings


# ---------------------------------------------------------------- install

_installed = {}


def install():
    """Wrap the render entry points (size, photos, source audio) and Layer 10's prerender (layout rule).
    Idempotent.

    - `layers.render.render` and `layers.loop_render.render`: render a 1080x1920 copy;
    - the outermost slot-render hook (Layer 9's `_zoomed_build_command`, which every render mode calls,
      including the loop modes that skip `render()`): 1080x1920, pre-scaled photos (in the caller's temp
      folder) and the reference's audio."""
    if _installed:
        return
    from . import loop_render
    from . import render as render_1b
    import reelcopier9 as l9
    real_render, real_loop = render_1b.render, loop_render.render
    real_zoomed, real_prerender = l9._zoomed_build_command, layout.prerender

    def render(template, out_path, **kw):
        return real_render(normalize_size(template), out_path, **kw)

    def loop(template, out_path, **kw):
        return real_loop(normalize_size(template), out_path, **kw)

    def build_command(template, out_path, tmp, **kw):
        t = normalize_size(template)
        t, n = prescale_photos(t, tmp)
        _last["prescaled"] = n
        t, warnings = with_source_audio(t)
        _last["source_audio"] = t.get("source_audio")
        args, w = real_zoomed(t, out_path, tmp, **kw)
        return args, warnings + w

    def prerender(template, sec, tmp):
        sec2 = copy.deepcopy(sec)
        by = {s["index"]: s for s in template["template"]["slots"]}
        notes = []
        for ls in sec2.get("slots") or []:
            if ls.get("type") == "full":
                continue
            s = by.get(ls["slot"])
            main = s.get("fill") if s else None
            what, why = decide(ls, main)
            if what == "full":
                ls["apply"] = False
                if main and why:
                    notes.append({"slot": ls["slot"], "type": ls["type"], "reason": why})
        t, warnings, done = real_prerender(template, sec2, tmp)
        _last["fullframe"] = notes
        return t, warnings + [f"slot {n['slot']}: {n['reason']}" for n in notes], done

    render_1b.render = render
    loop_render.render = loop
    l9._zoomed_build_command = build_command
    l9.install_render_hook()
    layout.prerender = prerender
    _installed.update(render=real_render, loop=real_loop, zoomed=real_zoomed, prerender=real_prerender)


def install_server_hooks():
    """Page renders: body `source_audio: {enabled, gain_db}` (default on) and `sfx: {enabled}` (default
    OFF: the synthetic sound effects are opt-in). Call after the Layer 13 server hooks."""
    import reelcopier1b as rc
    if getattr(rc.render_request, "_phase15", False):
        return
    real = rc.render_request

    def render_request(body):
        sa = body.get("source_audio") or {}
        sfx_on = bool((body.get("sfx") or {}).get("enabled", False))
        body = dict(body, sfx=dict(body.get("sfx") or {}, enabled=sfx_on))
        set_audio(source=sa.get("enabled", True), gain_db=sa.get("gain_db", 0.0), sfx=sfx_on)
        try:
            out = real(body)
        finally:
            reset_audio()
        out["source_audio"] = _last.get("source_audio")
        out["layout_fullframe"] = _last.get("fullframe")
        return out
    render_request._phase15 = True
    rc.render_request = render_request


_last = {"fullframe": [], "prescaled": 0, "source_audio": None}


def uninstall():
    from . import loop_render
    from . import render as render_1b
    import reelcopier9 as l9
    if _installed:
        render_1b.render = _installed["render"]
        loop_render.render = _installed["loop"]
        l9._zoomed_build_command = _installed["zoomed"]
        l9.install_render_hook()
        layout.prerender = _installed["prerender"]
        _installed.clear()
