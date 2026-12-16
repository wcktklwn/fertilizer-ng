"""Configuration management for fertilizer-ng."""

import os
from typing import Optional

from pydantic import BaseModel, Field


class Config(BaseModel):
    """Application configuration from environment variables."""
    
    red_key: Optional[str] = Field(default=None, alias="RED_KEY")
    ops_key: Optional[str] = Field(default=None, alias="OPS_KEY")
    qbittorrent_url: str = Field(default="http://localhost:8080", alias="QBITTORRENT_URL")
    inject_torrents: bool = Field(default=False, alias="INJECT_TORRENTS")
    injection_link_directory: Optional[str] = Field(default=None, alias="INJECTION_LINK_DIRECTORY")
    link_type: Optional[str] = Field(default=None, alias="LINK_TYPE")

    class Config:
        env_prefix = ""
        case_sensitive = False


def load_config() -> Config:
    """Load configuration from environment variables."""
    return Config()