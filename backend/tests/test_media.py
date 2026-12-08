import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.media import parse_vtt, subtitle_suffix

needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                  reason="ffmpeg not installed")

SRT = "1\n00:00:01,000 --> 00:00:02,500\nHello <i>there</i>\n<font color=red>x</font>\n\n2\n00:01:00,000 --> 00:01:01,000\nBye\n"


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


@pytest.fixture
def client(tmp_path):
    root = tmp_path / "media"
    root.mkdir()
    (root / "Film.srt").write_text(SRT)
    (root / "Film.swe.srt.bak").write_text(SRT)
    line = "Åke åt smörgås och drack mjölk medan vi väntade på färjan över sjön"
    (root / "Latin.srt").write_bytes(f"1\n00:00:01,000 --> 00:00:02,000\n{line}\n".encode("cp1252"))
    (root / "notes.txt").write_text("nope")
    (tmp_path / "secret.srt").write_text(SRT)
    (root / "link.srt").symlink_to(tmp_path / "secret.srt")
    settings = Settings(data_dir=tmp_path / "data", media_roots=[root])
    with TestClient(create_app(settings, start_runner=False)) as c:
        c.root = root
        c.line = line
        yield c


def test_parse_vtt_strips_unknown_tags_but_keeps_basic_formatting():
    cues = parse_vtt("WEBVTT\n\n00:01.000 --> 00:02.000 align:start\n<c.red>a</c> <b>b</b>\n")
    assert [(c.start, c.end, c.text) for c in cues] == [(1.0, 2.0, "a <b>b</b>")]


def test_subtitle_suffix_looks_through_backup_names():
    from pathlib import Path
    assert subtitle_suffix(Path("A.swe.srt.bak2")) == ".srt"
    assert subtitle_suffix(Path("A.srt.synced.bak")) == ".srt"
    assert subtitle_suffix(Path("A.ass")) == ".ass"


@needs_ffmpeg
def test_subtitle_cues(client):
    r = client.get("/api/media/subtitle", params={"path": str(client.root / "Film.srt")})
    assert r.status_code == 200
    cues = r.json()
    assert [(c["start"], c["end"]) for c in cues] == [(1.0, 2.5), (60.0, 61.0)]
    assert cues[0]["text"] == "Hello <i>there</i>\nx"


@needs_ffmpeg
def test_subtitle_backup_and_legacy_encoding(client):
    assert client.get("/api/media/subtitle", params={"path": str(client.root / "Film.swe.srt.bak")}).status_code == 200
    r = client.get("/api/media/subtitle", params={"path": str(client.root / "Latin.srt")})
    assert r.json()[0]["text"] == client.line


def test_media_paths_are_confined(client):
    for name in ("../secret.srt", "link.srt"):
        r = client.get("/api/media/subtitle", params={"path": str(client.root / name)})
        assert r.status_code in (403, 404)
    assert client.get("/api/media/subtitle", params={"path": str(client.root / "notes.txt")}).status_code == 422
    assert client.get("/api/media/video", params={"path": str(client.root / "Film.srt")}).status_code == 422
    assert client.get("/api/media/video", params={"path": "/etc/passwd"}).status_code == 403


@needs_ffmpeg
def test_video_range_info_and_transcode(client):
    mp4 = client.root / "ok.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc=d=3:s=160x120:r=10", "-f", "lavfi", "-i", "sine=d=3",
           "-c:v", "libx264", "-c:a", "aac", "-shortest", str(mp4))
    odd = client.root / "odd.mkv"  # codecs a browser will not play
    ffmpeg("-f", "lavfi", "-i", "testsrc=d=3:s=160x120:r=10", "-f", "lavfi", "-i", "sine=d=3",
           "-c:v", "mpeg4", "-c:a", "ac3", "-shortest", str(odd))

    info = client.get("/api/media/info", params={"path": str(mp4)}).json()
    assert info["direct_play"] is True and info["video_codec"] == "h264"
    assert 2.5 < info["duration"] < 3.5
    assert client.get("/api/media/info", params={"path": str(odd)}).json()["direct_play"] is False

    r = client.get("/api/media/video", params={"path": str(mp4)}, headers={"range": "bytes=0-99"})
    assert r.status_code == 206 and len(r.content) == 100

    t = client.get("/api/media/transcode", params={"path": str(odd), "start": 1})
    assert t.status_code == 200 and t.headers["content-type"] == "video/mp4"
    out = client.root / "out.mp4"
    out.write_bytes(t.content)
    probe = client.get("/api/media/info", params={"path": str(out)}).json()
    assert probe["direct_play"] is True
    assert 1.5 < probe["duration"] < 2.5  # started one second in


@needs_ffmpeg
def test_uploaded_subtitle_can_be_previewed_but_not_other_data(client):
    up = client.post("/api/uploads/subtitle", files={"file": ("x.srt", SRT.encode())})
    assert up.status_code == 200
    r = client.get("/api/media/subtitle", params={"path": up.json()["path"]})
    assert r.status_code == 200 and len(r.json()) == 2
    db = client.app.state.settings.db_path
    assert client.get("/api/media/subtitle", params={"path": str(db)}).status_code == 403
    # uploads are never served as video
    assert client.get("/api/media/video", params={"path": up.json()["path"]}).status_code == 403
