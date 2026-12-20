"""Daemon cycle-behavior tests (hermetic: fake clients, no network)."""

from typing import cast

from fertilizer.clients import TorrentClient
from fertilizer.config import Config
from fertilizer.daemon import FertilizerDaemon
from fertilizer.prowlarr import ProwlarrClient, ProwlarrIndexerError
from fertilizer.rtorrent import bencode


def _torrent_bytes(root: str = "Different Root (2024)", multi: bool = True) -> bytes:
    """Minimal valid .torrent bytes (multi-file by default) for tests."""
    info: dict = {"name": root, "piece length": 32768, "pieces": b"\x00" * 20}
    if multi:
        # Spec: file entries carry the filename as "name" (+ optional parent
        # "path" components); the path is relative to the torrent root.
        info["files"] = [{"name": "01. Track.flac", "length": 1000}]
    else:
        info["length"] = 1000
    return bencode({"announce": "http://tracker.example/announce", "info": info})


class FakeClient:
    def __init__(self, torrents_by_cat, hashes=None, loaded=None):
        self._torrents = torrents_by_cat
        self.added = []
        self._hashes = {h.lower() for h in (hashes or [])}
        # Hashes has_torrent() reports as loaded (the injection-time check).
        self._loaded = {h.lower() for h in (loaded or [])}

    @property
    def version(self) -> str:
        return "fake"

    def infohashes(self) -> set[str]:
        return set(self._hashes)

    def has_torrent(self, infohash) -> bool:
        return infohash.lower() in self._loaded

    def torrents_by_category(self, category):
        return list(self._torrents.get(category, []))

    def create_category(self, category):
        pass

    def add_torrent(self, torrent, category, save_path=None, skip_checking=False, paused=False):
        self.added.append((torrent, category, save_path))


class FakeProwlarr:
    def __init__(self, results=None, error=None, torrent_bytes=None):
        self.searches = []
        self.downloads = []
        self._results = results or []
        self._error = error
        self._torrent_bytes = torrent_bytes if torrent_bytes is not None else _torrent_bytes()

    def search(self, query, indexer_ids=None, **kwargs):
        self.searches.append(query)
        if self._error:
            raise self._error
        return list(self._results)

    def download_torrent(self, url):
        self.downloads.append(url)
        return self._torrent_bytes


def _torrent(
    infohash: str,
    category: str = "redacted.sh",
    name: str | None = None,
    save_path: str | None = None,
) -> dict:
    return {
        "hash": infohash,
        "name": name or f"Artist {infohash[:4]} - Album (2024) [FLAC]",
        "category": category,
        "size": 1000,
        "save_path": save_path or f"/data/torrents/music/Artist {infohash[:4]} - Album",
        "progress": 1.0,
    }


def _config(monkeypatch) -> Config:
    for var in [
        "CLIENT_TYPE",
        "RTORRENT_URL",
        "QBITTORRENT_URL",
        "SOURCE_CATEGORIES",
        "STATE_FILE",
        "MAX_TORREENTS_PER_CYCLE",
        "SEARCH_DELAY",
    ]:
        monkeypatch.delenv(var, raising=False)
    # No real sleeping in tests; the throttle test opts back in explicitly.
    monkeypatch.setenv("SEARCH_DELAY", "0")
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


def test_match_injects_via_proxy_download_url(monkeypatch, tmp_path):
    # End-to-end hermetic flow: match -> download via the proxy link as-is ->
    # link at <per-tracker folder>/<torrent content root> -> inject with the
    # per-tracker folder as save path -> mark. qBittorrent places content at
    # save_path/<content-root>, so those paths must line up (cross-seed's
    # flatLinking=false layout); the old code put links one level above where
    # qBittorrent looks, so every injection re-downloaded.
    link_calls = []
    monkeypatch.setattr(
        "fertilizer.daemon.create_links_for_torrent",
        lambda **kw: (link_calls.append(kw), (1, 0, 0))[1],
    )
    proxy = (
        "http://prowlarr:9696/api/v1/indexer/20/download"
        "?apikey=***&link=ENCRYPTED_LINK&file=Artist"
    )
    release = {
        "guid": "https://orpheus.network/torrents.php?id=1&torrentid=2",
        "downloadUrl": proxy,
        "title": "Artist aaaa - Album (2024) [FLAC Lossless / WEB]",
        "size": 1000,
        "infoHash": "b" * 40,
    }
    client = FakeClient({})
    prowlarr = FakeProwlarr(results=[release])
    daemon = _daemon(monkeypatch, tmp_path, client, prowlarr)
    daemon.process_torrent(_torrent("a" * 40))
    assert prowlarr.downloads == [proxy]
    assert len(link_calls) == 1
    # Source: this torrent's own content. save_path/<name> doesn't exist in
    # the fixture, so it falls back to the save path itself (rootless case).
    assert link_calls[0]["source_path"] == "/data/torrents/music/Artist aaaa - Album"
    # Links go one level below the injection save path, named after the
    # DOWNLOADED .torrent's content root — not the source torrent's name.
    assert (
        link_calls[0]["dest_path"] == "/data/torrents/music/orpheus.network/Different Root (2024)"
    )
    # Injection save path is the per-tracker folder itself.
    assert len(client.added) == 1
    assert client.added[0][2] == "/data/torrents/music/orpheus.network"
    assert "a" * 40 in daemon.state.hashes


def test_link_uses_only_the_torrents_own_content(monkeypatch, tmp_path):
    # The save path may be a shared category root: only this torrent's own
    # content (save_path/<name>) gets linked — and the hardlinks must land
    # where qBittorrent will look: <injection save path>/<content root>.
    save_root = tmp_path / "redacted.sh"
    own = save_root / "Artist aaaa - Album (2024) [FLAC]"
    other = save_root / "Some Other Album (2020)"
    own.mkdir(parents=True)
    other.mkdir(parents=True)
    (own / "01. Track.flac").write_bytes(b"track-data")
    (other / "01. Track.flac").write_bytes(b"other-data")

    release = {
        "guid": "https://orpheus.network/torrents.php?id=1&torrentid=2",
        "downloadUrl": "http://prowlarr:9696/api/v1/indexer/20/download?apikey=k",
        "title": "Artist aaaa - Album (2024) [FLAC Lossless / WEB]",
        "size": 1000,
        "infoHash": "b" * 40,
    }
    client = FakeClient({})
    daemon = _daemon(monkeypatch, tmp_path, client, FakeProwlarr(results=[release]))
    torrent = _torrent("a" * 40, name="Artist aaaa - Album (2024) [FLAC]", save_path=str(save_root))
    daemon.process_torrent(torrent)

    # Real hardlinks, own album only, at <base>/<content root from the .torrent>.
    linked = tmp_path / "orpheus.network" / "Different Root (2024)" / "01. Track.flac"
    assert linked.exists()
    assert linked.read_bytes() == b"track-data"
    assert linked.stat().st_nlink >= 2  # a real hardlink, not a copy
    assert not (tmp_path / "orpheus.network" / "Some Other Album (2020)").exists()
    # Injected with the per-tracker folder as save path.
    assert client.added[0][2] == str(tmp_path / "orpheus.network")


def test_skips_release_already_in_client(monkeypatch, tmp_path):
    # The matched release's infohash is already seeding in the client: don't
    # fetch its .torrent, don't inject — but still mark the source processed.
    release = {
        "guid": "https://orpheus.network/torrents.php?id=1&torrentid=2",
        "downloadUrl": "http://prowlarr:9696/api/v1/indexer/20/download?apikey=k",
        "title": "Artist aaaa - Album (2024) [FLAC Lossless / WEB]",
        "size": 1000,
        "infoHash": "b" * 40,
    }
    client = FakeClient({}, hashes={"b" * 40})
    prowlarr = FakeProwlarr(results=[release])
    daemon = _daemon(monkeypatch, tmp_path, client, prowlarr)
    daemon._client_hashes = client.infohashes()  # run_once normally refreshes this
    daemon.process_torrent(_torrent("a" * 40))
    assert prowlarr.searches == ["Artist aaaa - Album"]  # searched...
    assert prowlarr.downloads == []  # ...but never grabbed the .torrent
    assert client.added == []  # and never injected
    assert "a" * 40 in daemon.state.hashes  # marked done


def test_skips_incomplete_torrent(monkeypatch, tmp_path):
    # Not complete yet: don't search, don't mark — retry on a later cycle.
    prowlarr = FakeProwlarr(results=[])
    daemon = _daemon(monkeypatch, tmp_path, FakeClient({}), prowlarr)
    torrent = _torrent("a" * 40)
    torrent["progress"] = 0.5
    daemon.process_torrent(torrent)
    assert prowlarr.searches == []
    assert "a" * 40 not in daemon.state.hashes


def test_torrent_without_progress_field_is_processed(monkeypatch, tmp_path):
    # Clients that don't report progress: treat as complete (don't skip).
    prowlarr = FakeProwlarr(results=[])
    daemon = _daemon(monkeypatch, tmp_path, FakeClient({}), prowlarr)
    torrent = _torrent("a" * 40)
    del torrent["progress"]
    daemon.process_torrent(torrent)
    assert prowlarr.searches == ["Artist aaaa - Album"]
    assert "a" * 40 in daemon.state.hashes  # the no-match path marks it


def test_search_throttle_spaces_searches(monkeypatch, tmp_path):
    # SEARCH_DELAY=60: the first search fires immediately, the second waits
    # out the delay (trackers rate-limit aggressive search bursts).
    sleeps = []
    monkeypatch.setattr("fertilizer.daemon.time.sleep", sleeps.append)
    daemon = _daemon(
        monkeypatch,
        tmp_path,
        FakeClient({"redacted.sh": [_torrent("a" * 40), _torrent("b" * 40)]}),
        FakeProwlarr(results=[]),
    )
    daemon.config.search_delay = 60
    daemon.run_once()
    assert len(daemon.prowlarr.searches) == 2
    assert len(sleeps) == 1  # only the second search waited
    assert 55 <= sleeps[0] <= 60


def test_search_throttle_disabled_at_zero(monkeypatch, tmp_path):
    # SEARCH_DELAY=0 disables throttling entirely (no sleeps).
    sleeps = []
    monkeypatch.setattr("fertilizer.daemon.time.sleep", sleeps.append)
    daemon = _daemon(
        monkeypatch,
        tmp_path,
        FakeClient({"redacted.sh": [_torrent("a" * 40), _torrent("b" * 40)]}),
        FakeProwlarr(results=[]),
    )
    daemon.run_once()  # _config sets SEARCH_DELAY=0
    assert len(daemon.prowlarr.searches) == 2
    assert sleeps == []


def test_skips_injection_when_already_loaded_at_injection_time(monkeypatch, tmp_path):
    # The cycle snapshot can be stale: the release got loaded into the client
    # after the snapshot (mid-cycle race). The injection-time check must catch
    # it — never double-load — and still mark the source processed.
    release = {
        "guid": "https://orpheus.network/torrents.php?id=1&torrentid=2",
        "downloadUrl": "http://prowlarr:9696/api/v1/indexer/20/download?apikey=k",
        "title": "Artist aaaa - Album (2024) [FLAC Lossless / WEB]",
        "size": 1000,
        "infoHash": "b" * 40,
    }
    # Snapshot empty (match-time check passes), but loaded by injection time.
    client = FakeClient({}, loaded={"b" * 40})
    daemon = _daemon(monkeypatch, tmp_path, client, FakeProwlarr(results=[release]))
    save_root = tmp_path / "redacted.sh"
    own = save_root / "Artist aaaa - Album (2024) [FLAC]"
    own.mkdir(parents=True)
    (own / "01. Track.flac").write_bytes(b"track-data")
    torrent = _torrent("a" * 40, name="Artist aaaa - Album (2024) [FLAC]", save_path=str(save_root))
    daemon.process_torrent(torrent)
    assert client.added == []  # never injected
    assert "a" * 40 in daemon.state.hashes  # marked done
