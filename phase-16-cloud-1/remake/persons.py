"""Person masks with a local segmentation model (no network at run time).

Google's DeepLab-v3 (MobileNet-v2, PASCAL VOC, 21 classes; class 15 = person), the .tflite file published
for MediaPipe, shipped in ../models (Apache-2.0, sha256 ff36e24d...d561b3), run by OpenCV's own DNN module
run by Google's LiteRT interpreter (`ai-edge-litert`). OpenCV's DNN module also opens the .tflite but computes
garbage with it (vertical streaks, no person shapes: found in cloud session 4, after every cut-out and HUD
anchor had been built on it); it is used only if LiteRT is missing, and `self_test()` fails then. Returns a soft person mask at the
frame's size. Used for cut-out transitions (the next clip's person, traced) and the HUD's hurt flash.
"""
import functools
import os

import cv2
import numpy as np

MODEL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models", "deeplab_v3.tflite")
PERSON = 15


@functools.lru_cache(1)
def _litert():
    try:
        from ai_edge_litert.interpreter import Interpreter
    except ImportError:
        return None
    it = Interpreter(model_path=MODEL)
    it.allocate_tensors()
    return it


@functools.lru_cache(1)
def _net():
    return cv2.dnn.readNet(MODEL)          # fallback only: OpenCV's TFLite import gives wrong masks


def available():
    try:
        return _litert() is not None or bool(_net())
    except Exception:
        return False


def _classes(tile):
    """All 21 class probabilities (257 x 257 x 21) on one square RGB tile (model input scaled to [-1, 1])."""
    S = 257
    x = cv2.resize(np.ascontiguousarray(tile), (S, S), interpolation=cv2.INTER_AREA).astype(np.float32) / 127.5 - 1
    it = _litert()
    if it is not None:
        it.set_tensor(it.get_input_details()[0]["index"], x[None])
        it.invoke()
        lg = it.get_tensor(it.get_output_details()[0]["index"])[0]          # 257 x 257 x 21
    else:
        net = _net()
        net.setInput(x.transpose(2, 0, 1)[None])
        lg = net.forward()[0].transpose(1, 2, 0)
    e = np.exp(lg - lg.max(axis=-1, keepdims=True))
    return (e / e.sum(axis=-1, keepdims=True)).astype(np.float32)


def _forward(tile):
    """Person probability on one square RGB tile."""
    return _classes(tile)[..., PERSON]


def _thing(tile):
    """Probability of one of the model's things other than a person (animal, vehicle, ...): not background, not
    a person."""
    c = _classes(tile)
    return 1.0 - c[..., 0] - c[..., PERSON]


def _tiled(frame, fwd):
    """fwd (square tile -> probability map) over a frame of any shape: a tall/wide frame is run as overlapping
    square tiles so a subject keeps its proportions. Returns float32 at the frame's size."""
    H, W = frame.shape[:2]
    side = min(H, W)
    starts = [0] if max(H, W) == side else list(np.linspace(0, max(H, W) - side, int(np.ceil(max(H, W) / side)) + 1).astype(int))
    acc = np.zeros((H, W), np.float32)
    cnt = np.zeros((H, W), np.float32)
    for st in starts:
        tile = frame[:, st:st + side] if W >= H else frame[st:st + side]
        p = cv2.resize(fwd(tile), (side, side), interpolation=cv2.INTER_LINEAR)
        if W >= H:
            acc[:, st:st + side] += p
            cnt[:, st:st + side] += 1
        else:
            acc[st:st + side] += p
            cnt[st:st + side] += 1
    return acc / np.maximum(cnt, 1)


def person_prob(frame):
    """Person probability (0-1, float32) for an RGB frame, at the frame's size."""
    return _tiled(frame, _forward)


def thing_mask(frame, min_area=0.01, min_conf=0.75):
    """The frame's own things (the model's classes other than person: a bison, a horse, a car), as a bool mask of
    the sizable components the model is sure about; None when there is none. Used for object reveals: the
    incoming shot's own object is traced instead of the original's (a tree's crown punched into a mountain photo
    read as ragged blobs, DboT 15.63 s; a rock outline cut a bison in half, 17.77 s; LESSON 58). People are not
    an object reveal's object: his head traced in a car close-up for the rock reveal was the glitch of LESSON 50.
    Nor are the surroundings: a piece cut by two or more frame edges is a corner of the scene or the space the camera
    is in, not a figure (Daxton's car clips: the cabin read as "aeroplane", C0129 frame 118, 0.43 of the frame cut by
    3 edges; his hands holding the lottery ticket as "dining table", C0131 frame 767, 2 edges; the bison, a real
    object, touches no edge; LESSON 59)."""
    p = _tiled(frame, _thing)
    m = (p > 0.5).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    H, W = m.shape
    keep = [i for i in range(1, n) if st[i, cv2.CC_STAT_AREA] >= min_area * m.size and float(p[lab == i].mean()) >= min_conf
            and frame_edges(st[i], W, H) < 2]
    if not keep:
        return None
    return np.isin(lab, keep)


def frame_edges(stat, W, H):
    """How many frame edges a connected component (cv2 stats row: x, y, w, h, area) touches."""
    x, y, w, h = (int(v) for v in stat[:4])
    return (x == 0) + (y == 0) + (x + w >= W) + (y + h >= H)


def self_test(video=None):
    """The model must see people where they are: DdTe6VgI2Zh frame 700 shows three hikers side by side
    (x ~ 0.05-0.30, 0.30-0.55, 0.55-0.90 of the width, y ~ 0.25-0.80). Returns (ok, detail)."""
    from .frames import read_frames
    video = video or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                                  "targets", "DdTe6VgI2Zh.mp4")
    f = None
    for k, fr in enumerate(read_frames(video, w=360, h=640)):
        if k == 700:
            f = fr
            break
    p = person_prob(f) > 0.5
    cols = p[int(0.3 * 640):int(0.75 * 640)].mean(axis=0)
    thirds = [float(cols[int(a * 360):int(b * 360)].mean()) for a, b in ((0.05, 0.3), (0.3, 0.55), (0.55, 0.9))]
    sky = float(p[: int(0.12 * 640)].mean())
    ok = min(thirds) > 0.25 and sky < 0.05
    return ok, {"person share per hiker column": [round(v, 3) for v in thirds], "sky": round(sky, 3),
                "runtime": "litert" if _litert() is not None else "opencv-dnn"}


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
