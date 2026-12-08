"""Playback helpers: probing, subtitle cues and the transcoding fallback.

Everything here only *reads* from the library; paths are validated by the
caller through `library.resolve_in_roots`.
"""

import asyncio
import json
import re
import shutil
import subprocess
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path

from charset_normalizer import from_bytes
from pydantic import BaseModel

# Codecs every mainstream browser can decode natively. Anything else goes
# straight to the transcoder instead of playing silently or not at all.
DIRECT_VIDEO = frozenset({"h264", "vp8", "vp9", "av1"})
DIRECT_AUDIO = frozenset({"aac", "mp3", "opus", "vorbis", "flac"})

MAX_SUBTITLE_BYTES = 8 * 1024 * 1024


class MediaError(Exception):
    pass


class MediaInfo(BaseModel):
    duration: float | None
    video_codec: str | None
    audio_codec: str | None
    direct_play: bool  # codecs suitable for the browser; container may still fail


class Cue(BaseModel):
    start: float
    end: float
    text: str


def _tool(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise MediaError(f"{name} is not installed")
    return found


def probe(path: Path) -> MediaInfo:
    try:
        out = subprocess.run(
            [_tool("ffprobe"), "-v", "error", "-print_format", "json", "-show_format",
             "-show_streams", str(path)],
            capture_output=True, text=True, timeout=30, check=True,
        ).stdout
        data = json.loads(out)
    except (subprocess.SubprocessError, json.JSONDecodeError) as e:
        raise MediaError("could not read the video file") from e
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    try:
        duration = float(data.get("format", {}).get("duration"))
    except (TypeError, ValueError):
        duration = None
    v = video.get("codec_name") if video else None
    a = audio.get("codec_name") if audio else None
    direct = v in DIRECT_VIDEO and (a is None or a in DIRECT_AUDIO)
    return MediaInfo(duration=duration, video_codec=v, audio_codec=a, direct_play=direct)


_BACKUP = re.compile(r"(\.synced)?\.bak\d*$", re.IGNORECASE)


def subtitle_suffix(path: Path) -> str:
    """Format of a subtitle file, looking through our `.bak` / `.bak2` suffixes."""
    return Path(_BACKUP.sub("", path.name)).suffix.lower()


# Detectors often mistake Western-European text for these Central-European
# code pages; the two differ in a handful of letters (å, ä, ö, ...).
_LATIN_LOOKALIKES = frozenset({"cp1250", "iso8859_2", "mac_latin2", "cp852", "iso8859_16"})


def decode_text(raw: bytes, encoding: str | None = None) -> str:
    if encoding:
        try:
            return raw.decode(encoding, errors="replace")
        except LookupError:
            raise MediaError(f"unknown encoding: {encoding}")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        best = from_bytes(raw).best()
        if best is None or best.encoding in _LATIN_LOOKALIKES:
            return raw.decode("cp1252", errors="replace")
        return str(best)


_TIME = re.compile(r"(?:(\d+):)?(\d+):(\d+)[.,](\d+)")
_TAG = re.compile(r"</?(?!/?[ibu]\b)[^>]*>", re.IGNORECASE)


def _seconds(stamp: str) -> float:
    m = _TIME.fullmatch(stamp.strip())
    if not m:
        raise ValueError(stamp)
    h, mi, s, frac = m.groups()
    return int(h or 0) * 3600 + int(mi) * 60 + int(s) + int(frac) / 10 ** len(frac)


def parse_vtt(text: str) -> list[Cue]:
    cues: list[Cue] = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
        lines = block.strip().split("\n")
        idx = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if idx is None:
            continue
        left, _, right = lines[idx].partition("-->")
        try:
            start, end = _seconds(left), _seconds(right.split()[0])
        except (ValueError, IndexError):
            continue
        body = _TAG.sub("", "\n".join(lines[idx + 1:])).strip()
        if body:
            cues.append(Cue(start=start, end=end, text=body))
    cues.sort(key=lambda c: c.start)
    return cues


def subtitle_cues(path: Path, encoding: str | None = None) -> list[Cue]:
    """Any subtitle format ffmpeg understands, as cues in UTF-8 text."""
    if path.stat().st_size > MAX_SUBTITLE_BYTES:
        raise MediaError("subtitle file is too large to preview")
    text = decode_text(path.read_bytes(), encoding)
    suffix = subtitle_suffix(path)
    if suffix == ".vtt":
        return parse_vtt(text)
    with tempfile.TemporaryDirectory(prefix="assy-preview-") as tmp:
        src = Path(tmp) / ("in" + suffix)
        src.write_text(text, encoding="utf-8")
        proc = subprocess.run(
            [_tool("ffmpeg"), "-v", "error", "-sub_charenc", "UTF-8", "-i", str(src),
             "-f", "webvtt", "pipe:1"],
            capture_output=True, text=True, timeout=60,
        )
    if proc.returncode != 0:
        raise MediaError("could not read this subtitle format")
    return parse_vtt(proc.stdout)


def transcode_command(path: Path, start: float) -> list[str]:
    """Fragmented MP4 the browser can play while it is still being produced."""
    return [
        _tool("ffmpeg"), "-v", "error", "-nostdin",
        "-ss", f"{max(start, 0):.3f}", "-i", str(path),
        "-map", "0:v:0", "-map", "0:a:0?", "-sn",
        "-vf", "scale=-2:'min(720,ih)'",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ac", "2",
        "-movflags", "frag_keyframe+empty_moov+default_base_moof",
        "-f", "mp4", "pipe:1",
    ]


async def stream_transcode(path: Path, start: float) -> AsyncIterator[bytes]:
    proc = await asyncio.create_subprocess_exec(
        *transcode_command(path, start),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        assert proc.stdout is not None
        while chunk := await proc.stdout.read(256 * 1024):
            yield chunk
    finally:  # runs when the browser seeks or closes the player
        if proc.returncode is None:
            proc.kill()
        await proc.wait()
