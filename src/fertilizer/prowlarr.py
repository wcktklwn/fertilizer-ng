"""Prowlarr API client for searching and downloading torrents.

Prowlarr is an indexer manager that aggregates multiple torrent trackers.
This client uses the Prowlarr API to:
- search for torrents by query (with optional indexer filtering)
- download the .torrent file for a search result
- list available indexers (to map RED=4, OPS=20)

Prowlarr requires an API key (X-Api-Key header). The test box may have auth
disabled or may require a key; this client handles both.
"""

from __future__ import annotations

import logging

import requests

log = logging.getLogger(__name__)


class ProwlarrError(Exception):
    """Prowlarr API error."""

    pass


class ProwlarrClient:
    """Prowlarr API client using requests."""

    def __init__(self, base_url: str, api_key: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.session = requests.Session()
        if api_key:
            self.session.headers["X-Api-Key"] = api_key

    def _get(self, path: str, params: dict | None = None) -> requests.Response:
        """GET request to Prowlarr API."""
        url = f"{self.base_url}{path}"
        log.debug("GET %s params=%s", url, params)
        resp = self.session.get(url, params=params, timeout=30)
        if resp.status_code == 401:
            raise ProwlarrError("401 Unauthorized: check PROWLARR_API_KEY")
        if resp.status_code == 404:
            return resp  # 404 is valid for some endpoints (e.g. download)
        resp.raise_for_status()
        return resp

    def system_status(self) -> dict:
        """Check Prowlarr health/version."""
        resp = self._get("/api/v1/system/status")
        return resp.json()

    def indexers(self) -> list[dict]:
        """List all configured indexers."""
        resp = self._get("/api/v1/indexer")
        return resp.json()

    def search(
        self,
        query: str,
        indexer_ids: list[int] | None = None,
        categories: list[int] | None = None,
        limit: int | None = None,
    ) -> list[dict]:
        """Search for torrents.

        Args:
            query: search term
            indexer_ids: restrict to specific indexer IDs (e.g. [4] for RED)
            categories: Torznab category IDs
            limit: max results

        Returns:
            list of release dicts with: id, guid, size, title, indexerId,
            infoHash, downloadUrl, etc.
        """
        params: dict = {"query": query}
        if indexer_ids:
            # Prowlarr API uses comma-separated indexerIds
            params["indexerIds"] = ",".join(str(i) for i in indexer_ids)
        if categories:
            params["categories"] = ",".join(str(c) for c in categories)
        if limit:
            params["limit"] = limit

        resp = self._get("/api/v1/search", params=params)
        return resp.json()

    def download_torrent(self, indexer_id: int, guid: str) -> bytes:
        """Download the .torrent file for a search result.

        Args:
            indexer_id: the Prowlarr indexer ID (4 for RED, 20 for OPS)
            guid: the release GUID from a search result

        Returns:
            raw .torrent file bytes
        """
        url = f"{self.base_url}/api/v1/indexer/{indexer_id}/download"
        log.debug("downloading torrent: indexer=%d guid=%s", indexer_id, guid)
        resp = self.session.get(url, params={"link": guid}, timeout=30)
        resp.raise_for_status()
        return resp.content
