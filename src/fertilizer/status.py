"""Shared daemon status for the web UI.

The daemon updates a global :data:`STATUS` object as it processes torrents; the
web UI reads it. This keeps the monitoring in-process (no IPC) — the web server
runs in a thread inside the daemon process.
"""

from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import asdict, dataclass


@dataclass
class TorrentEvent:
    """One torrent's processing outcome, for the activity feed."""

    timestamp: float
    torrent_name: str
    source_tracker: str
    source_category: str
    status: str  # matched | injected | dry_run | no_match | no_results | error | skipped
    matched_title: str | None = None
    dest_tracker: str | None = None
    dest_category: str | None = None
    score: float | None = None
    detail: str = ""


class DaemonStatus:
    """In-memory status shared between the daemon loop and the web UI."""

    def __init__(self, max_events: int = 300, max_logs: int = 500):
        self.running: bool = False
        self.start_time: float | None = None
        self.cycles: int = 0
        self.last_cycle: float | None = None
        self.stats: dict[str, int] = {
            "checked": 0,
            "matched": 0,
            "injected": 0,
            "no_match": 0,
            "errors": 0,
        }
        self.events: deque[TorrentEvent] = deque(maxlen=max_events)
        self.logs: deque[str] = deque(maxlen=max_logs)

    # --- lifecycle ---
    def start(self) -> None:
        self.running = True
        self.start_time = time.time()

    def stop(self) -> None:
        self.running = False

    def end_cycle(self) -> None:
        self.cycles += 1
        self.last_cycle = time.time()

    # --- recording ---
    def add_event(
        self, name: str, source_tracker: str, source_category: str, status: str, **kw
    ) -> None:
        self.events.appendleft(
            TorrentEvent(
                timestamp=time.time(),
                torrent_name=name,
                source_tracker=source_tracker,
                source_category=source_category,
                status=status,
                **kw,
            )
        )

    def bump(self, key: str, n: int = 1) -> None:
        if key in self.stats:
            self.stats[key] += n

    def log(self, level: str, msg: str) -> None:
        self.logs.appendleft(f"{time.strftime('%H:%M:%S')} {level:<7} {msg}")

    # --- serialization ---
    def to_dict(self) -> dict:
        return {
            "running": self.running,
            "uptime_seconds": round(time.time() - self.start_time, 1) if self.start_time else 0,
            "cycles": self.cycles,
            "last_cycle": self.last_cycle,
            "last_cycle_ago": round(time.time() - self.last_cycle, 1) if self.last_cycle else None,
            "stats": dict(self.stats),
        }

    def events_list(self) -> list[dict]:
        return [asdict(e) for e in self.events]

    def logs_list(self) -> list[str]:
        return list(self.logs)


# Global singleton shared by the daemon and the web UI.
STATUS = DaemonStatus()


class StatusLogHandler(logging.Handler):
    """Logging handler that mirrors log records into STATUS.logs for the UI."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            STATUS.log(record.levelname, record.getMessage())
        except Exception:
            pass
