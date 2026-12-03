"""Create and validate browser-safe video previews while preserving originals."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess

VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}


class PreviewError(RuntimeError):
    """Raised when an uploaded video cannot be converted into a browser preview."""


def probe(path):
    """ffprobe's JSON. Warnings on stderr are ignored: a library notice must not be parsed as JSON."""
    try:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, check=False,
        )
    except OSError as exc:
        raise PreviewError(f"ffprobe could not read {pathlib.Path(path).name}: {exc}") from exc
    if proc.returncode != 0 or not proc.stdout.strip():
        detail = (proc.stderr or b"").decode("utf-8", "replace").strip()
        raise PreviewError(f"ffprobe could not read {pathlib.Path(path).name}: {detail or proc.returncode}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise PreviewError(f"ffprobe could not read {pathlib.Path(path).name}: {exc}") from exc


def _browser_video(stream):
    return stream.get("codec_name") == "h264" and stream.get("pix_fmt") in {"yuv420p", "yuvj420p"}


def ensure_browser_preview(template_dir, source):
    """Return a template-relative H.264/AAC MP4 preview path for *source*.

    The camera original is never modified. A same-name cache is regenerated when
    its source changes, written atomically, and validated with ffprobe.
    """
    template_dir = pathlib.Path(template_dir)
    source = pathlib.Path(source)
    if source.suffix.lower() not in VIDEO_EXTENSIONS:
        return None
    if not source.is_file():
        raise PreviewError(f"uploaded video is missing: {source.name}")

    output_dir = template_dir / "browser-previews"
    output_dir.mkdir(exist_ok=True)
    target = output_dir / f"{source.name}.mp4"
    if target.exists() and target.stat().st_mtime_ns >= source.stat().st_mtime_ns:
        return target.relative_to(template_dir).as_posix()

    info = probe(source)
    videos = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
    if not videos:
        raise PreviewError(f"{source.name} has no video stream")
    # Already H.264 4:2:0: copy the picture as is (seconds). Anything else (iPhone HEVC, 10-bit, 4K) is re-encoded,
    # scaled so its long side is at most 1920 px: this copy is only for watching/trimming in the browser (renders always
    # read the camera original), and a 4K re-encode at full size took minutes per clip.
    video_args = ["-c:v", "copy"] if _browser_video(videos[0]) else [
        "-vf", "scale='if(gt(iw,ih),min(1920,iw),-2)':'if(gt(iw,ih),-2,min(1920,ih))'",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"
    ]
    partial = target.with_name(target.name + ".partial.mp4")
    command = [
        "ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(source),
        "-map", "0:v:0", "-map", "0:a:0?", *video_args,
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
        "-movflags", "+faststart", str(partial),
    ]
    try:
        subprocess.run(command, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        result = probe(partial)
        result_video = next((s for s in result.get("streams", []) if s.get("codec_type") == "video"), None)
        result_audio = next((s for s in result.get("streams", []) if s.get("codec_type") == "audio"), None)
        if not result_video or not _browser_video(result_video):
            raise PreviewError(f"preview validation failed for {source.name}: expected H.264 yuv420p")
        source_has_audio = any(s.get("codec_type") == "audio" for s in info.get("streams", []))
        if source_has_audio and (not result_audio or result_audio.get("codec_name") != "aac"):
            raise PreviewError(f"preview validation failed for {source.name}: expected AAC audio")
        os.replace(partial, target)
    except OSError as exc:
        raise PreviewError(f"preview tools are unavailable: {exc}") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or b"").decode("utf-8", "replace").strip()
        raise PreviewError(f"could not prepare browser preview for {source.name}: {detail or exc}") from exc
    finally:
        try:
            partial.unlink()
        except FileNotFoundError:
            pass
    return target.relative_to(template_dir).as_posix()
