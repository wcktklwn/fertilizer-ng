"""fertilizer-ng CLI entry point.

Usage:
    fertilizer run        # run the daemon (poll forever)
    fertilizer once       # single polling cycle
    fertilizer check      # connectivity check (qBittorrent + Prowlarr)
    fertilizer --version
"""

from __future__ import annotations

import argparse
import logging
import sys

from . import __version__
from .config import load_config


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    # Mirror log records into the web UI's status buffer.
    from .status import StatusLogHandler

    root = logging.getLogger()
    if not any(isinstance(h, StatusLogHandler) for h in root.handlers):
        root.addHandler(StatusLogHandler())


def cmd_check(args: argparse.Namespace) -> int:
    """Check connectivity to qBittorrent and Prowlarr."""
    from .daemon import FertilizerDaemon

    config = load_config()
    _setup_logging(args.verbose)
    daemon = FertilizerDaemon(config)

    ok = True
    # Torrent client (qBittorrent or rTorrent)
    client_url = config.rtorrent_url if config.client_type == "rtorrent" else config.qbittorrent_url
    try:
        version = daemon.client.version
        print(f"[ok] torrent client ({config.client_type}) reachable at {client_url} (v{version})")
    except Exception as e:
        ok = False
        print(f"[FAIL] torrent client ({config.client_type}) at {client_url}: {e}")

    # Prowlarr
    try:
        status = daemon.prowlarr.system_status()
        print(f"[ok] Prowlarr reachable at {config.prowlarr_url} (v{status.get('version')})")
    except Exception as e:
        ok = False
        print(f"[FAIL] Prowlarr at {config.prowlarr_url}: {e}")

    return 0 if ok else 1


def cmd_once(args: argparse.Namespace) -> int:
    """Run a single polling cycle."""
    from .daemon import FertilizerDaemon

    config = load_config()
    _setup_logging(args.verbose)
    daemon = FertilizerDaemon(config)
    daemon.run_once()
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    """Run the daemon forever."""
    from .daemon import FertilizerDaemon

    config = load_config()
    _setup_logging(args.verbose)
    daemon = FertilizerDaemon(config)
    daemon.run_forever()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="fertilizer",
        description="Cross-seed RED <-> OPS via Prowlarr + qBittorrent/rTorrent",
    )
    parser.add_argument("--version", action="version", version=f"fertilizer-ng {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")

    sub = parser.add_subparsers(dest="command")
    sub.add_parser("run", help="run the daemon (poll forever)").set_defaults(func=cmd_run)
    sub.add_parser("once", help="single polling cycle").set_defaults(func=cmd_once)
    sub.add_parser("check", help="connectivity check").set_defaults(func=cmd_check)

    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
