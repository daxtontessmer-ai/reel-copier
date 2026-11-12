"""Hooks: the first seconds that make someone keep watching. A small library at the repo root, `hooks/`:

  hooks/words.json        word hooks: lines to put on screen in the first seconds (starter lines, lines added by
                          the user, and each template's own opening words as reference)
  hooks/video/index.json  video hooks: the opening of every template, measured (cuts, pace, text-first or
                          visual-first, transitions, speed ramps, zoom, motion) with labels and tips

What a hook can do to a render:
  add_text_hook(tpl, line)            the line on screen from frame 0, sized to read, in the platform's safe area,
                                      clear of the template's own words, held long enough to read (~3.3 words/s)
  extract(template_dir, out_dir)      a short self-contained template of a template's opening (its hook), which
                                      renders with the user's clips like any template (`reelcopier16.py auto`)
  join(hook_mp4, body_mp4, out)       the rendered hook in front of any reel (scaled / padded to the reel's size)

`check_text_hook(tpl, mp4)` is the render check: the hook's words are drawn on frame 0..end and readable.
"""
import copy
import json
import os
import re
import shutil
import subprocess
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
LIB = os.environ.get("RC_HOOKS_DIR") or os.path.join(REPO, "hooks")
TEMPLATES = os.path.join(os.path.dirname(HERE), "templates")

WORDS_PER_SECOND = 3.3          # on-screen reading speed most people manage on a phone
MIN_HOLD, MAX_HOLD = 1.5, 4.0   # a hook line is up long enough to read, and gone before it drags
HOOK_WINDOW = 3.0               # seconds most viewers decide in
SAFE_TOP, SAFE_BOTTOM = 0.12, 0.22   # share of a vertical frame under the app's header / caption + buttons
STYLES = ("curiosity", "story", "stakes", "contrarian", "pov", "question", "challenge", "list", "confession")


# ---------------------------------------------------------------- the library files

def _path(*p):
    return os.path.join(LIB, *p)


def load_words():
    p = _path("words.json")
    if not os.path.exists(p):
        return {"version": 1, "lines": []}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save_words(d):
    os.makedirs(LIB, exist_ok=True)
    tmp = _path("words.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, _path("words.json"))


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48] or "hook"


def add_words(text, style="curiosity", why="", tags=(), source="user"):
    """Add a word hook (dedup on the words, case and punctuation aside). Returns the entry."""
    text = " ".join((text or "").split())
    if not text:
        raise ValueError("empty hook line")
    if style not in STYLES:
        raise ValueError(f"style must be one of {', '.join(STYLES)}")
    d = load_words()
    key = _slug(text)
    for e in d["lines"]:
        if _slug(e["text"]) == key:
            return e
    ids = {e["id"] for e in d["lines"]}
    hid, n = key, 2
    while hid in ids:
        hid, n = f"{key}-{n}", n + 1
    e = {"id": hid, "text": text, "style": style, "why": why, "tags": list(tags), "source": source,
         "added": time.strftime("%Y-%m-%d")}
    d["lines"].append(e)
    save_words(d)
    return e


def remove_words(hid):
    d = load_words()
    n = len(d["lines"])
    d["lines"] = [e for e in d["lines"] if e["id"] != hid]
    save_words(d)
    return n != len(d["lines"])


def find_words(hid_or_text):
    for e in load_words()["lines"]:
        if e["id"] == hid_or_text:
            return e
    return None


def load_video():
    p = _path("video", "index.json")
    if not os.path.exists(p):
        return {"version": 1, "hooks": []}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- what a template's opening does

def _fps(tpl):
    return float(tpl.get("fps") or tpl["fps_num"] / tpl["fps_den"])


def hook_end(tpl, window=HOOK_WINDOW):
    """The frame the hook ends on: the first cut between 1.5 s and window + 0.6 s nearest the window, else the
    window itself (a long opening shot is cut mid-shot)."""
    fps = _fps(tpl)
    cuts = [s["start"] for s in tpl["slots"][1:]]
    lo, hi, want = int(1.5 * fps), int((window + 0.6) * fps), int(round(window * fps))
    near = [c for c in cuts if lo <= c <= hi]
    if near:
        return min(near, key=lambda c: abs(c - want))
    return min(want, tpl["n_frames"])


def _words_in(tpl, f1):
    """(start frame, words) of the template's own text items before f1, in reading order (auto.reading_order:
    by time, then row, then x). A word drawn inside a whole-line item at the same time (DZ0du's typed lines carry
    both) is read once; labels and app text (view counts, handles) are not hook words."""
    from .auto import reading_order
    from .textroles import role_of
    items = [it for it in tpl.get("text", []) if it["start"] < f1 and not it.get("hook")]
    word = lambda it: ((it.get("original_text") if not it.get("user_text") else it.get("text"))  # noqa: E731
                       or it.get("text") or "").strip()
    lines = [it for it in items if it.get("line_item")]
    out = []
    for i in reading_order(items):
        it = items[i]
        w = word(it)
        if not w or role_of(it) in ("label", "ui"):
            continue
        if not it.get("line_item") and any(ln["start"] == it["start"] and _overlap(ln["box"], it["box"]) > 0
                                           and w.lower() in word(ln).lower() for ln in lines):
            continue
        out.append((it["start"], w))
    return out


def opening_line(tpl, f1=None):
    """The template's own opening words, in on-screen order (reference only: never drawn into a render)."""
    f1 = f1 or hook_end(tpl)
    ws = _words_in(tpl, f1)
    line = " ".join(w for _, w in ws)
    return re.sub(r"\s+", " ", line).strip()


def analyze(tpl):
    """Measure a template's hook. Everything comes from the template's analysis (cuts, text items, transitions,
    fx, speed, motion), not from a guess."""
    fps = _fps(tpl)
    f1 = hook_end(tpl)
    w3 = int(round(HOOK_WINDOW * fps))
    cuts = [s["start"] for s in tpl["slots"][1:] if s["start"] < w3]
    first_cut = tpl["slots"][1]["start"] / fps if len(tpl["slots"]) > 1 else tpl["n_frames"] / fps
    text = [it for it in tpl.get("text", []) if it["start"] < f1]
    first_text = min((it["start"] for it in text), default=None)
    words = _words_in(tpl, f1)
    nwords = sum(len(w.split()) for _, w in words)
    trans = [t for t in tpl.get("transitions", []) if t["start"] < f1]
    fx = [x for x in tpl.get("fx", []) if x.get("start", 0) < f1 and x.get("type") not in ("cut",)]
    ramps = [s for s in tpl["slots"] if s["start"] < f1 and s.get("speed_kind") not in (None, "normal")]
    ovs = [o for o in tpl.get("overlays", []) if o.get("frame0", 0) < f1]
    mo = tpl.get("motion") or []

    def flow(a, b):
        v = [m.get("flow", 0.0) for m in mo[a:b] if isinstance(m, dict)]
        return float(np.mean(v)) if v else 0.0
    open_flow, all_flow = flow(0, f1), flow(0, len(mo))
    roles = {s.get("role") for s in tpl["slots"] if s["start"] < f1}
    aroll = any(0 in g.get("slots", []) for g in tpl.get("groups", []))
    feats = {
        "seconds": round(f1 / fps, 2),
        "end_frame": f1,
        "first_cut_s": round(first_cut, 2),
        "cuts_in_3s": len(cuts),
        "cuts_per_s": round(len(cuts) / HOOK_WINDOW, 2),
        "text_first": first_text is not None and first_text <= 0.3 * fps,
        "first_text_s": None if first_text is None else round(first_text / fps, 2),
        "words": nwords,
        "words_per_s": round(nwords / max(0.5, f1 / fps), 2),
        "transitions": sorted({t.get("type") for t in trans}),
        "effects": sorted({x.get("type") for x in fx}),
        "speed_ramps": sorted({s.get("speed_kind") for s in ramps}),
        "overlays": len(ovs),
        "talking_head": aroll,
        "motion_open": round(open_flow, 3),
        "motion_vs_reel": round(open_flow / all_flow, 2) if all_flow > 1e-6 else None,
        "roles": sorted(r for r in roles if r),
    }
    return {"features": feats, "labels": labels(feats), "tips": tips(feats)}


def labels(f):
    out = ["text-first" if f["text_first"] else "visual-first"]
    if f["cuts_in_3s"] >= 3:
        out.append("rapid-fire montage")
    elif f["cuts_in_3s"] == 0:
        out.append("single shot")
    if f["talking_head"]:
        out.append("talking head")
    if f["speed_ramps"]:
        out.append("speed ramp")
    if any(t in ("cutout", "layered", "carry", "matte", "panes") for t in f["transitions"]):
        out.append("subject reveal")
    if any(x in ("whip", "flash", "glitch") for x in f["effects"]):
        out.append("whip / flash")
    if any(x in ("zoom", "punch-in") for x in f["effects"]):
        out.append("punch-in")
    if f["overlays"]:
        out.append("picture-in-picture")
    if f["words_per_s"] > 4.0:
        out.append("dense words")
    return out


def tips(f):
    t = []
    if f["text_first"]:
        t.append(f"Words are on screen by {f['first_text_s']} s: lead with the hook line, not a caption.")
    else:
        t.append("The picture does the work: open on your most striking moment (motion, a face, a view).")
        t.append("A word hook on top still helps people watching muted: keep it under 10 words.")
    if f["cuts_in_3s"] >= 3:
        t.append(f"{f['cuts_in_3s']} cuts in 3 s: pick short, different-looking moments; no two from the same spot.")
    elif f["cuts_in_3s"] == 0:
        t.append(f"One shot holds {f['first_cut_s']} s: it must move or change on its own (walk-in, reveal, pan).")
    if f["speed_ramps"]:
        t.append("The opening shot ramps speed: a clip with real motion sells it; a still frame looks frozen.")
    if f["talking_head"]:
        t.append("Talking head: say the hook line in the first second, eyes to camera.")
    if f["words_per_s"] > 4.0:
        t.append(f"{f['words_per_s']} words/s is faster than most people read: shorten your line.")
    return t


# ---------------------------------------------------------------- word hooks on a render

def reading_seconds(line):
    n = len(line.split())
    return max(MIN_HOLD, min(MAX_HOLD, 0.5 + n / WORDS_PER_SECOND))


def _lines(text, size, font, maxw, tracking=0.0):
    from . import textrender as tr
    words, rows, cur = text.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if cur and tr.draw_ink(trial, size, tracking, font).width > maxw:
            rows.append(cur)
            cur = w
        else:
            cur = trial
    if cur:
        rows.append(cur)
    return rows


def _busy(tpl, f0, f1):
    """Boxes of the template's own words on screen between f0 and f1 (shown ones only)."""
    return [it["box"] for it in tpl.get("text", []) if not it.get("hook") and not it.get("hidden")
            and (it.get("text") or "").strip() and it["start"] < f1 and it["end"] > f0]


def _overlap(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def remove_text_hook(tpl):
    tpl["text"] = [it for it in tpl.get("text", []) if not it.get("hook")]
    tpl.pop("hook", None)


def add_text_hook(tpl, line, seconds=None, place="auto", font=None, rgb=(255, 255, 255), animation="pop",
                  outline=True):
    """Put a hook line on screen from frame 0. Returns the items added (also in tpl["text"], flagged hook=True).

    Size: ~8.5 % of the frame's short side per line, smaller until it fits in 3 lines at 86 % of the width.
    Place: "top" (just under the app header), "middle", or "auto" = the one of those clear of the template's own
    words at that time (a vertical reel keeps out of the bottom 22 %: caption + buttons).
    Time: reading time for its words (3.3 words/s, 1.5-4 s), or `seconds`.
    Look: white with a solid black outline (6 % of the size) so it reads over sky, snow or a dark cabin alike;
    outline=False leaves the render's automatic contrast (soft halo / outline only when needed)."""
    from . import textrender as tr
    line = " ".join((line or "").split())
    if not line:
        raise ValueError("empty hook line")
    remove_text_hook(tpl)
    W, H = tpl["w"], tpl["h"]
    fps = _fps(tpl)
    font = font or tr.DEFAULT_FONT
    hold = float(seconds) if seconds else reading_seconds(line)
    # gone 3 frames before a short template ends (a video hook): the line never runs into the reel behind it
    f1 = min(tpl["n_frames"] - 3 if tpl["n_frames"] < (hold + 0.5) * fps else tpl["n_frames"],
             max(1, int(round(hold * fps))))
    size = max(18, int(round(0.085 * min(W, H))))
    maxw = int(0.86 * W)
    rows = _lines(line, size, font, maxw)
    while len(rows) > 3 and size > 18:
        size = int(size * 0.9)
        rows = _lines(line, size, font, maxw)
    inks = [tr.draw_ink(r, size, 0.0, font) for r in rows]
    gap = int(0.28 * size) + (2 * max(3, int(round(0.06 * size))) if outline else 0)
    block_h = sum(i.height for i in inks) + gap * (len(inks) - 1)
    vertical = H > W
    top = int((SAFE_TOP if vertical else 0.08) * H)
    bottom = int((1 - (SAFE_BOTTOM if vertical else 0.10)) * H)
    cands = {"top": top, "middle": max(top, int(0.42 * H - block_h / 2))}
    busy = _busy(tpl, 0, f1)
    if place == "auto":
        def cost(y):
            box = [int((W - maxw) / 2), y, int((W + maxw) / 2), y + block_h]
            return sum(_overlap(box, b) for b in busy)
        place = min(("top", "middle"), key=lambda k: (cost(cands[k]), k != "top"))
    y = min(cands.get(place, top), bottom - block_h)
    items = []
    for r, ink in zip(rows, inks):
        x0 = int(round((W - ink.width) / 2))
        it = {"text": r, "box": [x0, y, x0 + ink.width, y + ink.height], "font": font, "size": size,
              "tracking": 0.0, "lock_box": True, "rgb": list(rgb), "start": 0, "end": f1, "shot_end": f1,
              "auto_contrast": not outline, "user_text": True, "hook": True, "label": "hook",
              "animation": {"type": animation, "frames": 4} if animation and animation != "none" else {"type": "none"}}
        if outline:
            it["outline"] = {"width": max(3, int(round(0.06 * size))), "rgb": [0, 0, 0]}
        items.append(it)
        y += ink.height + gap
    tpl.setdefault("text", []).extend(items)
    tpl["hook"] = {"text": line, "seconds": round(f1 / fps, 2), "place": place, "size": size, "rows": len(rows),
                   "clear_of_template_words": all(_overlap(it["box"], b) == 0 for it in items for b in busy)}
    return items


def check_text_hook(tpl, mp4):
    """The hook line is drawn and gone on time: edge density inside the hook's box near its start, middle and end
    against 2 frames after it ends (the words are gone there, the footage is the same shot). Also: is it shown long
    enough to read (<= 3.3 words/s + slack). Returns (pass, detail)."""
    import cv2
    from .frames import read_frames
    items = [it for it in tpl.get("text", []) if it.get("hook")]
    if not items:
        return True, {"skipped": "no hook"}
    fps = _fps(tpl)
    f_end = items[0]["end"]
    x0 = min(it["box"][0] for it in items); y0 = min(it["box"][1] for it in items)
    x1 = max(it["box"][2] for it in items); y1 = max(it["box"][3] for it in items)
    from itertools import islice
    fr = list(islice(read_frames(mp4), f_end + 3))
    if len(fr) <= f_end + 2:
        return False, {"error": f"render has {len(fr)} frames, hook ends at {f_end}"}
    W = tpl["w"]; s = fr[0].shape[1] / W

    outlined = all(it.get("outline") for it in items)
    k3 = np.ones((7, 7), np.uint8)

    def ink(i):
        reg = fr[i][int(y0 * s):int(y1 * s), int(x0 * s):int(x1 * s)]
        if outlined:
            # the hook's own look: near-white letters with a near-black rim right against them (photos and
            # footage rarely put pure white next to pure black over a whole text box)
            white = (reg.min(axis=2) > 215).astype(np.uint8)
            black = cv2.dilate((reg.max(axis=2) < 45).astype(np.uint8), k3)
            return float((white & black).mean())
        e = cv2.Canny(cv2.cvtColor(reg, cv2.COLOR_RGB2GRAY), 80, 200)
        return float((e > 0).mean())
    on = [ink(i) for i in (min(4, f_end - 1), f_end // 2, max(0, f_end - 2))]
    off = ink(min(len(fr) - 1, f_end + 2))
    ok = min(on) > max(0.01, 3 * off) if outlined else (min(on) > max(0.02, 1.4 * off))
    return ok, {"ink_on": [round(v, 3) for v in on], "ink_after": round(off, 3), "frames": f_end,
                "seconds": round(f_end / fps, 2), "readable": len(tpl["hook"]["text"].split()) / max(0.1, f_end / fps)
                <= WORDS_PER_SECOND + 0.6}


# ---------------------------------------------------------------- video hooks: a template's opening as its own template

def trim(tpl, n):
    """The template cut to its first n frames (a new dict): slots, transitions, effects, text, overlays, motion."""
    t = copy.deepcopy(tpl)
    fps = _fps(t)
    slots = [s for s in t["slots"] if s["start"] < n]
    last = slots[-1]
    if last["end"] > n:
        old = max(1, last["end"] - last["start"])
        last["end"] = n
        new = n - last["start"]
        last["duration"] = round(new / fps, 4)
        if "t1" in last:
            last["t1"] = round(n / fps, 4)
        if isinstance(last.get("frames"), int):
            last["frames"] = new
        if last.get("needs_seconds"):
            last["needs_seconds"] = round(last["needs_seconds"] * new / old, 4)
    keep = {s["index"] for s in slots}
    t["slots"] = slots
    t["transitions"] = [x for x in t.get("transitions", []) if x["end"] <= n and x.get("to_slot", 0) in keep]
    t["hidden_cuts"] = [c for c in t.get("hidden_cuts", []) if c < n]
    for k in ("fx", "timeline"):
        t[k] = [x for x in t.get(k, []) if x.get("start", 0) < n and x.get("end", 0) <= n and x.get("cut", 0) < n]
    text = []
    for it in t.get("text", []):
        if it["start"] < n:
            it["end"] = min(it["end"], n)
            if "shot_end" in it:
                it["shot_end"] = min(it["shot_end"], n)
            text.append(it)
    t["text"] = text
    for k in ("overlays", "pip"):
        out = []
        for o in t.get(k, []) or []:
            if o.get("frame0", 0) >= n:
                continue
            o["frame1"] = min(o.get("frame1", n), n)
            if "t1" in o:
                o["t1"] = round(o["frame1"] / fps, 4)
            if o.get("appear"):
                o["appear"] = [[a, min(b, n)] for a, b in o["appear"] if a < n]
            if o.get("keys"):
                ks = [kk for kk in o["keys"] if kk.get("frame", 0) < n]
                o["keys"] = ks or o["keys"][:1]
            out.append(o)
        if k in t:
            t[k] = out
    t["groups"] = [dict(g, slots=[i for i in g["slots"] if i in keep]) for g in t.get("groups", [])]
    t["groups"] = [g for g in t["groups"] if g["slots"]]
    if isinstance(t.get("motion"), list):
        t["motion"] = t["motion"][:n]
    t["n_frames"] = n
    t["duration"] = round(n / fps, 4)
    return t


def extract(template_dir, out_dir, seconds=None):
    """A template's hook as its own template folder (fonts, glyphs, mattes, audio, thumbs copied; renders with
    `reelcopier16.py auto <out_dir> <clips>`). Returns out_dir."""
    with open(os.path.join(template_dir, "template.json")) as f:
        tpl = json.load(f)
    n = hook_end(tpl, seconds or HOOK_WINDOW)
    if os.path.exists(out_dir):
        shutil.rmtree(out_dir)
    shutil.copytree(template_dir, out_dir, ignore=shutil.ignore_patterns("renders", "media", "browser-previews",
                                                                       ".regress", "*.mp4"))
    t = trim(tpl, n)
    t["id"] = f"{tpl.get('id') or os.path.basename(template_dir)}-hook"
    t["name"] = f"Hook from {tpl.get('id')} (first {n / _fps(tpl):.2f} s)"
    t["hook_of"] = {"template": tpl.get("id"), "frames": [0, n]}
    with open(os.path.join(out_dir, "template.json"), "w") as f:
        json.dump(t, f)
    return out_dir


def _probe(p):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,r_frame_rate", "-of", "json", p], capture_output=True, text=True,
                         check=True).stdout
    s = json.loads(out)["streams"][0]
    a, b = s["r_frame_rate"].split("/")
    has_audio = bool(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                                     "stream=index", "-of", "csv=p=0", p], capture_output=True, text=True).stdout.strip())
    return int(s["width"]), int(s["height"]), float(a) / float(b), has_audio


def join(hook_mp4, body_mp4, out, xfade=0.12):
    """hook then body, one file at the body's size and frame rate. The hook is scaled to cover the body's frame
    (cropped, never stretched); the two audio tracks meet with a short crossfade."""
    W, H, fps, _ = _probe(body_mp4)
    _, _, _, ha = _probe(hook_mp4)
    _, _, _, ba = _probe(body_mp4)
    v = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={fps:.5f},setsar=1,format=yuv420p[v0];"
         f"[1:v]fps={fps:.5f},setsar=1,format=yuv420p[v1];[v0][v1]concat=n=2:v=1:a=0[v]")
    if ha and ba:
        a = f"[0:a]aresample=48000[a0];[1:a]aresample=48000[a1];[a0][a1]acrossfade=d={xfade}[a]"
        maps = ["-map", "[v]", "-map", "[a]"]
        fc = v + ";" + a
    elif ba:
        fc = v + f";[1:a]aresample=48000,adelay={int(_dur(hook_mp4) * 1000)}:all=1[a]"
        maps = ["-map", "[v]", "-map", "[a]"]
    else:
        fc, maps = v, ["-map", "[v]"]
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", hook_mp4, "-i", body_mp4, "-filter_complex", fc] + maps +
                   ["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart", out], check=True)
    return out


def _dur(p):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p],
                                capture_output=True, text=True, check=True).stdout.strip())


# ---------------------------------------------------------------- the library index from the shipped templates

def build_video_index(templates_dir=TEMPLATES):
    """Measure the hook of every video template and write hooks/video/index.json; also adds each template's own
    opening words to words.json as reference lines (source template:<id>), so the library grows with every reel
    copied. Returns the index."""
    hooks = []
    for name in sorted(os.listdir(templates_dir)):
        p = os.path.join(templates_dir, name, "template.json")
        if not os.path.exists(p):
            continue
        with open(p) as f:
            tpl = json.load(f)
        if not tpl.get("slots"):
            continue                     # carousels: no opening seconds
        a = analyze(tpl)
        line = opening_line(tpl)
        hooks.append({"id": tpl.get("id") or name, "template": name, "size": [tpl["w"], tpl["h"]],
                      "fps": round(_fps(tpl), 3), **a, "opening_words": line})
        if line and len(line.split()) >= 3:
            d = load_words()
            if not any(e.get("source") == f"template:{name}" for e in d["lines"]):
                add_words(line, style="story" if a["features"]["text_first"] else "curiosity",
                          why="the original reel's own opening words (reference: write your own version)",
                          tags=["reference", name], source=f"template:{name}")
    idx = {"version": 1, "built": time.strftime("%Y-%m-%d %H:%M"), "hooks": hooks}
    os.makedirs(_path("video"), exist_ok=True)
    with open(_path("video", "index.json"), "w", encoding="utf-8") as f:
        json.dump(idx, f, indent=1, ensure_ascii=False)
        f.write("\n")
    return idx


def rank_video_hooks(goal=None):
    """Video hooks, the busiest openings first (cuts + subject reveals + ramps + text-first), or filtered by a label."""
    hs = load_video()["hooks"]
    if goal:
        hs = [h for h in hs if goal in h["labels"]]

    def score(h):
        f = h["features"]
        return (f["cuts_in_3s"] + 2 * ("subject reveal" in h["labels"]) + bool(f["speed_ramps"])
                + bool(f["text_first"]) + (f["motion_vs_reel"] or 0))
    return sorted(hs, key=score, reverse=True)


def summary_text():
    d, v = load_words(), load_video()
    out = [f"Word hooks ({len(d['lines'])}):"]
    for st in STYLES:
        rows = [e for e in d["lines"] if e["style"] == st]
        if rows:
            out.append(f"  {st}:")
            out += [f"    [{e['id']}] {e['text']}" + ("  (reference)" if e["source"].startswith("template:") else "")
                    for e in rows]
    out.append(f"\nVideo hooks ({len(v['hooks'])}):")
    for h in rank_video_hooks():
        f = h["features"]
        out.append(f"  {h['id']}: {f['seconds']} s, {', '.join(h['labels'])}; cuts in 3 s {f['cuts_in_3s']}, "
                   f"first cut {f['first_cut_s']} s" + (f"; words: \"{h['opening_words']}\"" if h["opening_words"] else ""))
    return "\n".join(out)
