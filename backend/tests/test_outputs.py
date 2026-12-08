from pathlib import Path

import pytest

from app import outputs
from app.outputs import commit, effective_tags, restore, target_path, unique_backup


@pytest.mark.parametrize("sub,lang,expected", [
    ("Movie.swe.srt", None, "Movie.swe.srt"),          # input style kept
    ("Movie.en.srt", None, "Movie.en.srt"),
    ("Movie.eng.srt", None, "Movie.eng.srt"),
    ("Movie.pt-BR.srt", None, "Movie.pt-BR.srt"),
    ("Movie.en.forced.srt", None, "Movie.en.forced.srt"),
    ("Movie.forced.en.srt", None, "Movie.forced.en.srt"),  # tag order kept
    ("Movie.swe.ass", None, "Movie.swe.srt"),           # converted to srt
    ("Movie.srt", "en", "Movie.en.srt"),                # supplied lang
    ("Movie.srt", "", "Movie.srt"),                     # explicit no tag
    ("Movie.swe.srt", "", "Movie.srt"),
    ("Movie.swe.srt", "eng", "Movie.eng.srt"),          # override replaces
    ("foo.srt", "sv", "Movie.sv.srt"),                  # unrelated/uploaded name
    ("foo.srt", None, "Movie.srt"),
])
def test_target_path(sub, lang, expected):
    assert target_path(Path("/m/Movie.mkv"), sub, lang) == Path("/m") / expected


def test_invalid_lang_rejected():
    with pytest.raises(ValueError):
        effective_tags("Movie", "Movie.srt", "../x")


def test_has_language():
    assert outputs.has_language(["swe"]) and outputs.has_language(["forced", "en"])
    assert not outputs.has_language([]) and not outputs.has_language(["forced"])


def test_unique_backup_never_overwrites(tmp_path):
    f = tmp_path / "a.srt"
    f.write_text("x")
    assert unique_backup(f).name == "a.srt.bak"
    (tmp_path / "a.srt.bak").write_text("old")
    assert unique_backup(f).name == "a.srt.bak2"
    (tmp_path / "a.srt.bak2").write_text("old")
    assert unique_backup(f).name == "a.srt.bak3"


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "Movie.mkv").write_bytes(b"v")
    synced = tmp_path / "scratch" / "out.srt"
    synced.parent.mkdir()
    synced.write_text("SYNCED")
    return tmp_path, synced


def test_commit_backs_up_input_and_writes_target(folder):
    root, synced = folder
    sub = root / "Movie.swe.srt"
    sub.write_text("ORIGINAL")
    backups = commit(synced=synced, target=sub, input_in_library=sub, job_id="j1")
    assert sub.read_text() == "SYNCED"
    assert (root / "Movie.swe.srt.bak").read_text() == "ORIGINAL"
    assert backups == [{"original": str(sub), "backup": str(root / "Movie.swe.srt.bak")}]
    assert not list(root.glob(".*.tmp"))


def test_commit_backs_up_input_in_other_format_and_existing_target(folder):
    root, synced = folder
    ass = root / "Movie.swe.ass"
    ass.write_text("ASS")
    old = root / "Movie.swe.srt"
    old.write_text("OLD")
    backups = commit(synced=synced, target=old, input_in_library=ass, job_id="j")
    assert (root / "Movie.swe.srt").read_text() == "SYNCED"
    assert (root / "Movie.swe.ass.bak").read_text() == "ASS"
    assert (root / "Movie.swe.srt.bak").read_text() == "OLD"
    assert len(backups) == 2 and not ass.exists()


def test_commit_without_existing_files(folder):
    root, synced = folder
    target = root / "Movie.en.srt"
    assert commit(synced=synced, target=target, input_in_library=None, job_id="j") == []
    assert target.read_text() == "SYNCED"


def test_existing_backup_is_never_overwritten(folder):
    root, synced = folder
    sub = root / "Movie.swe.srt"
    sub.write_text("SECOND")
    (root / "Movie.swe.srt.bak").write_text("FIRST")
    commit(synced=synced, target=sub, input_in_library=sub, job_id="j")
    assert (root / "Movie.swe.srt.bak").read_text() == "FIRST"
    assert (root / "Movie.swe.srt.bak2").read_text() == "SECOND"


def test_rollback_when_final_rename_fails(folder, monkeypatch):
    root, synced = folder
    sub = root / "Movie.swe.srt"
    sub.write_text("ORIGINAL")
    real_rename = outputs.os.rename

    def flaky(src, dst):
        if str(src).endswith(".tmp"):
            raise OSError("disk says no")
        return real_rename(src, dst)

    monkeypatch.setattr(outputs.os, "rename", flaky)
    with pytest.raises(OSError):
        commit(synced=synced, target=sub, input_in_library=sub, job_id="j")
    assert sub.read_text() == "ORIGINAL"  # original restored
    assert not (root / "Movie.swe.srt.bak").exists()
    assert not list(root.glob(".*.tmp"))


def test_failed_copy_changes_nothing(folder):
    root, _ = folder
    sub = root / "Movie.swe.srt"
    sub.write_text("ORIGINAL")
    with pytest.raises(FileNotFoundError):
        commit(synced=root / "missing.srt", target=sub, input_in_library=sub, job_id="j")
    assert sub.read_text() == "ORIGINAL" and not (root / "Movie.swe.srt.bak").exists()


def test_restore_round_trip(folder):
    root, synced = folder
    sub = root / "Movie.swe.srt"
    sub.write_text("ORIGINAL")
    backups = commit(synced=synced, target=sub, input_in_library=sub, job_id="j")
    restore(target=sub, backups=backups)
    assert sub.read_text() == "ORIGINAL"
    assert (root / "Movie.swe.srt.synced.bak").read_text() == "SYNCED"  # nothing lost
    assert not (root / "Movie.swe.srt.bak").exists()


def test_restore_refuses_when_backup_missing(folder):
    root, synced = folder
    sub = root / "Movie.swe.srt"
    sub.write_text("ORIGINAL")
    backups = commit(synced=synced, target=sub, input_in_library=sub, job_id="j")
    (root / "Movie.swe.srt.bak").unlink()
    with pytest.raises(FileNotFoundError):
        restore(target=sub, backups=backups)
    assert sub.read_text() == "SYNCED"  # untouched
