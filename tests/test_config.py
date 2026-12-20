"""Tests for fertilizer-ng configuration."""

import pytest
from pydantic import ValidationError

from fertilizer import __version__
from fertilizer.config import Config


def test_version():
    assert __version__ == "0.1.0"


def test_config_defaults(monkeypatch):
    # Clear any env vars that could leak in, and bypass the local .env file so
    # we assert the code's defaults rather than a developer's local config.
    for var in [
        "PROWLARR_URL",
        "CLIENT_TYPE",
        "RTORRENT_URL",
        "QBITTORRENT_URL",
        "LINK_TYPE",
        "MATCH_MODE",
        "INJECT_TORRENTS",
        "SOURCE_CATEGORIES",
        "SEARCH_DELAY",
    ]:
        monkeypatch.delenv(var, raising=False)
    # Indexer ids are required (no defaults), so supply them here.
    monkeypatch.setenv("RED_INDEX_ID", "1")
    monkeypatch.setenv("OPS_INDEX_ID", "2")
    config = Config(_env_file=None)
    assert config.prowlarr_url == "http://prowlarr:9696"
    assert config.client_type == "qbittorrent"
    assert config.link_type == "hardlink"
    assert config.match_mode == "flexible"
    assert config.source_category_list == ["redacted.sh", "orpheus.network"]
    assert config.inject_torrents is True
    assert config.web_enabled is True
    assert config.web_port == 9713
    assert config.search_delay == 60


def test_index_ids_required(monkeypatch):
    # RED/OPS indexer ids vary per installation; refuse to guess them.
    for var in ["RED_INDEX_ID", "OPS_INDEX_ID"]:
        monkeypatch.delenv(var, raising=False)
    with pytest.raises(ValidationError):
        Config(_env_file=None)


def test_config_from_env(monkeypatch):
    monkeypatch.setenv("QBITTORRENT_URL", "https://qb.example:8080")
    monkeypatch.setenv("LINK_TYPE", "symlink")
    monkeypatch.setenv("MATCH_MODE", "strict")
    monkeypatch.setenv("SEARCH_DELAY", "5")
    monkeypatch.setenv("RED_INDEX_ID", "7")
    monkeypatch.setenv("OPS_INDEX_ID", "12")
    config = Config(_env_file=None)
    assert config.qbittorrent_url == "https://qb.example:8080"
    assert config.link_type == "symlink"
    assert config.match_mode == "strict"
    assert config.search_delay == 5
    assert config.red_index_id == 7
    assert config.ops_index_id == 12


def test_rtorrent_requires_url(monkeypatch):
    monkeypatch.setenv("CLIENT_TYPE", "rtorrent")
    monkeypatch.delenv("RTORRENT_URL", raising=False)
    monkeypatch.setenv("RED_INDEX_ID", "1")
    monkeypatch.setenv("OPS_INDEX_ID", "2")
    with pytest.raises(ValidationError):
        Config(_env_file=None)


def test_rtorrent_from_env(monkeypatch):
    monkeypatch.setenv("CLIENT_TYPE", "rtorrent")
    monkeypatch.setenv("RTORRENT_URL", "http://rutorrent:80/RPC2")
    monkeypatch.setenv("RED_INDEX_ID", "1")
    monkeypatch.setenv("OPS_INDEX_ID", "2")
    config = Config(_env_file=None)
    assert config.client_type == "rtorrent"
    assert config.rtorrent_url == "http://rutorrent:80/RPC2"
