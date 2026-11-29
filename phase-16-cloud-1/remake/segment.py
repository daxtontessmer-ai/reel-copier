"""Cut-out mattes from the user's own clip: the subject of the incoming shot, found in that shot.

A template's cut-out transition (the next shot revealed in the shape of its subject) was measured as the
silhouette of the ORIGINAL reel's person. On new footage that shape is a random blob, so the render cuts the
matte again from the user's frame: the person (OpenCV Haar face -> a body box under it) or, without a face,
nothing (no person -> the clean wipe below), refined with GrabCut (classic graph-cut segmentation, no model
files). The next frames start from the previous mask so the shape follows the subject. If the segment is
implausible (too small, too big, ragged) or there is no person, no matte is drawn: the transition becomes a
hard cut at its end (lesson: never invent a matte that is not in the original). All local OpenCV.
"""
import cv2
import numpy as np

from .media import faces

SW = 270                     # working width


def _plausible(m):
    a = float(m.mean())
    if not 0.015 <= a <= 0.8:
        return False
    n, lab, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), 8)
    if n < 2:
        return False
    big = st[1:, cv2.CC_STAT_AREA].max()
    return big >= 0.5 * m.sum()


def _largest(m):
    n, lab, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), 8)
    if n < 2:
        return m
    k = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    out = (lab == k).astype(np.uint8)
    # fill holes
    ff = out.copy()
    h, w = ff.shape
    msk = np.zeros((h + 2, w + 2), np.uint8)
    cv2.floodFill(ff, msk, (0, 0), 1)
    return out | (1 - ff)


def _grabcut(img, mask=None, rect=None, fg_boxes=(), iters=4):
    h, w = img.shape[:2]
    gm = np.full((h, w), cv2.GC_BGD, np.uint8)
    if mask is not None:
        gm[:] = cv2.GC_PR_BGD
        er = cv2.erode(mask, np.ones((7, 7), np.uint8))
        dl = cv2.dilate(mask, np.ones((15, 15), np.uint8))
        gm[dl > 0] = cv2.GC_PR_FGD
        gm[er > 0] = cv2.GC_FGD
        gm[dl == 0] = cv2.GC_PR_BGD
        border = np.zeros_like(mask)
        border[:3], border[-3:], border[:, :3], border[:, -3:] = 1, 1, 1, 1
        gm[(border > 0) & (dl == 0)] = cv2.GC_BGD
    else:
        x0, y0, x1, y1 = rect
        gm[y0:y1, x0:x1] = cv2.GC_PR_FGD
    for x0, y0, x1, y1 in fg_boxes:
        gm[max(0, y0):y1, max(0, x0):x1] = cv2.GC_FGD
    bg, fg = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
    try:
        cv2.grabCut(cv2.cvtColor(img, cv2.COLOR_RGB2BGR), gm, None, bg, fg, iters, cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        return None
    return ((gm == cv2.GC_FGD) | (gm == cv2.GC_PR_FGD)).astype(np.uint8)


def subject(frame, prev=None):
    """Binary subject mask (SW wide) of an RGB frame, or None. `prev` = the previous frame's mask.
    The person is traced by the local person-segmentation model (`persons.py`, DeepLab-v3 in OpenCV DNN);
    no shape is ever made up: without a person this returns None."""
    from . import persons
    H0, W0 = frame.shape[:2]
    if persons.available():
        sh0 = int(round(SW * H0 / W0))
        small = cv2.resize(frame, (SW * 2, sh0 * 2), interpolation=cv2.INTER_AREA)
        pm = persons.person_mask(small, None)
        if pm is None:
            return None
        a = float((pm > 0.5).mean())
        if not 0.01 <= a <= 0.9:
            return None
        return refine(small, pm)                                         # 540 px wide
    return _subject_classic(frame, prev)


def refine(img, pm):
    """The model's person mask snapped to the frame's own edges (GrabCut seeded by the mask: sure inside the
    eroded mask, maybe-person where the model is unsure and around the head's top, maybe-background in a ring
    around it). The raw model mask leaves ragged see-through "crowns" where it half-catches a dark cap or hair
    (DboT 17.77 s on Daxton's C0128, LESSON 46). Returns float32 0/1 at the mask's size; the model mask if
    GrabCut fails."""
    h, w = pm.shape
    hard = (pm > 0.5).astype(np.uint8)
    if img.shape[:2] != (h, w):
        img = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA)
    k = max(3, w // 40)
    disk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1))
    gm = np.full((h, w), cv2.GC_BGD, np.uint8)
    gm[cv2.dilate(hard, disk) > 0] = cv2.GC_PR_BGD
    ys = np.nonzero(hard.any(1))[0]
    if len(ys):
        top, hh = ys[0], ys[-1] - ys[0]
        cols = np.nonzero(hard[top:top + max(2, hh // 4)].any(0))[0]
        gm[max(0, top - max(2, hh // 5)):top + hh // 4, cols[0]:cols[-1] + 1] = cv2.GC_PR_BGD
    gm[pm > 0.3] = cv2.GC_PR_FGD
    gm[cv2.erode(hard, disk) > 0] = cv2.GC_FGD
    if not (gm == cv2.GC_FGD).any():
        return hard.astype(np.float32)
    bg, fg = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
    try:
        cv2.grabCut(cv2.cvtColor(np.ascontiguousarray(img), cv2.COLOR_RGB2BGR), gm, None, bg, fg, 3,
                    cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        return hard.astype(np.float32)
    out = ((gm == cv2.GC_FGD) | (gm == cv2.GC_PR_FGD)).astype(np.float32)
    return out if out.mean() >= 0.5 * hard.mean() else hard.astype(np.float32)


def ragged(m):
    """Outline raggedness of a traced subject (largest solid component): its perimeter over its convex hull's.
    The raw model mask on a dark cap/hair edge is notched (see-through "crowns"); `refine` lowers it."""
    b = _solid(np.asarray(m) > 0.5).astype(np.uint8)
    cs, _ = cv2.findContours(b, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cs:
        return None
    c = max(cs, key=cv2.contourArea)
    return float(cv2.arcLength(c, True) / max(1.0, cv2.arcLength(cv2.convexHull(c), True)))


def _subject_classic(frame, prev=None):
    """Without the model: face -> GrabCut (only a GrabCut result, never its seed shape)."""
    H, W = frame.shape[:2]
    sh = int(round(SW * H / W))
    img = cv2.resize(frame, (SW, sh), interpolation=cv2.INTER_AREA)
    if prev is not None:
        m = _grabcut(img, mask=prev, iters=2)
        if m is not None:
            m = _largest(cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)))
            if _plausible(m) and abs(m.mean() - prev.mean()) < 0.5 * prev.mean() + 0.02:
                return m
    g = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    # faces are found at 480 px (small faces in group / car shots), segmentation runs at SW
    dw = 480
    gd = cv2.cvtColor(cv2.resize(frame, (dw, int(round(dw * H / W))), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY)
    fc = [(int(x * SW / dw), int(y * SW / dw), max(2, int(w * SW / dw)), max(2, int(h * SW / dw)), fr)
          for x, y, w, h, fr in faces(gd)]
    if fc:
        x, y, fw, fh, _ = fc[0]
        rect = (max(0, int(x - 1.3 * fw)), max(0, int(y - 0.5 * fh)), min(SW, int(x + 2.3 * fw)), sh)
        m = _grabcut(img, rect=rect, fg_boxes=[(x + fw // 4, y + fh // 4, x + 3 * fw // 4, y + 3 * fh // 4)])
        if m is None or not _plausible(_largest(cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)))):
            # seed with this person's head and shoulders (from their face) and let GrabCut fit the edges
            seed = np.zeros((sh, SW), np.uint8)
            cv2.ellipse(seed, (x + fw // 2, y + fh // 2), (int(0.6 * fw), int(0.75 * fh)), 0, 0, 360, 1, -1)
            pts = np.array([[x - int(0.9 * fw), sh], [x + fw + int(0.9 * fw), sh],
                            [x + fw + int(0.5 * fw), y + int(1.3 * fh)], [x - int(0.5 * fw), y + int(1.3 * fh)]])
            cv2.fillPoly(seed, [pts.astype(np.int32)], 1)
            m = _grabcut(img, mask=seed, iters=3)          # the seed itself is never used as the matte
    else:
        from .media import _cascade
        ub = _cascade("haarcascade_upperbody.xml").detectMultiScale(cv2.equalizeHist(g), 1.08, 3,
                                                                    minSize=(SW // 5, SW // 5))
        if not len(ub):
            return None      # no person: a guessed "object in the middle" is too often junk -> no matte
        x, y, w, h = max(ub, key=lambda r: r[2] * r[3])
        rect = (max(0, int(x - 0.1 * w)), max(0, int(y - 0.1 * h)), min(SW, int(x + 1.1 * w)), sh)
        m = _grabcut(img, rect=rect, fg_boxes=[(x + w // 3, y + h // 3, x + 2 * w // 3, y + 2 * h // 3)])
    if m is None:
        return None
    m = _largest(cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)))
    return m if _plausible(m) else None


def _solid(b):
    """A traced subject as a solid shape: components >= 15 % of the largest, holes filled."""
    n, lab, st, _ = cv2.connectedComponentsWithStats(b.astype(np.uint8))
    if n < 2:
        return b
    areas = st[1:, cv2.CC_STAT_AREA]
    keep = [i + 1 for i, a in enumerate(areas) if a >= 0.15 * areas.max()]
    out = np.isin(lab, keep).astype(np.uint8)
    inv = 1 - out
    n2, lab2, st2, _ = cv2.connectedComponentsWithStats(inv)
    h, w = b.shape
    for i in range(1, n2):
        x, y, bw, bh, _a = st2[i]
        if x > 0 and y > 0 and x + bw < w and y + bh < h:
            out[lab2 == i] = 1
    return out > 0


def ellipse(W, H, area, cx=0.5, cy=0.55):
    """A soft ellipse wipe of `area` (fraction of the frame) centred at (cx, cy)."""
    m = np.zeros((H, W), np.float32)
    a = np.sqrt(max(0.01, area) * W * H / np.pi / 1.6)       # semi-axes: b = 1.6 a (portrait-ish)
    cv2.ellipse(m, (int(cx * W), int(cy * H)), (int(a), int(1.6 * a)), 0, 0, 360, 1.0, -1)
    return cv2.GaussianBlur(m, (0, 0), 2)


SNAP_KEEP_IOU = 0.9           # fit_shape: a snapped silhouette must keep this much of the template's shape


def fit_shape(img, tm, fallback=True):
    """The original's subject silhouette `tm` (bool, img's size) snapped to the user's frame: GrabCut seeded by it
    (sure inside its eroded core, maybe-subject inside it, maybe-background in a ring around it, background beyond).
    The shape's size and place are the template's, its edges follow the user's own picture. Used for object
    reveals (a rock with hikers, a tree: a person model has nothing to find there) and when the user's person is
    far off the original's subject (LESSON 50). Falls back to the silhouette itself when GrabCut wanders off it."""
    h, w = tm.shape
    t8 = tm.astype(np.uint8)
    if t8.sum() < 0.002 * t8.size:
        return None
    k = max(3, w // 45)
    disk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1))
    gm = np.full((h, w), cv2.GC_BGD, np.uint8)
    gm[cv2.dilate(t8, disk, iterations=3) > 0] = cv2.GC_PR_BGD
    gm[t8 > 0] = cv2.GC_PR_FGD
    core = cv2.erode(t8, disk, iterations=2)
    gm[core > 0] = cv2.GC_FGD
    out = None
    if (gm == cv2.GC_FGD).any() and (gm != cv2.GC_FGD).any():
        bg, fg = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
        try:
            cv2.grabCut(cv2.cvtColor(np.ascontiguousarray(img), cv2.COLOR_RGB2BGR), gm, None, bg, fg, 3,
                        cv2.GC_INIT_WITH_MASK)
            out = (gm == cv2.GC_FGD) | (gm == cv2.GC_PR_FGD)
        except cv2.error:
            out = None
    # the snapped shape may only refine the silhouette's edges, never redraw it: on a picture with nothing like the
    # object in it GrabCut follows whatever edge is there (DboT 15.63 s on Daxton's mountain photo: the trunk dropped
    # and the leafy crown became the ridge line, IoU 0.76, read as "a broad irregular shape, not a tree"; 9.50 s: a
    # jagged fragment instead of the backpacker). Below SNAP_KEEP_IOU the template's own silhouette is used (LESSON 54)
    if out is None or (out & tm).sum() / max(1, (out | tm).sum()) < SNAP_KEEP_IOU:
        if not fallback:
            return None
        out = tm.copy()
    return _solid(out).astype(np.float32)


OBJECT_AREA = (0.3, 3.0)      # own_object: the user's object covers this x the original's object's area


def own_object(img, tm, prev=None, band=None):
    """The incoming shot's OWN object for an object reveal (LESSON 58): what the person model's 20 classes see
    in the user's frame other than people (his bison, a horse, a car), as many pieces as the original's object, edges
    snapped to the picture. The original's tree or rock outline punched into a different picture reads as ragged
    blobs (DboT 15.63 s: a leafy crown cut into a mountain range) or slices the user's object (17.77 s: the rock
    line through his bison). None when the frame has no thing, or one far off the original's size
    (OBJECT_AREA); `prev` keeps the last shape for a frame the model loses it on. In a layered reveal (`band`, bool
    at img's size) only what breaks out of the band counts, as for a traced person (`shape_gate`): it must break
    out, and by at most 2.5x the original's breakout (+ 0.01 of the frame)."""
    from . import persons
    if not persons.available():
        return None
    m = persons.thing_mask(img)
    if m is None:
        return prev
    m = keep_main(m, pieces(tm))
    if prev is None:
        t = np.asarray(tm) > 0.5
        if band is not None:
            pa, ta = float((m & ~band).mean()), float((t & ~band).mean())
            if pa < max(0.002, OBJECT_AREA[0] * ta) or pa > 2.5 * ta + 0.01:
                return None
        elif not OBJECT_AREA[0] <= float(m.mean()) / max(1e-4, float(t.mean())) <= OBJECT_AREA[1]:
            return None
    return _solid(refine(img, m.astype(np.float32)) > 0.5).astype(np.float32)


RAGGED_CLEAN = 1.6            # clean_shape: only an outline this ragged (perimeter / hull perimeter) is smoothed


def clean_shape(tm):
    """The original's object silhouette without its ragged bits (a tree crown's leaf fringe, stray specks), for an
    object reveal whose user shot has neither that object nor one of its own: an outline more ragged than
    RAGGED_CLEAN (DboT's tree 2.07; people and rocks 1.15-1.44) gets a closing and opening in step with the
    object's size (at most 2 % of the width), small pieces dropped, holes filled; others only lose specks and holes
    (a 2 % opening cut the 10.27 s jumper's legs off: IoU 0.58 with the original). Seen through a different picture the leaf fringe was a
    scatter of dark blobs (DboT 15.63 s on Daxton's mountain photo, LESSON 58)."""
    t = np.asarray(tm).astype(np.uint8)
    rg = ragged(t)
    if rg is None or rg < RAGGED_CLEAN:
        return _solid(t > 0).astype(np.float32)      # a plain outline (a jumper's thin legs) stays as it is
    k = int(np.clip(0.06 * np.sqrt(t.sum()), 1, t.shape[1] // 50))     # in step with the object's size
    disk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1))
    out = cv2.morphologyEx(cv2.morphologyEx(t, cv2.MORPH_CLOSE, disk), cv2.MORPH_OPEN, disk)
    if out.sum() < 0.5 * t.sum():
        out = t
    return _solid(out > 0).astype(np.float32)


def keep_main(m, n_keep=1, rel=0.5, min_frac=0.003):
    """The user's traced people trimmed to the original's subject count: the n_keep largest pieces, plus any piece
    at least `rel` of the largest. A second, smaller person in the back (DboT 13.67 s on Daxton's C0128: the
    back-seat passenger's head as a dark blob beside the centred person) is not part of a one-person reveal."""
    m = np.asarray(m) > 0.5
    n, lab, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8))
    if n <= 2:
        return m
    areas = st[1:, cv2.CC_STAT_AREA]
    order = np.argsort(-areas)
    keep = [i + 1 for k, i in enumerate(order)
            if areas[i] >= min_frac * m.size and (k < n_keep or areas[i] >= rel * areas[order[0]])]
    return np.isin(lab, keep) if keep else m


def pieces(tm, min_frac=0.003):
    """How many separate pieces the original's subject silhouette has (>= min_frac of the frame each)."""
    t = np.asarray(tm) > 0.5
    n, _l, st, _ = cv2.connectedComponentsWithStats(t.astype(np.uint8))
    return max(1, int(sum(st[i, cv2.CC_STAT_AREA] >= min_frac * t.size for i in range(1, n))))


LAYERED_AREA_MAX = 3.0        # a layered reveal's traced person, outside the band, on every frame: at most this x the
                              # original's (render check `subject_transitions`; the planner's `band_gate` replays it)


def shape_gate(pm, tm, band=None, max_area=2.5, min_iou=0.2):
    """Is the user's traced person a fair stand-in for the original's subject `tm`? Off when their boxes barely
    overlap (13.67 s: a hand at the left edge for a centred torso), or, in a layered reveal (band given: its
    subject only shows where it breaks out of the band), the person covers more than max_area x the original's
    subject outside the band (DboT 18.53 s: a car-interior close-up flooding the band and hiding the old shot).
    A plain cut-out keeps an oversized real person: the original's two-hiker silhouette cut from a car close-up
    read as a glitch, not a person (DboT 7.37 / 9.50 s on Daxton's clips, LESSON 50). Returns (ok, why)."""
    from .layers import subject_box
    from .auto import box_iou
    p = np.asarray(pm) > 0.5
    t = np.asarray(tm) > 0.5
    if band is not None:
        p, t = p & ~band, t & ~band
    ta, pa = float(t.mean()), float(p.mean())
    if ta < 0.002:
        return True, "no subject outside the band"
    if band is not None and pa > max_area * ta + 0.01:
        return False, f"person {pa:.3f} of the frame vs the original's {ta:.3f}"
    iou = box_iou(subject_box(p), subject_box(t)) if p.any() else 0.0
    if iou < min_iou:
        return False, f"person box IoU {iou:.2f} with the original's subject"
    return True, f"person area {pa:.3f} vs {ta:.3f}, box IoU {iou:.2f}"


def _sample(fb, out):
    """Frame + matte kept for the render check, at the tracer's own width (2 * SW): on a 240 px thumbnail the
    person model loses dark sleeves the tracer found and the check failed a good matte (DboT 7.37 s, LESSON 60)."""
    sz = (2 * SW, int(round(2 * SW * fb.shape[0] / fb.shape[1])))
    return cv2.resize(fb, sz, interpolation=cv2.INTER_AREA), cv2.resize(out, sz)


class UserMatte:
    """Per cut-out transition: the matte of frame f from the incoming (B) frame.

    The method follows the template's subject (LESSON 50): a PERSON reveal traces the user's person (`subject`);
    an OBJECT reveal, or a person reveal whose user person is far off the original's subject (`shape_gate`, decided
    once per transition on the first traced frame), snaps the original's silhouette to the user's frame
    (`fit_shape`). `mode` is "segment", "shape" or "none"."""

    def __init__(self, transition, W, H, base_area, kind="person"):
        self.t, self.W, self.H = transition, W, H
        self.prev = None
        self.area = base_area
        self.mode = None
        self.kind = kind
        self.why = None
        self.centre = (0.5, 0.55)
        self.sample = None
        self.n_keep = None
        self.clean = False

    def _object(self, small, t_s, b_s=None):
        """An object reveal, decided on its first frame (LESSON 58): the original's silhouette when the user's frame
        holds that very object (the snap keeps SNAP_KEEP_IOU of it) -> "shape"; else the user's own object, traced
        on every frame -> "object"; else the original's silhouette, cleaned (`clean_shape`) -> "shape"."""
        if self.mode is None:
            m = fit_shape(small, t_s, fallback=False)
            if m is not None:
                self.mode, self.why = "shape", "object subject: the original's object found in your shot"
                return m
            m = own_object(small, t_s, band=b_s)
            if m is not None:
                self.mode = "object"
                self.why = f"your shot's own object traced (area {float(m.mean()):.3f} vs the original's {float(t_s.mean()):.3f})"
                self.prev = m
                return m
            self.mode, self.clean = "shape", True
            self.why = "object subject: the original's silhouette (cleaned) on your shot, which has no object of its own"
            return clean_shape(t_s)
        m = own_object(small, t_s, prev=self.prev)
        self.prev = m if m is not None else self.prev
        return self.prev

    def _hard(self, m, fb):
        big = cv2.resize(m.astype(np.float32), (self.W, self.H), interpolation=cv2.INTER_LINEAR)
        out = np.clip(cv2.GaussianBlur(_solid(big > 0.5).astype(np.float32), (0, 0), 0.8), 0, 1)
        if self.sample is None:
            self.sample = _sample(fb, out)
        return out

    def get(self, fb, tm=None, band=None):
        """The subject's matte for the user's frame fb. tm: the original's subject silhouette on this frame (bool,
        any size), band: the layered reveal's band (bool, W x H) or None. Without a template shape and with no
        person in the user's shot the transition plays as a hard cut at its end (A until then)."""
        # "none" (no person found on the earlier frames) still goes through the gate: the first frame a person
        # turns up on decides, as the first frame would have (DboT 18.53 s: a person found from the 2nd frame on
        # skipped the gate, box match 0.06; LESSON 52)
        if self.mode == "object":                        # the user's own object, traced on every frame
            sw = SW * 2
            sh = int(round(sw * self.H / self.W))
            m = own_object(cv2.resize(fb, (sw, sh), interpolation=cv2.INTER_AREA), self.prev, prev=self.prev)
            self.prev = m if m is not None else self.prev
            return self._hard(self.prev, fb)
        if tm is not None and self.mode in (None, "none", "shape"):
            sw = SW * 2
            sh = int(round(sw * self.H / self.W))
            t_s = cv2.resize(tm.astype(np.uint8), (sw, sh), interpolation=cv2.INTER_NEAREST) > 0
            small = cv2.resize(fb, (sw, sh), interpolation=cv2.INTER_AREA)
            if self.kind == "object" and self.mode in (None, "object"):
                b_s = cv2.resize(band.astype(np.uint8), (sw, sh), interpolation=cv2.INTER_NEAREST) > 0 \
                    if band is not None else None
                m = self._object(small, t_s, b_s)
                if m is not None:
                    return self._hard(m, fb)
            use_shape = self.mode == "shape" or self.kind == "object"
            if not use_shape:
                m = subject(fb, self.prev)
                if m is not None:
                    self.n_keep = pieces(t_s)
                    m = keep_main(m, self.n_keep)
                    b_s = cv2.resize(band.astype(np.uint8), (sw, sh), interpolation=cv2.INTER_NEAREST) > 0 \
                        if band is not None else None
                    ok, self.why = shape_gate(m, t_s, b_s)
                    if ok:
                        self.mode = "segment"
                        self.prev = m
                        return self._hard(m, fb)
                    use_shape = True
                else:
                    # no person yet: this frame stays the old shot, and the gate decides on the first frame one
                    # turns up (not the ungated trace below, nor the person model run twice)
                    self.mode = self.mode or "none"
                    return np.zeros((self.H, self.W), np.float32)
            if use_shape:
                m = clean_shape(t_s) if self.clean else fit_shape(small, t_s)
                if m is not None:
                    if self.mode != "shape":
                        self.why = self.why or "object subject: the original's silhouette on the user's frame"
                    self.mode = "shape"
                    return self._hard(m, fb)
                if self.mode == "shape":
                    return np.zeros((self.H, self.W), np.float32)
        m = subject(fb, self.prev)
        if m is None and self.prev is None:
            # not (yet) found: this frame stays the old shot; the next frames try again
            if self.mode is None:
                self.mode = "none"
            return np.zeros((self.H, self.W), np.float32)
        if m is None:
            m = self.prev                     # lost for a frame: keep the last shape
        elif self.n_keep:
            m = keep_main(m, self.n_keep)     # as many people as the original's subject (LESSON 53)
        self.prev = m
        self.mode = "segment"
        big = cv2.resize(m.astype(np.float32), (self.W, self.H), interpolation=cv2.INTER_LINEAR)
        # hard and opaque, like the original's cut-outs (no stroke, no glow, no half-transparent ghost: the
        # model's soft edge made a see-through hand at DboT 13.67 s); a 1 px anti-aliased edge only
        out = np.clip(cv2.GaussianBlur(_solid(big > 0.5).astype(np.float32), (0, 0), 0.8), 0, 1)
        if self.sample is None:                          # kept for the render check (matte vs person)
            self.sample = _sample(fb, out)
        return out
