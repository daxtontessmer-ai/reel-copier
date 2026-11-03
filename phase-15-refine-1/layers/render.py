"""Layer 1b: render a filled template to MP4 with ffmpeg (one pass, one filter graph).

Every slot becomes exactly `frames` frames at the reference's resolution and frame rate:

    input -> scale/crop to fill WxH -> fps=REF -> hold last frame if short (tpad)
          -> trim=end_frame=frames

then all slots plus the end card are joined with `concat`, so slot k starts on the same
frame as clip k of the reference. Empty slots are generated colour placeholders.

Audio: silent, except the optional end-card sound (2 s, faded out) and an optional
click track on the beat markers (preview only; the spec says music is added in Instagram).
"""

import os
import shutil
import subprocess
import tempfile
import wave
from array import array

from . import media
from . import template as tpl

AUDIO_RATE = 48000
SEGMENT_MIN_SLOTS = 12         # phase 15: more slots than this are pre-rendered one by one (see _segments)


def _segments(sources, tmp, ffmpeg, rate):
    """Render every slot (its exact frames, scaled/cropped like the one-pass graph) one ffmpeg at a time.
    Returns the segment paths, or None (then the one-pass graph is used).

    Why: ffmpeg 7 keeps a few dozen decoded frames per *input* whether the concat needs them yet or not
    (~190 MB per 1080p input); a 43-slot reel filled with clips and photos took the one-pass graph past
    9 GB and it was killed. The main graph reads each segment with a `movie=` source instead, which decodes
    only when the concat asks for frames (r4: 9.4 GB -> under 2 GB)."""
    segs = []
    probe = media.find_tool("ffprobe")
    for k, (s, inp, body) in enumerate(sources):
        frames = s["frames"]
        seg = os.path.join(tmp, f"seg{k:03d}.mp4")
        cmd = [ffmpeg, "-y", "-v", "error", "-nostdin", *inp, "-vf",
               f"{body},tpad=stop_mode=clone:stop={frames},trim=end_frame={frames},setpts=N/({rate})/TB",
               "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "10",
               "-pix_fmt", "yuv420p", "-r", rate, seg]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not os.path.isfile(seg):
            return None
        got = subprocess.run([probe, "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
                              "stream=nb_read_packets", "-of", "csv=p=0", seg], capture_output=True, text=True).stdout.strip()
        if not got.isdigit() or int(got) != frames:
            return None
        segs.append(seg)
    return segs


def _movie_path(path):
    return path.replace("\\", "\\\\").replace("'", "\\'").replace(":", "\\:")


def _hex(color):
    c = (color or "#000000").strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in c):
        raise tpl.TemplateError(f"bad colour: {color!r} (use #rrggbb)")
    return "0x" + c.lower()


def _write_text(tmp, name, text):
    path = os.path.join(tmp, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def _font(tmp):
    """Copy-free font handle: symlink the font into the temp dir so the filter path is simple."""
    font = media.find_font()
    if not font:
        return None
    link = os.path.join(tmp, "font" + os.path.splitext(font)[1].lower())
    try:
        os.symlink(font, link)
    except OSError:
        shutil.copyfile(font, link)
    return link


def click_track(path, beats, duration, song_start=None):
    """Write a mono WAV with short clicks on each beat (accent on the song start)."""
    n = int(round(duration * AUDIO_RATE))
    buf = array("h", bytes(2 * n))
    click_len = int(0.03 * AUDIO_RATE)

    def click(t, freq, amp):
        i0 = int(round(t * AUDIO_RATE))
        for k in range(click_len):
            i = i0 + k
            if 0 <= i < n:
                env = 1.0 - k / click_len
                # square-ish tick: cheap and clearly audible
                v = amp * env * (1 if (k * freq * 2 // AUDIO_RATE) % 2 == 0 else -1)
                buf[i] = max(-32767, min(32767, buf[i] + int(v)))

    for t in beats:
        click(t, 1000, 9000)
    if song_start is not None:
        click(song_start, 2000, 14000)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(AUDIO_RATE)
        w.writeframes(buf.tobytes())
    return path


def build_command(template, out_path, tmp, *, labels=True, beat_guide=False, crf=18, preset="medium"):
    """Return (ffmpeg argv, warnings). Pure apart from writing small helper files into tmp."""
    t = template["template"]
    W, H = t["width"], t["height"]
    fps = tpl.fps_of(template)
    rate = f"{fps.numerator}/{fps.denominator}"
    ffmpeg = media.find_tool("ffmpeg")
    has_drawtext = media.has_filter("drawtext")
    font = _font(tmp) if has_drawtext else None
    warnings = []
    if not has_drawtext:
        warnings.append("this ffmpeg has no drawtext filter: placeholders and end card render without text")

    def text_filter(name, text, size, y_expr, color="white", box=False):
        if not has_drawtext or not text:
            return ""
        tf = _write_text(tmp, name, text)
        opts = [f"textfile={tf}", f"fontsize={size}", f"fontcolor={color}",
                "x=(w-text_w)/2", f"y={y_expr}"]
        if font:
            opts.insert(0, f"fontfile={font}")
        if box:
            opts += ["box=1", "boxcolor=black@0.35", f"boxborderw={max(4, size // 3)}"]
        return ",drawtext=" + ":".join(opts)

    def fit():
        return (f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={W}:{H},setsar=1,setpts=PTS-STARTPTS,fps={rate},format=yuv420p")

    args = [ffmpeg, "-y", "-v", "error", "-nostdin"]
    graph = []
    labels_out = []
    n_in = 0
    sources = []                      # per slot: (slot, input args, filter body)
    for s in t["slots"]:
        frames = s["frames"]
        seconds = frames / fps
        f = s.get("fill")
        if f and not os.path.isfile(f["path"]):
            warnings.append(f"slot {s['index']}: {f['path']} is missing, using the placeholder")
            f = None
        if f and f["kind"] == "photo":
            # phase 15: a still is read at 2 fps and the fps filter (after the scale/crop) repeats the
            # small output frame, instead of decoding the big photo at the reel's rate
            inp = ["-loop", "1", "-framerate", "2", "-t", f"{float(seconds) + 1.0:.4f}", "-i", f["path"]]
            body = fit()
        elif f:
            in_pt = float(f.get("in") or 0.0)
            try:
                src = media.probe(f["path"])
                dur, src_fps = src["duration"], float(src.get("fps") or fps)
            except (subprocess.CalledProcessError, KeyError, ValueError):
                dur, src_fps = 0.0, float(fps)
            if dur and in_pt > dur - 1.0 / float(fps):
                warnings.append(f"slot {s['index']}: in-point {in_pt:.2f}s is past the clip end "
                                f"({dur:.2f}s); using its last frame")
                in_pt = max(0.0, dur - 1.0 / float(fps))
            elif dur and dur - in_pt + 1e-6 < float(seconds):
                warnings.append(f"slot {s['index']}: clip is {dur - in_pt:.2f}s from the in-point but "
                                f"the slot is {float(seconds):.2f}s; holding the last frame")
            # seek half a frame early so an in-point on a frame (e.g. 20/30 s) keeps that frame
            seek = max(0.0, in_pt - 0.5 / max(float(fps), src_fps))
            inp = ["-ss", f"{seek:.4f}", "-t", f"{float(seconds) + 0.5:.4f}", "-i", f["path"]]
            body = fit()
        else:
            inp = ["-f", "lavfi", "-i", f"color=c={_hex(s['placeholder'])}:s={W}x{H}:r={rate}:d={float(seconds) + 1:.4f}"]
            body = "setsar=1,format=yuv420p"
            if labels:
                big = max(24, H // 18)
                body += text_filter(f"slot{s['index']}.txt", f"SLOT {s['index']}", big,
                                    f"(h/2)-{big}")
                body += text_filter(f"slot{s['index']}_len.txt", f"{float(seconds):.2f} s",
                                    big // 2, f"(h/2)+{big // 2}")
        sources.append((s, inp, body))

    segs = _segments(sources, tmp, ffmpeg, rate) if len(sources) > SEGMENT_MIN_SLOTS else None
    if segs:
        # phase 15: every slot was pre-rendered (see _segments); `movie=` sources decode on demand
        for (s, _, _), seg in zip(sources, segs):
            graph.append(f"movie='{_movie_path(seg)}':dec_threads=2,setpts=N/({rate})/TB,setsar=1,"
                         f"format=yuv420p[s{s['index']}]")
            labels_out.append(f"[s{s['index']}]")
    else:
        for s, inp, body in sources:
            frames = s["frames"]
            args += inp
            graph.append(f"[{n_in}:v]{body},tpad=stop_mode=clone:stop={frames},trim=end_frame={frames},"
                         f"setpts=PTS-STARTPTS[s{s['index']}]")
            labels_out.append(f"[s{s['index']}]")
            n_in += 1

    card = t["end_card"]
    card_frames = tpl.end_card_frames(template)
    audio_inputs = []
    if card_frames:
        card_s = card_frames / fps
        bg = _hex(card.get("background", "#111111"))
        args += ["-f", "lavfi", "-i", f"color=c={bg}:s={W}x{H}:r={rate}:d={float(card_s) + 1:.4f}"]
        chain = f"[{n_in}:v]setsar=1,format=yuv420p"
        base = f"{n_in}"
        n_in += 1
        logo = card.get("logo")
        text_y = "(h-text_h)/2"
        if logo and os.path.isfile(logo):
            args += ["-loop", "1", "-framerate", rate, "-t", f"{float(card_s) + 1:.4f}", "-i", logo]
            lw = int(W * 0.6) // 2 * 2
            graph.append(f"[{n_in}:v]scale={lw}:{lw}:force_original_aspect_ratio=decrease,"
                         f"format=rgba[logo]")
            graph.append(f"[{base}:v]setsar=1,format=yuv420p[cardbg]")
            chain = "[cardbg][logo]overlay=(W-w)/2:(H-h)/2-H/16:format=auto,format=yuv420p,setsar=1"
            text_y = "h*0.72"
            n_in += 1
        elif logo:
            warnings.append(f"end card logo {logo} is missing; showing text only")
        text = card.get("text", "")
        longest = max((len(line) for line in text.splitlines()), default=0)
        # bold sans glyphs average ~0.62 em wide: shrink long names to fit 88% of the width
        size = max(24, min(H // 16, int(W * 0.88 / (0.62 * max(1, longest)))))
        chain += text_filter("endcard.txt", text, size, text_y,
                             color=_hex(card.get("text_color", "#ffffff")))
        chain += (f",fade=t=in:st=0:d=0.4:color={bg},tpad=stop_mode=clone:stop={card_frames},"
                  f"trim=end_frame={card_frames},setpts=PTS-STARTPTS[endcard]")
        graph.append(chain)
        labels_out.append("[endcard]")
        audio = card.get("audio")
        if audio and os.path.isfile(audio):
            args += ["-i", audio]
            start_ms = int(round(float(t["frames"] / fps) * 1000))
            fade_st = max(0.0, float(card_s) - 0.3)
            graph.append(f"[{n_in}:a:0]atrim=0:{float(card_s):.4f},asetpts=PTS-STARTPTS,"
                         f"aresample={AUDIO_RATE},aformat=channel_layouts=stereo,"
                         f"afade=t=in:st=0:d=0.02,afade=t=out:st={fade_st:.3f}:d=0.3,"
                         f"adelay={start_ms}:all=1[endaudio]")
            audio_inputs.append("[endaudio]")
            n_in += 1
        elif audio:
            warnings.append(f"end card audio {audio} is missing; end card is silent")

    # phase 15: the reference reel's own audio (the song), from the first frame, under the copied format.
    # `source_audio` is set by layers/fullframe.py: {"enabled", "path", "offset" (audio start minus video
    # start in the reference, s), "gain_db"}. Slot 1 starts on the reference's frame 0, so output time t
    # hears the reference at time t: the cuts land where they did on the beat.
    sa = template.get("source_audio") or {}
    if sa.get("enabled") and sa.get("path") and os.path.isfile(sa["path"]):
        fmt_s = float(t["frames"] / fps)
        off = float(sa.get("offset") or 0.0)
        args += ["-vn", "-i", sa["path"]]
        chain = f"[{n_in}:a:0]asetpts=PTS-STARTPTS,"
        if off > 0.0005:
            chain += f"adelay={int(round(off * 1000))}:all=1,"
        elif off < -0.0005:
            chain += f"atrim=start={-off:.4f},asetpts=PTS-STARTPTS,"
        chain += (f"aresample={AUDIO_RATE},aformat=channel_layouts=stereo,atrim=0:{fmt_s:.4f},"
                  f"afade=t=out:st={max(0.0, fmt_s - 0.05):.4f}:d=0.05,volume={float(sa.get('gain_db') or 0.0)}dB"
                  f"[srcaudio]")
        graph.append(chain)
        audio_inputs.insert(0, "[srcaudio]")
        n_in += 1

    if beat_guide:
        beats = template.get("beats")
        if not beats:
            warnings.append("--beat-guide needs beat markers (run `template --beats`); skipped")
        else:
            wav = click_track(os.path.join(tmp, "beats.wav"), beats["beats"],
                              float(t["frames"] / fps), beats.get("song_start"))
            args += ["-i", wav]
            graph.append(f"[{n_in}:a]aresample={AUDIO_RATE},aformat=channel_layouts=stereo[clicks]")
            audio_inputs.append("[clicks]")
            n_in += 1

    total = t["frames"] + card_frames
    total_s = float(total / fps)
    maps = ["-map", "[v]"]
    if audio_inputs:
        mix = (f"{''.join(audio_inputs)}amix=inputs={len(audio_inputs)}:normalize=0:duration=longest,"
               if len(audio_inputs) > 1 else f"{audio_inputs[0]}")
        graph.append(f"{mix}{',' if len(audio_inputs) > 1 else ''}"
                     f"apad=whole_dur={total_s:.4f},atrim=0:{total_s:.4f}[a]")
        maps += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k", "-ar", str(AUDIO_RATE)]
    # the video concat stays the graph's LAST chain: Layer 11 rewrites it (phase 15: the audio mix used to
    # come after it, which broke transitions whenever the render had audio)
    graph.append("".join(labels_out) + f"concat=n={len(labels_out)}:v=1:a=0[v]")
    args += ["-filter_complex", ";\n".join(graph)] + maps
    args += ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-profile:v", "high",
             "-pix_fmt", "yuv420p", "-maxrate", "12M", "-bufsize", "24M", "-r", rate,
             "-frames:v", str(total), "-movflags", "+faststart", out_path]
    return args, warnings


def render(template, out_path, *, labels=True, beat_guide=False, cover=True, crf=18, preset="medium"):
    """Render the template to out_path. Returns info dict (frames, duration, warnings, cover)."""
    out_path = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="reelcopier-")
    try:
        args, warnings = build_command(template, out_path, tmp, labels=labels,
                                       beat_guide=beat_guide, crf=crf, preset=preset)
        part = out_path + ".part.mp4"
        args[-1] = part
        res = subprocess.run(args, capture_output=True, text=True)
        if res.returncode != 0:
            if os.path.exists(part):
                os.remove(part)
            raise RuntimeError(f"ffmpeg render failed: {res.stderr.strip()[-2000:]}")
        os.replace(part, out_path)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    fps = tpl.fps_of(template)
    info = {"path": out_path, "frames": tpl.total_frames(template),
            "duration": round(float(tpl.total_frames(template) / fps), 4), "warnings": warnings}
    if cover:
        first = template["template"]["slots"][0]
        info["cover"] = write_cover(out_path, float(first["frames"] / fps) / 2)
    return info


def write_cover(video, at):
    """Cover JPG next to the MP4 (a frame from the middle of slot 1; Layer 7 will pick better)."""
    cover = os.path.splitext(video)[0] + "_cover.jpg"
    subprocess.run([media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-ss", f"{at:.3f}",
                    "-i", video, "-frames:v", "1", "-q:v", "2", cover], check=True,
                   capture_output=True)
    return cover
