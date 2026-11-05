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
    (DboT 17.77 s on Daxton's C0128, LESSON 44). Returns float32 0/1 at the mask's size; the model mask if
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


class UserMatte:
    """Per cut-out transition: the matte of frame f from the incoming (B) frame."""

    def __init__(self, transition, W, H, base_area):
        self.t, self.W, self.H = transition, W, H
        self.prev = None
        self.area = base_area
        self.mode = None
        self.centre = (0.5, 0.55)
        self.sample = None

    def get(self, fb):
        """The subject's matte, or None when the user's shot has no person to cut out: the transition then
        plays as a hard cut at its end (A until then). An invented shape (an oval) is never drawn."""
        m = subject(fb, self.prev)
        if m is None and self.prev is None:
            # not (yet) found: this frame stays the old shot; the next frames try again
            if self.mode is None:
                self.mode = "none"
            return np.zeros((self.H, self.W), np.float32)
        if m is None:
            m = self.prev                     # lost for a frame: keep the last shape
        self.prev = m
        self.mode = "segment"
        big = cv2.resize(m.astype(np.float32), (self.W, self.H), interpolation=cv2.INTER_LINEAR)
        # hard and opaque, like the original's cut-outs (no stroke, no glow, no half-transparent ghost: the
        # model's soft edge made a see-through hand at DboT 13.67 s); a 1 px anti-aliased edge only
        out = np.clip(cv2.GaussianBlur(_solid(big > 0.5).astype(np.float32), (0, 0), 0.8), 0, 1)
        if self.sample is None:                          # kept for the render check (matte vs person)
            self.sample = (cv2.resize(fb, (240, int(240 * self.H / self.W))), cv2.resize(out, (240, int(240 * self.H / self.W))))
        return out
