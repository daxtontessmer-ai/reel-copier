"""Layer 1b: turn Layer 1's cut list into a blank template of slots.

Slot lengths are kept in whole frames of the reference (so 24.30 s at 30 fps stays exactly
729 frames). Seconds are derived from frames, never the other way round, so the rendered
cuts land on the same frames as the reference and a song added in Instagram lines up.

Template JSON (adds a `template` section next to Layer 1's `timing` section):

    "template": {
      "width": 1080, "height": 1920, "fps": "30/1", "frames": 729, "duration": 24.3,
      "slots": [{"index": 1, "start": 0.0, "end": 2.5, "length": 2.5,
                 "start_frame": 0, "frames": 75, "placeholder": "#3b82f6",
                 "fill": null | {"path": "...", "kind": "video"|"photo", "in": 0.0}}, ...],
      "end_card": {"enabled": true, "duration": 2.0, "text": "...", "background": "#111111",
                   "text_color": "#ffffff", "logo": null, "audio": null}
    }
"""

import json
import os
import subprocess
import sys

from . import media

PHASE01_CLI = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..",
                                            "phase-01-layer1-cuts", "reelcopier.py"))
END_CARD_SECONDS = 2.0
DEFAULT_END_TEXT = "Your Brand"
PALETTE = ["#2563eb", "#db2777", "#16a34a", "#ea580c", "#7c3aed", "#0891b2",
           "#ca8a04", "#dc2626", "#4f46e5", "#059669", "#c026d3", "#65a30d"]


class TemplateError(ValueError):
    pass


def cuts_from_video(video):
    """Run Layer 1 (phase-01, read-only) on a video and return its template JSON."""
    res = subprocess.run([sys.executable, PHASE01_CLI, "cuts", os.path.abspath(video), "--json"],
                         capture_output=True, text=True, cwd=os.path.dirname(PHASE01_CLI))
    if res.returncode != 0:
        raise TemplateError(f"Layer 1 cut detection failed: {res.stderr.strip()}")
    return json.loads(res.stdout)


def _timing_section(cuts):
    timing = cuts.get("timing", cuts)
    for key in ("fps", "frames", "clips"):
        if key not in timing:
            raise TemplateError(f"cuts JSON has no '{key}' (expected Layer 1 output)")
    return timing


def build(cuts, end_text=DEFAULT_END_TEXT, fps=None):
    """Cuts JSON (Layer 1 output, full or just its `timing` section) -> template JSON.

    `fps` may be an exact rate string like "30000/1001" (from ffprobe); otherwise the
    float in the cuts JSON is snapped to the nearest x/1001 or integer rate.
    """
    timing = _timing_section(cuts)
    rate = media.fps_fraction(fps if fps is not None else timing["fps"])
    total = int(timing["frames"])
    clips = sorted(timing["clips"], key=lambda c: c["start_frame"])
    if not clips:
        raise TemplateError("cuts JSON has no clips")

    starts = [int(c["start_frame"]) for c in clips]
    if starts[0] != 0 or len(set(starts)) != len(starts):
        raise TemplateError("clips must start at frame 0 and have distinct start frames")
    bounds = starts + [total]
    slots = []
    for i, c in enumerate(clips):
        f0, f1 = bounds[i], bounds[i + 1]
        if f1 <= f0:
            raise TemplateError(f"clip {i + 1} has no frames")
        slots.append({
            "index": i + 1,
            "start_frame": f0,
            "frames": f1 - f0,
            "start": round(float(f0 / rate), 4),
            "end": round(float(f1 / rate), 4),
            "length": round(float((f1 - f0) / rate), 4),
            "placeholder": PALETTE[i % len(PALETTE)],
            "fill": None,
        })

    template = {k: v for k, v in cuts.items() if k != "template"} if "timing" in cuts else {
        "version": 1, "source": timing.get("video", ""), "timing": timing}
    template["template"] = {
        "width": int(timing.get("width") or 1080),
        "height": int(timing.get("height") or 1920),
        "fps": f"{rate.numerator}/{rate.denominator}",
        "frames": total,
        "duration": round(float(total / rate), 4),
        "slots": slots,
        "end_card": {
            "enabled": True,
            "duration": END_CARD_SECONDS,
            "text": end_text,
            "background": "#111111",
            "text_color": "#ffffff",
            "logo": None,
            "audio": None,
        },
    }
    return template


def fps_of(template):
    return media.fps_fraction(template["template"]["fps"])


def end_card_frames(template):
    card = template["template"]["end_card"]
    if not card.get("enabled", True):
        return 0
    return int(round(card.get("duration", END_CARD_SECONDS) * fps_of(template)))


def total_frames(template):
    return template["template"]["frames"] + end_card_frames(template)


def get_slot(template, index):
    slots = template["template"]["slots"]
    if not 1 <= int(index) <= len(slots):
        raise TemplateError(f"slot {index} does not exist (1..{len(slots)})")
    return slots[int(index) - 1]


def fill(template, index, path, in_point=0.0):
    """Put a clip or photo in a slot. Returns a list of human-readable warnings."""
    slot = get_slot(template, index)
    if in_point < 0:
        raise TemplateError("in-point must be >= 0")
    if not os.path.isfile(path):
        raise TemplateError(f"no such file: {path}")
    kind = media.kind_of(path)
    if kind == "audio":
        raise TemplateError(f"{os.path.basename(path)} is audio, not a photo or video")
    slot["fill"] = {"path": os.path.abspath(path), "kind": kind, "in": round(float(in_point), 4)}
    warnings = []
    if kind == "video":
        try:
            dur = media.probe(path)["duration"]
        except (subprocess.CalledProcessError, KeyError, ValueError):
            dur = 0.0
        need = slot["length"] + in_point
        if dur and dur + 1e-6 < need:
            warnings.append(f"slot {index}: clip is {dur:.2f}s but needs {need:.2f}s "
                            f"(from in-point {in_point:.2f}s); its last frame will be held")
    return warnings


def clear(template, index):
    get_slot(template, index)["fill"] = None


def summary(template):
    """Plain-text slot list for the terminal."""
    t = template["template"]
    lines = [f"{template.get('source', '')}: {len(t['slots'])} slots, {t['duration']:.2f}s "
             f"({t['frames']} frames @ {t['fps']} fps, {t['width']}x{t['height']})",
             "  slot   start    end   length  frames  fill"]
    for s in t["slots"]:
        f = s["fill"]
        what = (f"{os.path.basename(f['path'])} ({f['kind']}, in {f['in']:.2f}s)" if f
                else f"empty -> placeholder {s['placeholder']}")
        lines.append(f"  {s['index']:>4} {s['start']:>7.2f} {s['end']:>6.2f} {s['length']:>7.2f}s "
                     f"{s['frames']:>6}  {what}")
    card = t["end_card"]
    if card.get("enabled", True):
        lines.append(f"  end  {t['duration']:>7.2f} {t['duration'] + card['duration']:>6.2f} "
                     f"{card['duration']:>7.2f}s {end_card_frames(template):>6}  end card: "
                     f"\"{card['text']}\"")
    beats = template.get("beats")
    if beats:
        lines.append(f"  beats: song start {beats['song_start']}s, ~{beats['bpm']} bpm, "
                     f"{len(beats['onsets'])} onsets")
    return "\n".join(lines)


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(template, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(template, f, indent=2)
