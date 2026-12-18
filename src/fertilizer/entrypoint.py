"""Container entrypoint: apply PUID/PGID/UMASK, then exec the fertilizer CLI.

Defaults (set in the Dockerfile): PUID=99, PGID=100, UMASK=002 — Unraid's
nobody:users with group-writable permissions, so hardlinked files, new link
trees, and the state file keep the ownership/permissions the array expects.

Started as root (the image default), privileges drop to PUID:PGID and /config
is chowned to match. Started non-root (``docker run -u ...``), the umask is
applied and a PUID/PGID mismatch is reported but not enforced.
"""

from __future__ import annotations

import logging
import os
import sys

log = logging.getLogger(__name__)


def _apply_identity(puid: int, pgid: int) -> None:
    """Drop root privileges to PUID:PGID (best effort) and fix /config ownership."""
    if os.geteuid() != 0:
        current = (os.geteuid(), os.getegid())
        if current != (puid, pgid):
            log.warning(
                "running as %d:%d; PUID/PGID (%d/%d) not applied (not root)",
                current[0],
                current[1],
                puid,
                pgid,
            )
        return
    if puid == 0 and pgid == 0:
        return  # explicitly root
    try:
        if pgid:
            os.setgid(pgid)
        if puid:
            os.setuid(puid)
        if os.path.isdir("/config"):
            os.chown("/config", puid, pgid)
    except OSError as e:
        log.warning("could not apply PUID/PGID (%s); continuing as-is", e)


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw, 8) if name == "UMASK" else int(raw)
    except ValueError:
        log.warning("invalid %s=%r; using %d", name, raw, default)
        return default


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    os.umask(_env_int("UMASK", 0o002))
    _apply_identity(_env_int("PUID", 99), _env_int("PGID", 100))

    argv = sys.argv[1:] or ["run"]
    os.execvp("fertilizer", ["fertilizer", *argv])


if __name__ == "__main__":
    main()
