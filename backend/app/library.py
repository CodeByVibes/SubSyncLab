"""Safe access to the mounted media library.

Every path that reaches the filesystem goes through `resolve_in_roots`, which
resolves symlinks and ".." before checking containment in the configured roots.
"""

import os
import re
from pathlib import Path

from pydantic import BaseModel, Field

# Mirrors upstream AutoSubSync's constants.py, plus common library containers.
VIDEO_EXTENSIONS = frozenset({
    ".mp4", ".mkv", ".avi", ".webm", ".flv", ".mov", ".wmv", ".mpg", ".mpeg",
    ".m4v", ".3gp", ".h264", ".h265", ".hevc", ".ts", ".m2ts",
})
SUBTITLE_EXTENSIONS = frozenset({
    ".srt", ".vtt", ".sbv", ".sub", ".ass", ".ssa", ".dfxp", ".ttml", ".itt",
    ".stl", ".idx", ".smi",
})

# Tags that may follow the title in Jellyfin/Plex-style subtitle names.
SUBTITLE_FLAGS = frozenset({"forced", "sdh", "hi", "cc", "default"})
_LANG_RE = re.compile(r"^[A-Za-z]{2,3}([-_][A-Za-z0-9]{2,4})?$")

MAX_SEARCH_RESULTS = 200


class PathNotAllowed(Exception):
    """The path resolves outside every configured media root."""


class SubtitleInfo(BaseModel):
    name: str
    path: str
    ext: str
    lang: str | None = None  # exactly as written in the filename (style is preserved)
    flags: list[str] = Field(default_factory=list)
    size: int
    mtime: float


class Entry(BaseModel):
    name: str
    path: str
    kind: str  # "dir" | "video"
    size: int | None = None
    mtime: float | None = None
    subtitles: list[SubtitleInfo] = Field(default_factory=list)


class Listing(BaseModel):
    path: str
    parent: str | None  # None when `path` is a root itself
    entries: list[Entry]


def _real_roots(roots: list[Path]) -> list[Path]:
    return [Path(os.path.realpath(r)) for r in roots]


def resolve_in_roots(path: str | os.PathLike[str], roots: list[Path]) -> Path:
    """Return the fully resolved path, or raise PathNotAllowed.

    Relative paths are rejected rather than guessed at. Symlinks are followed
    first, so a link inside a root that points outside it is refused.
    """
    raw = os.fspath(path)
    if not raw or "\x00" in raw or not os.path.isabs(raw):
        raise PathNotAllowed(raw)
    resolved = Path(os.path.realpath(raw))
    for root in _real_roots(roots):
        if resolved == root or root in resolved.parents:
            return resolved
    raise PathNotAllowed(raw)


def parse_subtitle_name(video_stem: str, filename: str) -> tuple[str | None, list[str]] | None:
    """Return (lang, flags) if `filename` is a subtitle of the video, else None.

    "Movie.swe.srt" -> ("swe", []); "Movie.en.forced.srt" -> ("en", ["forced"]);
    "Movie.srt" -> (None, []). The language is returned verbatim so the output
    can keep the input's code style (en vs eng).
    """
    base, ext = os.path.splitext(filename)
    if ext.lower() not in SUBTITLE_EXTENSIONS:
        return None
    if base == video_stem:
        return None, []
    if not base.startswith(video_stem + "."):
        return None
    lang: str | None = None
    flags: list[str] = []
    for tag in base[len(video_stem) + 1:].split("."):
        if tag.lower() in SUBTITLE_FLAGS:
            flags.append(tag.lower())
        elif lang is None and _LANG_RE.match(tag):
            lang = tag
        else:
            return None  # unrecognised tag: treat as someone else's file
    return lang, flags


def _is_hidden(name: str) -> bool:
    return name.startswith(".")


def subtitles_for(video: Path, roots: list[Path]) -> list[SubtitleInfo]:
    found: list[SubtitleInfo] = []
    try:
        names = sorted(os.listdir(video.parent))
    except OSError:
        return found
    for name in names:
        if _is_hidden(name):
            continue
        parsed = parse_subtitle_name(video.stem, name)
        if parsed is None:
            continue
        try:
            sub = resolve_in_roots(video.parent / name, roots)
            st = sub.stat()
        except (PathNotAllowed, OSError):
            continue
        if not sub.is_file():
            continue
        lang, flags = parsed
        found.append(SubtitleInfo(
            name=name, path=str(video.parent / name), ext=Path(name).suffix.lower(),
            lang=lang, flags=flags, size=st.st_size, mtime=st.st_mtime,
        ))
    return found


def list_directory(path: str, roots: list[Path]) -> Listing:
    directory = resolve_in_roots(path, roots)
    if not directory.is_dir():
        raise NotADirectoryError(path)

    entries: list[Entry] = []
    with os.scandir(directory) as it:
        for de in sorted(it, key=lambda e: e.name.lower()):
            if _is_hidden(de.name):
                continue
            try:
                resolved = resolve_in_roots(directory / de.name, roots)
                st = resolved.stat()
            except (PathNotAllowed, OSError):
                continue  # dangling or escaping symlink
            full = str(directory / de.name)
            if resolved.is_dir():
                entries.append(Entry(name=de.name, path=full, kind="dir", mtime=st.st_mtime))
            elif resolved.is_file() and Path(de.name).suffix.lower() in VIDEO_EXTENSIONS:
                entries.append(Entry(
                    name=de.name, path=full, kind="video", size=st.st_size, mtime=st.st_mtime,
                    subtitles=subtitles_for(directory / de.name, roots),
                ))
    entries.sort(key=lambda e: (e.kind != "dir", e.name.lower()))

    is_root = directory in _real_roots(roots)
    return Listing(path=str(directory), parent=None if is_root else str(directory.parent), entries=entries)


def search_videos(query: str, roots: list[Path], limit: int = MAX_SEARCH_RESULTS) -> list[Entry]:
    """Case-insensitive substring search over video filenames under all roots."""
    needle = query.strip().lower()
    if not needle:
        return []
    results: list[Entry] = []
    for root in _real_roots(roots):
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = sorted(d for d in dirnames if not _is_hidden(d))
            for name in sorted(filenames):
                if _is_hidden(name) or Path(name).suffix.lower() not in VIDEO_EXTENSIONS:
                    continue
                if needle not in name.lower():
                    continue
                full = Path(dirpath) / name
                try:
                    st = full.stat()
                except OSError:
                    continue
                if not full.is_file():
                    continue
                results.append(Entry(
                    name=name, path=str(full), kind="video", size=st.st_size, mtime=st.st_mtime,
                    subtitles=subtitles_for(full, roots),
                ))
                if len(results) >= limit:
                    return results
    return results
