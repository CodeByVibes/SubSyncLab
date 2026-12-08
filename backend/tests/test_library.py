import os

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.library import (
    PathNotAllowed, list_directory, parse_subtitle_name, resolve_in_roots, search_videos,
)
from app.main import create_app


@pytest.fixture
def lib(tmp_path):
    root = tmp_path / "media"
    outside = tmp_path / "secret"
    (root / "Movies" / "The Greenest Grass").mkdir(parents=True)
    outside.mkdir()
    (outside / "passwd.mkv").write_bytes(b"x")
    movie = root / "Movies" / "The Greenest Grass"
    (movie / "The Greenest Grass.mp4").write_bytes(b"video")
    (movie / "The Greenest Grass.swe.srt").write_text("1")
    (movie / "The Greenest Grass.en.forced.srt").write_text("1")
    (movie / "The Greenest Grass.srt").write_text("1")
    (movie / "The Greenest Grass.swe.srt.bak").write_text("backup")
    (movie / "The Greenest Grass.swe.srt.originalcopy").write_text("old")
    (movie / "Other Film.srt").write_text("1")
    (movie / ".hidden.mkv").write_bytes(b"x")
    (root / "escape").symlink_to(outside)  # dir symlink out of the root
    (root / "link.mkv").symlink_to(outside / "passwd.mkv")  # file symlink out
    return root


def test_resolve_accepts_inside_and_rejects_outside(lib, tmp_path):
    assert resolve_in_roots(str(lib / "Movies"), [lib]) == (lib / "Movies").resolve()
    assert resolve_in_roots(str(lib), [lib]) == lib.resolve()
    for bad in (str(tmp_path), str(lib / ".." / "secret"), str(lib / "escape"),
                str(lib / "escape" / "passwd.mkv"), "relative/path", "", str(lib) + "\x00"):
        with pytest.raises(PathNotAllowed):
            resolve_in_roots(bad, [lib])


def test_prefix_lookalike_root_is_not_inside(tmp_path):
    root = tmp_path / "media"
    root.mkdir()
    (tmp_path / "media-evil").mkdir()
    with pytest.raises(PathNotAllowed):
        resolve_in_roots(str(tmp_path / "media-evil"), [root])


def test_listing_hides_escaping_links_and_hidden_files(lib):
    top = list_directory(str(lib), [lib])
    assert top.parent is None
    assert [e.name for e in top.entries] == ["Movies"]  # no 'escape', no 'link.mkv'
    inner = list_directory(str(lib / "Movies" / "The Greenest Grass"), [lib])
    assert inner.parent == str((lib / "Movies").resolve())
    assert [e.name for e in inner.entries] == ["The Greenest Grass.mp4"]


def test_subtitles_keep_input_style_and_flags(lib):
    video = list_directory(str(lib / "Movies" / "The Greenest Grass"), [lib]).entries[0]
    by_name = {s.name: s for s in video.subtitles}
    assert set(by_name) == {"The Greenest Grass.srt", "The Greenest Grass.swe.srt",
                            "The Greenest Grass.en.forced.srt"}  # not .bak/.originalcopy/other film
    assert by_name["The Greenest Grass.swe.srt"].lang == "swe"
    assert by_name["The Greenest Grass.en.forced.srt"].lang == "en"
    assert by_name["The Greenest Grass.en.forced.srt"].flags == ["forced"]
    assert by_name["The Greenest Grass.srt"].lang is None


@pytest.mark.parametrize("name,expected", [
    ("Movie.srt", (None, [])),
    ("Movie.eng.srt", ("eng", [])),
    ("Movie.pt-BR.srt", ("pt-BR", [])),
    ("Movie.en.sdh.srt", ("en", ["sdh"])),
    ("Movie.forced.en.srt", ("en", ["forced"])),
    ("Movie.SRT", (None, [])),
    ("Movie.srt.bak", None),
    ("Movie 2.srt", None),
    ("Movie.something-else.srt", None),
    ("Movie.mkv", None),
])
def test_parse_subtitle_name(name, expected):
    assert parse_subtitle_name("Movie", name) == expected


def test_search(lib):
    assert [e.name for e in search_videos("greenest", [lib])] == ["The Greenest Grass.mp4"]
    assert search_videos("passwd", [lib]) == []  # outside root, via symlink
    assert search_videos("", [lib]) == []
    assert len(search_videos("e", [lib], limit=1)) <= 1


def test_api(lib):
    settings = Settings(data_dir=lib.parent / "data", media_roots=[lib])
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/library/roots").json() == [str(lib)]
        assert c.get("/api/library/browse").json()["entries"][0]["name"] == "Movies"
        movie_dir = str(lib / "Movies" / "The Greenest Grass")
        assert c.get("/api/library/browse", params={"path": movie_dir}).status_code == 200
        assert c.get("/api/library/browse", params={"path": "/etc"}).status_code == 403
        assert c.get("/api/library/browse", params={"path": str(lib / "escape")}).status_code == 403
        assert c.get("/api/library/browse", params={"path": str(lib / "nope")}).status_code == 404
        assert c.get("/api/library/browse", params={"path": movie_dir + "/The Greenest Grass.mp4"}).status_code == 404
        assert c.get("/api/library/search", params={"q": "grass"}).json()[0]["kind"] == "video"
