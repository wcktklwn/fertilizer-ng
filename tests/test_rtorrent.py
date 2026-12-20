"""Tests for the rTorrent client (hermetic: fake transport, no sockets)."""

import hashlib

import pytest

from fertilizer.rtorrent import (
    RtorrentClient,
    RtorrentError,
    bencode,
    encode_scgi_request,
    extract_scgi_body,
    torrent_files,
    torrent_info,
)

# Fixture .torrent files: real bencode output. The expected infohash is
# derived independently in the tests as sha1 of the raw info-dict bytes
# (the spec definition), not from our own bencode.
SINGLE_TORRENT = (
    b"d8:announce31:http://tracker.example/announce8:encoding5:UTF-8"
    b"4:infod6:lengthi12345e4:name20:My.Torrent.2024.FLAC12:piece lengthi262144e"
    b"6:pieces20:AAAAAAAAAAAAAAAAAAAAee"
)
MULTI_TORRENT = (
    b"d8:announce31:http://tracker.example/announce8:encoding5:UTF-8"
    b"4:infod5:filesld6:lengthi500e4:name7:f1.flac4:pathl3:subeee"
    b"4:name20:My.Torrent.2024.FLAC12:piece lengthi262144e"
    b"6:pieces20:AAAAAAAAAAAAAAAAAAAAee"
)


def _expected_infohash(raw: bytes) -> str:
    idx = raw.index(b"4:info") + len(b"4:info")
    return hashlib.sha1(raw[idx:-1]).hexdigest()


def test_torrent_info_single_file():
    infohash, name, is_multi = torrent_info(SINGLE_TORRENT)
    assert infohash == _expected_infohash(SINGLE_TORRENT)
    assert name == "My.Torrent.2024.FLAC"
    assert is_multi is False


def test_torrent_info_multi_file():
    infohash, name, is_multi = torrent_info(MULTI_TORRENT)
    assert infohash == _expected_infohash(MULTI_TORRENT)
    assert name == "My.Torrent.2024.FLAC"
    assert is_multi is True


def test_bencode_sorted_keys():
    obj = {b"c": {b"z": b"y"}, b"a": [b"x", 1], b"b": 2}
    assert bencode(obj) == b"d1:al1:xi1ee1:bi2e1:cd1:z1:yee"


def test_torrent_files_multi_and_single():
    is_multi, files = torrent_files(MULTI_TORRENT)
    assert is_multi is True
    # paths are relative to the torrent root (info name), not including it
    assert files == [("sub/f1.flac", 500)]

    is_multi, files = torrent_files(SINGLE_TORRENT)
    assert is_multi is False
    assert files == [("My.Torrent.2024.FLAC", 12345)]


def test_torrent_files_path_without_name():
    # Wild deviation seen on real OPS torrents: file entries carry "path"
    # (full path incl. filename) but no "name".
    info = {
        "name": "Album",
        "piece length": 32768,
        "pieces": b"\x00" * 20,
        "files": [{"length": 500, "path": ["sub", "f1.flac"]}],
    }
    raw = bencode({"announce": "http://tracker.example/announce", "info": info})
    is_multi, files = torrent_files(raw)
    assert is_multi is True
    assert files == [("sub/f1.flac", 500)]


class FakeTransport:
    """Records calls; returns canned responses keyed by method."""

    def __init__(self):
        self.calls: list[tuple[str, list]] = []
        self.download_list: list[str] = []
        self.multicall_results: list = []
        self.direct: dict[str, object] = {}

    def call(self, method: str, params: list):
        self.calls.append((method, params))
        if method == "download_list":
            return list(self.download_list)
        if method == "system.multicall":
            return list(self.multicall_results)
        return self.direct.get(method)


def _row(name, size, directory, is_multi, label, completed=None):
    # rTorrent's system.multicall wraps each return value in a one-element list.
    if completed is None:
        completed = size  # fully seeded by default
    return [[name], [str(size)], [directory], [is_multi], [label], [str(completed)]]


def test_torrents_by_category_filters_by_label():
    transport = FakeTransport()
    transport.download_list = ["A" * 40, "B" * 40, "C" * 40]
    transport.multicall_results = (
        _row("RED.Album", 100, "/data/torrents/music/RED.Album", "1", "redacted.sh")
        + _row("OPS.Album", 200, "/data/torrents/music", "0", "orpheus.network")
        + _row("Other.Thing", 300, "/data/other", "0", "some.label")
    )
    client = RtorrentClient("scgi://rtorrent:5000", transport=transport)
    result = client.torrents_by_category("redacted.sh")
    assert len(result) == 1
    row = result[0]
    assert row["hash"] == "a" * 40  # lowercased, like the qBittorrent client
    assert row["name"] == "RED.Album"
    assert row["size"] == 100
    # Multi-file torrents keep their root folder inside d.directory.
    assert row["save_path"] == "/data/torrents/music"
    assert row["category"] == "redacted.sh"
    assert row["progress"] == 1.0  # completed == size

    # Single-file: save_path is d.directory itself; matching is case-insensitive.
    result = client.torrents_by_category("ORPHEUS.NETWORK")
    assert len(result) == 1
    assert result[0]["save_path"] == "/data/torrents/music"


def test_torrents_by_category_unknown_label():
    transport = FakeTransport()
    transport.download_list = ["A" * 40]
    transport.multicall_results = _row("X", 1, "/data/x", "0", "some.label")
    client = RtorrentClient("scgi://rtorrent:5000", transport=transport)
    assert client.torrents_by_category("missing.label") == []


def test_torrents_by_category_reports_partial_progress():
    transport = FakeTransport()
    transport.download_list = ["A" * 40]
    transport.multicall_results = _row(
        "RED.Album", 200, "/data/torrents/music/RED.Album", "1", "redacted.sh", completed=50
    )
    client = RtorrentClient("scgi://rtorrent:5000", transport=transport)
    row = client.torrents_by_category("redacted.sh")[0]
    assert row["progress"] == 0.25


def test_infohashes_lowercased():
    transport = FakeTransport()
    transport.download_list = ["A" * 40, "B" * 40]
    client = RtorrentClient("scgi://rtorrent:5000", transport=transport)
    assert client.infohashes() == {"a" * 40, "b" * 40}


def test_has_torrent():
    transport = FakeTransport()
    transport.download_list = ["A" * 40]
    client = RtorrentClient("scgi://rtorrent:5000", transport=transport)
    assert client.has_torrent("a" * 40) is True
    assert client.has_torrent("A" * 40) is True  # case-insensitive
    assert client.has_torrent("b" * 40) is False


def test_add_torrent_default_recheck_flow():
    transport = FakeTransport()
    transport.download_list = [_expected_infohash(MULTI_TORRENT).upper()]
    transport.direct["d.hashing"] = "0"
    client = RtorrentClient("http://rutorrent/RPC2", transport=transport)
    client.add_torrent(MULTI_TORRENT, category="orpheus.network", save_path="/data/torrents/music")
    methods = [m for m, _ in transport.calls]
    assert methods == [
        "load.raw",
        "download_list",
        "d.pause",
        "d.check_hash",
        "d.hashing",
        "d.start",
        "d.resume",
    ]
    load_params = transport.calls[0][1]
    assert load_params[0] == ""
    assert load_params[1] == MULTI_TORRENT
    # Multi-file: directory_base is the torrent's root folder under the save path.
    assert 'd.directory_base.set="/data/torrents/music/My.Torrent.2024.FLAC"' in load_params
    assert 'd.custom1.set="orpheus.network"' in load_params


def test_add_torrent_single_file_directory_base():
    transport = FakeTransport()
    transport.download_list = [_expected_infohash(SINGLE_TORRENT).upper()]
    transport.direct["d.hashing"] = "0"
    client = RtorrentClient("http://rutorrent/RPC2", transport=transport)
    client.add_torrent(SINGLE_TORRENT, category="redacted.sh", save_path="/data/torrents")
    load_params = transport.calls[0][1]
    # Single-file: the save path is the file's directory itself.
    assert 'd.directory_base.set="/data/torrents"' in load_params


def test_add_torrent_skip_checking_starts_immediately():
    transport = FakeTransport()
    transport.download_list = [_expected_infohash(SINGLE_TORRENT).upper()]
    client = RtorrentClient("http://rutorrent/RPC2", transport=transport)
    client.add_torrent(
        SINGLE_TORRENT, category="redacted.sh", save_path="/data/t", skip_checking=True
    )
    methods = [m for m, _ in transport.calls]
    assert methods == ["load.raw_start", "download_list"]


def test_add_torrent_paused_stops_after_load():
    transport = FakeTransport()
    transport.download_list = [_expected_infohash(SINGLE_TORRENT).upper()]
    client = RtorrentClient("http://rutorrent/RPC2", transport=transport)
    client.add_torrent(SINGLE_TORRENT, category="redacted.sh", save_path="/data/t", paused=True)
    methods = [m for m, _ in transport.calls]
    assert methods == ["load.raw", "download_list", "d.pause"]


def test_add_torrent_missing_hash_raises(monkeypatch):
    transport = FakeTransport()  # download_list stays empty
    client = RtorrentClient("http://rutorrent/RPC2", transport=transport)
    monkeypatch.setattr("fertilizer.rtorrent.time.sleep", lambda _s: None)
    with pytest.raises(RtorrentError):
        client.add_torrent(SINGLE_TORRENT, category="redacted.sh", save_path="/data/t")


def test_encode_scgi_request():
    # Header block: CONTENT_LENGTH\0 3\0 SCGI\0 1\0  (24 bytes), then "24:" + , + body.
    assert encode_scgi_request(b"abc") == b"24:CONTENT_LENGTH\x003\x00SCGI\x001\x00,abc"


def test_extract_scgi_body():
    raw = b"HTTP/1.0 200 OK\r\nContent-Length: 5\r\n\r\nhello"
    assert extract_scgi_body(raw) == b"hello"


def test_extract_scgi_body_without_content_length():
    body = b'<?xml version="1.0"?><methodResponse><params></params></methodResponse>'
    raw = b"HTTP/1.0 200 OK\r\n\r\n" + body
    assert extract_scgi_body(raw) == body


def test_extract_scgi_body_truncated():
    raw = b"HTTP/1.0 200 OK\r\nContent-Length: 99\r\n\r\nhello"
    with pytest.raises(RtorrentError):
        extract_scgi_body(raw)


def test_extract_scgi_body_unterminated_response():
    raw = b'HTTP/1.0 200 OK\r\n\r\n<?xml version="1.0"?><methodResponse><params>'
    with pytest.raises(RtorrentError):
        extract_scgi_body(raw)


def test_rtorrent_url_validation():
    with pytest.raises(RtorrentError):
        RtorrentClient("scgi://rtorrent")  # needs a port
    with pytest.raises(RtorrentError):
        RtorrentClient("ftp://rtorrent")  # unsupported scheme
    with pytest.raises(RtorrentError):
        RtorrentClient("scgi://")  # no socket path
    # These build without connecting:
    RtorrentClient("scgi://rtorrent:5000")
    RtorrentClient("scgi:///var/run/rtorrent.sock")
    RtorrentClient("http://rutorrent:80/RPC2")
