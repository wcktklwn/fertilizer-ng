"""Tests for fertilizer-ng configuration."""

from fertilizer import __version__
from fertilizer.config import Config


def test_version():
    assert __version__ == "0.1.0"


def test_config_defaults(monkeypatch):
    # Clear any env vars that could leak in, and bypass the local .env file so
    # we assert the code's defaults rather than a developer's local config.
    for var in [
        "QBITTORRENT_URL",
        "LINK_TYPE",
        "MATCH_MODE",
        "RED_INDEX_ID",
        "OPS_INDEX_ID",
        "INJECT_TORRENTS",
        "SOURCE_CATEGORIES",
    ]:
        monkeypatch.delenv(var, raising=False)
    config = Config(_env_file=None)
    assert config.link_type == "hardlink"
    assert config.match_mode == "flexible"
    assert config.red_index_id == 4
    assert config.ops_index_id == 20
    assert config.source_category_list == ["redacted.sh", "orpheus.network"]
    assert config.inject_torrents is True
    assert config.web_enabled is True
    assert config.web_port == 8181


def test_config_from_env(monkeypatch):
    monkeypatch.setenv("QBITTORRENT_URL", "https://qb.example:8080")
    monkeypatch.setenv("LINK_TYPE", "symlink")
    monkeypatch.setenv("MATCH_MODE", "strict")
    monkeypatch.setenv("RED_INDEX_ID", "7")
    config = Config(_env_file=None)
    assert config.qbittorrent_url == "https://qb.example:8080"
    assert config.link_type == "symlink"
    assert config.match_mode == "strict"
    assert config.red_index_id == 7
