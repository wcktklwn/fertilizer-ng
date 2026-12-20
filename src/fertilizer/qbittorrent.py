"""qBittorrent API client wrapper.

Wraps the qbittorrent-api library to provide the operations the daemon needs:
- list torrents filtered by category (to detect new RED/OPS torrents)
- add a .torrent file with a category + save path
- fetch torrent properties (total size)
- handle optional auth (the test box runs with the WebUI login disabled)
"""

from __future__ import annotations

import logging

from qbittorrentapi import Client, TorrentDictionary

log = logging.getLogger(__name__)


class QbitClient:
    """Thin wrapper around qbittorrent-api.Client for the daemon's needs."""

    def __init__(
        self,
        host: str,
        username: str | None = None,
        password: str | None = None,
    ):
        self._client = Client(host=host, username=username, password=password)
        self._logged_in = False

    def _ensure_auth(self) -> None:
        """Log in if credentials are configured; no-op when auth is disabled."""
        if self._logged_in:
            return
        # The qbittorrent-api client auto-logs in on first call when username
        # and password are set. If they are None, the server may have auth
        # disabled entirely.
        self._logged_in = True

    @property
    def version(self) -> str:
        av = self._client.app_version
        # app_version is a method in some qbittorrent-api versions, a property in others.
        return av() if callable(av) else av

    def torrents_by_category(self, category: str) -> list[TorrentDictionary]:
        """Return all torrents whose category matches.

        The qBittorrent Web API category filter is case-sensitive exact-match,
        so we resolve the configured category against the live category list
        first (case-insensitive) and fall back to the raw value.
        """
        self._ensure_auth()
        resolved = self.resolve_category(category)
        if resolved is None:
            return []
        return self._client.torrents_info(category=resolved)

    def infohashes(self) -> set[str]:
        """All infohashes currently in the client (lowercase)."""
        self._ensure_auth()
        return {t.hash.lower() for t in self._client.torrents_info()}

    def has_torrent(self, infohash: str) -> bool:
        """True if a torrent with this infohash is already loaded.

        Targeted single-hash lookup so the injection-time double-load check
        stays cheap even with thousands of torrents.
        """
        self._ensure_auth()
        try:
            return bool(self._client.torrents_info(torrent_hashes=[infohash]))
        except Exception:
            # Never block an injection on a failed lookup; the client rejects
            # true duplicates anyway.
            log.warning("has_torrent lookup failed for %s", infohash)
            return False

    def category_names(self) -> list[str]:
        """Return the live category names currently configured in qBittorrent."""
        self._ensure_auth()
        return list(self._client.torrents_categories().keys())

    def resolve_category(self, category: str) -> str | None:
        """Resolve a configured category name to the live one (case-insensitive).

        Returns the exact live category name, or None if no match. This makes
        the daemon robust to category naming differences between environments
        (e.g. 'Redacted' vs 'redacted' vs 'redacted.sh').
        """
        try:
            live = self.category_names()
        except Exception:
            return category  # if we can't list, pass through the raw value
        if not live:
            return category
        target = category.strip().lower()
        # Exact (case-insensitive) match first.
        for name in live:
            if name.lower() == target:
                return name
        # Then prefix/substring match on the tracker keyword.
        for name in live:
            nl = name.lower()
            if target in nl or nl in target:
                return name
        return None

    def add_torrent(
        self,
        torrent: bytes,
        category: str,
        save_path: str | None = None,
        skip_checking: bool = False,
        paused: bool = False,
    ) -> None:
        """Add a torrent from raw .torrent bytes — no filesystem staging.

        ``skip_checking=True`` lets qBittorrent trust the existing data without
        a full recheck; we still force a quick check after linking.
        """
        self._ensure_auth()
        log.info(
            "adding torrent (%d bytes, category=%s save_path=%s)",
            len(torrent),
            category,
            save_path,
        )
        self._client.torrents_add(
            torrent_files=torrent,
            category=category,
            save_path=save_path,
            is_skip_checking=skip_checking,
            is_paused=paused,
        )

    def force_recheck(self, torrent_hash: str) -> None:
        """Force a recheck so qBittorrent validates linked data."""
        self._ensure_auth()
        self._client.torrents_recheck(torrent_hashes=torrent_hash)

    def create_category(self, category: str) -> None:
        self._ensure_auth()
        try:
            self._client.torrents_create_category(category=category)
        except Exception:
            # Already exists is fine.
            pass

    def torrent_properties(self, torrent_hash: str) -> dict:
        """Fetch properties for a single torrent by hash."""
        self._ensure_auth()
        props = self._client.torrents_properties(torrent_hash=torrent_hash)
        return props
