"""Synthetic reels with known on-screen text (ground truth for the Layer 5 tests and demo).

The footage is the first seconds of the reference reel (real, moving, with cuts at 2.50 and
4.50 s), so the detector has to find the text over real backgrounds, not a flat colour.
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from layers import media  # noqa: E402

REEL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")
FONT_BOLD = media.find_font()
FONT_REGULAR = next((p for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                                 "/System/Library/Fonts/Supplemental/Arial.ttf") if os.path.isfile(p)), FONT_BOLD)

# Times are frame-exact at 30 fps: start frame = start * 30, last frame = end * 30 - 1.
TRUTH = [
    {"text": "3 PLACES\nYOU MISSED", "start": 0.50, "end": 2.80, "size": 96, "color": "#ffffff",
     "weight": "bold", "align": "center", "top": 300, "box": None},
    {"text": "ask a local", "start": 3.00, "end": 5.00, "size": 64, "color": "#000000",
     "weight": "bold", "align": "left", "left": 100, "top": 1500, "box": "#ffffff"},
    {"text": "worth the drive", "start": 4.20, "end": 6.40, "size": 72, "color": "#ffd400",
     "weight": "regular", "align": "center", "top": 900, "box": None},
]
DURATION = 7.0


def _esc(path):
    return path.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def drawtext_chain(items, tmp):
    chains = []
    for k, it in enumerate(items):
        font = FONT_BOLD if it["weight"] == "bold" else FONT_REGULAR
        lines = it["text"].split("\n")
        pitch = int(it["size"] * 1.2)
        for i, line in enumerate(lines):
            tf = os.path.join(tmp, f"fx{k}_{i}.txt")
            with open(tf, "w", encoding="utf-8") as f:
                f.write(line)
            x = "(w-text_w)/2" if it["align"] == "center" else str(it.get("left", 100))
            box = (f":box=1:boxcolor=0x{it['box'].lstrip('#')}@1:boxborderw={int(it['size'] * 0.3)}"
                   if it["box"] else "")
            # half a frame of slack so float t never lands on the edge
            en = f"gte(t\\,{it['start'] - 1 / 60:.4f})*lt(t\\,{it['end'] - 1 / 60:.4f})"
            chains.append(f"drawtext=fontfile='{_esc(font)}':textfile='{_esc(tf)}':fontsize={it['size']}:"
                          f"fontcolor=0x{it['color'].lstrip('#')}:x={x}:y={it['top'] + i * pitch}{box}:enable='{en}'")
    return chains


def make_text_reel(out, tmp, items=TRUTH, duration=DURATION):
    """1080x1920 30 fps H.264 reel: reference footage + the given text items."""
    os.makedirs(tmp, exist_ok=True)
    vf = ",".join(["scale=1080:1920,setsar=1,fps=30"] + drawtext_chain(items, tmp) + ["format=yuv420p"])
    subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", REEL, "-t", f"{duration}",
                    "-vf", vf, "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", out], check=True)
    return out


if __name__ == "__main__":
    make_text_reel(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "/tmp/fx")


# ---------------------------------------------------------------- Layer 6: voiceover fixtures

import math  # noqa: E402
from array import array  # noqa: E402

import speech_synth as synth  # noqa: E402

# Two stretches of talking over the reference reel's own song (which has sung vocals).
VO_PLAN = [{"at": 1.5, "seconds": 4.0, "seed": 3, "voice": "male"},
           {"at": 9.0, "seconds": 4.5, "seed": 7, "voice": "female"}]
VO_DURATION = 16.0


def _rms_db(samples):
    return 10 * math.log10(sum(v * v for v in samples) / max(1, len(samples)) + 1e-12)


def _song_db(seconds):
    res = subprocess.run([media.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-i", REEL, "-t", f"{seconds}",
                          "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True, check=True)
    a = array("h")
    a.frombytes(res.stdout)
    return _rms_db([v / 32768.0 for v in a])


def make_vo_reel(out, tmp, smr_db=8.0, music=True, plan=VO_PLAN, duration=VO_DURATION):
    """1080x1920 30 fps reel: reference footage, its song (unless music=False), plus synthetic talking
    placed per `plan`, `smr_db` louder than the song. Returns (path, truth [(start, end)] in seconds)."""
    os.makedirs(tmp, exist_ok=True)
    song = _song_db(duration)
    voices, truth = [], []
    for k, p in enumerate(plan):
        s, phrases = synth.speak(p["seconds"], seed=p["seed"], voice=p["voice"])
        talk = [v for (a, b) in phrases for v in s[int(a * synth.RATE):int(b * synth.RATE)]]
        gain = 10 ** ((song + smr_db - _rms_db(talk)) / 20) if music else 0.25 / max(1e-9, 10 ** (_rms_db(talk) / 20))
        wav = os.path.join(tmp, f"vo{k}.wav")
        synth.write_wav(wav, [v * gain for v in s], gain=1.0)
        voices.append((wav, p["at"]))
        truth.append((round(p["at"] + phrases[0][0], 3), round(p["at"] + phrases[-1][1], 3)))
    cmd = [media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", REEL]
    for wav, _ in voices:
        cmd += ["-i", wav]
    if music:
        chains, labels = [], ["[0:a]"]
    else:   # quiet room tone instead of the song
        chains, labels = ["anoisesrc=c=pink:a=0.003:r=48000:seed=5,aformat=channel_layouts=stereo[bed]"], ["[bed]"]
    for k, (_, at) in enumerate(voices, 1):
        chains.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={int(at * 1000)}:all=1[v{k}]")
        labels.append(f"[v{k}]")
    graph = ";".join(chains + [f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=longest,"
                               f"atrim=duration={duration}[a]"])
    cmd += ["-t", f"{duration}", "-filter_complex", graph, "-map", "0:v", "-map", "[a]",
            "-vf", "scale=1080:1920,setsar=1,fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "23", "-c:a", "aac", "-b:a", "160k", out]
    subprocess.run(cmd, check=True)
    return out, truth


def make_take(out, seconds=3.0, lead_silence=0.6, seed=11, voice="male"):
    """Your take: `lead_silence` s of near-silence (as when you press record), then talking."""
    s, phrases = synth.speak(seconds, seed=seed, voice=voice)
    synth.write_wav(out, [0.0] * int(lead_silence * synth.RATE) + s)
    return out, round(lead_silence + phrases[0][0], 3), round(lead_silence + phrases[-1][1], 3)
