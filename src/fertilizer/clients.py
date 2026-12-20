"""Torrent client selection: qBittorrent (default) or rTorrent/ruTorrent.

``CLIENT_TYPE`` picks the implementation; both present the same surface the
daemon uses (the ``TorrentClient`` protocol below).
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from .config import Config
from .qbittorrent import QbitClient
from .rtorrent import RtorrentClient


@runtime_checkable
class TorrentClient(Protocol):
    """Operations the daemon needs from a download client."""

    @property
    def version(self) -> str: ...

    def torrents_by_category(self, category: str) -> list: ...

    def create_category(self, category: str) -> None: ...

    def add_torrent(
        self,
        torrent: bytes,
        category: str,
        save_path: str | None = None,
        skip_checking: bool = False,
        paused: bool = False,
    ) -> None: ...

    def infohashes(self) -> set[str]: ...

    def has_torrent(self, infohash: str) -> bool: ...


def create_torrent_client(config: Config) -> TorrentClient:
    if config.client_type == "rtorrent":
        if not config.rtorrent_url:
            raise ValueError("RTORRENT_URL is required when CLIENT_TYPE=rtorrent")
        return RtorrentClient(
            url=config.rtorrent_url,
            username=config.rtorrent_username,
            password=config.rtorrent_password,
        )
    return QbitClient(
        host=config.qbittorrent_url,
        username=config.qbittorrent_username,
        password=config.qbittorrent_password,
    )
