"""Self-contained templates: everything a render needs lives in the template folder.

  audio/original.m4a   the original song (from the reference reel, once)
  fonts/*.otf          every font the text items use (Inter / Inter Display, SIL Open Font License)
  overlay_plates/graphic*.png, matte_*/, glyphs/   graphics, cut-out mattes, captured glyphs
check() lists what is missing; make() copies/extracts it (the reference reel is only needed for the audio,
and only if the template does not already carry it).
"""
import os
import shutil

from . import textrender as tr

FONT_LICENSE = """Inter and Inter Display (rsms.me/inter) are licensed under the SIL Open Font License 1.1,
which allows bundling them with software. https://openfontlicense.org
Noto Color Emoji (Google) is licensed under the SIL Open Font License 1.1 as well.
"""


def fonts_used(tpl):
    names = {tr.DEFAULT_FONT}
    if any(tr.is_emoji(c) for it in tpl.get("text", []) for c in (it.get("original_text") or it.get("text") or "")):
        names.add(tr.EMOJI_FONT)
    for it in tpl.get("text", []):
        for k in ("font", "font_fallback"):
            if it.get(k) and it[k] != "original":
                names.add(it[k])
    return sorted(names)


def _paths(tpl):
    """Relative paths of files the template points to."""
    out = []
    for o in tpl.get("overlays", []):
        if o.get("kind") == "graphic" and o.get("original_fill"):
            out.append(o["original_fill"]["path"])
    for t in tpl.get("transitions", []):
        for f in t.get("frames", []):
            if "raster" in f:
                out.append(f["raster"])
    for it in tpl.get("text", []):
        if it.get("glyph"):
            out.append(it["glyph"])
    return out


def check(tpl, wd):
    miss = []
    au = (tpl.get("audio") or {}).get("original") or "audio/original.m4a"
    if not os.path.isfile(os.path.join(wd, au)):
        miss.append(au)
    for n in fonts_used(tpl):
        if not any(os.path.splitext(f)[0].lower() == n.lower() for f in os.listdir(os.path.join(wd, "fonts"))) \
                if os.path.isdir(os.path.join(wd, "fonts")) else True:
            miss.append(f"fonts/{n}")
    for p in _paths(tpl):
        if not os.path.isfile(os.path.join(wd, p)):
            miss.append(p)
    return miss


def make(wd):
    import json
    from . import assets
    from . import template as tp
    tpl = tp.load(wd)
    assets.ensure(tpl, wd, plates=False)          # audio + graphics from the reference if missing
    fd = os.path.join(wd, "fonts")
    os.makedirs(fd, exist_ok=True)
    for n in fonts_used(tpl):
        src = tr.font_path(n)
        dst = os.path.join(fd, os.path.basename(src))
        if not os.path.isfile(dst):
            shutil.copyfile(src, dst)
    with open(os.path.join(fd, "LICENSE.txt"), "w") as f:
        f.write(FONT_LICENSE)
    tpl.setdefault("audio", {})["original"] = "audio/original.m4a"
    tpl["self_contained"] = True
    tp.save(tpl, wd)
    return check(tpl, wd)
