"""Tests for the Prowlarr client (hermetic: fake session, no network)."""

import json

import pytest
import requests

from fertilizer.prowlarr import ProwlarrClient, ProwlarrError, ProwlarrIndexerError

DOWNLOAD_URL = "https://orpheus.network/ajax.php?action=download&id=3739486"
INFO_URL = "https://orpheus.network/torrents.php?id=1640956&torrentid=3739486"


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, content=b"", text=""):
        self.status_code = status_code
        self._json = json_data
        self.content = content
        self.text = text if text else (json.dumps(json_data) if json_data is not None else "")

    def json(self):
        if self._json is None:
            raise ValueError("no json body")
        return self._json

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error", response=self)


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.headers = {}

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        return self.responses.pop(0)


def test_download_torrent_sends_link_and_file():
    # Prowlarr's /indexer/{id}/download requires BOTH params; link must be the
    # release's downloadUrl (the guid is just the info-page URL).
    client = ProwlarrClient("http://prowlarr:9696", api_key="***")
    client.session = FakeSession([FakeResponse(200, content=b"torrentbytes")])
    data = client.download_torrent(20, DOWNLOAD_URL, "Album.torrent")
    assert data == b"torrentbytes"
    url, params = client.session.calls[0]
    assert url == "http://prowlarr:9696/api/v1/indexer/20/download"
    assert params == {"link": DOWNLOAD_URL, "file": "Album.torrent"}


def test_download_torrent_error_includes_prowlarr_message():
    client = ProwlarrClient("http://prowlarr:9696")
    client.session = FakeSession(
        [FakeResponse(400, json_data={"message": "Invalid Prowlarr link"})]
    )
    with pytest.raises(ProwlarrError, match="Invalid Prowlarr link"):
        client.download_torrent(20, INFO_URL, "a.torrent")


def test_search_400_is_indexer_error_with_message():
    # Prowlarr maps SearchFailedException (indexer blocked/rate-limited) to 400.
    client = ProwlarrClient("http://prowlarr:9696")
    client.session = FakeSession(
        [FakeResponse(400, json_data={"message": "Search failed: Orpheus is blocked"})]
    )
    with pytest.raises(ProwlarrIndexerError, match="Orpheus is blocked"):
        client.search("some query", indexer_ids=[20])


def test_search_429_is_indexer_error():
    client = ProwlarrClient("http://prowlarr:9696")
    client.session = FakeSession(
        [FakeResponse(429, json_data={"message": "Indexer is disabled till 10:51"})]
    )
    with pytest.raises(ProwlarrIndexerError, match="disabled"):
        client.search("some query", indexer_ids=[20])


def test_search_other_http_error_is_plain_error():
    client = ProwlarrClient("http://prowlarr:9696")
    client.session = FakeSession([FakeResponse(500, json_data={"message": "boom"})])
    with pytest.raises(ProwlarrError) as excinfo:
        client.search("some query", indexer_ids=[20])
    # A server-side failure is not an indexer-unavailable signal.
    assert not isinstance(excinfo.value, ProwlarrIndexerError)
    assert "boom" in str(excinfo.value)


def test_search_success_returns_json():
    client = ProwlarrClient("http://prowlarr:9696")
    results = [{"guid": INFO_URL, "downloadUrl": DOWNLOAD_URL, "title": "X", "size": 1}]
    client.session = FakeSession([FakeResponse(200, json_data=results)])
    assert client.search("x", indexer_ids=[20], limit=5) == results
    url, params = client.session.calls[0]
    assert url == "http://prowlarr:9696/api/v1/search"
    assert params["indexerIds"] == "20"
