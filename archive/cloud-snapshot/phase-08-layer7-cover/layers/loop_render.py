"""Layer 3: render a filled template so it loops like the original.

Two ffmpeg passes, so the Layer 1b renderer (copied unchanged) does all the slot work:

1. **Base**: Layer 1b renders the slots (and, in `bridge`/`end` mode, its 2 s end card) at
   high quality into a temp file.
2. **Loop pass**:
   * `overlay`: the brand card (panel + logo + text) is laid over the last 2 s of the copied
     format instead of being a separate slot. It fades in, then fades out before the wrap,
     and the end-card sound plays under it. The length stays the reference length.
   * the last `blend` seconds (of the last slot, or of the end card in `bridge`) dissolve
     into the **lead-in** of slot 1: the frames just before slot 1's in-point in its clip
     (pre-roll), or a hold of the first frame if there is no pre-roll. The final frame is
     then the frame right before frame 0, so the wrap is one ordinary frame step.
   * `end` is plain Layer 1b (the original doesn't loop): no second pass.

After rendering, the seam of the output (last frame -> first frame) is measured with the
same code as the reference analysis: `smooth` means it is no bigger than ~2.5 ordinary steps.
"""

import copy
import os
import shutil
import subprocess
import tempfile

from . import loop as loop_layer
from . import media
from . import render as render_1b
from . import template as tpl

CARD_FADE_IN = 0.4
MIN_FADE_OUT = 0.4
PANEL_ALPHA = 0.9


def _blend_expr(k):
    x = f"min(1,(N+1)/{k})"
    return f"A+(B-A)*(pow({x},2)*(3-2*{x}))"   # smoothstep; the last frame is 100 % lead-in


def build_loop_pass(template, base, out_path, tmp, *, mode, blend, base_frames, crf=18, preset="medium"):
    """ffmpeg argv for the loop pass over `base` (an MP4 from Layer 1b). Returns (argv, info)."""
    t = template["template"]
    W, H = t["width"], t["height"]
    fps = tpl.fps_of(template)
    rate = f"{fps.numerator}/{fps.denominator}"
    card = t["end_card"]
    card_frames = int(round(card.get("duration", tpl.END_CARD_SECONDS) * fps))
    slots = t["slots"]
    N = base_frames
    last_seg = card_frames if mode == "bridge" else slots[-1]["frames"]
    K = max(0, min(int(round(blend * fps)), last_seg - 1))
    info = {"blend_frames": K, "blend": round(float(K / fps), 4), "warnings": [], "lead_in": None}
    if K < round(blend * fps):
        info["warnings"].append(f"dissolve shortened to {K} frames to fit the last "
                                f"{'end card' if mode == 'bridge' else 'slot'}")

    args = [media.find_tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", base]
    n_in = 1
    graph = ["[0:v]setpts=PTS-STARTPTS,format=yuv420p,setsar=1[b0]"]
    cur = "b0"

    if mode == "overlay":
        cf = min(card_frames, N)
        card_s = cf / fps
        bg = render_1b._hex(card.get("background", "#111111"))
        px, py, pw, ph = int(W * 0.08) // 2 * 2, int(H * 0.33) // 2 * 2, int(W * 0.84) // 2 * 2, int(H * 0.34) // 2 * 2
        # an opaque brand panel, made see-through afterwards (drawing on a transparent canvas
        # would leave its alpha at 0), then shifted to start 2 s before the end
        args += ["-f", "lavfi", "-i", f"color=c={bg}:s={pw}x{ph}:r={rate}:d={float(card_s) + 1:.4f}"]
        gfx = f"[{n_in}:v]setsar=1,format=yuv420p"
        n_in += 1
        text_y = "(h-text_h)/2"
        logo = card.get("logo")
        if logo and os.path.isfile(logo):
            args += ["-loop", "1", "-framerate", rate, "-t", f"{float(card_s) + 1:.4f}", "-i", logo]
            graph.append(f"[{n_in}:v]scale={int(pw * 0.5)}:{int(ph * 0.55)}:force_original_aspect_ratio=decrease,"
                         f"format=rgba[logo]")
            graph.append(gfx + "[gbg]")
            gfx = f"[gbg][logo]overlay=(W-w)/2:{int(ph * 0.08)}:format=auto,format=yuv420p"
            text_y = f"{int(ph * 0.72)}"
            n_in += 1
        elif logo:
            info["warnings"].append(f"end card logo {logo} is missing; showing text only")
        text = card.get("text", "")
        if text and media.has_filter("drawtext"):
            font = render_1b._font(tmp)
            tf = render_1b._write_text(tmp, "overlay.txt", text)
            longest = max((len(line) for line in text.splitlines()), default=1)
            size = max(24, min(H // 18, int(pw * 0.9 / (0.62 * max(1, longest)))))
            opts = [f"textfile={tf}", f"fontsize={size}",
                    f"fontcolor={render_1b._hex(card.get('text_color', '#ffffff'))}",
                    "x=(w-text_w)/2", f"y={text_y}"]
            if font:
                opts.insert(0, f"fontfile={font}")
            gfx += ",drawtext=" + ":".join(opts)
        fade_out = max(MIN_FADE_OUT, float(K / fps))
        st_out = max(CARD_FADE_IN, float(card_s) - fade_out - float(1 / fps))
        start_s = float((N - cf) / fps)
        gfx += (f",format=yuva420p,colorchannelmixer=aa={PANEL_ALPHA},"
                f"fade=t=in:st=0:d={CARD_FADE_IN}:alpha=1,fade=t=out:st={st_out:.4f}:d={fade_out:.4f}:alpha=1,"
                f"trim=end_frame={cf},setpts=PTS-STARTPTS+{start_s:.6f}/TB[gfx]")
        graph.append(gfx)
        graph.append(f"[{cur}][gfx]overlay={px}:{py}:format=auto:eof_action=pass,format=yuv420p[b1]")
        cur = "b1"
        info["overlay"] = {"start": round(float((N - cf) / fps), 4), "frames": cf}

    if K > 0:
        s1 = slots[0]
        f = s1.get("fill")
        lead_from_clip = False
        if f and f.get("kind") == "video" and os.path.isfile(f["path"]):
            in_pt = float(f.get("in") or 0.0)
            pre = float(K / fps)
            if in_pt + 1e-6 >= pre:
                lead_from_clip = True
                seek = max(0.0, in_pt - pre - 0.5 / float(fps))
                args += ["-ss", f"{seek:.4f}", "-t", f"{pre + 0.5:.4f}", "-i", f["path"]]
                graph.append(f"[{n_in}:v]scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,"
                             f"crop={W}:{H},setsar=1,setpts=PTS-STARTPTS,fps={rate},format=yuv420p,"
                             f"tpad=stop_mode=clone:stop={K},trim=end_frame={K},setpts=PTS-STARTPTS[lead]")
                n_in += 1
                info["lead_in"] = (f"slot 1 pre-roll: {os.path.basename(f['path'])} "
                                   f"{in_pt - pre:.2f}-{in_pt:.2f} s (just before its in-point)")
            else:
                info["warnings"].append(f"slot 1 in-point is {in_pt:.2f} s, less than the {pre:.2f} s dissolve: "
                                        f"dissolving into a hold of its first frame instead (set the in-point "
                                        f"to >= {pre:.2f} s for a moving lead-in)")
        if lead_from_clip:
            graph.append(f"[{cur}]split=2[bm][bt]")
        else:
            graph.append(f"[{cur}]split=3[bm][bt][bz]")
            graph.append(f"[bz]trim=end_frame=1,setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop={K - 1},"
                         f"setpts=PTS-STARTPTS[lead]")
            info["lead_in"] = info["lead_in"] or "hold of the first frame (no pre-roll available)"
        graph.append(f"[bm]trim=end_frame={N - K},setpts=PTS-STARTPTS[head]")
        graph.append(f"[bt]trim=start_frame={N - K},setpts=PTS-STARTPTS[tail]")
        graph.append(f"[tail][lead]blend=all_expr='{_blend_expr(K)}',setsar=1[bl]")
        graph.append("[head][bl]concat=n=2:v=1:a=0[v]")   # (an fps filter here drops the last frame)
    else:
        graph.append(f"[{cur}]null[v]")

    # audio: whatever the base has (bridge card sound, beat guide), plus the overlay's card sound
    has_base_audio = media.probe(base).get("has_audio")
    audio = []
    if has_base_audio:
        graph.append("[0:a]aresample=48000,aformat=channel_layouts=stereo[a0]")
        audio.append("[a0]")
    total_s = float(N / fps)
    if mode == "overlay" and card.get("audio"):
        if os.path.isfile(card["audio"]):
            cf = info["overlay"]["frames"]
            card_s = float(cf / fps)
            args += ["-i", card["audio"]]
            graph.append(f"[{n_in}:a:0]atrim=0:{card_s:.4f},asetpts=PTS-STARTPTS,aresample=48000,"
                         f"aformat=channel_layouts=stereo,afade=t=in:st=0:d=0.02,"
                         f"afade=t=out:st={max(0.0, card_s - 0.3):.3f}:d=0.3,"
                         f"adelay={int(round(info['overlay']['start'] * 1000))}:all=1[ca]")
            audio.append("[ca]")
            n_in += 1
        else:
            info["warnings"].append(f"end card audio {card['audio']} is missing; silent")
    maps = ["-map", "[v]"]
    if audio:
        mix = (f"{''.join(audio)}amix=inputs={len(audio)}:normalize=0:duration=longest,"
               if len(audio) > 1 else f"{audio[0]}")
        graph.append(f"{mix}{',' if len(audio) > 1 else ''}apad=whole_dur={total_s:.4f},"
                     f"atrim=0:{total_s:.4f}[a]")
        maps += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
    args += ["-filter_complex", ";\n".join(graph)] + maps
    args += ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-profile:v", "high",
             "-pix_fmt", "yuv420p", "-maxrate", "12M", "-bufsize", "24M", "-r", rate,
             "-frames:v", str(N), "-movflags", "+faststart", out_path]
    return args, info


def render(template, out_path, *, mode="auto", blend=loop_layer.DEFAULT_BLEND, labels=True,
           beat_guide=False, cover=True, crf=18, preset="medium", check=True):
    """Render `template` so it loops the way its `loop` section says. Returns an info dict."""
    out_path = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    t = copy.deepcopy(template)
    card = t["template"]["end_card"]
    mode = loop_layer.resolve_mode(t.get("loop"), mode, card.get("enabled", True))
    fps = tpl.fps_of(t)
    if mode == "end":
        info = render_1b.render(t, out_path, labels=labels, beat_guide=beat_guide, cover=cover,
                                crf=crf, preset=preset)
        info.update(mode="end", blend=0.0, lead_in=None)
    else:
        base_t = copy.deepcopy(t)
        if mode in ("overlay", "off"):
            base_t["template"]["end_card"]["enabled"] = False
        tmp = tempfile.mkdtemp(prefix="reelcopier3-")
        try:
            base = os.path.join(tmp, "base.mp4")
            args, warnings = render_1b.build_command(base_t, base, tmp, labels=labels,
                                                     beat_guide=beat_guide, crf=10, preset="veryfast")
            res = subprocess.run(args, capture_output=True, text=True)
            if res.returncode != 0:
                raise RuntimeError(f"ffmpeg base render failed: {res.stderr.strip()[-2000:]}")
            n = tpl.total_frames(base_t)
            if mode == "off" and float(blend) <= 0:
                info = {"blend_frames": 0, "blend": 0.0, "warnings": [], "lead_in": None}
                shutil.copyfile(base, out_path)
            else:
                part = out_path + ".part.mp4"
                tmp2 = os.path.join(tmp, "loop")   # own folder: helper files don't clash with pass 1
                os.makedirs(tmp2)
                args2, info = build_loop_pass(t, base, part, tmp2, mode=mode, blend=float(blend),
                                              base_frames=n, crf=crf, preset=preset)
                res = subprocess.run(args2, capture_output=True, text=True)
                if res.returncode != 0:
                    if os.path.exists(part):
                        os.remove(part)
                    raise RuntimeError(f"ffmpeg loop pass failed: {res.stderr.strip()[-2000:]}")
                os.replace(part, out_path)
            if check:
                info["seam_without_loop_pass"] = _brief(loop_layer.seam_of_video(base, float(fps)))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        info["warnings"] = warnings + info["warnings"]
        if mode == "bridge" and info["blend_frames"] == 0:
            info["warnings"].append("bridge mode with no dissolve: the end card cuts hard to slot 1")
        info.update(path=out_path, mode=mode, frames=n, duration=round(float(n / fps), 4))
        if cover:
            info["cover"] = render_1b.write_cover(out_path, float(t["template"]["slots"][0]["frames"] / fps) / 2)
    info["description"] = loop_layer.MODE_TEXT[mode]
    if check:
        info["seam"] = _brief(loop_layer.seam_of_video(out_path, float(fps)))
    return info


def _brief(seam):
    return {k: seam[k] for k in ("frames", "diff", "step", "ratio", "structure", "smooth")}
