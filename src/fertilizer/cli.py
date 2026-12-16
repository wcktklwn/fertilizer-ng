"""Fertilizer-ng CLI entry point."""

import argparse
import sys

from fertilizer import __version__
from fertilizer.config import load_config


def main() -> int:
    """Main CLI entry point."""
    parser = argparse.ArgumentParser(
        prog="fertilizer",
        description="Cross-seeding tool for RED ↔ OPS torrent trackers",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"fertilizer-ng {__version__}",
    )
    parser.add_argument(
        "--config",
        type=str,
        help="Path to configuration file (optional)",
    )
    
    args = parser.parse_args()
    
    try:
        config = load_config()
        print(f"fertilizer-ng v{__version__}")
        print(f"qBittorrent URL: {config.qbittorrent_url}")
        print(f"Injection enabled: {config.inject_torrents}")
        return 0
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())