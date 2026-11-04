"""Fill a template from a folder of the user's media, with no one choosing anything.

plan(tpl, media) puts a clip (and the part of it to use, and where to crop it) in every slot and footage layer:

* A-roll groups (footage that keeps coming back, e.g. a talking head) get the clip that looks most like a
  talking head (`media.talking`). If it is long enough the slots stay in sync like the original (one in-point
  offset for all); if not, each slot gets its own best stretch of it, in order.
* Photo slots and photo layers get photos (best first, each used once before any repeats). With no photos,
  a video's best frame range is used.
* Every other video slot / layer gets the best stretch of any clip for its length (at its speed curve):
  sample scores (not dark, sharp, motion, subject) averaged over the window, minus a penalty for reusing
  the same clip back to back or the same part of a clip, so the B-roll varies. A slot that a cut-out
  transition reveals prefers a window that starts with a person in it (the matte is cut from that person).
* Crops: a landscape clip in a portrait slot (or a box of another shape) is cropped around the subject
  (face, else where the picture moves) instead of the centre.

words(tpl, text) swaps the template's words for the user's: never the original reel's words.
"""
import json
import os
import re

import numpy as np

from . import media as md
from . import textrender as tr

REUSE_SAME_CLIP_BACK_TO_BACK = 0.25
REUSE_OVERLAP = 0.6
REUSE_PER_USE = 0.04


def _window(m, t0, dur):
    s = m["samples"]
    a, b = int(t0 * md.SAMPLE_FPS), max(int(t0 * md.SAMPLE_FPS) + 1, int(np.ceil((t0 + dur) * md.SAMPLE_FPS)))
    w = s[a:min(b, len(s))]
    return w


def window_score(m, t0, dur):
    w = _window(m, t0, dur)
    if not w:
        return -1.0
    sc = np.array([x["score"] for x in w])
    # one dark/blurry moment hurts more than the mean says: blend in the worst tenth
    return float(0.7 * sc.mean() + 0.3 * np.percentile(sc, 10))


def face_share(m, t0, dur):
    w = _window(m, t0, dur)
    return float(np.mean([bool(x["face"]) for x in w])) if w else 0.0


def aroll_score(m, t0, dur):
    """An A-roll window: good picture and, above all, the person on camera."""
    return window_score(m, t0, dur) + 0.35 * face_share(m, t0, dur)


def _usable(m):
    return max(0.0, m.get("duration", 0) - 0.15)


def _overlap(a0, a1, b0, b1):
    return max(0.0, min(a1, b1) - max(a0, b0)) / max(1e-6, min(a1 - a0, b1 - b0))


def crop_for(m, t0, dur, box_aspect):
    """Crop fractions [x0, y0, x1, y1] of the source so it fills a box of aspect w/h, centred on the subject."""
    sa = m["w"] / m["h"]
    if abs(sa - box_aspect) < 0.02:
        return None
    w = _window(m, t0, dur) if m["kind"] == "video" else m["samples"]
    cxs = [x["face"][1] for x in w if x.get("face")] or [x["cx"] for x in w] or [0.5]
    cys = [x["face"][2] for x in w if x.get("face")]
    if sa > box_aspect:                                 # source wider: crop the sides
        fw = box_aspect / sa
        cx = float(np.median(cxs))
        cx = 0.5 + 0.8 * (cx - 0.5)                     # lean to the centre a little
        x0 = float(np.clip(cx - fw / 2, 0, 1 - fw))
        return [round(x0, 4), 0.0, round(x0 + fw, 4), 1.0]
    fh = sa / box_aspect                                # source taller: crop top/bottom, keep faces
    cy = float(np.median(cys)) + 0.1 if cys else 0.45
    y0 = float(np.clip(cy - fh / 2, 0, 1 - fh))
    return [0.0, round(y0, 4), 1.0, round(y0 + fh, 4)]


class Planner:
    def __init__(self, tpl, media):
        self.tpl = tpl
        self.videos = [m for m in media if m["kind"] == "video" and _usable(m) > 0.3]
        self.photos = [m for m in media if m["kind"] == "photo"]
        self.audio = [m for m in media if m["kind"] == "audio"]
        self.used = {}              # path -> [(t0, t1)]
        self.photo_uses = {}
        self.last_clip = None
        self.log = []

    # -- videos -------------------------------------------------------------------------------------------
    def best_window(self, dur, prefer_person=False, exclude=(), step=0.25, near=None, people=0):
        best = None
        for m in self.videos:
            if m["path"] in exclude:
                continue
            L = _usable(m)
            d = min(dur, L)
            for t0 in np.arange(0, max(0.0, L - d) + 1e-6, step):
                sc = window_score(m, t0, d)
                if d < dur:
                    sc -= 0.5 * (1 - d / dur)               # clip too short: it will hold its last frame
                if prefer_person:
                    # a cut-out reveals this shot's person: a face must be there at the very start
                    head = _window(m, t0, min(d, 0.5))
                    share = np.mean([bool(x["face"]) for x in head]) if head else 0
                    sc += 0.4 * share - (0.3 if share < 0.5 else 0)
                if people:
                    # nametags need people seen whole (heads in frame): as many as the original shows
                    w_ = _window(m, t0, d)
                    seen = np.mean([min(people, x.get("people", 0)) / people for x in w_]) if w_ else 0
                    sc += 0.6 * seen
                if m["path"] == self.last_clip:
                    sc -= REUSE_SAME_CLIP_BACK_TO_BACK
                for a, b in self.used.get(m["path"], []):
                    sc -= REUSE_OVERLAP * _overlap(t0, t0 + d, a, b)
                sc -= REUSE_PER_USE * len(self.used.get(m["path"], []))
                if near is not None:
                    sc -= 0.02 * abs(t0 - near)
                if best is None or sc > best[0]:
                    best = (sc, m, float(t0))
        return best

    def take(self, m, t0, dur):
        self.used.setdefault(m["path"], []).append((t0, t0 + dur))
        self.last_clip = m["path"]

    # -- photos -------------------------------------------------------------------------------------------
    def best_photo(self, aspect):
        if not self.photos:
            return None
        def key(m):
            sa = m["w"] / m["h"]
            fit = 1 - min(1.0, abs(np.log(sa / aspect)) / 1.5)          # less cropping is better
            return m["quality"] + 0.25 * fit - 0.5 * self.photo_uses.get(m["path"], 0)
        m = max(self.photos, key=key)
        self.photo_uses[m["path"]] = self.photo_uses.get(m["path"], 0) + 1
        return m


def _hud_slots(tpl):
    """Slots with game nametags: {slot index: how many people the original shows}."""
    out = {}
    for nt in (tpl.get("effects") or {}).get("people", []):
        for s in tpl["slots"]:
            if s["start"] < nt["end"] and nt["start"] < s["end"]:
                out[s["index"]] = max(out.get(s["index"], 0), len(nt["people"]))
    return out


def _cutout_targets(tpl):
    """Slots whose people matter: a cut-out reveals them, or game nametags/pearls follow them."""
    out = {t["to_slot"] for t in tpl.get("transitions", []) if t.get("type") == "cutout"}
    for nt in (tpl.get("effects") or {}).get("people", []):
        for s in tpl["slots"]:
            if s["start"] < nt["end"] and nt["start"] < s["end"]:
                out.add(s["index"])
    return out


def plan(tpl, media):
    """Fill tpl's slots and footage overlays in place. Returns a list of human-readable decisions."""
    P = Planner(tpl, media)
    W, H = tpl["w"], tpl["h"]
    slot_aspect = W / H
    cb = (tpl.get("canvas") or {}).get("box")            # slots play inside a box (letterbox / video on a card)
    if cb:
        slot_aspect = (cb[2] - cb[0]) * W / max(1e-6, (cb[3] - cb[1]) * H)
    cut_to = _cutout_targets(tpl)
    hud = _hud_slots(tpl)
    out = []
    if not P.videos and not P.photos:
        raise RuntimeError("no clips or photos found")
    # 1. A-roll groups: the most talking-head-like clip
    done = set()
    for g in tpl.get("groups", []):
        mem = [s for s in tpl["slots"] if s["index"] in g["slots"]]
        cands = sorted(P.videos, key=lambda m: (-m["talking"], -m["quality"]))
        cands = [m for m in cands if not any(m["path"] in u for u in [x for x in done])] or cands
        if not cands:
            continue
        m = cands[0]
        span0 = mem[0]["t0"]
        need = max(s["t0"] - span0 + s.get("needs_seconds", s["duration"]) for s in mem)
        L = _usable(m)
        if L >= need:
            best = None
            for base in np.arange(0, L - need + 1e-6, 0.25):
                sc = np.mean([aroll_score(m, base + s["t0"] - span0, s.get("needs_seconds", s["duration"]))
                              for s in mem])
                if best is None or sc > best[0]:
                    best = (sc, base)
            for s in mem:
                t0 = round(best[1] + s["t0"] - span0, 3)
                _set(s, m, t0, s.get("needs_seconds", s["duration"]), slot_aspect, P)
            out.append(f"{g['name']} ({len(mem)} slots): {_name(m['path'])} "
                       f"(talking-head score {m['talking']}), in sync from {best[1]:.2f} s")
        else:
            # too short to stay in sync: each slot its own best stretch, in story order
            cursor = 0.0
            for s in mem:
                d = min(s.get("needs_seconds", s["duration"]), L)
                cands_t = np.arange(0, max(0.0, L - d) + 1e-6, 0.25)
                def sc_of(t0):
                    v = aroll_score(m, t0, d)
                    for a, b in P.used.get(m["path"], []):
                        v -= REUSE_OVERLAP * _overlap(t0, t0 + d, a, b)
                    return v - (0.05 if t0 + 1e-6 < cursor else 0)
                t0 = float(max(cands_t, key=sc_of))
                _set(s, m, round(t0, 3), d, slot_aspect, P)
                cursor = t0 + d
            out.append(f"{g['name']} ({len(mem)} slots): {_name(m['path'])} "
                       f"(talking-head score {m['talking']}); it is {L:.1f} s, the A-roll needs {need:.1f} s, "
                       f"so each slot gets its own best part")
        done.add(m["path"])
        P.last_clip = None
    # 2. base slots
    for s in tpl["slots"]:
        if s.get("fill"):
            continue
        need = s.get("needs_seconds", s["duration"])
        if s.get("kind") == "photo" and P.photos:
            m = P.best_photo(slot_aspect)
            s["fill"] = {"path": m["path"], "in": 0.0, "auto": True}
            c = crop_for(m, 0, 0, slot_aspect)
            if c:
                s["fill"]["crop"] = c
            out.append(f"slot {s['id']} (photo, {s['duration']:.2f} s): {_name(m['path'])}")
            continue
        b = P.best_window(need, prefer_person=s["index"] in cut_to, people=hud.get(s["index"], 0),
                          exclude={x for x in done} if len(P.videos) > len(done) + 1 else ())
        if b is None:
            m = P.best_photo(slot_aspect)
            s["fill"] = {"path": m["path"], "in": 0.0, "auto": True}
            out.append(f"slot {s['id']}: no video left, photo {_name(m['path'])}")
            continue
        sc, m, t0 = b
        _set(s, m, round(t0, 3), need, slot_aspect, P)
        out.append(f"slot {s['id']} ({s['kind']}, needs {need:.2f} s): {_name(m['path'])} "
                   f"{t0:.2f}-{t0 + need:.2f} s (score {sc:.2f})"
                   + (", a person at the start for the cut-out" if s["index"] in cut_to else ""))
    # 3. footage layers (graphics stay)
    for o in tpl.get("overlays", []):
        if o.get("kind") == "graphic" or o.get("fill"):
            continue
        k = o["keys"][0]
        asp = k["w"] / max(1, k["h"])
        n = sum(b - a for a, b in (o.get("appear") or [[o["frame0"], o["frame1"]]])) / tpl["fps"]
        if o.get("kind") == "photo" and P.photos:
            m = P.best_photo(asp)
            o["fill"] = {"path": m["path"], "in": 0.0, "auto": True}
            c = crop_for(m, 0, 0, asp)
            if c:
                o["fill"]["crop"] = c
            out.append(f"layer {o['id']} (photo box {k['w']}x{k['h']}): {_name(m['path'])}")
            continue
        b = P.best_window(n)
        if b is None:
            continue
        sc, m, t0 = b
        P.take(m, t0, n)
        o["fill"] = {"path": m["path"], "in": round(t0, 3), "auto": True}
        c = crop_for(m, t0, n, asp)
        if c:
            o["fill"]["crop"] = c
        out.append(f"layer {o['id']} (video box {k['w']}x{k['h']}, {n:.2f} s): {_name(m['path'])} "
                   f"{t0:.2f} s")
    return out


def _name(p):
    return re.sub(r"^\d{10,}_", "", os.path.basename(p))


def _set(s, m, t0, need, aspect, P):
    s["fill"] = {"path": m["path"], "in": t0, "auto": True}
    c = crop_for(m, t0, need, aspect)
    if c:
        s["fill"]["crop"] = c
    P.take(m, t0, need)


# -- words ----------------------------------------------------------------------------------------------
def read_words(path):
    """A words file: free text (split into words, in order), or lines `#<n> = text` to set item n directly.
    JSON: {"words": "...", "items": {"3": "text"}}."""
    raw = open(path, encoding="utf-8").read()
    if path.lower().endswith(".json"):
        d = json.loads(raw)
        return d.get("words", "").split(), {int(k): v for k, v in (d.get("items") or {}).items()}
    words, items = [], {}
    for line in raw.splitlines():
        mm = re.match(r"^\s*#(\d+)\s*=\s*(.*)$", line)
        em = re.match(r"^\s*@(name|title|chat)(\d+)\s*=\s*(.*)$", line)
        if em:                     # game HUD words: @name1 = Daxton, @title2 = Lake Tahoe | 1,897 m, @chat1 = ...
            items[f"{em.group(1)}{int(em.group(2))}"] = em.group(3).strip().replace(" | ", "\n")
        elif mm:
            items[int(mm.group(1))] = mm.group(2).strip()
        elif not line.strip().startswith("//"):
            words += line.split()
    return words, items


def strip_original_words(tpl):
    """The template as shipped: no original words. Each item keeps its look/place/timing; its old wording is
    kept only as `original_text` (a hint in the editor, never drawn)."""
    for i, it in enumerate(tpl.get("text", [])):
        if "original_text" not in it:
            it["original_text"] = it.get("text", "")
            it["original_style"] = {k: it.get(k) for k in ("font", "size", "tracking", "lock_box")}
        if not it.get("user_text"):
            it["text"] = ""
    return tpl


def _font_for(it):
    f = it.get("font") or tr.DEFAULT_FONT
    return it.get("font_fallback") or tr.DEFAULT_FONT if f == "original" else f


def reading_order(items):
    """Item indices in reading order: by start time, then row (words whose boxes overlap vertically by half
    their height are one row, whatever their exact tops: "Loremaxxing" sits 1 px lower than "with"), then x."""
    bx = lambda i: items[i].get("original_box") or items[i]["box"]  # noqa: E731
    rows = []                                   # (start, top, bottom, [indices])
    for i in sorted(range(len(items)), key=lambda i: (items[i]["start"], bx(i)[1])):
        x0, y0, x1, y1 = bx(i)
        for r in rows:
            if r[0] == items[i]["start"] and min(y1, r[2]) - max(y0, r[1]) >= 0.5 * min(y1 - y0, r[2] - r[1]):
                r[3].append(i)
                r[1], r[2] = min(r[1], y0), max(r[2], y1)
                break
        else:
            rows.append([items[i]["start"], y0, y1, [i]])
    rows.sort(key=lambda r: (r[0], r[1]))
    return [i for r in rows for i in sorted(r[3], key=lambda i: bx(i)[0])]


def apply_words(tpl, words, items=None, base=None):
    """Put the user's words into the template's text items, in on-screen order. Lines of words (items on one
    row at the same time) are laid out again so longer/shorter words keep the spacing and alignment.
    Items left without a word are hidden. Returns (#used, #unused words)."""
    items = items or {}
    strip_original_words(tpl)
    W = tpl["w"]
    apply_hud_words(tpl, items)
    items = {k: v for k, v in items.items() if isinstance(k, int)}
    order = reading_order(tpl.get("text", []))
    wi = 0
    for n, i in enumerate(order):
        it = tpl["text"][i]
        if (n + 1) in items:
            it["text"] = items[n + 1]
        elif wi < len(words):
            it["text"] = words[wi]
            wi += 1
        else:
            it["text"] = ""
        it["user_text"] = bool(it["text"])
        it["auto_contrast"] = True
        it["hidden"] = not it["text"]
    _relayout(tpl, W, base)
    return wi, max(0, len(words) - wi)


def apply_hud_words(tpl, items):
    """@name / @title / @chat words into the game-HUD effects (names default to player1.., titles and chat
    lines stay empty unless given)."""
    eff = tpl.get("effects") or {}
    names = [items[k] for k in sorted((k for k in items if isinstance(k, str) and k.startswith("name")),
                                      key=lambda k: int(k[4:]))]
    for nt in eff.get("people", []):
        nt["names"] = [names[i] if i < len(names) else "" for i in range(len(nt["people"]))]
    for i, tw in enumerate(eff.get("titles", [])):
        tw["text"] = items.get(f"title{i + 1}", "")
    for i, ch in enumerate(eff.get("chat", [])):
        ch["text"] = items.get(f"chat{i + 1}", "")


def _vbox(text, size, font):
    """Ink top / bottom of `text` relative to its baseline at `size` (PIL, anchor 'ls')."""
    f = tr._font(tr.font_path(font), max(1, int(round(size))))
    b = f.getbbox(text or "x", anchor="ls")
    return b[1], b[3]


def _relayout(tpl, W, base=None):
    """New words in the measured places: same font size (fitted on the original word), natural width, on the
    original word's baseline; each row of words that are on screen together keeps its left/centre alignment
    and its word gap, so short/long words neither overlap nor leave holes."""
    txt = [it for it in tpl.get("text", []) if not it.get("hidden") and it.get("text")]
    for it in txt:
        if "original_box" not in it:
            it["original_box"] = list(it["box"])
    rows = []
    for it in sorted(txt, key=lambda i: (i["original_box"][3], i["original_box"][0])):
        x0, y0, x1, y1 = it["original_box"]
        for r in rows:
            ry0 = min(o["original_box"][1] for o in r)
            ry1 = max(o["original_box"][3] for o in r)
            ov = min(y1, ry1) - max(y0, ry0)
            if ov >= 0.45 * min(y1 - y0, ry1 - ry0) and it.get("track") == r[0].get("track") and \
                    any(o["start"] < it["end"] and it["start"] < o["end"] for o in r):
                r.append(it)
                break
        else:
            rows.append([it])
    for r in rows:
        r.sort(key=lambda i: i["original_box"][0])
        ox0, ox1 = min(i["original_box"][0] for i in r), max(i["original_box"][2] for i in r)
        gaps = [b["original_box"][0] - a["original_box"][2] for a, b in zip(r[:-1], r[1:])]
        hs = [i["original_box"][3] - i["original_box"][1] for i in r]
        gap = float(np.clip(np.median(gaps), 0.15 * np.median(hs), 0.6 * np.median(hs))) if gaps else 0.0
        centred = abs((ox0 + ox1) / 2 - W / 2) < 0.06 * W
        lay = []
        for it in r:                        # every word's fit first (the row median needs them all)
            if "orig_fit" not in it:
                o_ = "".join(c for c in (it.get("original_text") or it["text"]) if not tr.is_emoji(c)).strip() or "x"
                b_ = it["original_box"]
                sz_, tk_ = tr.fit(o_, b_[2] - b_[0], b_[3] - b_[1], _font_for(it))
                it["orig_fit"] = [sz_, tk_]
        for it in r:
            orig = "".join(c for c in (it.get("original_text") or it["text"]) if not tr.is_emoji(c)).strip() or "x"
            ob = it["original_box"]
            font = _font_for(it)
            if "orig_fit" not in it:
                size, track = tr.fit(orig, ob[2] - ob[0], ob[3] - ob[1], font)
                it["orig_fit"] = [size, track]
            size, track = it["orig_fit"]
            if len(r) >= 3:
                # one row shares one size: a fit thrown off by a misread (DdttsZCqYA5 "we" read "wel", an
                # ascender that is not there) takes the row's median
                med = float(np.median([i["orig_fit"][0] for i in r]))
                if abs(size - med) > 0.15 * med:
                    size = med
            track = max(-0.05, min(0.1, track))
            ink = tr.draw_ink(it["text"], size, track, font)
            top_o, bot_o = _vbox(orig, size, font)
            baseline = ob[3] - bot_o * (ob[3] - ob[1]) / max(1, bot_o - top_o)
            top_n, bot_n = _vbox(it["text"], size, font)
            lay.append((it, font, size, track, ink.width, baseline, top_n, bot_n))
        total = sum(x[4] for x in lay) + gap * (len(r) - 1)
        scale = min(1.0, 0.92 * W / max(1, total))
        x = (W - total * scale) / 2 if centred else max(0.04 * W, min(ox0, W - total * scale - 0.04 * W))
        for it, font, size, track, w, bl, tn, bn in lay:
            it["font"] = font
            it["size"], it["tracking"] = round(size * scale, 2), round(track, 4)
            it["box"] = [int(round(x)), int(round(bl + tn * scale)), int(round(x + w * scale)),
                         int(round(bl + bn * scale))]
            it["lock_box"] = True
            x += (w + gap) * scale


def fit_one(tpl, kind, ident, path):
    """The user dropped one file on a slot (kind "slot") or layer ("overlay"): pick its best part and crop.
    A-roll slots all get the clip, in sync when it is long enough, else each its own best part."""
    m = md.scan_file(path)
    W, H = tpl["w"], tpl["h"]
    if kind == "overlay":
        o = next(o for o in tpl["overlays"] if str(o["id"]) == str(ident))
        k = o["keys"][0]
        asp = k["w"] / max(1, k["h"])
        n = sum(b - a for a, b in (o.get("appear") or [[o["frame0"], o["frame1"]]])) / tpl["fps"]
        t0 = 0.0
        if m["kind"] == "video":
            P = Planner(tpl, [m])
            b = P.best_window(n)
            t0 = b[2] if b else 0.0
        o["fill"] = {"path": path, "in": round(t0, 3)}
        c = crop_for(m, t0, n, asp)
        if c:
            o["fill"]["crop"] = c
        return
    s = next(s for s in tpl["slots"] if str(s["id"]) == str(ident))
    mem = [x for x in tpl["slots"] if s.get("group") and x.get("group") == s["group"]] or [s]
    for x in mem:
        x["fill"] = None
    if m["kind"] == "photo":
        for x in mem:
            x["fill"] = {"path": path, "in": 0.0}
            c = crop_for(m, 0, 0, W / H)
            if c:
                x["fill"]["crop"] = c
        return
    sub = {k: v for k, v in tpl.items() if k != "groups"}
    sub["groups"] = [{"name": s.get("group") or "drop", "slots": [x["index"] for x in mem]}] if len(mem) > 1 else []
    sub["overlays"] = []
    if len(mem) > 1:
        plan(sub, [m])
    else:
        P = Planner(sub, [m])
        b = P.best_window(s.get("needs_seconds", s["duration"]))
        _set(s, m, round(b[2], 3) if b else 0.0, s.get("needs_seconds", s["duration"]), W / H, P)
    for x in mem:
        if x.get("fill"):
            x["fill"].pop("auto", None)
