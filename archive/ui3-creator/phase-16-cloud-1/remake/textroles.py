"""What each text item IS, so the user's words go to the right places (ChatGPT round 2 on De_Aq: the words file
filled every item in screen order, so an embedded reel's "11.7M views" became a caption word frozen for 12 s,
OCR specks ("ha", "4a") became huge words, and the "For eyes / For sales" labels got caption words).

Roles:
* main    - the reel's own words track: speech captions, build-up text, a static title. The words file fills
            these, in order.
* label   - a label on a graphic (an arrow's "For eyes"): `@label<n> = ...` in the words file.
* ui      - text that belongs to footage on screen (an embedded post's view count or headline), on screen
            >= 1 s while the main words change: `@ui<n> = ...`. Hidden unless given.
* noise   - duplicates of a caption word read by the generic reader, and specks (<= 2 letters that are not a
            word, letter/digit mixes): moved to text_rejected.
Labels and ui text are never filled with caption words.
"""
import re

SHORT_WORDS = {"a", "i", "o", "an", "am", "as", "at", "be", "by", "do", "go", "he", "if", "in", "is", "it", "me",
               "my", "no", "of", "oh", "ok", "on", "or", "so", "to", "up", "us", "we", "ya", "yo", "hi"}
MAIN_TRACKS = ("caption", "stacked", "static")


def _iou(a, b):
    x0, y0, x1, y1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x1 - x0) * max(0, y1 - y0)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / max(1, ua)


def is_speck(text):
    toks = [re.sub(r"[^\w.,]", "", w).strip(".,") for w in (text or "").lower().split()]
    toks = [t for t in toks if t]
    if not toks:
        return True
    return all(_speck_token(t) for t in toks)


def _speck_token(t):
    if re.fullmatch(r"[\d.,]+(k|m|b|st|nd|rd|th|s|%)?", t):
        return False                                  # a number or a count: 11.7m, 46,506, 1st
    t = t.replace(".", "").replace(",", "")
    if re.search(r"\d", t) and re.search(r"[a-z]", t) and not re.fullmatch(r"\d+(k|m|st|nd|rd|th|s)?", t):
        return True                                   # "4a": a reading of a blob, not a word or a count
    return len(t) <= 2 and t.isalpha() and t not in SHORT_WORDS


def classify(tpl):
    """Set it['role'] on every text item; noise goes to text_rejected. Returns {role: count}."""
    fps = tpl.get("fps") or tpl["fps_num"] / tpl["fps_den"]
    items = tpl.get("text", [])
    main = [it for it in items if it.get("track") in MAIN_TRACKS]
    has_main = len(main) >= 1
    keep, counts = [], {}
    rej = tpl.setdefault("text_rejected", [])
    for it in items:
        txt = it.get("original_text") or it.get("text") or ""
        tr = it.get("track")
        role = None
        cx, cy = (it["box"][0] + it["box"][2]) / 2, (it["box"][1] + it["box"][3]) / 2
        in_post = any(o.get("inset") and any(a < it["end"] and it["start"] < b for a, b in o.get("appear", [])) and
                      o["keys"][0]["x"] <= cx <= o["keys"][0]["x"] + o["keys"][0]["w"] and
                      o["keys"][0]["y"] <= cy <= o["keys"][0]["y"] + o["keys"][0]["h"]
                      for o in tpl.get("overlays", []))
        if in_post and tr != "label":
            role = "ui"                               # the embedded post's own text (its headline, view count)
        elif tr in MAIN_TRACKS:
            role = "main"
        elif tr == "label":
            role = "label"
        else:
            dup = any(m is not it and m["start"] < it["end"] and it["start"] < m["end"] and
                      _iou(m["box"], it["box"]) > 0.25 for m in main)
            dur = (it["end"] - it["start"]) / fps
            if dup:
                role = "noise"
                why = "a caption word read again by the generic reader"
            elif is_speck(txt):
                role = "noise"
                why = "a speck, not a word"
            elif dur >= 1.0 and sum(1 for m in main if m.get("track") == "caption" and
                                    it["start"] <= m["start"] < it["end"]) >= 3:
                role = "ui"                           # on screen while the captions change: part of the footage
            else:
                role = "main"
        counts[role] = counts.get(role, 0) + 1
        if role == "noise":
            rej.append(dict(it, rejected_because=why, role="noise"))
            continue
        it["role"] = role
        keep.append(it)
    tpl["text"] = keep
    return counts


def role_of(it):
    r = it.get("role")
    if r:
        return r
    return "label" if it.get("track") == "label" else "main"
