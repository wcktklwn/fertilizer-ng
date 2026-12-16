"""Link creation for cross-seeding: symlink, hardlink, or none.

When a new cross-tracker torrent is injected into qBittorrent, we want it to
reuse the existing data instead of re-downloading. The standard approach
(cross-seed's flatLinking=false) is to build a mirror directory tree at the
destination save path, where each file is a hardlink or symlink to the source
file. qBittorrent then force-rechecks and finds the data instantly.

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

log = logging.getLogger(__name__)

LinkType = Literal["hardlink", "symlink", "none"]


def _mirror_tree(src_root: Path, dst_root: Path, link_type: LinkType) -> tuple[int, int, int]:
    """Walk src_root, creating a mirrored tree at dst_root with links.

    Returns (files_linked, dirs_created, errors).
    """
    files_linked = 0
    dirs_created = 0
    errors = 0

    for dirpath, dirnames, filenames in os.walk(src_root):
        rel = Path(dirpath).relative_to(src_root)
        target_dir = dst_root / rel
        target_dir.mkdir(parents=True, exist_ok=True)
        dirs_created += 1

        for name in filenames:
            src_file = Path(dirpath) / name
            dst_file = target_dir / name
            if dst_file.exists() or dst_file.is_symlink():
                continue  # already linked
            try:
                if link_type == "hardlink":
                    os.link(src_file, dst_file)
                elif link_type == "symlink":
                    # Use relative symlink so the tree can be moved.
                    os.symlink(os.path.relpath(src_file, target_dir), dst_file)
                files_linked += 1
            except OSError as e:
                # Cross-device hardlink failure is expected on some setups.
                log.warning("link failed %s -> %s: %s", src_file, dst_file, e)
                errors += 1

    return files_linked, dirs_created, errors


def create_links(
    source_path: str,
    dest_path: str,
    link_type: LinkType,
) -> tuple[int, int, int]:
    """Create the link tree from source_path to dest_path.

    Args:
        source_path: existing content path (qBittorrent save path of source torrent)
        dest_path:   destination content path for the new torrent
        link_type:   hardlink | symlink | none

    Returns:
        (files_linked, dirs_created, errors)
    """
    if link_type == "none":
        return (0, 0, 0)

    src = Path(source_path)
    dst = Path(dest_path)

    if not src.exists():
        raise FileNotFoundError(f"source path does not exist: {src}")

    # If source is a single file (not a directory), link it directly.
    if src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists() or dst.is_symlink():
            return (0, 0, 0)
        try:
            if link_type == "hardlink":
                os.link(src, dst)
            else:
                os.symlink(os.path.relpath(src, dst.parent), dst)
            return (1, 0, 0)
        except OSError as e:
            log.warning("link failed %s -> %s: %s", src, dst, e)
            return (0, 0, 1)

    # Source is a directory: mirror the tree.
    return _mirror_tree(src, dst, link_type)
