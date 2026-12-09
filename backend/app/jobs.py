"""Job model and repository."""

import json
import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from .db import connect

log = logging.getLogger("subsynclab.jobs")


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_STATUSES = {JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED}

# Engines exposed by upstream's `assy-cli --tool`.
SYNC_TOOLS = ("ffsubsync", "alass", "lapse", "autosubsync", "suba")
# "shift" applies a fixed millisecond offset (upstream `assy-cli shift`).
JOB_TOOLS = SYNC_TOOLS + ("shift",)


class Job(BaseModel):
    id: str
    status: JobStatus
    tool: str
    video_path: str
    subtitle_path: str
    options: dict[str, Any] = Field(default_factory=dict)
    progress: float = 0.0
    message: str | None = None
    output_path: str | None = None
    backups: list[dict[str, str]] = Field(default_factory=list)
    needs_review: bool = False
    elapsed_ms: int | None = None
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _row_to_job(row: sqlite3.Row) -> Job:
    data = dict(row)
    data["options"] = json.loads(data["options"] or "{}")
    data["backups"] = json.loads(data["backups"] or "[]")
    data["needs_review"] = bool(data["needs_review"])
    return Job(**data)


class JobRepository:
    def __init__(self, db_path: Path):
        self._db_path = db_path

    def create(self, *, tool: str, video_path: str, subtitle_path: str,
               options: dict[str, Any] | None = None) -> Job:
        if tool not in JOB_TOOLS:
            raise ValueError(f"unknown tool {tool!r}; expected one of {JOB_TOOLS}")
        job_id = uuid.uuid4().hex
        log.info("[%s] queued %s: %s <- %s", job_id[:8], tool, video_path, subtitle_path)
        with connect(self._db_path) as conn:
            conn.execute(
                "INSERT INTO jobs (id, status, tool, video_path, subtitle_path, options, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (job_id, JobStatus.QUEUED.value, tool, video_path, subtitle_path,
                 json.dumps(options or {}), _now()),
            )
        return self.get(job_id)  # type: ignore[return-value]

    def get(self, job_id: str) -> Job | None:
        with connect(self._db_path) as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return _row_to_job(row) if row else None

    def list_all(self, *, status: JobStatus | None = None, limit: int = 100) -> list[Job]:
        query, args = "SELECT * FROM jobs", []
        if status:
            query += " WHERE status = ?"
            args.append(status.value)
        query += " ORDER BY created_at DESC LIMIT ?"
        args.append(limit)
        with connect(self._db_path) as conn:
            return [_row_to_job(r) for r in conn.execute(query, args).fetchall()]

    def next_queued(self) -> Job | None:
        with connect(self._db_path) as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE status = ? ORDER BY created_at ASC LIMIT 1",
                (JobStatus.QUEUED.value,),
            ).fetchone()
        return _row_to_job(row) if row else None

    def claim_next(self) -> Job | None:
        """Atomically move the oldest queued job to running and return it."""
        while True:
            candidate = self.next_queued()
            if candidate is None:
                return None
            with connect(self._db_path) as conn:
                cur = conn.execute(
                    "UPDATE jobs SET status = ?, started_at = ? WHERE id = ? AND status = ?",
                    (JobStatus.RUNNING.value, _now(), candidate.id, JobStatus.QUEUED.value),
                )
                if cur.rowcount == 1:
                    log.info("[%s] started %s", candidate.id[:8], candidate.tool)
                    return self.get(candidate.id)

    def cancel_if_queued(self, job_id: str) -> bool:
        with connect(self._db_path) as conn:
            cur = conn.execute(
                "UPDATE jobs SET status = ?, message = ?, finished_at = ? WHERE id = ? AND status = ?",
                (JobStatus.CANCELLED.value, "cancelled", _now(), job_id, JobStatus.QUEUED.value),
            )
            if cur.rowcount == 1:
                log.info("[%s] cancelled while queued", job_id[:8])
            return cur.rowcount == 1

    def active_for(self, video_path: str, subtitle_path: str) -> Job | None:
        with connect(self._db_path) as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE video_path = ? AND subtitle_path = ? AND status IN (?, ?) LIMIT 1",
                (video_path, subtitle_path, JobStatus.QUEUED.value, JobStatus.RUNNING.value),
            ).fetchone()
        return _row_to_job(row) if row else None

    def set_restored(self, job_id: str, message: str) -> None:
        with connect(self._db_path) as conn:
            conn.execute("UPDATE jobs SET backups = '[]', message = ? WHERE id = ?", (message, job_id))
        log.info("[%s] %s", job_id[:8], message)

    def mark_running(self, job_id: str) -> None:
        with connect(self._db_path) as conn:
            conn.execute(
                "UPDATE jobs SET status = ?, started_at = ? WHERE id = ? AND status = ?",
                (JobStatus.RUNNING.value, _now(), job_id, JobStatus.QUEUED.value),
            )

    def update_progress(self, job_id: str, progress: float) -> None:
        with connect(self._db_path) as conn:
            conn.execute(
                "UPDATE jobs SET progress = ? WHERE id = ?",
                (max(0.0, min(100.0, progress)), job_id),
            )

    def finish(self, job_id: str, status: JobStatus, *, message: str | None = None,
               output_path: str | None = None, backups: list[dict[str, str]] | None = None,
               needs_review: bool = False, elapsed_ms: int | None = None) -> None:
        if status not in TERMINAL_STATUSES:
            raise ValueError(f"{status} is not a terminal status")
        progress_sql = ", progress = 100" if status is JobStatus.SUCCEEDED else ""
        with connect(self._db_path) as conn:
            conn.execute(
                f"UPDATE jobs SET status = ?, message = ?, output_path = ?, backups = ?,"
                f" needs_review = ?, elapsed_ms = ?, finished_at = ?{progress_sql} WHERE id = ?",
                (status.value, message, output_path, json.dumps(backups or []), int(needs_review),
                 elapsed_ms, _now(), job_id),
            )
        level = logging.ERROR if status is JobStatus.FAILED else logging.INFO
        log.log(level, "[%s] %s%s%s", job_id[:8], status.value, f": {message}" if message else "",
                f" ({elapsed_ms} ms)" if elapsed_ms is not None else "")

    def recover_interrupted(self) -> int:
        """Jobs left 'running' by a crash or restart can never finish; fail them."""
        with connect(self._db_path) as conn:
            cur = conn.execute(
                "UPDATE jobs SET status = ?, message = ?, finished_at = ? WHERE status = ?",
                (JobStatus.FAILED.value, "interrupted by restart", _now(), JobStatus.RUNNING.value),
            )
            if cur.rowcount:
                log.warning("%d job(s) interrupted by a restart were marked failed", cur.rowcount)
            return cur.rowcount

    def append_log(self, job_id: str, line: str) -> None:
        with connect(self._db_path) as conn:
            conn.execute(
                "INSERT INTO job_logs (job_id, seq, ts, line)"
                " VALUES (?, COALESCE((SELECT MAX(seq) + 1 FROM job_logs WHERE job_id = ?), 0), ?, ?)",
                (job_id, job_id, _now(), line),
            )
        log.info("[%s] %s", job_id[:8], line)

    def logs(self, job_id: str, *, after_seq: int = -1) -> list[dict[str, Any]]:
        with connect(self._db_path) as conn:
            rows = conn.execute(
                "SELECT seq, ts, line FROM job_logs WHERE job_id = ? AND seq > ? ORDER BY seq",
                (job_id, after_seq),
            ).fetchall()
        return [dict(r) for r in rows]

    def delete_older_than(self, cutoff_iso: str) -> list[str]:
        """Delete finished jobs created before the cutoff; returns their ids."""
        terminal = tuple(s.value for s in TERMINAL_STATUSES)
        marks = ",".join("?" * len(terminal))
        with connect(self._db_path) as conn:
            ids = [r["id"] for r in conn.execute(
                f"SELECT id FROM jobs WHERE status IN ({marks}) AND created_at < ?",
                (*terminal, cutoff_iso),
            ).fetchall()]
            conn.executemany("DELETE FROM jobs WHERE id = ?", [(i,) for i in ids])
        return ids

    def delete_finished(self, job_id: str | None = None) -> int:
        """Remove finished jobs (one, or all) and their logs. Active jobs are never touched."""
        terminal = tuple(s.value for s in TERMINAL_STATUSES)
        marks = ",".join("?" * len(terminal))
        sql, args = f"DELETE FROM jobs WHERE status IN ({marks})", list(terminal)
        if job_id is not None:
            sql, args = sql + " AND id = ?", [*args, job_id]
        with connect(self._db_path) as conn:
            count = conn.execute(sql, args).rowcount
        log.info("cleared %d finished job(s)%s", count, f" [{job_id[:8]}]" if job_id else "")
        return count
