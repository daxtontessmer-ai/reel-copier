"""Cut-out mattes from the user's own clip: the subject of the incoming shot, found in that shot.

A template's cut-out transition (the next shot revealed in the shape of its subject) was measured as the
silhouette of the ORIGINAL reel's person. On new footage that shape is a random blob, so the render cuts the
matte again from the user's frame: the person (OpenCV Haar face -> a body box under it) or, without a face,
the thing in the middle that stands out, refined with GrabCut (classic graph-cut segmentation, no model
files). The next frames start from the previous mask so the shape follows the subject. If the segment is
implausible (too small, too big, ragged), a clean ellipse wipe of the original matte's area is used instead,
centred where the subject is. All local OpenCV.
"""
import cv2
import numpy as np

from .media import faces

SW = 270                     # working width


def _plausible(m):
    a = float(m.mean())
    if not 0.04 <= a <= 0.75:
        return False
    n, lab, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), 8)
    if n < 2:
        return False
    i = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    if st[i, cv2.CC_STAT_AREA] < 0.7 * m.sum():
        return False
    # a person/object is not a thin flat strip (a horizon band, a caption bar, a test barcode)
    bw, bh = st[i, cv2.CC_STAT_WIDTH], st[i, cv2.CC_STAT_HEIGHT]
    return bh >= 0.2 * m.shape[0] and bw <= 4 * bh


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
    """Binary subject mask (SW wide) of an RGB frame, or None. `prev` = the previous frame's mask."""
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
    fc = faces(g)
    if fc:
        x, y, fw, fh, _ = fc[0]
        rect = (max(0, int(x - 1.3 * fw)), max(0, int(y - 0.5 * fh)), min(SW, int(x + 2.3 * fw)), sh)
        m = _grabcut(img, rect=rect, fg_boxes=[(x + fw // 4, y + fh // 4, x + 3 * fw // 4, y + 3 * fh // 4)])
    else:
        rect = (int(0.15 * SW), int(0.12 * sh), int(0.85 * SW), int(0.95 * sh))
        m = _grabcut(img, rect=rect)
    if m is None:
        return None
    m = _largest(cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)))
    return m if _plausible(m) else None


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

    def get(self, fb):
        m = subject(fb, self.prev)
        if m is not None and self.mode != "ellipse":
            self.prev = m
            self.mode = "segment"
            ys, xs = np.nonzero(m)
            self.centre = (xs.mean() / m.shape[1], ys.mean() / m.shape[0])
            big = cv2.resize(m.astype(np.float32), (self.W, self.H), interpolation=cv2.INTER_LINEAR)
            return cv2.GaussianBlur(big, (0, 0), 1.5)
        if self.mode is None:
            # nothing to cut out: find where the subject is from a face or the centre
            g = cv2.cvtColor(cv2.resize(fb, (SW, int(SW * self.H / self.W))), cv2.COLOR_RGB2GRAY)
            fc = faces(g)
            if fc:
                x, y, fw, fh, _ = fc[0]
                self.centre = ((x + fw / 2) / SW, min(0.7, (y + fh * 1.5) / g.shape[0]))
            self.mode = "ellipse"
        if self.mode == "segment" and self.prev is not None:
            big = cv2.resize(self.prev.astype(np.float32), (self.W, self.H), interpolation=cv2.INTER_LINEAR)
            return cv2.GaussianBlur(big, (0, 0), 1.5)
        return ellipse(self.W, self.H, self.area, *self.centre)
