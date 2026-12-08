"""FastAPI application factory."""

import asyncio
import json
import mimetypes
import shutil
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__
from .auth import BasicAuthMiddleware
from .config import Settings, get_settings
from .db import init_db
from .logs import log_file, setup_logging, tail
from .jobs import TERMINAL_STATUSES, Job, JobRepository, JobStatus
from .library import (
    SUBTITLE_EXTENSIONS, VIDEO_EXTENSIONS, Entry, Listing, PathNotAllowed, list_directory,
    resolve_in_roots, search_videos,
)
from . import media
from .outputs import restore
from .runner import JobRunner
from .service import JobCreate, JobError, create_job, new_upload_id, safe_filename


class UploadResult(BaseModel):
    upload_id: str
    name: str
    size: int
    path: str


class BatchCreate(BaseModel):
    jobs: list[JobCreate]


class BatchResult(BaseModel):
    created: list[Job]
    errors: list[dict]


def adopt_legacy_database(settings: Settings) -> None:
    """Pre-rename installs kept their history in assydocker.sqlite3; carry it over."""
    old = settings.data_dir / "assydocker.sqlite3"
    if settings.db_path.exists() or not old.exists():
        return
    for suffix in ("", "-wal", "-shm"):
        if (src := Path(str(old) + suffix)).exists():
            src.rename(Path(str(settings.db_path) + suffix))


def create_app(settings: Settings | None = None, *, start_runner: bool = True) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        for d in (settings.data_dir, settings.effective_scratch_dir, settings.uploads_dir):
            d.mkdir(parents=True, exist_ok=True)
        setup_logging(settings.data_dir, settings.log_level)
        adopt_legacy_database(settings)
        init_db(settings.db_path)
        app.state.settings = settings
        app.state.jobs = JobRepository(settings.db_path)
        app.state.jobs.recover_interrupted()
        app.state.runner = JobRunner(settings, app.state.jobs)
        if start_runner:
            app.state.runner.start()
        yield
        await app.state.runner.stop()

    app = FastAPI(title="SubSyncLab", version=__version__, lifespan=lifespan)
    if settings.auth_user and settings.auth_password:
        app.add_middleware(BasicAuthMiddleware, username=settings.auth_user,
                           password=settings.auth_password.get_secret_value())

    def repo_dep(request: Request) -> JobRepository:
        return request.app.state.jobs

    def get_job_or_404(repo: JobRepository, job_id: str) -> Job:
        job = repo.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        return job

    # health ------------------------------------------------------------
    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    # application log ----------------------------------------------------
    @app.get("/api/log")
    def app_log(request: Request, lines: int = 500, download: bool = False):
        path = log_file(request.app.state.settings.data_dir)
        if download:
            if not path.is_file():
                raise HTTPException(status_code=404, detail="no log file yet")
            return FileResponse(path, filename="subsynclab.log", media_type="text/plain")
        text = tail(path, min(max(lines, 1), 5000))
        return PlainTextResponse(text)

    # library -----------------------------------------------------------
    @app.get("/api/library/roots", response_model=list[str])
    def library_roots(request: Request) -> list[str]:
        return [str(r) for r in request.app.state.settings.media_roots]

    @app.get("/api/library/browse", response_model=Listing)
    def library_browse(request: Request, path: str | None = None) -> Listing:
        roots = request.app.state.settings.media_roots
        if path is None:
            if len(roots) != 1:
                raise HTTPException(status_code=400, detail="path is required with multiple roots")
            path = str(roots[0])
        try:
            return list_directory(path, roots)
        except PathNotAllowed:
            raise HTTPException(status_code=403, detail="path is outside the media roots")
        except (FileNotFoundError, NotADirectoryError):
            raise HTTPException(status_code=404, detail="directory not found")

    @app.get("/api/library/search", response_model=list[Entry])
    def library_search(request: Request, q: str, limit: int = 100) -> list[Entry]:
        roots = request.app.state.settings.media_roots
        return search_videos(q, roots, limit=min(max(limit, 1), 200))

    # uploads (small subtitle files only) -----------------------------------
    @app.post("/api/uploads/subtitle", response_model=UploadResult)
    async def upload_subtitle(request: Request, file: UploadFile) -> UploadResult:
        cfg: Settings = request.app.state.settings
        name = safe_filename(file.filename or "subtitle.srt")
        if Path(name).suffix.lower() not in SUBTITLE_EXTENSIONS:
            raise HTTPException(status_code=422, detail="unsupported subtitle format")
        upload_id = new_upload_id()
        folder = cfg.uploads_dir / upload_id
        folder.mkdir(parents=True)
        size = 0
        try:
            with open(folder / name, "wb") as out:
                while chunk := await file.read(64 * 1024):
                    size += len(chunk)
                    if size > cfg.max_subtitle_upload_bytes:
                        raise HTTPException(status_code=413, detail="subtitle file too large")
                    out.write(chunk)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return UploadResult(upload_id=upload_id, name=name, size=size, path=str(folder / name))

    # playback ----------------------------------------------------------
    def library_file(request: Request, path: str, extensions: frozenset[str], *, subtitle=False) -> Path:
        cfg: Settings = request.app.state.settings
        # Uploaded subtitles live outside the library but may be previewed too.
        roots = [*cfg.media_roots, cfg.uploads_dir] if subtitle else cfg.media_roots
        try:
            real = resolve_in_roots(path, roots)
        except PathNotAllowed:
            raise HTTPException(status_code=403, detail="path is outside the media roots")
        suffix = media.subtitle_suffix(real) if subtitle else real.suffix.lower()
        if suffix not in extensions:
            raise HTTPException(status_code=422, detail="unsupported file type")
        if not real.is_file():
            raise HTTPException(status_code=404, detail="file not found")
        return real

    @app.get("/api/media/info", response_model=media.MediaInfo)
    def media_info(request: Request, path: str) -> media.MediaInfo:
        file = library_file(request, path, VIDEO_EXTENSIONS)
        try:
            return media.probe(file)
        except media.MediaError as e:
            raise HTTPException(status_code=422, detail=str(e))

    @app.get("/api/media/video")
    def media_video(request: Request, path: str) -> FileResponse:
        """The original file, with Range support so the browser can seek."""
        file = library_file(request, path, VIDEO_EXTENSIONS)
        return FileResponse(file, media_type=mimetypes.guess_type(file.name)[0] or "video/mp4")

    @app.get("/api/media/transcode")
    async def media_transcode(request: Request, path: str, start: float = 0) -> StreamingResponse:
        """Fallback for codecs the browser cannot play: H.264/AAC from `start` seconds."""
        file = library_file(request, path, VIDEO_EXTENSIONS)
        try:
            media.transcode_command(file, start)  # fail early if ffmpeg is missing
        except media.MediaError as e:
            raise HTTPException(status_code=503, detail=str(e))
        return StreamingResponse(media.stream_transcode(file, start), media_type="video/mp4")

    @app.get("/api/media/subtitle", response_model=list[media.Cue])
    def media_subtitle(request: Request, path: str, encoding: str | None = None) -> list[media.Cue]:
        file = library_file(request, path, SUBTITLE_EXTENSIONS, subtitle=True)
        try:
            return media.subtitle_cues(file, encoding)
        except media.MediaError as e:
            raise HTTPException(status_code=422, detail=str(e))

    # jobs ---------------------------------------------------------------
    def _create(request: Request, payload: JobCreate) -> Job:
        job = create_job(request.app.state.settings, request.app.state.jobs, payload)
        request.app.state.runner.notify()
        return job

    @app.post("/api/jobs", response_model=Job, status_code=201)
    def post_job(request: Request, payload: JobCreate) -> Job:
        try:
            return _create(request, payload)
        except JobError as e:
            raise HTTPException(status_code=e.status_code, detail=e.detail)

    @app.post("/api/jobs/batch", response_model=BatchResult)
    def post_batch(request: Request, payload: BatchCreate) -> BatchResult:
        created: list[Job] = []
        errors: list[dict] = []
        for index, item in enumerate(payload.jobs):
            try:
                created.append(_create(request, item))
            except JobError as e:
                errors.append({"index": index, "status": e.status_code, "detail": e.detail})
        return BatchResult(created=created, errors=errors)

    @app.get("/api/jobs", response_model=list[Job])
    def list_jobs(status: JobStatus | None = None, limit: int = 100,
                  repo: JobRepository = Depends(repo_dep)) -> list[Job]:
        return repo.list_all(status=status, limit=min(max(limit, 1), 500))

    @app.delete("/api/jobs")
    def clear_jobs(repo: JobRepository = Depends(repo_dep)) -> dict[str, int]:
        """Clear the finished jobs from the list. Files on disk, backups included, stay."""
        return {"deleted": repo.delete_finished()}

    @app.delete("/api/jobs/{job_id}")
    def delete_job(job_id: str, repo: JobRepository = Depends(repo_dep)) -> dict[str, int]:
        job = get_job_or_404(repo, job_id)
        if job.status not in TERMINAL_STATUSES:
            raise HTTPException(status_code=409, detail="cancel the job before removing it")
        return {"deleted": repo.delete_finished(job_id)}

    @app.get("/api/jobs/{job_id}", response_model=Job)
    def get_job(job_id: str, repo: JobRepository = Depends(repo_dep)) -> Job:
        return get_job_or_404(repo, job_id)

    @app.get("/api/jobs/{job_id}/logs")
    def get_logs(job_id: str, after: int = -1, repo: JobRepository = Depends(repo_dep)) -> list[dict]:
        get_job_or_404(repo, job_id)
        return repo.logs(job_id, after_seq=after)

    @app.post("/api/jobs/{job_id}/cancel", response_model=Job)
    def cancel_job(request: Request, job_id: str, repo: JobRepository = Depends(repo_dep)) -> Job:
        job = get_job_or_404(repo, job_id)
        if job.status in TERMINAL_STATUSES:
            raise HTTPException(status_code=409, detail=f"job already {job.status.value}")
        request.app.state.runner.cancel(job_id)
        return get_job_or_404(repo, job_id)

    @app.post("/api/jobs/{job_id}/restore", response_model=Job)
    def restore_job(request: Request, job_id: str, repo: JobRepository = Depends(repo_dep)) -> Job:
        job = get_job_or_404(repo, job_id)
        if job.status is not JobStatus.SUCCEEDED or not job.backups or not job.output_path:
            raise HTTPException(status_code=409, detail="nothing to restore for this job")
        try:
            restore(target=Path(job.output_path), backups=job.backups)
        except FileNotFoundError as e:
            raise HTTPException(status_code=409, detail=str(e))
        repo.set_restored(job_id, "original subtitle restored; synced file kept as .synced.bak")
        return get_job_or_404(repo, job_id)

    @app.get("/api/jobs/{job_id}/download")
    def download(request: Request, job_id: str, repo: JobRepository = Depends(repo_dep)) -> FileResponse:
        job = get_job_or_404(repo, job_id)
        if job.status is not JobStatus.SUCCEEDED or not job.output_path:
            raise HTTPException(status_code=409, detail="job has no result")
        try:
            path = resolve_in_roots(job.output_path, request.app.state.settings.media_roots)
        except PathNotAllowed:
            raise HTTPException(status_code=403, detail="result is outside the media roots")
        if not path.is_file():
            raise HTTPException(status_code=404, detail="result file no longer exists")
        return FileResponse(path, filename=Path(job.output_path).name, media_type="application/x-subrip")

    @app.get("/api/jobs/{job_id}/events")
    async def job_events(job_id: str, repo: JobRepository = Depends(repo_dep)) -> StreamingResponse:
        """Server-sent events: `log` lines as they appear and `job` on every state change."""
        get_job_or_404(repo, job_id)

        async def stream():
            last_seq, last_state = -1, None
            while True:
                job = repo.get(job_id)
                if job is None:
                    return
                for row in repo.logs(job_id, after_seq=last_seq):
                    last_seq = row["seq"]
                    yield f"event: log\ndata: {json.dumps(row)}\n\n"
                state = (job.status, job.progress, job.message)
                if state != last_state:
                    last_state = state
                    yield f"event: job\ndata: {job.model_dump_json()}\n\n"
                if job.status in TERMINAL_STATUSES and not repo.logs(job_id, after_seq=last_seq):
                    yield "event: end\ndata: {}\n\n"
                    return
                await asyncio.sleep(0.5)

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # The built web UI, served last so it never shadows /api.
    static = settings.effective_static_dir
    if (static / "index.html").is_file():
        app.mount("/", StaticFiles(directory=static, html=True), name="ui")

    return app
