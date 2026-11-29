"""Editing skills the creator can turn on or off for a render.

The catalog is every capability the phase-16 renderer and planner actually run. Older
experiment folders (voiceover, sound-effect markers, hook patterns, loop-point detection)
are not wired into this app, so they are not skills. The simple upload/replace page is
`/simple`, a separate screen, not a render skill.

Missing `editing_skills` (or a missing id) means on. `prepare` returns the same object
when every skill is on, so a template that never touched the pills renders as before.
"""
import copy

CATALOG = (
    {"id": "cuts", "label": "Copy clip timing and cuts"},
    {"id": "audio", "label": "Capture audio"},
    {"id": "captions", "label": "On-screen words / captions"},
    {"id": "overlays", "label": "All overlays (picture-in-picture, multi-pane, rectangles, cut-outs)"},
    {"id": "people", "label": "Track people in frame (subject cut-outs, outlines, carrying subjects into the next clip)"},
    {"id": "zoom", "label": "Zoom (push-in and pull-back)"},
    {"id": "pan", "label": "Pan across the frame"},
    {"id": "speed", "label": "Speed ramps"},
    {"id": "fades", "label": "Fade vs cut detection"},
    {"id": "whip", "label": "Whip pans"},
    {"id": "flash", "label": "Flash transitions"},
    {"id": "music", "label": "Music sync (snap cuts to the beat)"},
    {"id": "photo_video", "label": "Photo and video mix"},
    {"id": "carousel", "label": "Photo carousel"},
    {"id": "layout", "label": "Layout detection (panes, split screen, letterbox, collage)"},
    {"id": "color", "label": "Color match and grade"},
    {"id": "text_anim", "label": "Text animation (pop, fade, slide, typewriter)"},
    {"id": "hud", "label": "Game HUD (hearts, pearls, nametags)"},
    {"id": "cards", "label": "Graphic cards"},
    {"id": "social", "label": "Social post frame"},
    {"id": "cover", "label": "Cover frame"},
    {"id": "aroll", "label": "A-roll (one clip returns across shots)"},
)

# Real code elsewhere in the repo, but not part of this app's render, so not pills.
NOT_IN_THIS_APP = ("sfx", "voiceover", "hook", "loop")

# Subject-shaped transitions (layers.py). People tracking draws these; the overlays
# skill includes them too (cut-outs, carry).
SUBJECT_TYPES = ("cutout", "layered", "carry")
# Rectangles, shape wipes, and multi-pane windows.
OVERLAY_TRANSITIONS = ("inset", "wipe", "panels") + SUBJECT_TYPES


def enabled(spec, skill_id):
    """True unless this template explicitly turned the skill off."""
    if not isinstance(spec, dict):
        return True
    chosen = spec.get("editing_skills")
    if not isinstance(chosen, dict) or skill_id not in chosen:
        return True
    return bool(chosen[skill_id])


def any_off(spec):
    return any(not enabled(spec, s["id"]) for s in CATALOG)


def _drop_types(spec, types):
    spec["transitions"] = [t for t in spec.get("transitions") or [] if t.get("type") not in types]


def _flatten_cuts(spec):
    """One clip across the whole reel: the copied cut list is not applied."""
    slots = spec.get("slots") or []
    n = int(spec.get("n_frames") or 0)
    spec["transitions"] = []
    if not slots or n <= 0:
        return
    base = next((s for s in slots if (s.get("fill") or {}).get("path")), slots[0])
    one = copy.deepcopy(base)
    one["start"] = 0
    one["end"] = n
    one["index"] = 0
    fps = spec.get("fps")
    if not fps and spec.get("fps_num") and spec.get("fps_den"):
        fps = spec["fps_num"] / spec["fps_den"]
    if fps:
        if "t0" in one:
            one["t0"] = 0.0
        if "t1" in one:
            one["t1"] = round(n / fps, 3)
        if "duration" in one:
            one["duration"] = round(n / fps, 3)
    if "frames" in one:
        one["frames"] = n
    spec["slots"] = [one]


def prepare(spec):
    """A spec for this render. The same object when every skill is on."""
    if not isinstance(spec, dict) or not any_off(spec):
        return spec
    out = copy.deepcopy(spec)
    if not enabled(out, "cuts"):
        _flatten_cuts(out)
    if not enabled(out, "audio"):
        au = dict(out.get("audio") or {})
        au["use_original"] = False
        au["swap"] = None
        au["snap_beats"] = False
        out["audio"] = au
    if not enabled(out, "captions"):
        out["text"] = []
    if not enabled(out, "overlays"):
        out["overlays"] = []
        out["pip"] = []
        _drop_types(out, OVERLAY_TRANSITIONS)
    if not enabled(out, "people"):
        _drop_types(out, SUBJECT_TYPES)
        for t in out.get("transitions") or []:
            t.pop("stroke", None)
    if not enabled(out, "zoom"):
        for s in out.get("slots") or []:
            s["zoom"] = []
    if not enabled(out, "pan"):
        for s in out.get("slots") or []:
            if s.get("pan"):
                s["pan_off"] = True
    if not enabled(out, "speed"):
        for s in list(out.get("slots") or []) + list(out.get("overlays") or []):
            s["speed"] = None
            if "speed_kind" in s:
                s["speed_kind"] = "normal"
    if not enabled(out, "fades"):
        out["fades"] = []
        out["fx"] = [e for e in out.get("fx") or [] if e.get("type") != "fade"]
        _drop_types(out, ("dissolve",))
    if not enabled(out, "whip"):
        out["fx"] = [e for e in out.get("fx") or [] if e.get("type") != "whip"]
    if not enabled(out, "flash"):
        out["fx"] = [e for e in out.get("fx") or [] if e.get("type") != "flash"]
    if not enabled(out, "music"):
        au = dict(out.get("audio") or {})
        au["snap_beats"] = False
        out["audio"] = au
    if not enabled(out, "color"):
        out["grade"] = {}
        for s in out.get("slots") or []:
            if isinstance(s.get("grade"), dict):
                s["grade"] = dict(s["grade"], match_original=False)
    if not enabled(out, "text_anim"):
        for it in out.get("text") or []:
            it["animation"] = {"type": "none"}
    if not enabled(out, "hud"):
        out["effects"] = None
    if not enabled(out, "cards"):
        for o in out.get("overlays") or []:
            if o.get("kind") == "card":
                o["kind"] = "graphic"
    if not enabled(out, "social"):
        for o in out.get("overlays") or []:
            o.pop("chrome", None)
    if not enabled(out, "layout"):
        out["canvas"] = None
        for o in out.get("overlays") or []:
            o.pop("shape", None)
            o.pop("backdrop", None)
        _drop_types(out, ("panels",))
    return out
