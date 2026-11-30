"""A synthetic reel with known text animations (ground truth for the Layer 13 tests and demo).

The footage is the first 19 s of the reference reel (real, moving, with real cuts). Seven text items,
one after another, each with a known animation drawn by ffmpeg drawtext expressions:

  T1 pop in (0.30 s, from 20 %, overshoot), drop shadow       T5 fade in 0.40 s, fade out 0.40 s
  T2 slide in from the left (0.40 s), fade out (0.30 s)       T6 static, black outline, yellow word highlight
  T3 typewriter on a white label box (0.80 s)                 T7 static, red box behind each word in turn
  T4 word-by-word (5 words, 0.25 s apart)
"""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from layers import media  # noqa: E402
from layers import textanim  # noqa: E402  (only its text_widths ruler, to place the highlight words)

REEL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")
FONT = media.find_font()
DURATION = 19.0
FPS = 30

TRUTH = [
    {"id": 1, "text": "POP IN", "start": 0.50, "end": 2.50, "size": 120, "color": "#ffffff", "cy": 460,
     "entrance": {"type": "pop", "duration": 0.30, "from_scale": 0.2}, "exit": {"type": "cut"},
     "shadow": {"color": "#000000", "offset": 8}},
    {"id": 2, "text": "slide over", "start": 2.80, "end": 4.80, "size": 90, "color": "#ffd400", "left": 100, "top": 1400,
     "entrance": {"type": "slide", "duration": 0.40, "direction": "left", "from": -700},
     "exit": {"type": "fade", "duration": 0.30}},
    {"id": 3, "text": "type it out", "start": 5.00, "end": 7.50, "size": 80, "color": "#000000", "left": 120, "top": 500,
     "box": "#ffffff", "entrance": {"type": "typewriter", "duration": 0.80}, "exit": {"type": "cut"}},
    {"id": 4, "text": "one word at a time", "start": 7.80, "end": 10.50, "size": 72, "color": "#ffffff", "top": 1200,
     "entrance": {"type": "word_by_word", "duration": 1.00}, "exit": {"type": "cut"}},
    {"id": 5, "text": "fade in", "start": 10.80, "end": 12.80, "size": 100, "color": "#ffffff", "top": 800,
     "entrance": {"type": "fade", "duration": 0.40}, "exit": {"type": "fade", "duration": 0.40}},
    {"id": 6, "text": "these words light up", "start": 13.00, "end": 16.00, "size": 80, "color": "#ffffff", "top": 1000,
     "entrance": {"type": "cut"}, "exit": {"type": "cut"}, "outline": {"color": "#000000", "width": 6},
     "highlight": {"style": "color", "color": "#ffd400", "first": 13.30, "per_word": 0.60}},
    {"id": 7, "text": "boxed word pop", "start": 16.30, "end": 18.80, "size": 80, "color": "#ffffff", "top": 600,
     "entrance": {"type": "cut"}, "exit": {"type": "cut"},
     "highlight": {"style": "box", "color": "#e01e37", "first": 16.50, "per_word": 0.60}},
]


def _esc(path):
    return path.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def _tf(tmp, name, text):
    p = os.path.join(tmp, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return _esc(p)


def _en(a, b):
    return f"gte(t\\,{a - 1 / 60:.4f})*lt(t\\,{b - 1 / 60:.4f})"


def chains(tmp, items=TRUTH):
    out = []
    font = _esc(FONT)
    for it in items:
        c, s, en = it["color"].lstrip("#"), it["size"], _en(it["start"], it["end"])
        e, x = it["entrance"], it["exit"]
        if it["id"] == 1:
            d, s0 = e["duration"], e["from_scale"]
            p = f"clip((t-{it['start']:.4f})/{d}\\,0\\,1)"
            k = f"({s0}+{1 - s0}*(1+2.7*pow({p}-1\\,3)+1.7*pow({p}-1\\,2)))"
            off = it["shadow"]["offset"]
            out.append(f"drawtext=fontfile='{font}':textfile='{_tf(tmp, 'a1.txt', it['text'])}':fontsize='max(1\\,{s}*{k})':"
                       f"fontcolor=0x{c}:x='(w-text_w)/2':y='{it['cy']}-text_h/2':shadowx={off}:shadowy={off}:"
                       f"shadowcolor=0x000000:enable='{en}'")
        elif it["id"] == 2:
            p = f"clip((t-{it['start']:.4f})/{e['duration']}\\,0\\,1)"
            q = f"clip(({it['end']:.4f}-t)/{x['duration']}\\,0\\,1)"
            out.append(f"drawtext=fontfile='{font}':textfile='{_tf(tmp, 'a2.txt', it['text'])}':fontsize={s}:"
                       f"fontcolor=0x{c}:x='{it['left']}+({e['from'] - it['left']})*pow(1-{p}\\,2)':y={it['top']}:"
                       f"alpha='{q}':enable='{en}'")
        elif it["id"] in (3, 4):
            text = it["text"]
            if it["id"] == 3:
                cuts = [j for j in range(1, len(text) + 1) if text[j - 1] != " "]
            else:
                cuts = [j for j in range(1, len(text) + 1) if (j == len(text) or text[j] == " ") and text[j - 1] != " "]
            d = e["duration"]
            box = f":box=1:boxcolor=0x{it['box'].lstrip('#')}:boxborderw={int(s * 0.3)}" if it.get("box") else ""
            full_w = textanim.text_widths(FONT, s, [text])[text]
            left = it.get("left", (1080 - full_w) / 2)
            for k, j in enumerate(cuts):
                a = it["start"] + d * k / len(cuts)
                b = it["start"] + d * (k + 1) / len(cuts) if k + 1 < len(cuts) else it["end"]
                out.append(f"drawtext=fontfile='{font}':textfile='{_tf(tmp, f'a{it['id']}_{k}.txt', text[:j])}':"
                           f"fontsize={s}:fontcolor=0x{c}:x={left:.1f}:y={it['top']}{box}:enable='{_en(a, b)}'")
        elif it["id"] == 5:
            p = f"clip((t-{it['start']:.4f})/{e['duration']}\\,0\\,1)*clip(({it['end']:.4f}-t)/{x['duration']}\\,0\\,1)"
            out.append(f"drawtext=fontfile='{font}':textfile='{_tf(tmp, 'a5.txt', it['text'])}':fontsize={s}:"
                       f"fontcolor=0x{c}:x='(w-text_w)/2':y={it['top']}:alpha='{p}':enable='{en}'")
        else:
            h = it["highlight"]
            words = it["text"].split(" ")
            pres = [" ".join(words[:k + 1]) for k in range(len(words))]
            wd = textanim.text_widths(FONT, s, [it["text"]] + pres + words)
            left = (1080 - wd[it["text"]]) / 2
            base = (f"drawtext=fontfile='{font}':textfile='{_tf(tmp, f'a{it['id']}.txt', it['text'])}':fontsize={s}:"
                    f"fontcolor=0x{c}:x={left:.1f}:y={it['top']}")
            if it.get("outline"):
                base += f":borderw={it['outline']['width']}:bordercolor=0x{it['outline']['color'].lstrip('#')}"
            boxes, recol = [], []
            for k, w in enumerate(words):
                a, b = h["first"] + k * h["per_word"], h["first"] + (k + 1) * h["per_word"]
                x0 = left + wd[pres[k]] - wd[w]
                if h["style"] == "box":
                    pad = 12
                    boxes.append(f"drawbox=x={x0 - pad:.0f}:y={it['top'] - pad}:w={wd[w] + 2 * pad}:h={s + 2 * pad}:"
                                 f"color=0x{h['color'].lstrip('#')}:t=fill:enable='{_en(a, b)}'")
                else:
                    recol.append(f"drawtext=fontfile='{font}':textfile='{_tf(tmp, f'a{it['id']}w{k}.txt', w)}':"
                                 f"fontsize={s}:fontcolor=0x{h['color'].lstrip('#')}:x={x0:.1f}:y={it['top']}:"
                                 f"enable='{_en(a, b)}'")
            out += boxes + [base + f":enable='{en}'"] + recol
    return out


def make_reel(out, tmp, items=TRUTH, duration=DURATION):
    os.makedirs(tmp, exist_ok=True)
    vf = ",".join(["scale=1080:1920,setsar=1,fps=30"] + chains(tmp, items) + ["format=yuv420p"])
    subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", REEL, "-t", f"{duration}",
                    "-vf", vf, "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", out], check=True)
    return out


def make_plain(out, start, seconds):
    """A stand-in clip without text: the reference footage from `start`."""
    subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-ss", f"{start:.3f}", "-i", REEL,
                    "-t", f"{seconds:.3f}", "-vf", "scale=1080:1920,setsar=1,fps=30,format=yuv420p", "-an",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", out], check=True)
    return out


if __name__ == "__main__":
    make_reel(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "/tmp/tafx")
