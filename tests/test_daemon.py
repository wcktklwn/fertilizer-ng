"""Daemon cycle-behavior tests (hermetic: fake clients, no network)."""

from typing import cast

from fertilizer.clients import TorrentClient
from fertilizer.config import Config
from fertilizer.daemon import FertilizerDaemon
from fertilizer.prowlarr import ProwlarrClient, ProwlarrIndexerError


class FakeClient:
    def __init__(self, torrents_by_cat):
        self._torrents = torrents_by_cat

    @property
    def version(self) -> str:
        return "fake"

    def torrents_by_category(self, category):
        return list(self._torrents.get(category, []))

    def create_category(self, category):
        pass

    def add_torrent(self, torrent, category, save_path=None, skip_checking=False, paused=False):
        pass


class FakeProwlarr:
    def __init__(self, results=None, error=None):
        self.searches = []
        self._results = results or []
        self._error = error

    def search(self, query, indexer_ids=None, **kwargs):
        self.searches.append(query)
        if self._error:
            raise self._error
        return list(self._results)


def _torrent(infohash: str, category: str = "redacted.sh") -> dict:
    return {
        "hash": infohash,
        "name": f"Artist {infohash[:4]} - Album (2024) [FLAC]",
        "category": category,
        "size": 1000,
        "save_path": f"/data/torrents/music/Artist {infohash[:4]} - Album",
    }


def _config(monkeypatch) -> Config:
    for var in [
        "CLIENT_TYPE",
        "RTORRENT_URL",
        "QBITTORRENT_URL",
        "SOURCE_CATEGORIES",
        "STATE_FILE",
        "MAX_TORREENTS_PER_CYCLE",
    ]:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("RED_INDEX_ID", "4")
    monkeypatch.setenv("OPS_INDEX_ID", "20")
    monkeypatch.setenv("PROWLARR_API_KEY", "***")
    return Config(_env_file=None)


def _daemon(monkeypatch, tmp_path, client: FakeClient, prowlarr: FakeProwlarr) -> FertilizerDaemon:
    daemon = FertilizerDaemon(_config(monkeypatch), state_path=tmp_path / "state.json")
    daemon.client = cast(TorrentClient, client)
    daemon.prowlarr = cast(ProwlarrClient, prowlarr)
    return daemon


def test_run_once_ends_cycle_on_indexer_unavailable(monkeypatch, tmp_path):
    # When the indexer is rate-limited/blocked, the remaining searches would all
    # fail the same way — the cycle must end after the first such failure.
    daemon = _daemon(
        monkeypatch,
        tmp_path,
        FakeClient({"redacted.sh": [_torrent("a" * 40), _torrent("b" * 40)]}),
        FakeProwlarr(error=ProwlarrIndexerError("400: indexer blocked")),
    )
    daemon.run_once()
    assert len(daemon.prowlarr.searches) == 1
    # Nothing was marked processed — the torrents retry on a later cycle.
    assert daemon.state.hashes == {}


def test_run_once_processes_all_when_searches_succeed(monkeypatch, tmp_path):
    daemon = _daemon(
        monkeypatch,
        tmp_path,
        FakeClient({"redacted.sh": [_torrent("a" * 40), _torrent("b" * 40), _torrent("c" * 40)]}),
        FakeProwlarr(results=[]),  # no matches
    )
    daemon.run_once()
    assert len(daemon.prowlarr.searches) == 3
    assert len(daemon.state.hashes) == 3


def test_process_torrent_requires_download_url(monkeypatch, tmp_path):
    # A matched release without downloadUrl must error cleanly (the old code
    # sent the guid — the info-page URL — which Prowlarr rejects).
    release = {
        "guid": "https://orpheus.network/torrents.php?id=1&torrentid=2",
        "title": "Artist aaaa - Album (2024) [FLAC Lossless / WEB]",
        "size": 1000,
        "infoHash": "b" * 40,
        # no downloadUrl
    }
    daemon = _daemon(monkeypatch, tmp_path, FakeClient({}), FakeProwlarr(results=[release]))
    errors_before = daemon._stats["errors"]
    daemon.process_torrent(_torrent("a" * 40))
    assert daemon._stats["errors"] == errors_before + 1
    assert "a" * 40 not in daemon.state.hashes
