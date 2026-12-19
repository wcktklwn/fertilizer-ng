"""Tests for the linking module (new-torrent file-layout mapping)."""

import os

import pytest

from fertilizer.linking import create_links_for_torrent
from fertilizer.rtorrent import bencode


def _torrent_bytes(files: list[tuple[list[str], int]], name: str = "Album (2024)") -> bytes:
    """Build a multi-file .torrent from (path components, length) entries.

    Per spec each file entry carries its filename as ``name`` plus optional
    parent ``path`` components; the helper splits the last component out.
    """
    info = {
        "name": name,
        "piece length": 32768,
        "pieces": b"\x00" * 20,
        "files": [
            {"name": parts[-1], "path": parts[:-1], "length": length} for parts, length in files
        ],
    }
    return bencode({"announce": "http://tracker.example/announce", "info": info})


def _single_torrent_bytes(name: str = "Track.flac", length: int = 100) -> bytes:
    info = {"name": name, "piece length": 32768, "pieces": b"\x00" * 20, "length": length}
    return bencode({"announce": "http://tracker.example/announce", "info": info})


def test_hardlink_uses_new_torrent_paths(tmp_path):
    # Identical relative paths: linked at the new torrent's paths, sharing inodes.
    src = tmp_path / "src"
    (src / "sub").mkdir(parents=True)
    (src / "01. Track.flac").write_bytes(b"x" * 100)
    (src / "sub" / "02. Track.flac").write_bytes(b"y" * 50)

    tb = _torrent_bytes([(["01. Track.flac"], 100), (["sub", "02. Track.flac"], 50)])
    dst = tmp_path / "dst"
    files, dirs, errs = create_links_for_torrent(tb, str(src), str(dst), "hardlink")
    assert (files, dirs, errs) == (2, 2, 0)
    assert os.stat(src / "01. Track.flac").st_ino == os.stat(dst / "01. Track.flac").st_ino
    assert (dst / "sub" / "02. Track.flac").exists()


def test_renamed_files_map_by_length(tmp_path):
    # Trackers rename between releases: "01. Name.flac" -> "01 - Name.flac".
    # Identical lengths map by size even though the names differ.
    src = tmp_path / "src"
    src.mkdir()
    (src / "01. Original.flac").write_bytes(b"a" * 100)
    (src / "02. Original.flac").write_bytes(b"b" * 200)

    tb = _torrent_bytes([(["01 - Renamed.flac"], 100), (["02 - Renamed.flac"], 200)])
    dst = tmp_path / "dst"
    files, dirs, errs = create_links_for_torrent(tb, str(src), str(dst), "hardlink")
    assert (files, dirs, errs) == (2, 1, 0)
    assert (dst / "01 - Renamed.flac").read_bytes() == b"a" * 100
    assert (dst / "02 - Renamed.flac").read_bytes() == b"b" * 200


def test_length_ties_broken_by_basename(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "01. A.flac").write_bytes(b"a" * 100)
    (src / "02. B.flac").write_bytes(b"b" * 100)  # same length

    tb = _torrent_bytes([(["02. B.flac"], 100), (["01. A.flac"], 100)])
    dst = tmp_path / "dst"
    files, _dirs, errs = create_links_for_torrent(tb, str(src), str(dst), "hardlink")
    assert (files, errs) == (2, 0)
    assert (dst / "01. A.flac").read_bytes() == b"a" * 100
    assert (dst / "02. B.flac").read_bytes() == b"b" * 100


def test_unmappable_file_counted_as_error(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "01. Track.flac").write_bytes(b"a" * 100)

    tb = _torrent_bytes([(["01. Track.flac"], 100), (["02. Missing.flac"], 999)])
    dst = tmp_path / "dst"
    files, _dirs, errs = create_links_for_torrent(tb, str(src), str(dst), "hardlink")
    assert (files, errs) == (1, 1)
    assert (dst / "01. Track.flac").exists()
    assert not (dst / "02. Missing.flac").exists()


def test_single_file_torrent_links_to_dest_path(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "Track.flac").write_bytes(b"a" * 100)

    tb = _single_torrent_bytes(name="Track.flac", length=100)
    dst_file = tmp_path / "dst" / "Track.flac"
    files, _dirs, errs = create_links_for_torrent(tb, str(src), str(dst_file), "hardlink")
    assert (files, errs) == (1, 0)
    assert os.stat(src / "Track.flac").st_ino == os.stat(dst_file).st_ino


def test_symlinks_are_relative(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "Track.flac").write_bytes(b"a" * 100)

    dst_file = tmp_path / "dst" / "Track.flac"
    files, _dirs, errs = create_links_for_torrent(
        _single_torrent_bytes(), str(src), str(dst_file), "symlink"
    )
    assert (files, errs) == (1, 0)
    assert not os.path.isabs(os.readlink(dst_file))
    assert dst_file.read_bytes() == b"a" * 100


def test_existing_dest_skipped(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "Track.flac").write_bytes(b"new" * 30)

    dst_file = tmp_path / "dst" / "Track.flac"
    dst_file.parent.mkdir()
    dst_file.write_bytes(b"old")
    files, _dirs, errs = create_links_for_torrent(
        _single_torrent_bytes(), str(src), str(dst_file), "hardlink"
    )
    assert (files, errs) == (0, 0)
    assert dst_file.read_bytes() == b"old"


def test_none_does_nothing(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "Track.flac").write_bytes(b"x")
    files, dirs, errs = create_links_for_torrent(
        _single_torrent_bytes(), str(src), str(tmp_path / "dst"), "none"
    )
    assert (files, dirs, errs) == (0, 0, 0)
    assert not (tmp_path / "dst").exists()


def test_missing_source_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        create_links_for_torrent(
            _single_torrent_bytes(), str(tmp_path / "nope"), str(tmp_path / "dst"), "hardlink"
        )
