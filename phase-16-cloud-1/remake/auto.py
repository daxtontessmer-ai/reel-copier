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
RESERVED_OVERLAP = 3.0          # a window overlapping a hand-picked / kept moment: last resort only
TALKING_MIN = 0.3            # below this no clip is a talking head (ChatGPT round 2: 0.107 was used)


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


def box_iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - ix
    return ix / ua if ua > 0 else 0.0


def subject_fit(m, t, box, span=0.0):
    """0-1: how well the clip's person box matches the original's subject box (IoU of the boxes) over the
    samples from t to t + span (the whole transition: a person seen on one sample only is traced on one frame,
    DboT 228), at least the nearest sample. 0 where no person is seen."""
    ss = m.get("samples") or []
    if not ss:
        return 0.0
    xs = [x for x in ss if t - 0.13 <= x.get("t", 0) <= t + span + 0.13] or \
        [min(ss, key=lambda s: abs(s.get("t", 0) - t))]
    return float(np.mean([box_iou(x["pbox"], box) if x.get("pbox") else 0.0 for x in xs]))


def area_match(m, t, area, span=0.0):
    """0-1: how close the clip's person AREA is to the original subject's (smaller / larger, mean over the samples
    from t to t + span); 1 where unknown. Boxes alone miss a flooded trace: DboT 13.67 s on Daxton's C0128, the
    person model took the front passenger, the back-seat one and the seats as one person (box match 0.55, area 0.74
    of the frame vs the original's 0.33; LESSON 56)."""
    ss = m.get("samples") or []
    xs = [x for x in ss if t - 0.13 <= x.get("t", 0) <= t + span + 0.13 and x.get("parea") is not None]
    if not area or not xs:
        return 1.0
    return float(np.mean([min(x["parea"], area) / max(x["parea"], area) if x["parea"] > 0 else 0.0 for x in xs]))


def subject_cover(m, t, span=0.0):
    """Share of the clip's samples from t to t + span with a person in view."""
    ss = m.get("samples") or []
    xs = [x for x in ss if t - 0.13 <= x.get("t", 0) <= t + span + 0.13] or \
        ([min(ss, key=lambda s: abs(s.get("t", 0) - t))] if ss else [])
    return float(np.mean([bool(x.get("pbox")) for x in xs])) if xs else 0.0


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
        self.locked = {}            # path -> [(t0, t1)] picked by hand / kept (reserve): never replayed while others fit
        self.photo_uses = {}
        self.photo_at = {}          # path -> [times (s) in the reel where the photo is shown]
        self.last_clip = None
        self.log = []
        mv = sorted(x["motion"] for m in self.videos for x in m["samples"][1:])
        self.motion_sorted = np.array(mv or [0.0])

    def motion_level(self, w):
        """Where a window's motion sits among all the user's footage: 0 = stillest, 1 = busiest."""
        if not w:
            return 0.5
        v = float(np.mean([x["motion"] for x in w]))
        return float(np.searchsorted(self.motion_sorted, v) / max(1, len(self.motion_sorted)))

    @staticmethod
    def disruptions(w):
        """Moments a viewer reads as accidents: a camera swing (one sample moving far more than the rest of
        the window) or the lens covered (a sample much darker / blurrier than its neighbours)."""
        if len(w) < 3:
            return 0.0
        mo = np.array([x["motion"] for x in w])
        sh = np.array([x["sharp"] for x in w])
        br = np.array([x["bright"] for x in w])
        med_m, med_s, med_b = np.median(mo), np.median(sh), np.median(br)
        swing = float(np.sum(mo > 3 * med_m + 0.03))
        # a cut inside the clip (DfBga review 12.6 s: car group -> cap close-up) or a sudden reframing: one
        # sample whose picture changes almost entirely, far beyond the window's own motion; costs more than a swing
        hard = float(np.sum(mo[1:] > np.maximum(0.12, 5 * med_m))) if len(mo) > 1 else 0.0
        covered = float(np.sum((sh < med_s - 1.2) | (np.abs(br - med_b) > 45)))
        return swing + covered + 2 * hard

    # -- videos -------------------------------------------------------------------------------------------
    def best_window(self, dur, prefer_person=False, exclude=(), step=0.25, near=None, people=0, level=None,
                    no_people=False, lateral=0.0, arrive=False, subject_box=None, subject_at=(0.0, 0.0),
                    text_bands=None, subject_area=None, people_like=None, orig_bands=None, contrast_with=None, cut_from=None):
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
                    share = np.mean([bool(x["face"]) or x.get("people", 0) > 0 for x in head]) if head else 0
                    sc += 0.4 * share - (0.3 if share < 0.5 else 0)
                    # ... and seen clearly (a blurred whip of a person is no one to cut out or recolour)
                    med_sh = m.setdefault("_med_sharp", float(np.median([x["sharp"] for x in m["samples"]])))
                    if head and np.mean([x["sharp"] for x in head]) < med_sh - 0.8:
                        sc -= 0.35
                    if subject_box:
                        # the cut-out keeps the subject where it is in this shot (no jump at the hand-off), so
                        # its size and place come from the moment chosen: the one whose person box best
                        # matches the original's subject (DboT 7.37 s: a close-up filled the whole frame)
                        sc += 0.6 * subject_fit(m, t0 + subject_at[0], subject_box, subject_at[1]) - 0.3
                        # the person must be there for the whole transition, not walk in during it
                        sc -= 0.6 * (1 - subject_cover(m, t0 + subject_at[0], subject_at[1]))
                        # ... and about as big: a person flooding the frame is a trace of seats and passengers
                        sc -= AREA_W * (1 - area_match(m, t0 + subject_at[0], subject_area, subject_at[1]))
                        if t0 + subject_at[0] < 0:
                            sc -= 0.3             # the subject frames would be the clip's frozen first frame
                if people:
                    # nametags need people seen whole (heads in frame): as many as the original shows
                    w_ = _window(m, t0, d)
                    seen = np.mean([min(people, x.get("people", 0)) / people for x in w_]) if w_ else 0
                    sc += 0.6 * seen
                if arrive:
                    # the teleport arrival recolours the people the moment the shot starts: a face must be seen
                    # clearly in the first half second (a hand or a blur is no one to arrive)
                    hd = _window(m, t0, min(d, 0.5))
                    fs = np.mean([bool(x["face"]) for x in hd]) if hd else 0
                    med_sh = m.setdefault("_med_sharp", float(np.median([x["sharp"] for x in m["samples"]])))
                    sharp_ok = bool(hd) and np.mean([x["sharp"] for x in hd]) >= med_sh - 0.3
                    sc += 0.8 * fs - (0.5 if fs < 0.5 else 0) - (0.3 if not sharp_ok else 0)
                if level is not None or no_people:
                    w_ = _window(m, t0, d)
                if level is not None:
                    # the original shot's motion (rank among its shots) vs this window's (rank among the user's
                    # footage): a fast pass-by wants a busy window, a still wide shot a calm one
                    sc -= 0.45 * abs(self.motion_level(w_) - level)
                sc -= 0.12 * self.disruptions(_window(m, t0, d))
                if text_bands:
                    # the template's words sit on this shot: black words want a light background behind them,
                    # white words a dark one (DfBga 0-6 s: black quote over the sky, not over a car's dark roof)
                    sc -= 0.4 * text_clash(_window(m, t0, d), text_bands)
                if lateral >= 0.15:
                    # the original's shot moves sideways fast (a car passing): a window that moves sideways too
                    w2 = _window(m, t0, d)
                    lat = float(np.mean([abs(x.get("pan", [0, 0])[0]) for x in w2])) * md.SAMPLE_FPS if w2 else 0
                    sc += 0.35 * min(1.0, lat / lateral) - 0.15
                if people_like is not None and not prefer_person and not no_people:
                    # people in the original shot (share of its frames) vs people in this window: a shot of two
                    # friends at sunset wants people, a landscape wants none (DboT shot 6, Dec 4 iteration 002:
                    # a close-up of rock filled the handshake shot)
                    w3 = _window(m, t0, d)
                    have = float(np.mean([min(1, x.get("people", 0)) for x in w3])) if w3 else 0.0
                    sc -= PEOPLE_MATCH_W * abs(have - people_like)
                if contrast_with is not None:
                    # the next shot of a tilted-panel transition shows in panes over the previous one: alike in
                    # colour and light, the panes vanish (the copy draws no frame of its own, and neither does
                    # the original, where cool mountains sit over a warm sunset) - Dec 4 iteration 009
                    w5 = _window(m, t0, d)
                    lab = np.mean([x["lab"] for x in w5 if x.get("lab")] or [contrast_with], axis=0)
                    sc -= PANES_CONTRAST_W * max(0.0, 1.0 - float(np.linalg.norm(lab - np.asarray(contrast_with))) / 30.0)
                if cut_from is not None:
                    # a hard cut in the original (ffmpeg's scene score > 0.3 there): the new shot should not look
                    # like the one before it, or the cut melts into a jump inside one shot (DboT 415 and 433 went
                    # missing whenever two alike clips met there) - Dec 4 iteration 019
                    w6 = _window(m, t0, min(d, 0.5))
                    lab = np.mean([x["lab"] for x in w6 if x.get("lab")] or [cut_from], axis=0)
                    sc -= CUT_CONTRAST_W * max(0.0, 1.0 - float(np.linalg.norm(lab - np.asarray(cut_from))) / 25.0)
                if orig_bands:
                    # sky over land stays sky over land: the original's light layout (DboT: bright sunset skies
                    # over dark ground) - Dec 4 iteration 004
                    sc -= BANDS_W * bands_gap(_window(m, t0, d), orig_bands)
                if no_people:
                    # the empty landing shot of a teleport: scenery, nobody in it (the people arrive next)
                    sc -= 0.5 * (np.mean([min(1, x.get("people", 0)) for x in w_]) if w_ else 0)
                    sc -= 0.3 * face_share(m, t0, d)
                if m["path"] == self.last_clip:
                    sc -= REUSE_SAME_CLIP_BACK_TO_BACK
                if any(_overlap(t0, t0 + d, a, b) > 0 for a, b in self.locked.get(m["path"], [])):
                    sc -= RESERVED_OVERLAP
                for a, b in self.used.get(m["path"], []):
                    ov_ = _overlap(t0, t0 + d, a, b)
                    sc -= REUSE_OVERLAP * ov_ + (0.6 if ov_ > 0.5 else 0)   # the same moment twice reads as a loop
                sc -= REUSE_PER_USE * len(self.used.get(m["path"], []))
                if near is not None:
                    sc -= 0.02 * abs(t0 - near)
                if best is None or sc > best[0]:
                    best = (sc, m, float(t0))
        return best

    def take(self, m, t0, dur):
        self.used.setdefault(m["path"], []).append((t0, t0 + dur))
        self.last_clip = m["path"]

    def reserve(self, tpl, base=None):
        """Clips already on shots / layers (picked by hand, or kept) count as used, so the empty ones are not
        filled with the very same moment (LESSONS 48)."""
        by = {os.path.realpath(m["path"]): m for m in self.videos + self.photos}
        fps = tpl.get("fps") or tpl["fps_num"] / tpl["fps_den"]
        for x in tpl["slots"] + tpl.get("overlays", []):
            f = x.get("fill") or {}
            if not f.get("path") or x.get("kind") == "graphic":
                continue
            p = f["path"] if os.path.isabs(f["path"]) or not base else os.path.join(base, f["path"])
            m = by.get(os.path.realpath(p))
            if not m:
                continue
            if m["kind"] == "photo":
                self.photo_uses[m["path"]] = self.photo_uses.get(m["path"], 0) + 1
            else:
                dur = x.get("needs_seconds") or x.get("duration") or (x.get("frame1", 0) - x.get("frame0", 0)) / fps
                self.used.setdefault(m["path"], []).append((f.get("in") or 0.0, (f.get("in") or 0.0) + dur))
                # a moment the user put on a shot is theirs: other shots take it only when nothing else is left
                # (the soft reuse penalty let it back in whenever the other picks moved: sabotage 22, run 22)
                self.locked.setdefault(m["path"], []).append((f.get("in") or 0.0, (f.get("in") or 0.0) + dur))

    # -- photos -------------------------------------------------------------------------------------------
    def reuse_pen(self, path, t=None):
        """What showing a photo again costs: per earlier use, plus as much again for each use within NEAR_REUSE_S of
        t (the same photo twice two shots apart reads as a glitch: DboT 16.89 s and 18.27 s; LESSON 55)."""
        n = self.photo_uses.get(path, 0)
        near = sum(1 for u in self.photo_at.get(path, []) if t is not None and abs(u - t) < NEAR_REUSE_S)
        return 0.5 * n + 0.5 * near

    def _use(self, path, t=None):
        self.photo_uses[path] = self.photo_uses.get(path, 0) + 1
        if t is not None:
            self.photo_at.setdefault(path, []).append(t)

    def scenery_photo(self, aspect, look=None, t=None, own=None):
        """The best photo with little person in it, unused ones first, for an object reveal: (photo, crop, in-view
        person area), or None when there is none. The person is measured in the part of the photo the slot SHOWS
        (the crop), by area (<= OBJECT_PERSON_MAX) and height (<= OBJECT_PERSON_H): DboT is landscape, so a
        portrait photo's middle third was shown and its small standing man (0.03 of the whole photo) filled 70 % of
        the frame's height in the rock reveal (ChatGPT DboT 2026-11-06 AM, 17.77 s; LESSON 54). With the slot's
        `look`, a photo nearer the original shot's colour wins (a warm field for a sunset band; LESSON 55). With
        `own` ((photo, crop) -> `object_gate` mode), a photo whose own object the render will trace, or that holds the
        original's object, gains OWN_OBJECT_BONUS over one that only shows the original's outline (LESSON 59)."""
        cands = []
        for m in self.photos:
            c = crop_for(m, 0, 0, aspect)
            vb = view_box(photo_person_box(m), c)
            pa = (vb[2] - vb[0]) * (vb[3] - vb[1]) if vb else 0.0
            if pa <= OBJECT_PERSON_MAX and (not vb or vb[3] - vb[1] <= OBJECT_PERSON_H):
                cands.append((m, c, pa))
        if not cands:
            return None
        def key(x):
            m, _c, pa = x
            sa = m["w"] / m["h"]
            fit = 1 - min(1.0, abs(np.log(sa / aspect)) / 1.5)
            return (m["quality"] + 0.25 * fit - self.reuse_pen(m["path"], t) - pa
                    - HUE_WEIGHT * hue_gap(look, m["samples"])
                    + (OWN_OBJECT_BONUS if own is not None and own(m, _c) in ("object", "shape") else 0.0))
        best = max(cands, key=key)
        self._use(best[0]["path"], t)
        return best

    def use_photo(self, m, t=None):
        self._use(m["path"], t)

    def best_photo(self, aspect, t=None):
        if not self.photos:
            return None
        def key(m):
            sa = m["w"] / m["h"]
            fit = 1 - min(1.0, abs(np.log(sa / aspect)) / 1.5)          # less cropping is better
            return m["quality"] + 0.25 * fit - self.reuse_pen(m["path"], t)
        m = max(self.photos, key=key)
        self._use(m["path"], t)
        return m


def _hud_slots(tpl):
    """Slots with game nametags: {slot index: how many people the original shows}."""
    out = {}
    for nt in (tpl.get("effects") or {}).get("people", []):
        for s in tpl["slots"]:
            if s["start"] < nt["end"] and nt["start"] < s["end"]:
                out[s["index"]] = max(out.get(s["index"], 0), len(nt["people"]))
    return out


SHOT_LOOK = 0.85         # how far a user clip moves toward the original shot's look (0 = not at all; 0.7 before iteration 012)


PEOPLE_MATCH_W = 0.35     # how much a window loses when its people / no people differs from the original shot


def original_people(tpl, base=None):
    """{slot index: share of the original shot that shows people (0-1)}, from 3 frames per shot of the original
    reel, with the same person model and frame size the clip scan uses. {} when the original is not on disk."""
    from . import assets
    from . import media as md_
    try:
        ref = assets.reference(tpl)
    except Exception:
        return {}
    if not ref or not os.path.isfile(ref):
        return {}
    import subprocess
    fps = tpl["fps_num"] / tpl["fps_den"]
    W, H = tpl["w"], tpl["h"]
    aw = md_.AW if W >= H else int(md_.AW * W / H) // 2 * 2
    ah = int(round(aw * H / W / 2)) * 2
    out = {}
    import cv2
    for s in tpl["slots"]:
        hits, bands, pboxes = [], [], []
        for q in (0.25, 0.5, 0.75):
            t = (s["start"] + q * (s["end"] - s["start"])) / fps
            raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{t:.3f}", "-i", ref, "-frames:v", "1",
                                  "-vf", f"scale={aw}:{ah}:flags=area", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                 capture_output=True).stdout
            if len(raw) < aw * ah * 3:
                continue
            f = np.frombuffer(raw[:aw * ah * 3], np.uint8).reshape(ah, aw, 3)
            c_, pb_, _ = md_._people(f, box=True)
            hits.append(min(1, c_))
            if pb_:
                pboxes.append(pb_)
            g = cv2.cvtColor(f, cv2.COLOR_RGB2GRAY)
            bands.append([float(g[k * ah // 3:(k + 1) * ah // 3].mean()) for k in range(3)])
        if hits:
            out[s["index"]] = float(np.mean(hits))
            tpl.setdefault("_orig_bands", {})[s["index"]] = [round(float(v), 1) for v in np.mean(bands, axis=0)]
            if len(pboxes) >= 2:
                tpl.setdefault("_orig_pbox", {})[s["index"]] = [round(float(v), 3) for v in np.median(pboxes, axis=0)]
        # the shot's motion in the clip scan's own units (grey change over 1 / SAMPLE_FPS s at the scan's size),
        # measured on two frames of the original inside the shot (the cut's own frames left out)
        a = s["start"] + 2
        b = min(a + int(round(fps / md_.SAMPLE_FPS)), s["end"] - 1)
        if b > a:
            fr = []
            for k in (a, b):
                raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{k / fps:.4f}", "-i", ref, "-frames:v",
                                      "1", "-vf", f"scale={aw}:{ah}:flags=area", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                                     capture_output=True).stdout
                if len(raw) >= aw * ah:
                    fr.append(np.frombuffer(raw[:aw * ah], np.uint8).reshape(ah, aw))
            if len(fr) == 2:
                mv = float(cv2.absdiff(fr[0], fr[1]).mean() / 255) * (fps / md_.SAMPLE_FPS) / (b - a)
                tpl.setdefault("_orig_motion", {})[s["index"]] = round(mv, 4)
    return out


CUT_CONTRAST_W = 0.3      # a shot after one of the original's hard cuts loses this when it looks like the shot before
PANES_CONTRAST_W = 0.4    # a panel transition's next shot loses this when it looks like the shot under it
BANDS_W = 0.3             # how much a window loses when its light layout (top / middle / bottom) differs


def bands_gap(w, ob):
    """0-1: how different a window's light layout (brightness of the top, middle and bottom thirds, each minus
    the frame's own average, so a dark clip with a bright sky still matches a bright sunset with a bright sky)
    is from the original shot's."""
    if not w or not ob:
        return 0.0
    u = np.mean([x["bands"] for x in w if x.get("bands")] or [[0, 0, 0]], axis=0)
    o = np.asarray(ob, float)
    return float(min(1.0, np.abs((u - u.mean()) - (o - o.mean())).mean() / 40.0))


def reel_grade(tpl, log=None):
    """A reel with a muted cinematic grade (DZ-In: colour spread a* 2.9 / b* 6.8 in Lab, where ordinary footage
    is 5-9 / 9-22) gets that grade on the user's clips: their colour is pulled down to the reel's spread and
    toward its tint. Other reels keep the user's own colour."""
    L = [s_["look"] for s_ in tpl["slots"] if s_.get("look")]
    if not L:
        return
    look = {"a_std": float(np.median([l_["std"][1] for l_ in L])), "b_std": float(np.median([l_["std"][2] for l_ in L])),
            "a": float(np.median([l_["mean"][1] for l_ in L])), "b": float(np.median([l_["mean"][2] for l_ in L]))}
    g = tpl.setdefault("grade", {})
    g["reel_look"] = {k: round(v, 2) for k, v in look.items()}
    g["match_reel"] = bool(look["a_std"] < 4.5 and look["b_std"] < 9)
    if g["match_reel"] and log is not None:
        log.append(f"grade: the reel's muted colour (Lab spread {look['a_std']:.1f}/{look['b_std']:.1f}) applied to every clip")
    # every other reel: each shot gets part of the original shot's own look (its light and colour cast), so a
    # golden-hour reel stays golden with cool footage (DboT Dec 4 benchmark: Delta E 24.9 per shot without it)
    g["match_shots"] = not g["match_reel"]
    if g["match_shots"] and log is not None:
        log.append(f"grade: each shot pulled {int(SHOT_LOOK * 100)} % toward the original shot's light and colour")


def _motion_levels(tpl, P=None):
    """Each slot's motion in the original as a rank among the reel's slots (0 = stillest, 1 = busiest), from
    the template's per-frame picture change.
    With the user's footage (P), the rank is capped by where the original shot's motion sits in absolute terms
    among the user's windows: DfBga's shots are all calm landscapes (0.9-1.4 grey levels a frame), so its
    "busiest" ones must not ask for the user's busiest handheld car footage (review 2026-11-05, 0:12.6 and
    0:36.4: whip pans in for a calm seated view)."""
    mo = tpl.get("motion") or []
    if not mo:
        return {}
    lv = {}
    for s in tpl["slots"]:
        m = mo[s["start"]:s["end"]]
        if m:
            lv[s["index"]] = float(np.mean([x.get("diff", 0) for x in m]))
    order = sorted(lv, key=lv.get)
    rank = {k: (i / max(1, len(order) - 1)) for i, k in enumerate(order)}
    if P is None or not len(P.motion_sorted):
        return rank
    fps = float(tpl.get("fps") or 24.0)
    out = {}
    for k, v in lv.items():
        # grey levels per frame -> the media samples' unit (0-1, change over 1 / SAMPLE_FPS s); motion adds up
        # less than linearly over frames, so this is an upper estimate (it never makes a shot look calmer)
        same_units = v * fps / md.SAMPLE_FPS / 255.0
        if k in (tpl.get("_orig_motion") or {}):
            # measured on the original in the scan's own units (Dec 4 iteration 006): the estimate above runs
            # high, so calm shots asked for busy handheld windows (DboT: the copy moved more in 17 of 19 shots)
            same_units = tpl["_orig_motion"][k]
        pct = float(np.searchsorted(P.motion_sorted, same_units) / len(P.motion_sorted))
        out[k] = min(rank[k], pct + 0.25)
    return out


def _lateral(tpl):
    """Each slot's sideways speed in the original (frame widths per second, mean |dx|)."""
    mo = tpl.get("motion") or []
    fps = tpl.get("fps") or 30
    return {s["index"]: float(np.mean([abs(x.get("dx", 0)) for x in mo[s["start"]:s["end"]]])) * fps
            for s in tpl["slots"] if mo[s["start"]:s["end"]]}


def _game_roles(tpl):
    """Teleport roles: {slot: 'land'} for the shots where thrown pearls come down on an empty spot, and
    {slot: 'arrive'} for the shot after it, where the people appear (the arrival effect needs them)."""
    eff = tpl.get("effects") or {}
    roles = {}
    slot_of = {}
    for s in tpl["slots"]:
        for k in (s["start"],):
            slot_of[k] = s["index"]
    for pr in eff.get("pearls", []):
        if pr.get("role") == "land" and not any(s["index"] == pr["slot"] and any(
                nt["start"] < s["end"] and s["start"] < nt["end"] for nt in eff.get("people", []))
                for s in tpl["slots"]):
            roles[pr["slot"]] = "land"
    for a in eff.get("hurt", []):
        for s in tpl["slots"]:
            if s["start"] <= a["start"] < s["end"]:
                roles.setdefault(s["index"], "arrive")
    return roles


def _cutout_targets(tpl):
    """Slots whose people matter: a cut-out reveals them, or game nametags/pearls follow them. An object reveal
    (a rock, a tree: `layers.transition_kind`) needs no person (LESSON 50)."""
    from .layers import SUBJECT_TYPES, transition_kind
    out = {t["from_slot"] if t.get("type") == "carry" else t["to_slot"] for t in tpl.get("transitions", [])
           if t.get("type") in SUBJECT_TYPES and (t.get("type") == "carry" or transition_kind(t) == "person")}
    for nt in (tpl.get("effects") or {}).get("people", []):
        for s in tpl["slots"]:
            if s["start"] < nt["end"] and nt["start"] < s["end"]:
                out.add(s["index"])
    return out


OBJECT_PERSON_MAX = 0.12     # share of the frame a person may cover in the shot an object reveal shows (the
                             # original's rock / tree shots: tiny hikers; Daxton's car windows 0.2-0.6)


def person_area(m, a, b):
    """The largest person box (share of the frame) in a clip's samples between a and b seconds."""
    best = 0.0
    for x in m.get("samples") or []:
        if a - 1e-6 <= x.get("t", 0.0) <= b + 1e-6 and x.get("pbox"):
            x0, y0, x1, y1 = x["pbox"]
            best = max(best, (x1 - x0) * (y1 - y0))
    return best


OBJECT_LOOK_GAP = 40         # an object reveal's window this much darker (grey 0-255) than the original's shot
NEAR_REUSE_S = 3.0           # a photo shown again within this many seconds pays the reuse cost twice
OBJECT_HUE_GAP = 25          # ... or this far in colour (Lab a/b distance, 0-255 scale) from the original's shot
OWN_OBJECT_BONUS = 0.3      # an object reveal's photo with an object of its own (less than one reuse, 0.5: his bison
                             # is not worth a third showing within 3 s; LESSON 59)
HUE_WEIGHT = 0.01            # a scenery photo's score loses this per unit of a/b distance from the slot's look


def hue_gap(look, xs):
    """Lab a/b distance between a slot's original look and samples' mean colour (0 when either is unknown)."""
    ab = [x["lab"][1:] for x in xs if x.get("lab")]
    if not look or not ab:
        return 0.0
    return float(np.hypot(*(np.mean(ab, 0) - np.array(look["mean"][1:]))))
OBJECT_PERSON_H = 0.45       # height share a person may take in the part of a photo an object reveal shows
SUBJECT_PHOTO_MIN = 0.4      # a reframed photo stands in for a person reveal's shot from this box IoU ...
SUBJECT_PHOTO_GAIN = 0.2     # ... and when it beats the best video window's box match by this much
PEOPLE_MISMATCH = 0.25       # a reframed photo with another number of people than the original's subject
VIDEO_FIT_POOR = 0.2         # ... and only when that window misses the subject (a moving shot beats a still)
MAX_REFRAME_ZOOM = 2.5       # how far past its cover crop a photo may be zoomed to place its person
REFRAME_TRIES = 6            # ranked crops of one photo tried against the render's gates (each runs the tracer)


def view_box(pb, crop):
    """A person box (fractions of the source) in the view a crop [x0, y0, x1, y1] shows (None crop: whole
    source); None when the person is not in view."""
    if not pb:
        return None
    if not crop:
        return list(pb)
    x0, y0, x1, y1 = crop
    cw, ch = max(1e-6, x1 - x0), max(1e-6, y1 - y0)
    b = [min(1.0, max(0.0, v)) for v in ((pb[0] - x0) / cw, (pb[1] - y0) / ch, (pb[2] - x0) / cw, (pb[3] - y0) / ch)]
    return b if b[2] > b[0] and b[3] > b[1] else None


def _area(b):
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1]) if b else 0.0


def _unclipped(pb, crop):
    x0, y0, x1, y1 = crop
    cw, ch = max(1e-6, x1 - x0), max(1e-6, y1 - y0)
    return [(pb[0] - x0) / cw, (pb[1] - y0) / ch, (pb[2] - x0) / cw, (pb[3] - y0) / ch]


def _tb_vis(tb):
    """How much of the original's subject is likely in view: one that reaches the frame's bottom edge is cut there
    (a standing man seen to the knees); allow a person shown down to 70 %."""
    return 0.7 if tb[3] >= 0.98 else 1.0


def _span_iou(a0, a1, b0, b1):
    return max(0.0, min(a1, b1) - max(a0, b0)) / max(1e-6, max(a1, b1) - min(a0, b0))


def reframe(m, aspect, pb, tb):
    """The crop of a photo (fractions [x0, y0, x1, y1], of aspect w/h `aspect` once shown) that best puts its person
    box pb on the target box tb (the original's subject), and the box IoU it reaches (`reframes`' first)."""
    opts = reframes(m, aspect, pb, tb)
    return (opts[0][1], opts[0][2]) if opts else (None, -1.0)


def reframes(m, aspect, pb, tb):
    """Crops of a photo putting its person box pb on the target box tb, best first: [(rank, crop, box IoU)]. Tries
    zooms from the plain cover crop up to MAX_REFRAME_ZOOM and, per zoom, the person's centre or its top on the
    target's. Ranked by box IoU x sqrt(height-span IoU): a wide torso shot from behind (his hiker DAX09309, box
    0.32 x 0.56) kept its plain crop by box IoU (0.56 vs 0.55 zoomed), head mid-band, where the original's
    purple-hoodie man reaches the band's top (DboT 11.60 s, ChatGPT 2026-11-06: "protrudes below rather than
    above"; LESSON 62). The caller takes the first crop the render's gates accept."""
    sa = m["w"] / m["h"]
    fw0, fh0 = (aspect / sa, 1.0) if sa > aspect else (1.0, sa / aspect)
    out = {}
    for z in np.linspace(1.0, MAX_REFRAME_ZOOM, 13):
        fw, fh = fw0 / z, fh0 / z
        xs = [(pb[0] + pb[2]) / 2 - fw * (tb[0] + tb[2]) / 2]
        ys = [(pb[1] + pb[3]) / 2 - fh * (tb[1] + tb[3]) / 2, pb[1] - fh * tb[1]]
        for x0 in xs:
            for y0 in ys:
                x0c, y0c = float(np.clip(x0, 0, 1 - fw)), float(np.clip(y0, 0, 1 - fh))
                c = [round(x0c, 4), round(y0c, 4), round(x0c + fw, 4), round(y0c + fh, 4)]
                vb = view_box(pb, c)
                # the box is clipped to the view: a man cut off at the frame's bottom (head and shoulders only)
                # matched a small whole hiker at 0.99 (DboT 9.50 s). The share of the person in view counts too
                vis = _area(vb) / max(1e-6, _area(_unclipped(pb, c))) if vb else 0.0
                iou = box_iou(vb, tb) * min(1.0, vis / max(1e-6, _tb_vis(tb))) ** 0.5 if vb and vis >= 0.5 else 0.0
                rank = iou * _span_iou(vb[1], vb[3], tb[1], tb[3]) ** 0.5 if iou > 0 else 0.0
                if tuple(c) not in out or rank > out[tuple(c)][0] + 1e-6:
                    out[tuple(c)] = (rank, c, round(iou, 3))
    return sorted(out.values(), key=lambda o: -o[0])


def photo_person_box(m):
    """A photo's person box (fractions of the photo), or None; measured once with `photo_person_area`."""
    photo_person_area(m)
    return m.get("_pbox")


def photo_person_area(m):
    """A photo's person box share, measured once (photos are not run through the person model when sampled)."""
    if "_person_area" not in m:
        from PIL import Image, ImageOps
        from .media import AW, _people
        try:
            im = ImageOps.exif_transpose(Image.open(m["path"])).convert("RGB")
            w, h = im.size
            im = im.resize((AW, max(2, int(AW * h / w))) if w >= h else (max(2, int(AW * w / h)), AW))
            _n, box, _a = _people(np.asarray(im), box=True)
        except Exception:
            box, _n = None, 0
        m["_pbox"] = [float(v) for v in box] if box else None
        m["_npeople"] = int(_n) if box else 0
        m["_person_area"] = round((box[2] - box[0]) * (box[3] - box[1]), 4) if box else 0.0
    return m["_person_area"]


def _object_targets(tpl):
    """Slots an object reveal shows (a rock with hikers, a tree): scenery is wanted there, not a close-up person
    (ChatGPT DboT 2026-11-05, 17.77 s: a huge head instead of the rock)."""
    from .layers import SUBJECT_TYPES, transition_kind
    return {t["to_slot"] for t in tpl.get("transitions", []) if t.get("type") in SUBJECT_TYPES
            and t.get("type") != "carry" and transition_kind(t) == "object"}


def _subject_target(tpl, s):
    """The original's subject box for a slot whose subject a cut-out transition shows (the box on the
    transition's middle frame), and when in the slot's clip that frame comes (seconds from the window start;
    negative for a "next" subject, shown before the slot starts). (None, 0) for other slots."""
    from .layers import SUBJECT_TYPES, transition_kind
    for t in tpl.get("transitions", []):
        if t.get("type") not in SUBJECT_TYPES or (t.get("type") != "carry" and transition_kind(t) == "object"):
            continue
        carry = t.get("type") == "carry"
        if (t["from_slot"] if carry else t["to_slot"]) != s["index"]:
            continue
        # a layered reveal's silhouette is only the breakout below/above its band; the whole person (measured on
        # the original, `layers.person_box`) is what the user's shot must match (LESSON 54)
        boxes = [f.get("person_box") or f.get("subject_box") for f in t["frames"] if f.get("subject_box")]
        if not boxes:
            continue
        mid = boxes[len(boxes) // 2]
        # the transition's middle frame, in the slot's clip time: a "next" subject plays BEFORE the slot starts
        # (the render takes those frames from just before the chosen window), a "carry" one after it
        return mid, ((t["start"] - s["start"]) / tpl["fps"], (t["end"] - t["start"]) / tpl["fps"])
    return None, (0.0, 0.0)


AREA_W = 0.5        # a cut-out shot's score loses this x (1 - person area match with the original's subject)


def subject_area(tpl, s, base):
    """The original subject's area (share of the frame) on the middle frame of the plain cut-out that reveals slot s,
    from its silhouette; None for other slots, layered reveals (the silhouette is only the breakout) or no file."""
    from .layers import SUBJECT_TYPES, transition_kind
    for t in tpl.get("transitions", []):
        if t.get("type") not in SUBJECT_TYPES or t.get("type") == "carry" or t["to_slot"] != s["index"] \
                or transition_kind(t) == "object":
            continue
        frs = [f for f in t["frames"] if f.get("subject")]
        if not frs or any(f.get("band") for f in frs) or not base:
            return None
        p = os.path.join(base, frs[len(frs) // 2]["subject"])
        if not os.path.isfile(p):
            return None
        from PIL import Image
        return float((np.asarray(Image.open(p).convert("L")) > 127).mean())
    return None


DRIFT_PX = 1.5      # net picture shift over a "still" slot: DZ0du's night bridge 4.2 px; real stills <= 0.75 px


def slot_drift(tpl, s, base):
    """Net shift (px) of the original shot between its 3rd and 3rd-last frame, from the template's plate (a slow
    handheld drift that per-frame motion rounds to nothing: ChatGPT DZ0du round 1, slot 14). 0 if no plate."""
    if s.get("drift_px") is not None:
        return float(s["drift_px"])
    p = (s.get("original_fill") or {}).get("path")
    if not base or not p or not os.path.exists(os.path.join(base, p)):
        return 0.0
    import cv2
    from .frames import read_frames
    fr = [cv2.cvtColor(f, cv2.COLOR_RGB2GRAY).astype(np.float32) for f in read_frames(os.path.join(base, p), w=270, h=480)]
    if len(fr) < 8:
        return 0.0
    (dx, dy), _ = cv2.phaseCorrelate(fr[2], fr[-3])
    s["drift_px"] = round(float(np.hypot(dx, dy)) * tpl["w"] / 270, 2)
    return s["drift_px"]


def traceable(m, crop, aspect):
    """Does the render's tracer (`segment.subject`) find a person in this view of a photo? The person box comes from
    the whole photo; a reframe that shows only a head at the frame's edge has no one to cut out (DboT 9.50 s:
    the reveal fell back to a hard cut)."""
    from PIL import Image, ImageOps
    from .render import cover
    from .segment import subject
    try:
        im = np.asarray(ImageOps.exif_transpose(Image.open(m["path"])).convert("RGB"))
        w = 640
        return subject(cover(im, w, int(round(w / aspect)), crop)) is not None
    except Exception:
        return False


def _layered_reveal(tpl, s):
    """The layered PERSON reveal (band + subject breaking out of it) that shows slot s, or None."""
    from .layers import transition_kind
    for t in tpl.get("transitions", []):
        if t.get("type") == "layered" and t.get("to_slot") == s["index"] and transition_kind(t) == "person" \
                and any(f.get("band") and f.get("subject") for f in t.get("frames", [])):
            return t
    return None


def band_gate(tpl, s, fill, base):
    """Will the render's tracer keep the user's person in the layered reveal that shows slot s (`segment.shape_gate`
    with the band: the person outside the band at most 2.5 x the original's breakout)? Replays the render's own
    decision (first frame a person is traced on) on the frames the fill really plays there. A box match alone missed
    it: DboT 11.60 s on Daxton's C0129, an arm by the car door matched the original's purple-hoodie box (0.55) but
    covered 0.099 of the frame outside the band vs 0.035, so the render fell back to the original's silhouette cut
    from the car interior, a person-shaped hole of seats (LESSON 57). (True, why) when there is no such reveal."""
    T = _layered_reveal(tpl, s)
    if T is None or not fill or not base:
        return True, "no layered person reveal"
    import cv2
    from PIL import Image, ImageOps
    from .frames import probe, read_frames
    from .layers import rect_mask
    from .render import IMG_EXT, cover
    from .segment import LAYERED_AREA_MAX, SW, keep_main, pieces, shape_gate, subject
    W, H, fps = tpl["w"], tpl["h"], tpl["fps"]
    frs = [f for f in T["frames"] if f.get("band") and f.get("subject")
           and os.path.exists(os.path.join(base, f["subject"]))]
    if not frs:
        return True, "no silhouette"
    p, crop = fill["path"], fill.get("crop")
    if p.lower().endswith(IMG_EXT):
        im = cover(np.asarray(ImageOps.exif_transpose(Image.open(p)).convert("RGB")), W, H, crop)
        views = [im] * len(frs)
    else:
        t0 = max(0.0, float(fill.get("in", 0.0)) + (frs[0]["frame"] - s["start"]) / fps)
        n = int(round((frs[-1]["frame"] - frs[0]["frame"]) * probe(p)["fps"] / fps)) + 1
        views = [cover(f, W, H, crop) for f in read_frames(p, start=t0, count=n)]
        views = [views[min(len(views) - 1, int(round(i * (len(views) - 1) / max(1, len(frs) - 1))))]
                 for i in range(len(frs))] if views else []
    sw = SW * 2
    sh = int(round(sw * H / W))
    # the render decides on the first frame a person is traced on (`shape_gate`); its check then holds EVERY frame to
    # LAYERED_AREA_MAX x the original's breakout, which shrinks as the band closes: DboT 11.60 s, his hiker zoomed
    # onto the band's top passed the first frame (2.5 x) and failed frame 284 (3.2 x), LESSON 62. Both replayed.
    first, worst, traced = None, (0.0, None), {}
    for fr, v in zip(frs, views):
        key = id(v) if p.lower().endswith(IMG_EXT) else fr["frame"]       # a photo is traced once
        if key not in traced:
            traced[key] = subject(v)
        m = traced[key]
        if m is None:
            continue
        tm = np.asarray(Image.open(os.path.join(base, fr["subject"])).convert("L")) > 127
        t_s = cv2.resize(tm.astype(np.uint8), (sw, sh), interpolation=cv2.INTER_NEAREST) > 0
        b_s = cv2.resize(rect_mask(fr["band"], H, W).astype(np.uint8), (sw, sh), interpolation=cv2.INTER_NEAREST) > 0
        mk = keep_main(m, pieces(t_s))
        if first is None:
            first = shape_gate(mk, t_s, b_s)
            if not first[0]:
                return first
        r = float(((np.asarray(mk) > 0.5) & ~b_s).mean()) / max(0.003, float((t_s & ~b_s).mean()))
        worst = max(worst, (r, fr["frame"]), key=lambda x: x[0])
    if first is None:
        return True, "no person traced"
    if worst[0] > LAYERED_AREA_MAX + 1e-6:
        return False, f"person {worst[0]:.1f} x the original's breakout on frame {worst[1]}"
    return first


def object_gate(tpl, s, photo, crop, base):
    """What the render's object reveal showing slot s will do with this photo (`segment.UserMatte._object` on the
    first silhouette frame): "shape" (the original's object found in it), "object" (its own object traced, his bison),
    "clean" (neither: the original's outline punched into it, a tree-shaped window of a mountain range at DboT
    15.63 s), or None when no object reveal shows slot s (LESSON 59)."""
    from .layers import SUBJECT_TYPES, rect_mask, transition_kind
    T = next((t for t in tpl.get("transitions", []) if t.get("type") in SUBJECT_TYPES and t.get("type") != "carry"
              and t.get("to_slot") == s["index"] and transition_kind(t) == "object"), None)
    if T is None or not base:
        return None
    fr = next((f for f in T["frames"] if f.get("subject") and os.path.exists(os.path.join(base, f["subject"]))), None)
    if fr is None:
        return None
    import cv2
    from PIL import Image, ImageOps
    from .render import cover
    from .segment import SW, fit_shape, own_object
    W, H = tpl["w"], tpl["h"]
    sw = SW * 2
    sh = int(round(sw * H / W))
    im = cover(np.asarray(ImageOps.exif_transpose(Image.open(photo)).convert("RGB")), W, H, crop)
    small = cv2.resize(im, (sw, sh), interpolation=cv2.INTER_AREA)
    tm = np.asarray(Image.open(os.path.join(base, fr["subject"])).convert("L")) > 127
    t_s = cv2.resize(tm.astype(np.uint8), (sw, sh), interpolation=cv2.INTER_NEAREST) > 0
    b_s = cv2.resize(rect_mask(fr["band"], H, W).astype(np.uint8), (sw, sh), interpolation=cv2.INTER_NEAREST) > 0 \
        if fr.get("band") else None
    if fit_shape(small, t_s, fallback=False) is not None:
        return "shape"
    return "object" if own_object(small, t_s, band=b_s) is not None else "clean"


def _subject_pieces(tpl, s, base):
    """How many separate people the original's subject is on the middle frame of the reveal showing slot s
    (`segment.pieces` of its silhouette), 1 when unknown."""
    from .layers import SUBJECT_TYPES
    for t in tpl.get("transitions", []):
        if t.get("type") in SUBJECT_TYPES and t.get("type") != "carry" and t["to_slot"] == s["index"]:
            frs = [f for f in t["frames"] if f.get("subject")]
            if frs and base and os.path.exists(os.path.join(base, frs[len(frs) // 2]["subject"])):
                from PIL import Image
                from .segment import pieces
                return pieces(np.asarray(Image.open(os.path.join(base, frs[len(frs) // 2]["subject"])).convert("L")) > 127)
    return 1


def subject_photos(tpl, P, cut_to, roles, aspect, base=None, force=None):
    """Person reveals no video window can serve, each given a photo of a person reframed onto the original's whole
    subject (`reframe`): {slot index: (box IoU, photo, crop, video window's match, its name)}. A slot qualifies when
    its best video window's person box matches the original's below VIDEO_FIT_POOR (DboT on Daxton's car interiors:
    9.50 s a dark fragment at 0.15, 18.53 s a hand close-up at 0.02) and a photo reaches SUBJECT_PHOTO_MIN, at least
    SUBJECT_PHOTO_GAIN better. Each photo goes to one slot; slots and photos are paired for the largest total gain
    (two reveals wanting the same standing-person photo: LESSON 54). A photo with another number of people than the
    original's subject costs PEOPLE_MISMATCH (18.53 s is one standing man, not two photographers). `force`:
    {slot index: the box match its window really got} from a first plan (`plan` re-runs with it, LESSON 56)."""
    if not P.photos:
        return {}
    rows = []
    for s in tpl["slots"]:
        if s.get("fill") or s.get("kind") == "photo" or s["index"] not in cut_to or roles.get(s["index"]) == "arrive":
            continue
        sb, sat = _subject_target(tpl, s)
        if not sb:
            continue
        b = P.best_window(s.get("needs_seconds", s["duration"]), prefer_person=True, subject_box=sb, subject_at=sat,
                          subject_area=subject_area(tpl, s, base))
        vfit = subject_fit(b[1], b[2] + sat[0], sb, sat[1]) if b else 0.0
        if force and s["index"] in force:
            vfit = min(vfit, force[s["index"]])
        if vfit >= VIDEO_FIT_POOR:
            continue
        opts = {}
        n_want = _subject_pieces(tpl, s, base)
        for j, m in enumerate(P.photos):
            pb = photo_person_box(m)
            if pb:
                # ranked crops (`reframes`), the first the render's tracer and band gate accept (a zoom that puts
                # his hiker's head on the band's top can flood past the band: DboT 11.60 s, LESSON 62)
                ok = [(iou, c) for _r, c, iou in reframes(m, aspect, pb, sb)
                      if iou >= SUBJECT_PHOTO_MIN and iou >= vfit + SUBJECT_PHOTO_GAIN]
                # ... and, last, the best box match (the crop chosen before LESSON 62), so no photo is lost
                ok = ok[:REFRAME_TRIES - 1] + [max(ok, key=lambda o: o[0])] if ok else []
                for iou, c in ok:
                    if traceable(m, c, aspect) and band_gate(tpl, s, {"path": m["path"], "crop": c}, base)[0]:
                        opts[j] = (iou, c, PEOPLE_MISMATCH * (m.get("_npeople", 1) != n_want))
                        break
        if opts:
            rows.append((s["index"], vfit, f"{_name(b[1]['path'])} {b[2]:.2f} s" if b else "none", opts))
    if not rows:
        return {}
    from scipy.optimize import linear_sum_assignment
    G = np.full((len(rows), len(P.photos)), -1e3)
    for i, (_si, vfit, _n, opts) in enumerate(rows):
        for j, (iou, _c, miss) in opts.items():
            G[i, j] = iou - vfit - miss - 0.3 * P.photo_uses.get(P.photos[j]["path"], 0)
    out = {}
    for i, j in zip(*linear_sum_assignment(-G)):
        if G[i, j] <= -1e2:
            continue
        si, vfit, vname, opts = rows[i]
        out[si] = (opts[j][0], P.photos[j], opts[j][1], vfit, vname)
        P.use_photo(P.photos[j], next(x.get("t0") for x in tpl["slots"] if x["index"] == si))
    return out


def plan(tpl, media, base=None, _force=None):
    """Fill tpl's slots and footage overlays in place. Returns a list of human-readable decisions.
    A person reveal whose window lost to another reveal (the planner looked for a photo against the best window on
    its own, then an earlier reveal took that window: DboT 9.50 s left with box match 0.15) gets the photo search
    again: the plan is re-run once with those slots' real matches (LESSON 56). So does a layered person reveal whose
    window's person the render would reject (`band_gate`: it floods past the band, LESSON 57)."""
    snap = json.loads(json.dumps(tpl)) if _force is None else None
    out = _plan(tpl, media, base, _force)
    if snap is None:
        return out
    by = {m["path"]: m for m in media}
    poor = {}
    for s in tpl["slots"]:
        f = s.get("fill") or {}
        sb, sat = _subject_target(tpl, s)
        if sb and f.get("path") in by and by[f["path"]]["kind"] == "video" and not f.get("subject_photo"):
            fit = subject_fit(by[f["path"]], f.get("in", 0.0) + sat[0], sb, sat[1])
            if fit < VIDEO_FIT_POOR:
                poor[s["index"]] = fit
            elif not band_gate(tpl, s, f, base)[0]:
                poor[s["index"]] = 0.0          # the render would drop its person: no match at all (LESSON 57)
    if not poor:
        return out
    tpl.clear()
    tpl.update(snap)
    return _plan(tpl, media, base, poor)


def _plan(tpl, media, base, force):
    from .skills import enabled
    P = Planner(tpl, media)
    tdir = base                       # (the A-roll search below reuses the name `base`)
    W, H = tpl["w"], tpl["h"]
    slot_aspect = W / H
    cb = (tpl.get("canvas") or {}).get("box")            # slots play inside a box (letterbox / video on a card)
    if cb and enabled(tpl, "layout"):
        slot_aspect = (cb[2] - cb[0]) * W / max(1e-6, (cb[3] - cb[1]) * H)
    reel_grade(tpl, out_log := [])
    cut_to = _cutout_targets(tpl)
    obj_to = _object_targets(tpl) - cut_to
    hud = _hud_slots(tpl)
    roles = _game_roles(tpl)
    orig_people = original_people(tpl, tdir)
    levels = _motion_levels(tpl, P)
    lateral = _lateral(tpl)
    cut_to |= {k for k, v in roles.items() if v == "arrive"}
    out = list(out_log)
    if not enabled(tpl, "photo_video"):
        out.append("photo and video mix: off (photo shots take video; stills are not pulled from clips)")
    if not P.videos and not P.photos:
        raise RuntimeError("no clips or photos found")
    P.reserve(tpl, base)
    # 1. A-roll groups: the most talking-head-like clip
    done = set()
    groups = tpl.get("groups") or []
    if not enabled(tpl, "aroll"):
        groups = []
        out.append("A-roll: off (returning shots are filled one by one)")
    for g in groups:
        mem = [s for s in tpl["slots"] if s["index"] in g["slots"]]
        cands = sorted(P.videos, key=lambda m: (-m["talking"], -m["quality"]))
        cands = [m for m in cands if not any(m["path"] in u for u in [x for x in done])] or cands
        if not cands:
            continue
        m = cands[0]
        if m["talking"] < TALKING_MIN:
            # nobody talks to the camera in these clips: no clip is passed off as the presenter. Each A-roll
            # slot gets the steadiest window with a face in it (any clip), and the report says what is missing.
            for s in mem:
                d = s.get("needs_seconds", s["duration"])
                best = None
                for mv in P.videos:
                    L = _usable(mv)
                    dd = min(d, L)
                    for t0 in np.arange(0, max(0.0, L - dd) + 1e-6, 0.25):
                        w_ = _window(mv, t0, dd)
                        sc = window_score(mv, t0, dd) + 0.5 * face_share(mv, t0, dd) - 0.5 * P.motion_level(w_) \
                            - 0.12 * P.disruptions(w_) - (0.5 * (1 - dd / d) if dd < d else 0)
                        for a, b in P.used.get(mv["path"], []):
                            sc -= REUSE_OVERLAP * _overlap(t0, t0 + dd, a, b)
                        if best is None or sc > best[0]:
                            best = (sc, mv, float(t0))
                _set(s, best[1], round(best[2], 3), d, slot_aspect, P)
            out.append(f"{g['name']} ({len(mem)} slots): WARNING no clip looks like a talking head (best "
                       f"{_name(m['path'])}, score {m['talking']} < {TALKING_MIN}); each slot uses the steadiest "
                       f"window with a face. Add a clip of you talking to the camera for this template.")
            P.last_clip = None
            continue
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
    # 2. base slots. The shots a subject reveal shows go first (they need a particular kind of picture: a person
    # where the original's subject is, or scenery), plain photo slots last (any photo will do there): DboT's plain
    # photo slot at 17.27 s took the only rock-with-hikers photo before the rock reveal at 17.77 s was planned
    seg0 = len(out)
    pre = subject_photos(tpl, P, cut_to, roles, slot_aspect, tdir, force)
    reveal = cut_to | obj_to
    order = sorted(tpl["slots"], key=lambda s: (0 if s["index"] in reveal else 2 if s.get("kind") == "photo" else 1))
    for s in order:
        if s.get("fill"):
            continue
        if s.get("kind") == "card":
            # a plain title card stays a plain card (its words come from the words file)
            s["fill"] = {"path": s["card"]["path"], "in": 0.0, "auto": True, "card": True}
            out.append(f"slot {s['id']} (plain card, {s['duration']:.2f} s): the card's own colour")
            continue
        need = s.get("needs_seconds", s["duration"])
        if s.get("kind") == "photo" and P.photos and enabled(tpl, "photo_video"):
            m = P.best_photo(slot_aspect, s.get("t0"))
            s["fill"] = {"path": m["path"], "in": 0.0, "auto": True}
            c = crop_for(m, 0, 0, slot_aspect)
            if c:
                s["fill"]["crop"] = c
            # the cut itself is not the shot's motion: its first two frames are left out (with them, DZ0du's night
            # bridge, a near-still hold that drifts, averaged 0.81 and stayed frozen; without, holds 0.28-0.36,
            # true stills 0.13-0.14)
            mo = (tpl.get("motion") or [])[s["start"] + 2:s["end"]]
            if mo and not s.get("zoom") and np.mean([x.get("diff", 0) for x in mo]) > 0.2:
                # the original shot is not frozen (a handheld hold): a photo gets a slow 4 % push-in, not a stop
                s["zoom"] = [{"t": 0.0, "mag": 1.0}, {"t": round(s["duration"], 3), "mag": 1.04}]
            out.append(f"slot {s['id']} (photo, {s['duration']:.2f} s): {_name(m['path'])}"
                       + (", slow push-in (the original shot moves a little)" if s.get("zoom") else ""))
            continue
        if s["index"] in pre:
            iou, pm, c, vfit, vname = pre[s["index"]]
            s["fill"] = {"path": pm["path"], "in": 0.0, "auto": True, "crop": c, "subject_photo": True}
            if not s.get("zoom"):
                s["zoom"] = [{"t": 0.0, "mag": 1.0}, {"t": round(s["duration"], 3), "mag": 1.03}]
            out.append(f"slot {s['id']} ({s['kind']}, needs {need:.2f} s): photo {_name(pm['path'])} reframed so its "
                       f"person lands on the original's subject (box match {iou:.2f}; the best video window, {vname}, "
                       f"matches {vfit:.2f}), slow push-in")
            continue
        sb, sat = _subject_target(tpl, s)
        contrast = _panes_under(tpl, s, P)
        cut_from = _before_hard_cut(tpl, s, P)
        b = P.best_window(need, text_bands=text_bands(tpl, s), prefer_person=s["index"] in cut_to, people=hud.get(s["index"], 0),
                          subject_box=sb, subject_at=sat, subject_area=subject_area(tpl, s, tdir),
                          level=levels.get(s["index"]), no_people=roles.get(s["index"]) == "land" or s["index"] in obj_to,
                          lateral=lateral.get(s["index"], 0.0), arrive=roles.get(s["index"]) == "arrive",
                          people_like=orig_people.get(s["index"]),
                          orig_bands=(tpl.get("_orig_bands") or {}).get(s["index"]),
                          contrast_with=contrast, cut_from=cut_from,
                          exclude={x for x in done} if len(P.videos) > len(done) + 1 else ())
        if b is None:
            m = P.best_photo(slot_aspect, s.get("t0"))
            s["fill"] = {"path": m["path"], "in": 0.0, "auto": True}
            out.append(f"slot {s['id']}: no video left, photo {_name(m['path'])}")
            continue
        sc, m, t0 = b
        if s["index"] in obj_to and P.photos:
            # an object reveal (a rock, a tree) shows this shot inside the original's object silhouette. A window
            # that is a close-up of people (Daxton's car interiors: a hand and a ticket in the rock's shape at
            # DboT 17.77 s, a sleeve in the tree's at 15.63 s) reads as an intrusion, not an object: a scenery photo
            # reads as the reveal (ChatGPT DboT 2026-11-06, LESSON 52)
            pa = person_area(m, t0 - 0.5, t0 + 0.5)
            # ... and a window far darker than the original's shot is no open scenery either (DboT 15.63 s: a
            # person-free car-roof window, brightness 72, through the tree shape of a bright meadow, Lab L 149,
            # read as a car, not a tree; LESSON 54)
            w_ = _window(m, t0, need)
            gap = (s["look"]["mean"][0] - float(np.mean([x["bright"] for x in w_]))) if s.get("look") and w_ else 0.0
            # ... nor one far off in colour: a grey car window (Lab a/b 127/113) as the band of DboT 10.27 s, a warm
            # sunset (139/146), passed the brightness rule (ChatGPT DboT 2026-11-06 AM; LESSON 55)
            hg = hue_gap(s.get("look"), w_)
            off = pa > OBJECT_PERSON_MAX or gap > OBJECT_LOOK_GAP or hg > OBJECT_HUE_GAP
            ph = P.scenery_photo(slot_aspect, s.get("look"), s.get("t0"),
                                 own=lambda pm, pc: object_gate(tpl, s, pm["path"], pc, tdir)) if off else None
            if ph is not None:
                ph, c, ppa = ph
                s["fill"] = {"path": ph["path"], "in": 0.0, "auto": True}
                if c:
                    s["fill"]["crop"] = c
                if not s.get("zoom"):
                    s["zoom"] = [{"t": 0.0, "mag": 1.0}, {"t": round(s["duration"], 3), "mag": 1.04}]
                s["fill"]["object_photo"] = True
                out.append(f"slot {s['id']} ({s['kind']}, needs {need:.2f} s): scenery photo {_name(ph['path'])} for "
                           f"the object reveal (the best video window, {_name(m['path'])} {t0:.2f} s, is "
                           f"{pa:.2f} person, {gap:.0f} darker and {hg:.0f} off in colour from the original's shot; a photo with {ppa:.2f} person in view), "
                           f"slow push-in")
                continue
        _set(s, m, round(t0, 3), need, slot_aspect, P)
        still_note = ""
        rc = None if s["fill"].get("crop") else reframe_to(tpl, s, m, t0, need)
        if rc:
            s["fill"]["crop"] = rc
            still_note += ", reframed so the person sits where the original's does"
        if s.get("kind") == "photo" and enabled(tpl, "photo_video"):
            # a photo shot with no photo uploaded: one sharp frame of the clip, held, like the original's still
            # (DboT 15.3, 17.3, 19.3 s moved 3-10 grey levels a frame in the copy vs 0.1 in the original; Dec 4
            # iteration 013). The same slow push-in a photo gets when the original's still drifts a little.
            w_ = _window(m, t0, need)
            if w_:
                k = int(np.argmax([x["sharp"] - 20 * x["motion"] for x in w_]))
                s["fill"]["in"] = round(t0 + k / md.SAMPLE_FPS, 3)
            s["fill"]["still"] = True
            mo = (tpl.get("motion") or [])[s["start"] + 2:s["end"]]
            if mo and not s.get("zoom") and np.mean([x.get("diff", 0) for x in mo]) > 0.2:
                s["zoom"] = [{"t": 0.0, "mag": 1.0}, {"t": round(s["duration"], 3), "mag": 1.04}]
            still_note = f", held as a still at {s['fill']['in']:.2f} s (the original shot is a photo)"
        if s.get("pan"):
            # the original's camera move is made by a crop-pan, unless the user's own window already moves so
            w_ = _window(m, t0, need)
            own = [sum(x.get("pan", [0, 0])[i] for x in w_) for i in (0, 1)]
            want = (s["pan"]["dx"], s["pan"]["dy"])
            same = sum(o * np.sign(v) for o, v in zip(own, want) if abs(v) >= 0.25)
            s["pan_off"] = bool(same >= 0.5 * s["pan"]["travel"])
        out.append(f"slot {s['id']} ({s['kind']}, needs {need:.2f} s): {_name(m['path'])} "
                   f"{t0:.2f}-{t0 + need:.2f} s (score {sc:.2f})"
                   + (", a person at the start for the cut-out" if s["index"] in cut_to and roles.get(s["index"]) != "arrive" else "")
                   + (f" (subject box match {subject_fit(m, t0 + sat[0], sb, sat[1]):.2f} IoU with the original's)" if sb else "")
                   + (", people at the start for the teleport arrival" if roles.get(s["index"]) == "arrive" else "")
                   + (", an empty spot for the pearls to land" if roles.get(s["index"]) == "land" else "")
                   + (f", motion rank {levels[s['index']]:.2f} in the original" if s["index"] in levels else "")
                   + still_note)
    seg = out[seg0:]
    out[seg0:] = sorted(seg, key=lambda x: int(x.split()[1].rstrip(":")) if x.startswith("slot ") and
                        x.split()[1].rstrip(":").isdigit() else 10 ** 6)
    # 3. footage layers (graphics stay)
    for o in tpl.get("overlays", []):
        if o.get("kind") == "card":
            # a card is rebuilt from its own drawing; only its photo region (an avatar) takes the user's photo
            o["fill"] = {"path": o["card"]["base"], "in": 0.0, "auto": True, "card": True}
            if o["card"].get("photos") and P.photos:
                m = P.best_photo(1.0)
                o["card_photo"] = {"path": m["path"]}
            out.append(f"layer {o['id']} (card: {len(o['card'].get('lines', []))} text lines"
                       + (f", photo {_name(o['card_photo']['path'])}" if o.get("card_photo") else "") + ")")
            continue
        if o.get("kind") == "graphic" or o.get("fill"):
            continue
        k = o["keys"][0]
        asp = k["w"] / max(1, k["h"])
        n = sum(b - a for a, b in (o.get("appear") or [[o["frame0"], o["frame1"]]])) / tpl["fps"]
        if o.get("kind") == "photo" and P.photos and enabled(tpl, "photo_video"):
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


def text_bands(tpl, s):
    """{third of the frame (0 top, 1 middle, 2 bottom): the luminance of the template's main words there} for the
    words on screen for at least a third of slot s (one-word flashes don't count)."""
    from .textroles import role_of
    H = tpl["h"]
    acc = {}
    for it in tpl.get("text", []):
        ov = min(it["end"], s["end"]) - max(it["start"], s["start"])
        if ov < (s["end"] - s["start"]) / 3 or role_of(it) != "main" or not it.get("rgb"):
            continue
        b = it.get("original_box") or it["box"]
        band = int(min(2, max(0, ((b[1] + b[3]) / 2) / H * 3)))
        acc.setdefault(band, []).append(float(np.dot(it["rgb"], [0.299, 0.587, 0.114])))
    return {k: float(np.median(v)) for k, v in acc.items() if len(v) >= 3}


def text_clash(w, bands):
    """Share of a window's samples where some third with words in it is too close in brightness to them."""
    if not w or not bands:
        return 0.0
    bad = 0
    for x in w:
        bb = x.get("bands")
        if bb and any(abs(bb[k] - tl) < 70 for k, tl in bands.items()):
            bad += 1
    return bad / len(w)


def _name(p):
    return re.sub(r"^\d{10,}_", "", os.path.basename(p))


def _hard_cuts(tpl):
    """Frames where the original has a hard cut (ffmpeg's scene score > 0.3), measured once per plan."""
    if "_hard_cuts" not in tpl:
        from . import assets
        from .verify import scene_cuts
        try:
            tpl["_hard_cuts"] = scene_cuts(assets.reference(tpl))
        except Exception:
            tpl["_hard_cuts"] = []
    return tpl["_hard_cuts"]


def _before_hard_cut(tpl, s, P):
    """Mean Lab colour of the last half second of the clip already on the shot before `s` when the original
    cuts hard into `s` (no transition in between), else None."""
    if not any(abs(c - s["start"]) <= 1 for c in _hard_cuts(tpl)):
        return None
    if any(t.get("to_slot") == s["index"] for t in tpl.get("transitions", [])):
        return None
    a = next((x for x in tpl["slots"] if x["index"] == s["index"] - 1), None)
    f = (a or {}).get("fill") or {}
    m = next((v for v in P.videos if v["path"] == f.get("path")), None)
    if m is None:
        return None
    need = a.get("needs_seconds", a["duration"])
    w = _window(m, float(f.get("in", 0)) + max(0.0, need - 0.5), min(need, 0.5))
    labs = [x["lab"] for x in w if x.get("lab")]
    return np.mean(labs, axis=0) if labs else None


def _panes_under(tpl, s, P):
    """Mean Lab colour of the clip window already under shot `s` when `s` is the next shot of a tilted-panel
    transition (its panes show over that clip), else None."""
    for t in tpl.get("transitions", []):
        if t.get("type") != "panels" or t.get("to_slot") != s["index"]:
            continue
        a = next((x for x in tpl["slots"] if x["index"] == t.get("from_slot")), None)
        f = (a or {}).get("fill") or {}
        m = next((v for v in P.videos if v["path"] == f.get("path")), None)
        if m is None:
            return None
        w = _window(m, float(f.get("in", 0)), a.get("needs_seconds", a["duration"]))
        labs = [x["lab"] for x in w if x.get("lab")]
        return np.mean(labs, axis=0) if labs else None
    return None


REFRAME_ZOOM = 1.18      # a reframe crops to 1 / 1.18 of the clip (85 %) so the person can move toward the original's spot


def reframe_to(tpl, s, m, t0, need):
    """Crop [x0, y0, x1, y1] that moves the person in this clip window toward where the original shot has its
    person (a friend on the left third stays on the left third), or None when either has no person, they
    already line up, or the shot takes part in a transition (its mattes are traced on the uncropped frame)."""
    ob = (tpl.get("_orig_pbox") or {}).get(s["index"])
    if not ob or s.get("zoom") or any(t.get("from_slot") == s["index"] or t.get("to_slot") == s["index"]
                                      for t in tpl.get("transitions", [])):
        return None
    w = [x for x in _window(m, t0, need) if x.get("pbox") and x.get("people", 0) > 0]
    if len(w) < max(1, len(_window(m, t0, need)) // 2):
        return None
    ub = np.median([x["pbox"] for x in w], axis=0)
    ucx, ucy = (ub[0] + ub[2]) / 2, (ub[1] + ub[3]) / 2
    ocx, ocy = (ob[0] + ob[2]) / 2, (ob[1] + ob[3]) / 2
    if abs(ucx - ocx) < 0.08 and abs(ucy - ocy) < 0.08:
        return None
    f = 1.0 / REFRAME_ZOOM
    # the crop's own place for the person = the original's place: x0 + ocx * f = ucx
    x0 = float(np.clip(ucx - ocx * f, 0, 1 - f))
    y0 = float(np.clip(ucy - ocy * f, 0, 1 - f))
    return [round(x0, 4), round(y0, 4), round(x0 + f, 4), round(y0 + f, 4)]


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
        em = re.match(r"^\s*@(name|title|chat|label|ui|card|post)(\d+)\s*=\s*(.*)$", line)
        if em:                     # game HUD words: @name1 = Daxton, @title2 = Lake Tahoe | 1,897 m, @chat1 = ...
            items[f"{em.group(1)}{int(em.group(2))}"] = em.group(3).strip().replace(" | ", "\n")
        elif mm:
            items[int(mm.group(1))] = mm.group(2).strip()
        elif not line.strip().startswith("//"):
            words += line.split()
            if line.strip():
                items.setdefault("_lines", []).append(line.strip())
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
    Items left without a word are hidden. Returns (#used, #unused words).
    A hook line (hooks.add_text_hook, items flagged `hook`) is not a caption: it keeps its words and place."""
    hook_items = [it for it in tpl.get("text", []) if it.get("hook")]
    if hook_items:
        tpl["text"] = [it for it in tpl["text"] if not it.get("hook")]
        try:
            return apply_words(tpl, words, items, base)
        finally:
            tpl["text"] = tpl["text"] + hook_items
    items = items or {}
    strip_original_words(tpl)
    W = tpl["w"]
    apply_hud_words(tpl, items)
    items_s = {k: v for k, v in items.items() if isinstance(k, str)}
    lines = items_s.pop("_lines", [])
    items = {k: v for k, v in items.items() if isinstance(k, int)}
    from .textroles import role_of
    if lines and not items and _fill_by_lines(tpl, lines):
        _relayout(tpl, W, base)
        return sum(len(x.split()) for x in lines), 0
    order = reading_order(tpl.get("text", []))
    blocks = {} if items else {b[0]: b for b in buildup_blocks(tpl["text"], order)}
    wi = 0
    nrole = {}
    fill = {}                                  # item index -> words planned by its build-up block
    for n, i in enumerate(order):
        it = tpl["text"][i]
        role = role_of(it)
        if i in blocks and role == "main":
            # a build-up block (DfBga's 0-6 s quote) is one sentence: it takes the user's sentence whole,
            # never half of it with the rest spilling into the next block
            k = _sentence_len(words, wi, len(blocks[i]))
            parts = words[wi:wi + k]
            for j, q in enumerate(blocks[i]):
                fill[q] = parts[j] if j < len(blocks[i]) - 1 else " ".join(parts[j:])
            wi += len(parts)
        if role in ("label", "ui"):
            # labels and footage text take only their own words (@label1, @ui1), never caption words
            nrole[role] = nrole.get(role, 0) + 1
            it["text"] = items_s.get(f"{role}{nrole[role]}", "")
        elif (n + 1) in items:
            it["text"] = items[n + 1]
        elif i in fill:
            it["text"] = fill[i]
        elif wi < len(words):
            it["text"] = words[wi]
            wi += 1
        else:
            it["text"] = ""
        it["user_text"] = bool(it["text"])
        it["auto_contrast"] = True
        it["hidden"] = not it["text"]
    for b in blocks.values():
        _tier_sizes(tpl["text"], b)
    _relayout(tpl, W, base)
    for first, b in blocks.items():
        shown = [tpl["text"][q] for q in b if not tpl["text"][q].get("hidden")]
        if shown:
            box = [min(q["box"][0] for q in shown), min(q["box"][1] for q in shown),
                   max(q["box"][2] for q in shown), max(q["box"][3] for q in shown)]
            for q in shown:
                q["contrast_group"] = {"id": f"block{first}", "box": box}
                if not q.get("outline") or q["outline"].get("auto"):
                    q.pop("outline", None)        # a measured outline stays; an earlier automatic one is redone
    return wi, max(0, len(words) - wi)


# little words a build-up typesets small (DfBga: "if", "the", "you" at ~70 px next to ~115 px words)
FUNCTION_WORDS = set("""a an the and or but nor so yet if as of at by for from in into on onto to up with over
than then that this these those i you he she it we they me him her us my your his its our their what when who
whom which where why how is am are was were be been do does did not no can will just""".split())


def _bare(w):
    return "".join(c for c in (w or "").lower() if c.isalnum() or c == "'")


def is_function_word(w):
    return _bare(w) in FUNCTION_WORDS


def buildup_blocks(txt, order):
    """Build-up text (track "stacked": words piling up over one shot) split into its blocks, each a list of item
    indices in reading order. A block ends where the next word sits well below it (DfBga: the quote at the top,
    y 37-416, then a second one at the bottom from y 788)."""
    from .textroles import role_of
    out = []
    by_shot = {}
    bx = lambda i: txt[i].get("original_box") or txt[i]["box"]  # noqa: E731
    for i in order:
        it = txt[i]
        if it.get("track") == "stacked" and role_of(it) == "main":
            by_shot.setdefault(it.get("shot_end", it["end"]), []).append(i)
    for se, idx in by_shot.items():
        lh = float(np.median([bx(i)[3] - bx(i)[1] for i in idx]))
        # a word the build-up pass missed (DfBga's first "if", too small for it) but the generic pass read: same
        # shot, same colour, inside the block's area -> part of the block (and its rows) too
        x0 = min(bx(i)[0] for i in idx) - lh
        y0 = min(bx(i)[1] for i in idx) - lh
        x1 = max(bx(i)[2] for i in idx) + lh
        y1 = max(bx(i)[3] for i in idx) + lh
        cols = {txt[i].get("colour") for i in idx}
        for i in order:
            it, b = txt[i], bx(i)
            if i not in idx and not it.get("track") and role_of(it) == "main" and it.get("colour") in cols and \
                    it["end"] == se and it["start"] < se and b[0] >= x0 and b[1] >= y0 and b[2] <= x1 and b[3] <= y1:
                it["track"] = "stacked"
                idx.append(i)
        idx.sort(key=order.index)
        cur, bottom = [], None
        for i in idx:
            b = bx(i)
            if cur and b[1] > bottom + 1.5 * lh:
                out.append(cur)
                cur = []
            cur.append(i)
            bottom = b[3] if len(cur) == 1 else max(bottom, b[3])
        out.append(cur)
    return [b for b in out if len(b) >= 3]


def _sentence_len(words, wi, n):
    """How many of the user's words (from wi) a block of n words takes: the sentence that ends nearest to n words
    when one ends within a few words of n (a 13-word question into a 12-word block), else n."""
    best = None
    for j in range(wi, min(len(words), wi + n + max(2, n // 4) + 1)):
        if words[j].rstrip("\"')”’").endswith((".", "?", "!")):
            k = j - wi + 1
            if abs(k - n) <= max(2, n // 4) and (best is None or abs(k - n) < abs(best - n)):
                best = k
    return best or n


def _tier_sizes(txt, block):
    """A build-up's size hierarchy belongs to the words, not the slots: where the original sets its little words
    small (every small word a function word, measured on its own fitted sizes), a user's function word in a big
    slot takes the block's small size and a content word in a small slot the block's middle size."""
    its = [txt[i] for i in block]
    sz = []
    for it in its:
        o = (it.get("original_text") or "").strip()
        b = it.get("original_box") or it["box"]
        if not o:
            return
        sz.append(tr.fit(o, b[2] - b[0], b[3] - b[1], _font_for(it))[0])
    med = float(np.median(sz))
    small = [k for k, s in enumerate(sz) if s < 0.8 * med]
    big = [k for k, s in enumerate(sz) if s >= 0.8 * med]
    if len(small) < 2 or not big:
        return
    fn_small = np.mean([is_function_word(its[k]["original_text"]) for k in small])
    fn_big = np.mean([is_function_word(its[k]["original_text"]) for k in big])
    if fn_small < 0.75 or fn_big > 0.25:
        return                                   # this template's sizes don't follow the words: keep the slots'
    s_small = float(np.median([sz[k] for k in small]))
    s_mid = float(np.median([sz[k] for k in big if sz[k] < 1.3 * med] or [med]))
    for k, it in enumerate(its):
        it.pop("tier_scale", None)
        words = (it.get("text") or "").split()
        if not words:
            continue
        fn = all(is_function_word(w) for w in words)
        if fn and k in big:
            it["tier_scale"] = round(s_small / sz[k], 3)
        elif not fn and k in small:
            it["tier_scale"] = round(s_mid / sz[k], 3)


def _merge_typeon(first, row, line, boxes):
    """A typed line filled as one item: one reveal for the whole line from its words' reveals (the typed edge
    across the line's box), the cursor likewise; the item starts with the line's first letter."""
    if not any((q.get("animation") or {}).get("type") == "type-on" for q in row):
        return
    x0, x1 = line[0], line[2]
    st0 = min(q["start"] for q in row)
    end = max(q["end"] for q in row)
    edge, cur = {}, {}
    for q, bx in zip(row, boxes):
        an = q.get("animation") or {}
        rev = an.get("reveal") or [[0, 1.0]]
        for k in range(q["start"], end):
            v = 0.0
            for off, sh in rev:
                if k - q["start"] >= off:
                    v = sh
            if v > 0:
                edge[k] = max(edge.get(k, x0), bx[0] + v * (bx[2] - bx[0]))
        for off, c in an.get("cursor") or []:
            if c is not None and c >= 0:
                cur[q["start"] + off] = bx[0] + c * (bx[2] - bx[0])
            else:
                cur.setdefault(q["start"] + off, None)
    rv, last = [], -1.0
    for k in range(st0, end):
        v = round(float(np.clip((edge.get(k, x0) - x0) / max(1, x1 - x0), 0, 1)), 3)
        v = max(v, last)
        if v - last >= 0.01:
            rv.append([k - st0, v])
            last = v
    cv, lastc = [], "x"
    for k in sorted(cur):
        c = cur[k]
        val = -1 if c is None else round((c - x0) / max(1, x1 - x0), 3)
        if val != lastc:
            cv.append([k - st0, val])
            lastc = val
    first["start"] = st0
    first["end"] = end
    first["animation"] = {"type": "type-on", "reveal": rv, "cursor": cv}


def _fill_by_lines(tpl, lines):
    """When the words file has exactly one line per caption line on screen (main words that sit on one row at the
    same time: a static caption read as 2 or 4 OCR pieces), each line goes to its row as a whole: the row's first
    item carries the line, the other pieces are hidden, and the relayout places it on the original baseline."""
    from .textroles import role_of
    txt = tpl.get("text", [])
    main = [i for i in reading_order(txt) if role_of(txt[i]) == "main"]
    rows = []
    for i in main:
        it = txt[i]
        b = it.get("original_box") or it["box"]
        for r in rows:
            j = r[0]
            bj = txt[j].get("original_box") or txt[j]["box"]
            # one row: same start, or (a line that types on word by word) the same measured line box while both
            # are on screen
            same_line = it.get("line_box") and txt[j].get("line_box") == it.get("line_box") and \
                it["start"] < txt[j]["end"] and txt[j]["start"] < it["end"]
            if (txt[j]["start"] == it["start"] or same_line) and \
                    min(b[3], bj[3]) - max(b[1], bj[1]) >= 0.4 * min(b[3] - b[1], bj[3] - bj[1]):
                r.append(i)
                break
        else:
            rows.append([i])
    if len(rows) != len(lines) or (len(rows) == len(main) and not any(txt[i].get("line_item") for i in main)):
        return False                       # not line-shaped: one word per item as before (a template whose
        #                                    captions are whole-line items is line-shaped by itself)
    for r, line in zip(rows, lines):
        r = sorted(r, key=lambda i: (txt[i].get("original_box") or txt[i]["box"])[0])
        for k, i in enumerate(r):
            it = txt[i]
            if k == 0:
                bs = [(txt[q].get("original_box") or txt[q]["box"]) for q in r]
                bs += [txt[q]["line_box"] for q in r if txt[q].get("line_box")]   # the whole inked line
                lb = [min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)]
                # the words' own boxes, before the first word's box becomes the line's
                _merge_typeon(it, [txt[q] for q in r], lb,
                              [list(txt[q].get("original_box") or txt[q]["box"]) for q in r])
                it["original_box"] = lb
                it["original_text"] = " ".join(txt[q].get("original_text") or "" for q in r).strip() or it.get("original_text")
                it.pop("orig_fit", None)
                it["text"] = line
                if (it.get("animation") or {}).get("type") == "type":
                    it["last_typed"] = True          # the whole line types from this item
            else:
                it["text"] = ""
            it["user_text"] = bool(it["text"])
            it["auto_contrast"] = True
            it["hidden"] = not it["text"]
    for i in range(len(txt)):
        if i not in main:
            txt[i]["text"], txt[i]["hidden"] = txt[i].get("text", "") if txt[i].get("user_text") else "", \
                not txt[i].get("user_text")
    return True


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
    for i, o in enumerate([o for o in tpl.get("overlays", []) if o.get("kind") == "card"]):
        v = items.get(f"card{i + 1}", "")
        o["card_text"] = [p.strip() for p in v.split("\n")] if v else []
    # embedded posts' app chrome: @post1 = handle | likes | comments | reposts | shares
    posts = [o for o in tpl.get("overlays", []) if o.get("chrome")]
    for i, o in enumerate(posts):
        v = items.get(f"post{i + 1}") or items.get("post1") or ""
        parts = [p.strip() for p in v.split("\n")] if v else []
        o["chrome"]["handle"] = parts[0] if parts else ""
        o["chrome"]["counts"] = parts[1:5]


def _vbox(text, size, font):
    """Ink top / bottom of `text` relative to its baseline at `size` (PIL, anchor 'ls')."""
    f = tr._font(tr.font_path(font), max(1, int(round(size))))
    b = f.getbbox(text or "x", anchor="ls")
    return b[1], b[3]


def _style_key(it):
    """Caption style class: white-ish text vs coloured (DZ0du's yellow title-card lines are their own style)."""
    rgb = it.get("rgb") or [255, 255, 255]
    return (it.get("colour"), min(rgb) >= 180)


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
    # rows that overlap once complete are one row (DfBga "if somebody else": "else" sits in the middle of the tall
    # "somebody" line but comes first by its bottom, before "somebody" joined "if")
    merged = True
    while merged:
        merged = False
        for a in range(len(rows)):
            for b in range(a + 1, len(rows)):
                ra, rb = rows[a], rows[b]
                a0, a1 = min(o["original_box"][1] for o in ra), max(o["original_box"][3] for o in ra)
                b0, b1 = min(o["original_box"][1] for o in rb), max(o["original_box"][3] for o in rb)
                if min(a1, b1) - max(a0, b0) >= 0.8 * min(a1 - a0, b1 - b0) and \
                        ra[0].get("track") == rb[0].get("track") == "stacked" and \
                        any(o["start"] < p["end"] and p["start"] < o["end"] for o in ra for p in rb):
                    rows[a] = ra + rb
                    del rows[b]
                    merged = True
                    break
            if merged:
                break
    # items far apart on one line are separate lines (two labels under two pictures), not one row of words
    split = []
    for r in rows:
        r.sort(key=lambda i: i["original_box"][0])
        cur = [r[0]]
        for a, b in zip(r[:-1], r[1:]):
            h_ = max(a["original_box"][3] - a["original_box"][1], b["original_box"][3] - b["original_box"][1])
            if b["original_box"][0] - a["original_box"][2] > 1.5 * h_:
                split.append(cur)
                cur = []
            cur.append(b)
        split.append(cur)
    rows = split
    # one caption style per reel: held / phrase captions of one colour class share one size (their measured boxes swing
    # 36-82 px with footage specks, DZ0du); a line more than 8 % off the style's median takes the median
    style = {}
    for it in txt:
        if it.get("track") == "static":
            if "orig_fit" not in it:
                o_ = "".join(c for c in (it.get("original_text") or it["text"]) if not tr.is_emoji(c)).strip() or "x"
                b_ = it["original_box"]
                it["orig_fit"] = list(tr.fit(o_, b_[2] - b_[0], b_[3] - b_[1], _font_for(it)))
            style.setdefault(_style_key(it), []).append(it["orig_fit"][0])
    style_med = {k: float(np.median(v)) for k, v in style.items() if len(v) >= 4}
    for r in rows:
        r.sort(key=lambda i: i["original_box"][0])
        ox0, ox1 = min(i["original_box"][0] for i in r), max(i["original_box"][2] for i in r)
        gaps = [b["original_box"][0] - a["original_box"][2] for a, b in zip(r[:-1], r[1:])]
        hs = [i["original_box"][3] - i["original_box"][1] for i in r]
        gap = float(np.clip(np.median(gaps), 0.15 * np.median(hs), 0.6 * np.median(hs))) if gaps else 0.0
        centred = abs((ox0 + ox1) / 2 - W / 2) < 0.06 * W
        if centred and r[0].get("track") == "stacked":
            # a full-width line of a left-aligned build-up is not centred: it starts on the block's left margin
            # like the other lines on screen with it (DfBga "if somebody else" at x 24 like "trained", "would")
            lefts = [min(o["original_box"][0] for o in q) for q in rows if q is not r and
                     q[0].get("track") == "stacked" and any(o["start"] < p["end"] and p["start"] < o["end"]
                                                            for o in q for p in r)]
            if sum(abs(lx - ox0) < 0.03 * W for lx in lefts) >= 2:
                centred = False
        if any((i.get("animation") or {}).get("type") == "type-on" for i in r):
            centred = False                 # a typed line grows from its left edge: keep that edge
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
            if track < -0.02:
                # the stand-in font is wider than the reel's: a smaller size, not letters (and the spaces between
                # words) squeezed together ("whatifwemisstheexit?" at -0.05)
                w_at = tr.draw_ink(orig, size, -0.02, font).width
                size *= min(1.0, (ob[2] - ob[0]) / max(1, w_at))
                track = -0.02
            track = max(-0.05, min(0.1, track))
            size *= it.get("tier_scale", 1.0)        # build-up hierarchy follows the user's words (_tier_sizes)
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


def fit_one(tpl, kind, ident, path, cache_dir=None):
    """The user dropped one file on a slot (kind "slot") or layer ("overlay"): pick its best part and crop.
    A-roll slots all get the clip, in sync when it is long enough, else each its own best part.
    cache_dir: the template's .cache, where the upload pre-scan left this clip's scan."""
    m = md.scan_file(path, cache_dir=cache_dir)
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
