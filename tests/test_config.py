"""Tests for fertilizer-ng."""

import pytest

from fertilizer import __version__
from fertilizer.config import Config, load_config


def test_version():
    """Test that version is accessible."""
    assert __version__ == "0.1.0"


def test_config_defaults():
    """Test configuration defaults."""
    config = Config()
    assert config.qbittorrent_url == "http://localhost:8080"
    assert config.inject_torrents is False


def test_load_config():
    """Test config loading from environment."""
    config = load_config()
    assert config is not None