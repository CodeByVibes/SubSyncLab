"""Job creation: validation shared by the single and batch endpoints."""

import re
import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from .config import Settings
from .jobs import JOB_TOOLS, Job, JobRepository
from .library import SUBTITLE_EXTENSIONS, VIDEO_EXTENSIONS, PathNotAllowed, resolve_in_roots
from .outputs import effective_tags, has_language


class JobError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code, self.detail = status_code, detail


class JobOptions(BaseModel):
    encoding: str | None = None
    embedded_subtitles: bool | None = None
    # None keeps the input subtitle's language tag; "" writes an untagged file.
    lang: str | None = None
    shift_ms: int | None = None
    # Engine option overrides, e.g. {"lapse_use_whisper": true}.
    config: dict[str, Any] = Field(default_factory=dict)


class JobCreate(BaseModel):
    video_path: str
    subtitle_path: str | None = None
    upload_id: str | None = None
    tool: str = "ffsubsync"
    options: JobOptions = Field(default_factory=JobOptions)


_UPLOAD_ID = re.compile(r"^[0-9a-f]{32}$")
_SAFE_NAME = re.compile(r"[^\w .()\[\]'&+,-]")


def safe_filename(name: str) -> str:
    base = Path(name.replace("\\", "/")).name.strip().lstrip(".")
    return _SAFE_NAME.sub("_", base)[:200] or "subtitle.srt"


def new_upload_id() -> str:
    return uuid.uuid4().hex


def upload_file(settings: Settings, upload_id: str) -> Path:
    if not _UPLOAD_ID.match(upload_id):
        raise JobError(422, "invalid upload_id")
    folder = settings.uploads_dir / upload_id
    files = [p for p in folder.iterdir() if p.is_file()] if folder.is_dir() else []
    if len(files) != 1:
        raise JobError(404, "upload not found")
    return files[0]


def create_job(settings: Settings, repo: JobRepository, payload: JobCreate) -> Job:
    roots = settings.media_roots
    if payload.tool not in JOB_TOOLS:
        raise JobError(422, f"unknown tool {payload.tool!r}; expected one of {list(JOB_TOOLS)}")
    if payload.tool == "shift" and payload.options.shift_ms is None:
        raise JobError(422, "options.shift_ms is required for tool 'shift'")
    if (payload.subtitle_path is None) == (payload.upload_id is None):
        raise JobError(422, "provide exactly one of subtitle_path or upload_id")

    try:
        video = resolve_in_roots(payload.video_path, roots)
    except PathNotAllowed:
        raise JobError(403, "video is outside the media roots")
    if not video.is_file() or video.suffix.lower() not in VIDEO_EXTENSIONS:
        raise JobError(404, "video not found")

    if payload.upload_id is not None:
        subtitle = upload_file(settings, payload.upload_id)
    else:
        try:
            subtitle = resolve_in_roots(payload.subtitle_path, roots)  # type: ignore[arg-type]
        except PathNotAllowed:
            raise JobError(403, "subtitle is outside the media roots")
        if not subtitle.is_file():
            raise JobError(404, "subtitle not found")
    if subtitle.suffix.lower() not in SUBTITLE_EXTENSIONS:
        raise JobError(422, f"unsupported subtitle format {subtitle.suffix!r}")

    video_path = Path(payload.video_path)
    subtitle_path = subtitle if payload.upload_id else Path(payload.subtitle_path)  # type: ignore[arg-type]
    try:
        tags = effective_tags(video_path.stem, subtitle_path.name, payload.options.lang)
    except ValueError as e:
        raise JobError(422, str(e))
    if payload.options.lang is None and not has_language(tags):
        raise JobError(
            422,
            "the subtitle has no language tag in its name; set options.lang "
            "(for example 'en'), or '' to write an untagged file",
        )

    if repo.active_for(str(video_path), str(subtitle_path)):
        raise JobError(409, "a job for this video and subtitle is already queued or running")
    return repo.create(
        tool=payload.tool, video_path=str(video_path), subtitle_path=str(subtitle_path),
        options=payload.options.model_dump(),
    )
