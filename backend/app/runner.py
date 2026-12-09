"""Background job execution."""

import asyncio
import errno
import logging
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import Settings
from .engine import EngineProcess, run_engine
from .jobs import Job, JobRepository, JobStatus
from .library import PathNotAllowed, resolve_in_roots
from .outputs import commit, target_path

log = logging.getLogger("subsynclab.runner")


class JobRunner:
    def __init__(self, settings: Settings, repo: JobRepository):
        self.settings, self.repo = settings, repo
        self._wake = asyncio.Event()
        self._tasks: list[asyncio.Task] = []
        self._handles: dict[str, EngineProcess] = {}

    # lifecycle ---------------------------------------------------------
    def start(self) -> None:
        for _ in range(self.settings.max_concurrent_jobs):
            self._tasks.append(asyncio.create_task(self._worker()))
        self._tasks.append(asyncio.create_task(self._janitor()))

    async def stop(self) -> None:
        for handle in self._handles.values():
            handle.cancel()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    def notify(self) -> None:
        self._wake.set()

    def cancel(self, job_id: str) -> bool:
        """Cancel a queued or running job. Returns False if it is not cancellable."""
        if self.repo.cancel_if_queued(job_id):
            return True
        handle = self._handles.get(job_id)
        if handle:
            handle.cancel()
            return True
        return False

    # internals -----------------------------------------------------------
    async def _worker(self) -> None:
        while True:
            job = self.repo.claim_next()
            if job is None:
                self._wake.clear()
                try:
                    await asyncio.wait_for(self._wake.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    pass
                continue
            try:
                await self._run(job)
            except asyncio.CancelledError:
                self.repo.finish(job.id, JobStatus.FAILED, message="server shutting down")
                raise
            except Exception as e:  # noqa: BLE001 - a job must never kill the worker
                log.exception("job %s crashed", job.id)
                self.repo.finish(job.id, JobStatus.FAILED, message=f"internal error: {e}")

    async def _run(self, job: Job) -> None:
        started = time.monotonic()
        repo, roots = self.repo, self.settings.media_roots
        scratch = self.settings.effective_scratch_dir / job.id
        try:
            video = Path(job.video_path)
            subtitle = Path(job.subtitle_path)
            try:
                resolve_in_roots(video, roots)
            except PathNotAllowed:
                return repo.finish(job.id, JobStatus.FAILED, message="video is outside the media roots")
            in_library = _inside(subtitle, roots)
            if not in_library and not _inside(subtitle, [self.settings.uploads_dir]):
                return repo.finish(job.id, JobStatus.FAILED, message="subtitle location not allowed")
            if not video.is_file() or not subtitle.is_file():
                return repo.finish(job.id, JobStatus.FAILED, message="input file no longer exists")

            (scratch / "in").mkdir(parents=True)
            (scratch / "out").mkdir()
            local_subtitle = scratch / "in" / subtitle.name
            shutil.copyfile(subtitle, local_subtitle)
            synced = scratch / "out" / "synced.srt"

            opts = job.options
            request = {
                "op": "shift" if job.tool == "shift" else "sync",
                "tool": job.tool, "video": str(video), "subtitle": str(local_subtitle),
                "output": str(synced), "encoding": opts.get("encoding"),
                "embedded_subtitles": opts.get("embedded_subtitles"),
                "shift_ms": opts.get("shift_ms"), "config": opts.get("config") or {},
                "suba_dir": str(self.settings.suba_dir),
            }

            def on_event(event: dict) -> None:
                if event["type"] == "log":
                    repo.append_log(job.id, str(event["line"]))
                elif event["type"] == "progress":
                    repo.update_progress(job.id, float(event["value"]))

            handle = EngineProcess()
            self._handles[job.id] = handle
            try:
                result = await run_engine(request, on_event, handle)
            finally:
                self._handles.pop(job.id, None)
            elapsed = int((time.monotonic() - started) * 1000)

            if result.get("cancelled"):
                return repo.finish(job.id, JobStatus.CANCELLED, message="cancelled", elapsed_ms=elapsed)
            if not result["ok"]:
                return repo.finish(job.id, JobStatus.FAILED, message=result["message"], elapsed_ms=elapsed)

            target = target_path(video, subtitle.name, opts.get("lang"))
            backups = await asyncio.to_thread(
                commit, synced=synced, target=target,
                input_in_library=subtitle if in_library else None, job_id=job.id,
            )
            for b in backups:
                repo.append_log(job.id, f"backed up {b['original']} -> {b['backup']}")
            repo.append_log(job.id, f"wrote {target}")
            repo.finish(job.id, JobStatus.SUCCEEDED, message=result["message"], output_path=str(target),
                        backups=backups, needs_review=bool(result.get("needs_review")), elapsed_ms=elapsed)
        except OSError as e:
            repo.finish(job.id, JobStatus.FAILED, message=_write_error(e, Path(job.video_path).parent))
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    async def _janitor(self) -> None:
        while True:
            try:
                self.cleanup()
            except Exception:  # noqa: BLE001
                log.exception("cleanup failed")
            await asyncio.sleep(1800)

    def cleanup(self) -> None:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=self.settings.job_ttl_hours)
        self.repo.delete_older_than(cutoff.isoformat(timespec="milliseconds"))
        limit = cutoff.timestamp()
        for base in (self.settings.uploads_dir, self.settings.effective_scratch_dir):
            if base.is_dir():
                for child in base.iterdir():
                    try:
                        if child.stat().st_mtime < limit:
                            shutil.rmtree(child, ignore_errors=True)
                    except OSError:
                        pass


def _write_error(error: OSError, folder: Path) -> str:
    if error.errno == errno.EROFS:
        return f"{folder} is mounted read-only; mount your media folder read-write to save results"
    if isinstance(error, PermissionError):
        return (f"not allowed to write to {folder}; check the folder's permissions "
                "and the container's PUID/PGID")
    return f"could not write the result: {error}"


def _inside(path: Path, roots: list[Path]) -> bool:
    try:
        resolve_in_roots(path, roots)
        return True
    except PathNotAllowed:
        return False
