"""Configuration management for fertilizer-ng.

All configuration is read from environment variables (and an optional
``.env`` file), so secrets like tracker keys are never committed. This mirrors
the container deployment where everything is wired through env vars.
"""

from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    """Application configuration, populated from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Prowlarr (the intermediary to the trackers) ---
    prowlarr_url: str = Field(default="http://prowlarr:9696", alias="PROWLARR_URL")
    prowlarr_api_key: str | None = Field(default=None, alias="PROWLARR_API_KEY")

    # Indexer ids in Prowlarr for each tracker. These vary between
    # installations, so there are no defaults — set them explicitly.
    red_index_id: int = Field(alias="RED_INDEX_ID")
    ops_index_id: int = Field(alias="OPS_INDEX_ID")

    # --- qBittorrent ---
    qbittorrent_url: str = Field(default="http://qbittorrent:8080", alias="QBITTORRENT_URL")
    # Auth is optional: the test box runs with the WebUI login disabled.
    qbittorrent_username: str | None = Field(default=None, alias="QBITTORRENT_USERNAME")
    qbittorrent_password: str | None = Field(default=None, alias="QBITTORRENT_PASSWORD")

    # --- Torrent client ---
    # CLIENT_TYPE selects the download client the daemon monitors + injects into.
    client_type: Literal["qbittorrent", "rtorrent"] = Field(
        default="qbittorrent", alias="CLIENT_TYPE"
    )
    # rTorrent endpoint: http(s)://host/RPC2 (ruTorrent's Apache XML-RPC),
    # scgi://host:port (network.scgi.open_port) or scgi:///path/to/socket
    # (network.scgi.open_local). Required when CLIENT_TYPE=rtorrent.
    rtorrent_url: str | None = Field(default=None, alias="RTORRENT_URL")
    rtorrent_username: str | None = Field(default=None, alias="RTORRENT_USERNAME")
    rtorrent_password: str | None = Field(default=None, alias="RTORRENT_PASSWORD")

    # --- Source categories/labels to monitor for new torrents ---
    # Redacted and Orpheus torrents live in these categories.
    source_categories: str = Field(
        default="redacted.sh,orpheus.network",
        alias="SOURCE_CATEGORIES",
    )

    # --- Behaviour ---
    inject_torrents: bool = Field(default=True, alias="INJECT_TORRENTS")
    # symlink | hardlink | none
    link_type: Literal["symlink", "hardlink", "none"] = Field(default="hardlink", alias="LINK_TYPE")
    # Where the daemon stores fertilizer-state.json (processed-infohash memory).
    # In containers, point this at a persisted mount.
    state_file: str = Field(default="fertilizer-state.json", alias="STATE_FILE")
    # cross-seed style match modes: strict | flexible | partial
    match_mode: Literal["strict", "flexible", "partial"] = Field(
        default="flexible", alias="MATCH_MODE"
    )
    # Fuzzy size tolerance as a fraction (e.g. 0.05 == 5%).
    fuzzy_size_threshold: float = Field(default=0.05, alias="FUZZY_SIZE_THRESHOLD")
    # Seconds between qBittorrent polling cycles.
    poll_interval: int = Field(default=300, alias="POLL_INTERVAL")
    search_delay: int = Field(default=60, alias="SEARCH_DELAY")
    # One-shot run instead of a long-running daemon.
    dry_run: bool = Field(default=False, alias="DRY_RUN")
    # Cap torrents processed per cycle (0 = unlimited). Useful for testing.
    max_torrents_per_cycle: int = Field(default=0, alias="MAX_TORREENTS_PER_CYCLE")

    # --- Web UI ---
    web_enabled: bool = Field(default=True, alias="WEB_ENABLED")
    web_host: str = Field(default="0.0.0.0", alias="WEB_HOST")
    web_port: int = Field(default=9713, alias="WEB_PORT")

    # Convenience: list of source categories as a list.
    @property
    def source_category_list(self) -> list[str]:
        return [c.strip() for c in self.source_categories.split(",") if c.strip()]

    @model_validator(mode="after")
    def _rtorrent_requires_url(self) -> "Config":
        if self.client_type == "rtorrent" and not self.rtorrent_url:
            raise ValueError("RTORRENT_URL is required when CLIENT_TYPE=rtorrent")
        return self


def load_config() -> Config:
    """Load configuration from environment variables (and .env if present)."""
    return Config()
