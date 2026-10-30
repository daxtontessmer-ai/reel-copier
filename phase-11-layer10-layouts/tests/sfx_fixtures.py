"""Synthetic reels with known sound effects (ground truth for the Layer 8 tests and demo).

Every sound is made by ffmpeg (aevalsrc / anoisesrc + filters), and none of them is a library
sound, so the tests don't just find the library in itself:

  whoosh   pink noise through a 2.2 kHz band-pass, swelling in 0.40 s and out in 0.30 s
  boom     a 70 -> 42 Hz sine drop with a 0.6 s decay plus a short low thump, faded out by 1.2 s
  click    a 12 ms broadband noise tick with a 3 kHz ping
  riser    a 220 -> 1100 Hz swept tone plus high-passed noise, climbing for 2.0 s, ending hard

The music bed is either a synthetic song (`make_bed`: kick and strummed chords on every beat at
120 bpm, hi-hats on the off-beats, a sung-like vibrato melody every 2 s, so drums, strums and
note onsets are all there to be wrongly flagged), or the reference reel's own song.

The footage is the first 16 s of the reference reel (cuts at 2.50, 4.50, 7.00, 9.00, 11.50, 13.00,
15.50 s), and the effects sit on those cuts as editors put them.
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from layers import media  # noqa: E402

REEL = os.path.join(os.path.dirname(ROOT), "test_reels", "Story_RiversAndRoads.mp4")
DURATION = 16.0
# where each effect *hits*: whoosh = its loudest point, boom/click = onset, riser = its end
TRUTH = [
    {"type": "whoosh", "at": 4.50, "start": 4.10, "end": 4.80},
    {"type": "boom", "at": 7.00, "start": 7.00, "end": 8.20},
    {"type": "click", "at": 8.20, "start": 8.20, "end": 8.212},
    {"type": "riser", "at": 11.50, "start": 9.50, "end": 11.50},
    {"type": "whoosh", "at": 13.00, "start": 12.60, "end": 13.30},
]

SOUNDS = {
    "whoosh": ("anoisesrc=d=0.7:c=pink:r=48000:a=0.9:s=5,bandpass=f=2200:width_type=o:w=1.6,"
               "bandpass=f=2200:width_type=o:w=2,afade=t=in:d=0.40:curve=qsin,afade=t=out:st=0.40:d=0.30:curve=qsin,"
               "volume=2.2", 0.40),
    "boom": ("aevalsrc='0.9*sin(2*PI*(42*t+28*(1-exp(-6*t))/6))*exp(-t/0.6)*min(1,t*400)"
             "+0.5*sin(2*PI*90*t)*exp(-t/0.04)':s=48000:d=1.2,afade=t=out:st=0.9:d=0.3", 0.0),
    "click": ("aevalsrc='(0.8*(2*random(0)-1)+0.6*sin(2*PI*3000*t))*exp(-t/0.003)':s=48000:d=0.012", 0.0),
    "riser": ("aevalsrc='(t/2)^2*(0.45*sin(2*PI*(220*t+220*t*t))+0.25*(2*random(0)-1))':s=48000:d=2.0,"
              "highpass=f=200", 2.0),
}

# 120 bpm: kick + strum on each beat (0.5 s), hats on the off-beats, a vibrato melody note every 2 s
BED = ("aevalsrc='0.55*sin(2*PI*55*t)*exp(-22*mod(t,0.5))"
       "+0.10*(if(lt(mod(t,4),2),sin(2*PI*196*t)+sin(2*PI*247*t)+sin(2*PI*294*t)+0.5*sin(2*PI*392*t),"
       "sin(2*PI*220*t)+sin(2*PI*262*t)+sin(2*PI*330*t)+0.5*sin(2*PI*440*t)))*exp(-5*mod(t,0.5))"
       "+0.12*sin(2*PI*if(lt(mod(t,4),2),523,587)*t+2*sin(2*PI*5.5*t))*min(1,mod(t,2)*10)*exp(-0.7*mod(t,2))"
       "+0.10*(2*random(0)-1)*exp(-70*mod(t+0.25,0.5))':s=48000:d={d}")


def _ff(*args):
    subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", *args], check=True)


def make_sound(kind, out):
    """One effect alone as a WAV; returns its anchor (s into the file)."""
    src, anchor = SOUNDS[kind]
    _ff("-f", "lavfi", "-i", src, "-ac", "1", out)
    return anchor


def make_bed(out, duration=DURATION):
    _ff("-f", "lavfi", "-i", BED.format(d=duration), "-af", "highpass=f=30", "-ac", "2", out)


def make_sfx_reel(out, tmp, music="synth", truth=TRUTH, duration=DURATION, sfx_gain_db=0.0, video=True):
    """A reel (video = the reference's first seconds, or audio only) with the effects at known times.

    music: "synth" (make_bed), "song" (the reference's own audio) or None (silence under the effects)."""
    os.makedirs(tmp, exist_ok=True)
    ins, chains, labels = [], [], []
    if music == "synth":
        bed = os.path.join(tmp, "bed.wav")
        make_bed(bed, duration)
        ins += ["-i", bed]
    elif music == "song":
        ins += ["-t", f"{duration}", "-i", REEL]
    else:
        ins += ["-f", "lavfi", "-t", f"{duration}", "-i", "anullsrc=r=48000:cl=stereo"]
    chains.append("[0:a]aresample=48000,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS[bed]")
    labels.append("[bed]")
    for k, h in enumerate(truth, 1):
        wav = os.path.join(tmp, f"fx{k}_{h['type']}.wav")
        anchor = make_sound(h["type"], wav)
        at = h["at"] - anchor
        ins += ["-i", wav]
        chains.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,volume={sfx_gain_db}dB,"
                      f"adelay={int(round(at * 1000))}:all=1[f{k}]")
        labels.append(f"[f{k}]")
    graph = ";".join(chains) + f";{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=first," \
                               f"atrim=duration={duration}[a]"
    n = len(truth) + 1
    if video:
        ins += ["-t", f"{duration}", "-i", REEL]
        _ff(*ins, "-filter_complex", graph, "-map", f"{n}:v", "-map", "[a]", "-c:v", "libx264", "-preset",
            "veryfast", "-crf", "26", "-c:a", "aac", "-b:a", "192k", "-t", f"{duration}", out)
    else:
        _ff(*ins, "-filter_complex", graph, "-map", "[a]", out)
    return out
