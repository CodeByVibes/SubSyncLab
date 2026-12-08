import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import init_db
from app.jobs import JobRepository, JobStatus
from app.main import create_app


@pytest.fixture
def repo(tmp_path):
    db = tmp_path / "t.sqlite3"
    init_db(db)
    return JobRepository(db)


def test_create_and_get(repo):
    job = repo.create(tool="alass", video_path="/media/a.mkv", subtitle_path="/media/a.en.srt",
                      options={"encoding": "utf_8"})
    assert job.status is JobStatus.QUEUED
    assert job.options == {"encoding": "utf_8"}
    assert repo.get(job.id) == job
    assert repo.get("nope") is None


def test_rejects_unknown_tool(repo):
    with pytest.raises(ValueError):
        repo.create(tool="bogus", video_path="v", subtitle_path="s")


def test_lifecycle(repo):
    job = repo.create(tool="ffsubsync", video_path="v", subtitle_path="s")
    assert repo.next_queued().id == job.id
    repo.mark_running(job.id)
    assert repo.get(job.id).status is JobStatus.RUNNING
    assert repo.next_queued() is None
    repo.update_progress(job.id, 140)  # clamped
    assert repo.get(job.id).progress == 100.0
    repo.finish(job.id, JobStatus.SUCCEEDED, output_path="/o.srt", needs_review=True, elapsed_ms=9,
                backups=[{"original": "/a.srt", "backup": "/a.srt.bak"}])
    done = repo.get(job.id)
    assert done.status is JobStatus.SUCCEEDED and done.needs_review and done.finished_at
    assert done.backups == [{"original": "/a.srt", "backup": "/a.srt.bak"}]


def test_finish_requires_terminal_status(repo):
    job = repo.create(tool="alass", video_path="v", subtitle_path="s")
    with pytest.raises(ValueError):
        repo.finish(job.id, JobStatus.RUNNING)


def test_logs_are_ordered_and_incremental(repo):
    job = repo.create(tool="alass", video_path="v", subtitle_path="s")
    for line in ("one", "two", "three"):
        repo.append_log(job.id, line)
    assert [r["line"] for r in repo.logs(job.id)] == ["one", "two", "three"]
    assert [r["line"] for r in repo.logs(job.id, after_seq=1)] == ["three"]


def test_recover_interrupted(repo):
    job = repo.create(tool="alass", video_path="v", subtitle_path="s")
    repo.mark_running(job.id)
    assert repo.recover_interrupted() == 1
    assert repo.get(job.id).status is JobStatus.FAILED


def test_delete_older_than_only_removes_finished(repo):
    done = repo.create(tool="alass", video_path="v", subtitle_path="s")
    repo.finish(done.id, JobStatus.FAILED)
    queued = repo.create(tool="alass", video_path="v", subtitle_path="s")
    assert repo.delete_older_than("9999-01-01") == [done.id]
    assert repo.get(queued.id) is not None


def test_api(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", media_roots=[tmp_path])
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/health").json()["status"] == "ok"
        assert client.get("/api/jobs").json() == []
        assert client.get("/api/jobs/missing").status_code == 404
        job = client.app.state.jobs.create(tool="alass", video_path="v", subtitle_path="s")
        assert client.get(f"/api/jobs/{job.id}").json()["status"] == "queued"
        assert len(client.get("/api/jobs", params={"status": "queued"}).json()) == 1
