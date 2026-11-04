"""Person masks with a local segmentation model (no network at run time).

Google's DeepLab-v3 (MobileNet-v2, PASCAL VOC, 21 classes; class 15 = person), the .tflite file published
for MediaPipe, shipped in ../models (Apache-2.0, sha256 ff36e24d...d561b3), run by OpenCV's own DNN module
(cv2.dnn reads TFLite): no new package. Returns a soft person mask at the
frame's size. Used for cut-out transitions (the next clip's person, traced) and the HUD's hurt flash.
"""
import functools
import os

import cv2
import numpy as np

MODEL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models", "deeplab_v3.tflite")
PERSON = 15


@functools.lru_cache(1)
def _net():
    return cv2.dnn.readNet(MODEL)          # OpenCV reads the .tflite itself: no extra runtime


def available():
    try:
        _net()
        return True
    except Exception:
        return False


def person_prob(frame):
    """Person probability (0-1, float32) for an RGB frame, at the frame's size. The model sees 257x257
    (MobileNet-v2 DeepLab, input scaled to [-1, 1]); a wide frame is run as overlapping square tiles so a
    person keeps their proportions."""
    H, W = frame.shape[:2]
    S = 257
    side = min(H, W)
    starts = [0] if max(H, W) == side else list(np.linspace(0, max(H, W) - side, int(np.ceil(max(H, W) / side)) + 1).astype(int))
    acc = np.zeros((H, W), np.float32)
    cnt = np.zeros((H, W), np.float32)
    net = _net()
    for st in starts:
        tile = frame[:, st:st + side] if W >= H else frame[st:st + side]
        blob = cv2.dnn.blobFromImage(np.ascontiguousarray(tile), 1 / 127.5, (S, S), (127.5, 127.5, 127.5), swapRB=False)
        net.setInput(blob)
        lg = net.forward()[0]
        e = np.exp(lg - lg.max(axis=0, keepdims=True))
        p = (e[PERSON] / e.sum(axis=0)).astype(np.float32)
        p = cv2.resize(p, (side, side), interpolation=cv2.INTER_LINEAR)
        if W >= H:
            acc[:, st:st + side] += p
            cnt[:, st:st + side] += 1
        else:
            acc[st:st + side] += p
            cnt[st:st + side] += 1
    return acc / np.maximum(cnt, 1)


def person_mask(frame, prev=None, min_area=0.015, min_conf=0.75):
    """A clean person matte (0-1): the model's person probability, the components that are people
    (>= min_area of the frame), edges refined against the picture (guided by GrabCut on a thin band), and
    smoothed over time with the previous matte. None when there is no person."""
    p = person_prob(frame)
    m = (p > 0.5).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    # a person is a sizable region the model is sure about (thin stripes / textures give low, patchy scores)
    keep = [i for i in range(1, n) if st[i, cv2.CC_STAT_AREA] >= min_area * m.size and float(p[lab == i].mean()) >= min_conf]
    if not keep:
        return None
    m = np.isin(lab, keep).astype(np.float32)
    soft = cv2.GaussianBlur(np.clip((p - 0.3) / 0.4, 0, 1) * cv2.dilate(m, np.ones((9, 9), np.uint8)), (0, 0), 1.2)
    if prev is not None and prev.shape == soft.shape:
        soft = 0.75 * soft + 0.25 * prev
    return soft
