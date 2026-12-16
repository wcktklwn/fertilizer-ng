"""Tests for the linking module."""

import os

from fertilizer.linking import create_links


def test_hardlink_tree(tmp_path):
    src = tmp_path / "src"
    (src / "sub").mkdir(parents=True)
    (src / "file.mkv").write_bytes(b"x" * 100)
    (src / "sub" / "sample.mkv").write_bytes(b"y" * 50)

    dst = tmp_path / "dst"
    files, dirs, errs = create_links(str(src), str(dst), "hardlink")
    assert files == 2
    assert errs == 0
    assert (dst / "file.mkv").exists()
    assert (dst / "sub" / "sample.mkv").exists()
    # Hardlinks share inode with source.
    assert os.stat(src / "file.mkv").st_ino == os.stat(dst / "file.mkv").st_ino


def test_symlink_tree(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "file.mkv").write_bytes(b"x" * 100)

    dst = tmp_path / "dst"
    files, dirs, errs = create_links(str(src), str(dst), "symlink")
    assert files == 1
    assert errs == 0
    assert (dst / "file.mkv").is_symlink()
    assert (dst / "file.mkv").read_bytes() == b"x" * 100


def test_none_does_nothing(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "file.mkv").write_bytes(b"x")
    dst = tmp_path / "dst"
    files, dirs, errs = create_links(str(src), str(dst), "none")
    assert files == 0
    assert not (dst / "file.mkv").exists()


def test_missing_source_raises(tmp_path):
    import pytest

    with pytest.raises(FileNotFoundError):
        create_links(str(tmp_path / "nope"), str(tmp_path / "dst"), "hardlink")
