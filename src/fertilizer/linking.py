"""Link creation for cross-seeding: symlink, hardlink, or none.

When a new cross-tracker torrent is injected into the client, we want it to
reuse the existing data instead of re-downloading. The destination tree is
built from the NEW torrent's file list — that is what the client will look
for under its save path — never a mirror of the source tree: trackers often
rename files between releases of the same content (RED "01. Name.flac" vs
OPS "01 - Name.flac"), and a source-shaped tree fails the force-recheck.

Each new file is mapped to a source file cross-seed-style
(``linkAllFilesInMetafile``): identical relative path first (same release
mirrored across trackers), then exact length with a basename tiebreak
(renames/reorders). Unmappable files are counted as errors; the client
re-downloads whatever isn't linked.

link_type:
- "hardlink": os.link each file (same filesystem only; best for NAS /data)
- "symlink":  os.symlink each file (works across filesystems)
- "none":     do nothing (qBittorrent will re-download)
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Literal

from .rtorrent import torrent_files

log = logging.getLogger(__name__)

LinkType = Literal["hardlink", "symlink", "none"]


def _find_source(
    by_rel: dict[str, Path],
    by_length: dict[int, list[Path]],
    rel: str,
    length: int,
    used: set[Path],
) -> Path | None:
    """Map one new-torrent file to an unused source file.

    Identical relative path wins (same release mirrored across trackers);
    otherwise exact length, preferring an identical basename. Each source
    file is consumed at most once.
    """
    candidate = by_rel.get(rel)
    if candidate is not None and candidate not in used:
        used.add(candidate)
        return candidate
    candidates = [p for p in by_length.get(length, []) if p not in used]
    if not candidates:
        return None
    basename = Path(rel).name
    for p in candidates:
        if p.name == basename:
            used.add(p)
            return p
    used.add(candidates[0])
    return candidates[0]


def create_links_for_torrent(
    torrent_bytes: bytes,
    source_path: str,
    dest_path: str,
    link_type: LinkType,
) -> tuple[int, int, int]:
    """Build the link tree at dest_path following the new torrent's layout.

    Args:
        torrent_bytes: the downloaded .torrent file bytes
        source_path:   existing content — a directory to walk, or a single file
        dest_path:     destination for the new torrent's content root: a
                       directory for multi-file torrents, the file itself for
                       single-file torrents
        link_type:     hardlink | symlink | none

    Returns:
        (files_linked, dirs_created, errors). Unmappable or failed files are
        counted as errors; the client re-downloads whatever isn't linked.
    """
    if link_type == "none":
        return (0, 0, 0)

    is_multi, files = torrent_files(torrent_bytes)
    src = Path(source_path)
    if not src.exists():
        raise FileNotFoundError(f"source path does not exist: {src}")

    # Source inventory: relative path -> file, plus lengths for fallback.
    by_rel: dict[str, Path] = {}
    by_length: dict[int, list[Path]] = {}
    if src.is_dir():
        for dirpath, _dirnames, filenames in os.walk(src):
            for fname in filenames:
                fpath = Path(dirpath) / fname
                by_rel[str(fpath.relative_to(src))] = fpath
                try:
                    size = fpath.stat().st_size
                except OSError:
                    continue
                by_length.setdefault(size, []).append(fpath)
    else:
        by_rel[src.name] = src
        try:
            by_length.setdefault(src.stat().st_size, []).append(src)
        except OSError:
            pass

    def make_link(src_file: Path, dst_file: Path) -> None:
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        if link_type == "hardlink":
            os.link(src_file, dst_file)
        else:
            # Relative symlink so the tree can be moved.
            os.symlink(os.path.relpath(src_file, dst_file.parent), dst_file)

    used: set[Path] = set()

    if not is_multi:
        # Single file: dest_path IS the file.
        rel, length = files[0]
        dst = Path(dest_path)
        if dst.exists() or dst.is_symlink():
            return (0, 0, 0)
        src_file = _find_source(by_rel, by_length, rel, length, used)
        if src_file is None:
            log.warning("link: no source file for %r (length %d)", rel, length)
            return (0, 0, 1)
        try:
            make_link(src_file, dst)
        except OSError as e:
            log.warning("link failed %s -> %s: %s", src_file, dst, e)
            return (0, 0, 1)
        return (1, 0, 0)

    # Multi-file: pre-create destination directories, then link per file.
    dirs_created = 0
    for rel, _length in files:
        parent = (Path(dest_path) / rel).parent
        if not parent.exists():
            parent.mkdir(parents=True, exist_ok=True)
            dirs_created += 1

    files_linked = 0
    errors = 0
    for rel, length in files:
        dst = Path(dest_path) / rel
        if dst.exists() or dst.is_symlink():
            continue  # already linked
        src_file = _find_source(by_rel, by_length, rel, length, used)
        if src_file is None:
            log.warning("link: no source file for %r (length %d)", rel, length)
            errors += 1
            continue
        try:
            make_link(src_file, dst)
            files_linked += 1
        except OSError as e:
            # Cross-device hardlink failure is expected on some setups.
            log.warning("link failed %s -> %s: %s", src_file, dst, e)
            errors += 1

    return (files_linked, dirs_created, errors)
