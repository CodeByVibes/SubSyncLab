"""Output naming, backup and restore for synced subtitles.

Rules (ASSYDOCKER-19):
  * the result is written next to the video as ``<video stem>.<tags>.srt``;
  * the language tag keeps the input's style (``swe`` stays ``swe``) and tag
    order (``forced``/``sdh`` flags are preserved);
  * any file the result replaces, plus the input subtitle when it lives in the
    library, is renamed to ``<name>.bak`` (``.bak2``, ... if taken) first, and
    backups are never overwritten. ``.bak`` is not a subtitle extension, so
    Jellyfin and Plex ignore it;
  * the result is copied beside the video under a hidden temporary name first,
    so a failed copy leaves everything untouched, and a failed rename rolls
    the backups back.
"""

import os
import shutil
from pathlib import Path

from .library import _LANG_RE, SUBTITLE_FLAGS


def _tags_after_stem(video_stem: str, subtitle_name: str) -> list[str]:
    base = os.path.splitext(subtitle_name)[0]
    if base.startswith(video_stem + "."):
        return [t for t in base[len(video_stem) + 1:].split(".") if t]
    return []


def _is_lang(tag: str) -> bool:
    return tag.lower() not in SUBTITLE_FLAGS and bool(_LANG_RE.match(tag))


def effective_tags(video_stem: str, subtitle_name: str, lang: str | None) -> list[str]:
    """Tags for the output name.

    lang=None keeps the input's language tag; lang="" removes it; any other
    value replaces it (or is inserted first if the input had none).
    """
    tags = _tags_after_stem(video_stem, subtitle_name)
    if lang is None:
        return tags
    lang = lang.strip()
    if lang and not _LANG_RE.match(lang):
        raise ValueError(f"invalid language code {lang!r}")
    idx = next((i for i, t in enumerate(tags) if _is_lang(t)), None)
    if idx is None:
        return ([lang] if lang else []) + tags
    if lang:
        tags[idx] = lang
    else:
        del tags[idx]
    return tags


def has_language(tags: list[str]) -> bool:
    return any(_is_lang(t) for t in tags)


def target_path(video: Path, subtitle_name: str, lang: str | None) -> Path:
    tags = effective_tags(video.stem, subtitle_name, lang)
    return video.with_name(video.stem + "".join(f".{t}" for t in tags) + ".srt")


def unique_backup(path: Path, suffix: str = ".bak") -> Path:
    candidate = path.with_name(path.name + suffix)
    n = 2
    while candidate.exists() or candidate.is_symlink():
        candidate = path.with_name(f"{path.name}{suffix}{n}")
        n += 1
    return candidate


def commit(*, synced: Path, target: Path, input_in_library: Path | None,
           job_id: str) -> list[dict[str, str]]:
    """Move the synced file into place; return the backups that were made."""
    tmp = target.with_name(f".{target.name}.{job_id}.tmp")
    shutil.copyfile(synced, tmp)
    renames: list[dict[str, str]] = []
    try:
        victims: list[Path] = []
        for p in (input_in_library, target):
            if p is not None and p.exists() and not any(_same(p, v) for v in victims):
                victims.append(p)
        for victim in victims:
            try:
                shutil.copymode(victim, tmp)
            except OSError:
                pass
            backup = unique_backup(victim)
            os.rename(victim, backup)
            renames.append({"original": str(victim), "backup": str(backup)})
        os.rename(tmp, target)
    except Exception:
        for r in reversed(renames):
            try:
                os.rename(r["backup"], r["original"])
            except OSError:
                pass
        tmp.unlink(missing_ok=True)
        raise
    return renames


def restore(*, target: Path, backups: list[dict[str, str]]) -> None:
    """Undo `commit`: put the originals back and keep the synced file aside."""
    for r in backups:
        if not Path(r["backup"]).exists():
            raise FileNotFoundError(f"backup is missing: {r['backup']}")
    if target.exists():
        os.rename(target, unique_backup(target, ".synced.bak"))
    for r in backups:
        original = Path(r["original"])
        if original.exists():  # someone created a new file there since
            os.rename(original, unique_backup(original, ".synced.bak"))
        os.rename(r["backup"], original)


def _same(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return a == b
