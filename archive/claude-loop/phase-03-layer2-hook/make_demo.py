#!/usr/bin/env python3
"""Layer 2 demo on ../test_reels/Story_RiversAndRoads.mp4 -> outputs/.

  outputs/hook_result.json         the hook breakdown (`reelcopier2.py hook --json`)
  outputs/rivers_template.json     Layer 1b template + beats + the new `hook` section
  outputs/rivers_hook_snapshot.html  the comparison page with the hook panel (open in a browser)
  outputs/hook_check.mp4           side-by-side check video of the first 3 s (original | labels)
  outputs/hook_frames.jpg          contact sheet of the first 3 s (every 5th frame) for checking by eye
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
REEL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")
OUT = os.path.join(ROOT, "outputs")
sys.path.insert(0, ROOT)
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")


def cli(*args):
    print("$ python3 reelcopier2.py " + " ".join(os.path.relpath(a, ROOT) if os.path.isabs(a) else a
                                               for a in args), flush=True)
    res = subprocess.run([sys.executable, os.path.join(ROOT, "reelcopier2.py"), *args],
                         capture_output=True, text=True, cwd=ROOT)
    if res.returncode != 0:
        sys.exit(res.stderr)
    return res.stdout


def main():
    os.makedirs(OUT, exist_ok=True)
    tpl = os.path.join(OUT, "rivers_template.json")
    cli("hook", REEL, "-o", os.path.join(OUT, "hook_result.json"))
    print(cli("template", REEL, "-o", tpl, "--beats", "--end-text", "Rivers & Roads"))
    cli("check", tpl, "-o", os.path.join(OUT, "hook_check.mp4"))
    cli("snapshot", tpl, os.path.join(OUT, "rivers_hook_snapshot.html"))
    from layers import media
    subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", REEL, "-t", "3",
                    "-vf", "select='not(mod(n\\,5))',scale=180:320,tile=9x2", "-frames:v", "1",
                    "-q:v", "3", os.path.join(OUT, "hook_frames.jpg")], check=True)
    print("wrote:", *sorted(os.listdir(OUT)), sep="\n  ")


if __name__ == "__main__":
    main()
