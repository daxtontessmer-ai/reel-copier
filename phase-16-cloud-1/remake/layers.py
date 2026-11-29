"""Subject transitions, split into their layers (LESSONS 40-42).

A "cut-out" transition in a template reel is not one blob. Measured on DboT (frames 177, 228, 246, 328, 426, 444):

- **subject** layer: one shot's subject (people, a rock with hikers on it) drawn with hard edges over the other
  shot, at the place it has in its own shot, so when the cut comes the subject does not move (the hand-off).
  Usually the NEXT shot's subject arrives early over the old shot ("next"); the mirror case keeps the OLD shot's
  subject over the incoming shot until it hands off ("carry"). Both are the same edit: one shot inside a subject
  matte, the other outside.
- **band** layer: a straight strip / box of the same next shot that grows with it (DboT 10.27 s and 18.53 s: a
  horizontal band of the sunset shot, and the person in it breaks out above and below the band).
- **stroke**: an outline drawn around the subject (a white/colour rim). Measured, never assumed: a ring around
  the subject's edge that matches neither shot and has one colour. DboT has none (its edge goes straight onto
  the old shot), so nothing is drawn there.

`decompose` reads one transition frame (480 px wide analysis frames), `split_transition` a whole transition,
`stroke_of` measures the outline at full size. The render (`render._subject_layers`) draws the same layers from
the user's footage: the band from the template's geometry, the subject traced in the user's shot.
"""
import cv2
import numpy as np

SUBJECT_TYPES = ("cutout", "layered", "carry")


def _runs(on, gap=3):
    idx = np.nonzero(on)[0]
    if not len(idx):
        return []
    runs, a = [], idx[0]
    for p, q in zip(idx[:-1], idx[1:]):
        if q - p > gap:
            runs.append((int(a), int(p)))
            a = q
    runs.append((int(a), int(idx[-1])))
    return runs


def _straight(m, a, b, tol=0.035):
    """The band's inner edges (rows a and b of a row-band) are straight lines: per column, where the band's
    mask ends above a / below b, its spread (middle 60 % of columns, so a subject breaking out does not count)
    is within tol of the height. A tree canopy or a person's shoulders cover whole rows too, with a ragged edge."""
    h, w = m.shape
    for edge, step in ((a, -1), (b, 1)):
        if edge in (0, h - 1):
            continue
        lo, hi = (max(0, edge - int(0.15 * h)), edge + 1) if step < 0 else (edge, min(h, edge + int(0.15 * h)))
        seg = m[lo:hi]
        if step < 0:
            # last uncovered row going up from the edge
            pos = np.array([np.max(np.nonzero(~c)[0]) if (~c).any() else 0 for c in seg.T])
        else:
            pos = np.array([np.min(np.nonzero(~c)[0]) if (~c).any() else len(c) for c in seg.T])
        q = np.percentile(pos, [20, 80])
        if q[1] - q[0] > tol * h:
            return False
    return True


def find_band(m, min_len=0.08, cover=0.6, mean_cover=0.8):
    """A straight strip of the matte: rows (or columns) covered >= `cover` across the frame forming one run of
    >= min_len of the frame (mean coverage >= mean_cover: dark parts of the band can look like the old shot), with sharp ends (coverage falls below 0.45 within 4 % of the frame on each side
    that is not the frame edge). Returns [x0, y0, x1, y1] fractions or None. A person or rock never covers 75 %
    of a row with straight edges; a band does even with its subject punching a hole in it."""
    h, w = m.shape
    best = None
    for ax in (1, 0):                       # ax=1: row coverage -> horizontal band
        cov = m.mean(axis=ax)
        L = len(cov)
        for a, b in _runs(cov >= cover):
            if b - a + 1 < min_len * L or b - a + 1 > 0.97 * L or cov[a:b + 1].mean() < mean_cover:
                continue
            step = max(2, int(0.04 * L))
            sharp_a = a == 0 or cov[max(0, a - step):a].min() <= 0.45
            sharp_b = b == L - 1 or cov[b + 1:min(L, b + 1 + step)].min() <= 0.45
            if not (sharp_a and sharp_b):
                continue
            if not _straight(m if ax == 1 else m.T, a, b):
                continue
            if best is None or b - a > best[1] - best[0]:
                best = (a, b, ax)
    if best is None:
        return None
    a, b, ax = best
    if ax == 1:
        cols = m[a:b + 1].mean(axis=0)
        xs = np.nonzero(cols >= 0.5)[0]
        return [round(xs.min() / w, 4), round(a / h, 4), round((xs.max() + 1) / w, 4), round((b + 1) / h, 4)]
    rows = m[:, a:b + 1].mean(axis=1)
    ys = np.nonzero(rows >= 0.5)[0]
    return [round(a / w, 4), round(ys.min() / h, 4), round((b + 1) / w, 4), round((ys.max() + 1) / h, 4)]


def find_box(m, fill=0.9, min_side=0.15):
    """An inset BOX the matte is mostly made of (not a full-width band: DboT 11.60 s, a box 0.77 of the width
    with the next shot's person breaking out above and below it): the span of columns / rows covered >= 3/4
    of the box's plateau (a breakout or a horizon sliver beside the box covers far less), filled >= `fill`, each side >= min_side of the frame and short of the
    whole frame, with sharp sides. Returns [x0, y0, x1, y1] fractions or None. A silhouette's bounding
    box is never 90 % filled."""
    h, w = m.shape
    if m.sum() < 0.02 * m.size:
        return None
    cols, rows = m.mean(axis=0), m.mean(axis=1)
    # the box's columns / rows share one coverage (its plateau: the median covered one); the breakout's columns
    # cover more (box + legs + hair), the rows beside the box far less
    xs = np.nonzero(cols > 0.75 * np.median(cols[cols > 0.05]))[0]
    ys = np.nonzero(rows > 0.75 * np.median(rows[rows > 0.05]))[0]
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    if x1 - x0 < min_side * w or y1 - y0 < min_side * h or (x1 - x0 > 0.97 * w and y1 - y0 > 0.97 * h):
        return None
    if m[y0:y1, x0:x1].mean() < fill:
        return None
    # sharp sides: just inside each side is covered, just outside mostly not (a breakout crosses part of a side;
    # the box's own dark pixels can look like the old shot, so inside is not always full)
    d = max(2, int(0.012 * w))
    for inside, outside in ((m[y0:y0 + d, x0:x1], m[max(0, y0 - 2 * d):y0 - d, x0:x1] if y0 >= 2 * d else None),
                            (m[y1 - d:y1, x0:x1], m[y1 + d:y1 + 2 * d, x0:x1] if y1 + 2 * d <= h else None),
                            (m[y0:y1, x0:x0 + d], m[y0:y1, max(0, x0 - 2 * d):x0 - d] if x0 >= 2 * d else None),
                            (m[y0:y1, x1 - d:x1], m[y0:y1, x1 + d:x1 + 2 * d] if x1 + 2 * d <= w else None)):
        o = float(outside.mean()) if outside is not None and outside.size else 0.0
        if inside.mean() < 0.6 or o > 0.5 or inside.mean() - o < 0.35:     # DboT 278: in 0.66-1.0, out <= 0.29
            return None
    return [round(x0 / w, 4), round(y0 / h, 4), round(x1 / w, 4), round(y1 / h, 4)]


def rect_mask(r, h, w):
    m = np.zeros((h, w), bool)
    if r:
        m[int(round(r[1] * h)):int(round(r[3] * h)), int(round(r[0] * w)):int(round(r[2] * w))] = True
    return m


def _clean(m, min_frac=0.004, rel=0.12):
    """Drop specks and thin texture (trees, grass that happen to look like the other shot), fill holes."""
    h, w = m.shape
    k = max(3, (w // 160) | 1)
    u = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(u)
    if n < 2:
        return np.zeros_like(m, bool)
    areas = st[1:, cv2.CC_STAT_AREA]
    big = areas.max()
    keep = [i + 1 for i, a in enumerate(areas) if a >= min_frac * h * w and a >= rel * big]
    out = np.isin(lab, keep).astype(np.uint8)
    out = cv2.morphologyEx(out, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    inv = 1 - out
    n2, lab2, st2, _ = cv2.connectedComponentsWithStats(inv)
    for i in range(1, n2):
        x, y, bw, bh, _a = st2[i]
        if x > 0 and y > 0 and x + bw < w and y + bh < h:
            out[lab2 == i] = 1
    return out > 0


def people(frame):
    """Person probability at the frame's size (None without the model)."""
    from . import persons
    if not persons.available():
        return None
    return persons.person_prob(frame)


def _person_layer(p, m, keep_in=None, u=None, boxed=False):
    """Person components (model p > 0.5) that are mostly inside the matte m (dilated): the people the matte
    is made of. keep_in: extra area a person may also cover (the band); boxed: keep_in is a measured inset box
    (a PiP box the subject breaks out of), whose inside is the new shot's on every pixel."""
    if p is None:
        return None
    pm = p > 0.5
    if u is not None:
        # people of the outside shot touching the inside shot's person (DboT 228: the hiker in front of the two
        # men) are one blob to the model; only pixels unlike the outside shot (or in the matte) are the new one
        pm &= cv2.dilate(u.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool) | m
        pm = cv2.morphologyEx(pm.astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)) > 0
    pm = pm.astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(pm)
    md = cv2.dilate(m.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
    if keep_in is not None:
        md = md | keep_in
    out = np.zeros(m.shape, bool)
    for i in range(1, n):
        comp = lab == i
        if st[i, cv2.CC_STAT_AREA] < 0.002 * m.size:
            continue
        # mostly inside the matte (dilated), and really part of it: an old-shot person's moving edge is
        # "unlike" the old frame but not like the new shot (DboT 228: the left man's hair rim)
        thick = cv2.erode(comp.astype(np.uint8), np.ones((5, 5), np.uint8)).sum() >= 0.25 * comp.sum()
        # an inset box is the new shot on every pixel: a person standing in it with only legs and hair outside it
        # (DboT 11.60 s: 25 % outside) is the new shot's, as long as some of them breaks out. Not for a found
        # band (DboT 18.53 s keeps its object breakout: the band's own people stay in the band)
        own = (comp & m).sum() >= 0.3 * comp.sum() or (boxed and (comp & m).sum() >= 0.1 * comp.sum()
                                                        and (comp & (m | keep_in)).sum() >= 0.6 * comp.sum())
        if thick and (comp & md).sum() >= 0.6 * comp.sum() and own and float(p[comp].mean()) >= 0.7:
            out |= comp
    return out


def unlike(F, X, thr=28):
    """Pixels of F clearly unlike frame X (blurred, mean abs difference > thr)."""
    a = cv2.GaussianBlur(F.astype(np.float32), (0, 0), 1.5)
    b = cv2.GaussianBlur(X.astype(np.float32), (0, 0), 1.5)
    return np.abs(a - b).mean(axis=2) > thr


def grow(m, u, share=0.3):
    """m grown into the components of u (pixels unlike the outside shot) that m already holds >= share of:
    the inside shot's subject moves between the reveal and the reference frame after the cut, so "looks like
    the reference" alone leaves holes (DboT 228: the hiker over the sunset)."""
    n, lab, st, _ = cv2.connectedComponentsWithStats(u.astype(np.uint8))
    md = cv2.dilate(m.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    hit = np.bincount(lab[md].ravel(), minlength=n)
    keep = [i for i in range(1, n) if hit[i] >= share * st[i, cv2.CC_STAT_AREA]]
    return m | np.isin(lab, keep)


def decompose(F, raw, p=None, out_ref=None, band=None):
    """One transition frame -> {band, subject (bool mask), kind, matte (bool, band | subject)}.
    raw: the "looks like the inside shot" matte (float 0-1) at F's size; p: person probability of F;
    out_ref: the outside shot's last clean frame (its "unlike" mask finds a band whose content moved);
    band: a box already measured (an inset's rect the next shot's subject breaks out of), else it is looked for."""
    m = raw > 0.5
    h, w = m.shape
    u = unlike(F, out_ref) if out_ref is not None else m
    boxed = band is not None
    if band is None:
        b1, b2 = find_band(m), find_band(m | u)
        # the band of the matte or, when it holds that band, the band of "unlike the old shot" (the band's
        # content moved: DboT 446-449, a sunset sky that pans)
        band = b2 if b2 and (not b1 or (b2[1] <= b1[1] + 0.01 and b2[3] >= b1[3] - 0.01)) else b1
    bm = rect_mask(band, h, w)
    spill = _clean(m & ~bm)
    persons_ = _person_layer(p, m & ~bm if band else m, keep_in=bm if band else None,
                             u=u if out_ref is not None else None, boxed=boxed)
    kind = "object"
    is_person = persons_ is not None and persons_.sum() and spill.sum() and (persons_ & ~bm).sum() >= 0.4 * spill.sum()
    if not is_person and out_ref is not None:
        # an object: grow into what is clearly not the outside shot, unless the outside shot itself moved
        # (a camera move makes "unlike" cover the frame: DboT 179+)
        g = grow(m, u & ~bm)
        if (g & ~bm).sum() <= 1.6 * max(1, (m & ~bm).sum()):
            spill = _clean(g & ~bm)
    if is_person:
        subj = persons_ | (spill & cv2.dilate(persons_.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool))
        kind = "person"
    elif band:
        subj = spill
    else:
        subj = _clean(m)
    if subj.sum() < 0.002 * m.size:
        subj = np.zeros_like(m)
    return {"band": band, "subject": subj, "kind": kind, "matte": bm | subj}


def side(F, A, B, raw):
    """Which shot's SUBJECT is the silhouette: "next" when the matte (pixels like B) is the silhouette, "carry"
    when the matte is most of the frame and what is left (pixels like A) is a silhouette over the new shot."""
    a = float((raw > 0.5).mean())
    return "carry" if a >= 0.55 and find_band(raw > 0.5) is None else "next"


def stroke_of(Ff, Af, Bf, subj, inside="B", max_w=14):
    """Outline around the subject, measured at full size: rings 1..max_w px outside the subject edge. A ring is
    stroke when it matches neither shot there (min(|F-A|, |F-B|) > 30) on >= 70 % of it and its colour is one
    colour (median channel spread < 40). Returns {"width", "rgb"} or None (no outline: the edge goes straight
    onto the other shot)."""
    H, W = Ff.shape[:2]
    s = cv2.resize(subj.astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST)
    if s.sum() < 200:
        return None
    other = Af if inside == "B" else Bf
    own = Bf if inside == "B" else Af
    d = np.minimum(np.abs(Ff.astype(np.int16) - other.astype(np.int16)).mean(axis=2),
                   np.abs(Ff.astype(np.int16) - own.astype(np.int16)).mean(axis=2))
    prev = s.copy()
    width, cols = 0, []
    for r in range(1, max_w + 1):
        dl = cv2.dilate(s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
        ring = (dl > 0) & (prev == 0)
        prev = dl
        if ring.sum() < 50:
            break
        foreign = d[ring] > 30
        if foreign.mean() < 0.7:
            break
        c = Ff[ring][foreign]
        if np.median(c.max(axis=1).astype(int) - c.min(axis=1)) > 40 and np.std(c, axis=0).mean() > 30:
            break
        width = r
        cols.append(np.median(c, axis=0))
    if width < 2:
        return None
    return {"width": width, "rgb": [int(v) for v in np.median(np.array(cols), axis=0)]}


def split_transition(frames, raws, A, B, people_fn=people, bands=None):
    """A whole transition: per frame decompose; the transition's type is "layered" when a band shows on >= half
    of its frames and a subject breaks out of it, "carry" when the old shot's subject is kept over the new one,
    else "cutout". bands: per-frame boxes already measured (an inset with a breakout: never a carry).
    Returns (type, per-frame dicts)."""
    sides = [side(F, A, B, r) for F, r in zip(frames, raws)]
    carry = bands is None and sides.count("carry") > 0.5 * len(sides)
    out = []
    for i, (F, r) in enumerate(zip(frames, raws)):
        rr = (1 - r) if carry else r
        out.append(decompose(F, rr, people_fn(F) if people_fn else None, out_ref=B if carry else A,
                             band=bands[i] if bands else None))
    # a subject that collapses on one frame (the model merged it with someone of the other shot: DboT 232) holds
    # the shape it had the frame before; the original's reveals keep their shape from frame to frame
    areas = [float(d["subject"].mean()) for d in out]
    med = float(np.median(areas)) if areas else 0.0
    for i in range(1, len(out)):
        if med > 0 and areas[i] < 0.4 * med and areas[i - 1] >= 0.4 * med:
            d = out[i]
            d["subject"] = out[i - 1]["subject"].copy()
            d["held"] = True
            d["matte"] = rect_mask(d["band"], *d["subject"].shape) | d["subject"]
            areas[i] = areas[i - 1]
    nb = sum(d["band"] is not None for d in out)
    ns = sum(bool(d["subject"].sum()) for d in out)
    if carry:
        typ = "carry"
    elif nb >= 0.5 * len(out) and ns >= 0.5 * nb and any(d["band"] and (d["subject"] & ~rect_mask(
            d["band"], *d["subject"].shape)).sum() > 0.003 * d["subject"].size for d in out):
        typ = "layered"
    else:
        typ = "cutout"
    return typ, out


def breakout(raw, rect, min_comp=0.004):
    """Share of the frame where the inside shot shows OUTSIDE an inset's box, in pieces touching the box: the next
    shot's subject breaking out of its PiP box (DboT 11.60 s: the hooded man's legs below the box, his hair above
    it). Specks, the box's own edge fuzz (< min_comp of the frame each) and thin slivers (the old shot's moving
    person's edges look like the new shot: DZ-In 4.3 s, a split screen) do not count: pieces must be solid (an
    opening 1/48 of the width wide)."""
    m = raw > 0.5
    h, w = m.shape
    r = rect_mask(rect, h, w)
    near = cv2.dilate(r.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    k = max(3, (w // 48) | 1)
    solid = cv2.morphologyEx((m & ~r).astype(np.uint8), cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    near = cv2.dilate(near.astype(np.uint8), np.ones((k, k), np.uint8)) > 0     # the opening eats the contact rim
    n, lab, st, _ = cv2.connectedComponentsWithStats(solid)
    return float(sum(st[i, cv2.CC_STAT_AREA] for i in range(1, n)
                     if st[i, cv2.CC_STAT_AREA] >= min_comp * m.size and near[lab == i].any()) / m.size)


def breaks_out(raws, rects, share=0.01, steady=0.6):
    """An inset whose subject breaks out of its box on >= `steady` of its frames (>= share of the frame each): a
    layered reveal with the box as its band, not a plain PiP box (LESSON 51). A real breakout holds through the
    reveal (DboT 11.60 s: 7/7 frames, 0.03 each); the old shot's moving person flickers in and out (DZ-In: 5/12)."""
    hits = [breakout(r, b) >= share for r, b in zip(raws, rects)]
    return bool(hits) and sum(hits) >= steady * len(hits)


def transition_kind(T):
    """What a subject transition's subject is, over the whole transition: "object" (a rock with hikers, a tree:
    DboT 15.64, 17.77 s) when most of its frames' subjects are objects, else "person" (a tie goes to person). One
    answer per transition, so the user's matte does not switch method half way (LESSON 50)."""
    ks = [f.get("subject_kind") for f in T.get("frames", []) if f.get("subject_kind")]
    return "object" if ks and ks.count("object") > len(ks) / 2 else "person"


def person_box(frame, subj):
    """The whole person a subject silhouette belongs to (fractions [x0, y0, x1, y1]), or None: the person model's
    pieces on the original frame that hold at least a third of the silhouette. A layered reveal's silhouette is only
    the part breaking OUT of the band (DboT 18.53 s: the man's legs below it, y 0.86-1.0); the person stands on in
    the band (y 0.39-1.0), and that whole figure is what the user's shot must match (LESSON 54)."""
    import cv2
    from . import persons
    s = np.asarray(subj) > 0
    if not s.any():
        return None
    try:
        p = persons.person_prob(np.ascontiguousarray(frame)) > 0.5
    except Exception:
        return None
    if p.shape != s.shape:
        s = cv2.resize(s.astype(np.uint8), (p.shape[1], p.shape[0]), interpolation=cv2.INTER_NEAREST) > 0
    n, lab, _st, _ = cv2.connectedComponentsWithStats(p.astype(np.uint8))
    keep = np.zeros(p.shape, bool)
    for i in range(1, n):
        c = lab == i
        if (c & s).sum() >= max(1, s.sum()) / 3:
            keep |= c
    return subject_box(keep | s) if keep.any() else None


def subject_box(m):
    """Bounding box (fractions) of a bool mask, or None."""
    ys, xs = np.nonzero(m)
    if not len(xs):
        return None
    h, w = m.shape
    return [round(xs.min() / w, 4), round(ys.min() / h, 4), round((xs.max() + 1) / w, 4), round((ys.max() + 1) / h, 4)]
