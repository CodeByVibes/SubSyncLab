import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import engine as engine_mod
from app import runner as runner_mod
from app.config import Settings
from app.main import create_app


@pytest.fixture
def env(tmp_path):
    root = tmp_path / "media"
    movie = root / "Movies" / "Film"
    movie.mkdir(parents=True)
    (movie / "Film.mkv").write_bytes(b"video")
    (movie / "Film.swe.srt").write_text("ORIGINAL")
    (movie / "Film.srt").write_text("UNTAGGED")
    settings = Settings(data_dir=tmp_path / "data", media_roots=[root])
    return settings, movie


def fake_engine(ok=True, needs_review=False, delay=0.0):
    async def run(request, on_event, handle):
        on_event({"type": "log", "line": f"fake {request['tool']}"})
        on_event({"type": "progress", "value": 50})
        deadline = time.monotonic() + delay
        while time.monotonic() < deadline:
            if handle.cancelled:
                return {"ok": False, "cancelled": True, "message": "cancelled"}
            await __import__("asyncio").sleep(0.02)
        if not ok:
            return {"type": "result", "ok": False, "message": "boom", "needs_review": False}
        Path(request["output"]).write_text("SYNCED")
        return {"type": "result", "ok": True, "message": "ok", "needs_review": needs_review,
                "elapsed_ms": 5, "output": request["output"], "tool": request["tool"]}
    return run


def wait_done(client, job_id, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("succeeded", "failed", "cancelled"):
            return job
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def post(client, movie, **kw):
    body = {"video_path": str(movie / "Film.mkv"), "subtitle_path": str(movie / "Film.swe.srt"),
            "tool": "alass"}
    body.update(kw)
    return client.post("/api/jobs", json=body)


def test_full_flow_with_backup_restore_and_download(env, monkeypatch):
    settings, movie = env
    monkeypatch.setattr(runner_mod, "run_engine", fake_engine(needs_review=True))
    with TestClient(create_app(settings)) as c:
        r = post(c, movie)
        assert r.status_code == 201
        job = wait_done(c, r.json()["id"])
        assert job["status"] == "succeeded" and job["needs_review"] and job["progress"] == 100
        assert (movie / "Film.swe.srt").read_text() == "SYNCED"
        assert (movie / "Film.swe.srt.bak").read_text() == "ORIGINAL"
        assert job["backups"][0]["backup"].endswith("Film.swe.srt.bak")
        assert c.get(f"/api/jobs/{job['id']}/download").text == "SYNCED"
        assert any("wrote" in row["line"] for row in c.get(f"/api/jobs/{job['id']}/logs").json())
        assert not list((settings.effective_scratch_dir).iterdir())  # scratch cleaned

        restored = c.post(f"/api/jobs/{job['id']}/restore")
        assert restored.status_code == 200 and restored.json()["backups"] == []
        assert (movie / "Film.swe.srt").read_text() == "ORIGINAL"
        assert c.post(f"/api/jobs/{job['id']}/restore").status_code == 409


def test_failed_sync_leaves_files_alone(env, monkeypatch):
    settings, movie = env
    monkeypatch.setattr(runner_mod, "run_engine", fake_engine(ok=False))
    with TestClient(create_app(settings)) as c:
        job = wait_done(c, post(c, movie).json()["id"])
        assert job["status"] == "failed" and job["message"] == "boom"
        assert (movie / "Film.swe.srt").read_text() == "ORIGINAL"
        assert not (movie / "Film.swe.srt.bak").exists()


def test_cancel_running_job(env, monkeypatch):
    settings, movie = env
    monkeypatch.setattr(runner_mod, "run_engine", fake_engine(delay=30))
    with TestClient(create_app(settings)) as c:
        job_id = post(c, movie).json()["id"]
        end = time.monotonic() + 5
        while c.get(f"/api/jobs/{job_id}").json()["status"] != "running" and time.monotonic() < end:
            time.sleep(0.05)
        time.sleep(0.2)
        assert c.post(f"/api/jobs/{job_id}/cancel").status_code == 200
        assert wait_done(c, job_id)["status"] == "cancelled"
        assert (movie / "Film.swe.srt").read_text() == "ORIGINAL"
        assert c.post(f"/api/jobs/{job_id}/cancel").status_code == 409


def test_validation(env):
    settings, movie = env
    with TestClient(create_app(settings, start_runner=False)) as c:
        assert post(c, movie, video_path="/etc/passwd").status_code == 403
        assert post(c, movie, subtitle_path="/etc/passwd").status_code == 403
        assert post(c, movie, video_path=str(movie / "nope.mkv")).status_code == 404
        assert post(c, movie, tool="bogus").status_code == 422
        assert post(c, movie, tool="shift").status_code == 422
        assert post(c, movie, upload_id="x" * 32).status_code == 422
        both = post(c, movie, upload_id="a" * 32)
        assert both.status_code == 422
        # untagged subtitle needs an explicit language decision
        untagged = post(c, movie, subtitle_path=str(movie / "Film.srt"))
        assert untagged.status_code == 422 and "language" in untagged.json()["detail"]
        assert post(c, movie, subtitle_path=str(movie / "Film.srt"),
                    options={"lang": ""}).status_code == 201
        assert post(c, movie, options={"lang": "../x"}).status_code == 422
        # duplicate active job
        assert post(c, movie).status_code == 201
        assert post(c, movie).status_code == 409


def test_upload_flow_names_output_from_lang(env, monkeypatch):
    settings, movie = env
    monkeypatch.setattr(runner_mod, "run_engine", fake_engine())
    with TestClient(create_app(settings)) as c:
        up = c.post("/api/uploads/subtitle", files={"file": ("../weird name.srt", b"1\n", "text/plain")})
        assert up.status_code == 200 and "/" not in up.json()["name"]
        assert c.post("/api/uploads/subtitle", files={"file": ("x.exe", b"1")}).status_code == 422
        job = c.post("/api/jobs", json={
            "video_path": str(movie / "Film.mkv"), "upload_id": up.json()["upload_id"],
            "tool": "alass", "options": {"lang": "en"}})
        assert job.status_code == 201
        done = wait_done(c, job.json()["id"])
        assert done["status"] == "succeeded" and done["output_path"].endswith("Film.en.srt")
        assert (movie / "Film.en.srt").read_text() == "SYNCED" and done["backups"] == []
        assert (movie / "Film.swe.srt").read_text() == "ORIGINAL"  # unrelated file untouched


def test_upload_size_limit(env):
    settings, _ = env
    settings.max_subtitle_upload_bytes = 10
    with TestClient(create_app(settings, start_runner=False)) as c:
        assert c.post("/api/uploads/subtitle",
                      files={"file": ("a.srt", b"x" * 100)}).status_code == 413
        assert list(settings.uploads_dir.iterdir()) == []


def test_batch_reports_partial_errors(env, monkeypatch):
    settings, movie = env
    with TestClient(create_app(settings, start_runner=False)) as c:
        good = {"video_path": str(movie / "Film.mkv"), "subtitle_path": str(movie / "Film.swe.srt")}
        bad = {"video_path": "/etc/passwd", "subtitle_path": "/etc/passwd"}
        r = c.post("/api/jobs/batch", json={"jobs": [good, bad]}).json()
        assert len(r["created"]) == 1 and r["errors"][0]["index"] == 1


def test_events_stream(env, monkeypatch):
    settings, movie = env
    monkeypatch.setattr(runner_mod, "run_engine", fake_engine())
    with TestClient(create_app(settings)) as c:
        job_id = post(c, movie).json()["id"]
        with c.stream("GET", f"/api/jobs/{job_id}/events") as resp:
            body = "".join(resp.iter_text())
        assert "event: log" in body and "event: job" in body and body.rstrip().endswith("data: {}")
        final = [json.loads(b.split("data: ", 1)[1]) for b in body.split("\n\n") if b.startswith("event: job")][-1]
        assert final["status"] == "succeeded"


def test_janitor_cleanup(env):
    settings, _ = env
    settings.job_ttl_hours = 1
    app = create_app(settings, start_runner=False)
    with TestClient(app) as c:
        old = settings.uploads_dir / "old"
        old.mkdir()
        import os
        os.utime(old, (0, 0))
        (settings.uploads_dir / "fresh").mkdir()
        app.state.runner.cleanup()
        assert [p.name for p in settings.uploads_dir.iterdir()] == ["fresh"]


def test_serves_built_ui_without_shadowing_api(env, tmp_path):
    settings, _ = env
    settings.static_dir = tmp_path / "dist"
    settings.static_dir.mkdir()
    (settings.static_dir / "index.html").write_text("<html>UI</html>")
    with TestClient(create_app(settings, start_runner=False)) as c:
        assert c.get("/").text == "<html>UI</html>"
        assert c.get("/api/health").json()["status"] == "ok"
        assert c.get("/api/nope").status_code == 404


def test_unwritable_folder_gives_a_clear_error_and_changes_nothing(env, monkeypatch):
    import os
    settings, movie = env
    if os.geteuid() == 0:
        pytest.skip("root ignores directory permissions")
    monkeypatch.setattr(runner_mod, "run_engine", fake_engine())
    movie.chmod(0o555)
    try:
        with TestClient(create_app(settings)) as c:
            job = wait_done(c, post(c, movie).json()["id"])
    finally:
        movie.chmod(0o755)
    assert job["status"] == "failed" and "PUID/PGID" in job["message"]
    assert (movie / "Film.swe.srt").read_text() == "ORIGINAL"
    assert not list(movie.glob("*.bak*")) and not list(movie.glob(".*.tmp"))


def test_clear_finished_jobs_keeps_active_and_files(env, monkeypatch):
    settings, movie = env
    monkeypatch.setattr(runner_mod, "run_engine", fake_engine())
    with TestClient(create_app(settings)) as c:
        done = wait_done(c, post(c, movie).json()["id"])
        assert c.delete(f"/api/jobs/{done['id']}").json() == {"deleted": 1}
        assert c.get(f"/api/jobs/{done['id']}").status_code == 404
        assert c.delete(f"/api/jobs/{done['id']}").status_code == 404
        assert (movie / "Film.swe.srt.bak").exists()  # the files on disk are never touched

        wait_done(c, post(c, movie).json()["id"])
        wait_done(c, post(c, movie).json()["id"])
        assert c.delete("/api/jobs").json() == {"deleted": 2}
        assert c.get("/api/jobs").json() == []


def test_active_job_cannot_be_cleared(env, monkeypatch):
    settings, movie = env
    monkeypatch.setattr(runner_mod, "run_engine", fake_engine(delay=30))
    with TestClient(create_app(settings)) as c:
        job_id = post(c, movie).json()["id"]
        assert c.delete(f"/api/jobs/{job_id}").status_code == 409
        assert c.delete("/api/jobs").json() == {"deleted": 0}
        assert c.get(f"/api/jobs/{job_id}").status_code == 200
        c.post(f"/api/jobs/{job_id}/cancel")


def test_log_file_records_jobs_and_outlives_clearing(env, monkeypatch):
    settings, movie = env
    monkeypatch.setattr(runner_mod, "run_engine", fake_engine())
    with TestClient(create_app(settings)) as c:
        job = wait_done(c, post(c, movie).json()["id"])
        c.delete("/api/jobs")
        text = c.get("/api/log").text
        assert f"[{job['id'][:8]}] queued alass" in text
        assert f"[{job['id'][:8]}] succeeded" in text
        assert "fake alass" in text and "cleared 1 finished job" in text
        assert c.get("/api/log", params={"lines": 1}).text.count("\n") == 1
        dl = c.get("/api/log", params={"download": "true"})
        assert dl.status_code == 200 and "attachment" in dl.headers["content-disposition"]
    assert (settings.data_dir / "logs" / "subsynclab.log").is_file()


def test_history_from_before_the_rename_is_adopted(env):
    settings, movie = env
    settings.data_dir.mkdir(parents=True)
    from app.db import init_db
    from app.jobs import JobRepository
    legacy = settings.data_dir / "assydocker.sqlite3"
    init_db(legacy)
    old = JobRepository(legacy).create(tool="alass", video_path="/v", subtitle_path="/s")
    with TestClient(create_app(settings, start_runner=False)) as c:
        assert [j["id"] for j in c.get("/api/jobs").json()] == [old.id]
    assert not legacy.exists() and settings.db_path.exists()
