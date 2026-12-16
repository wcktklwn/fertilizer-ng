# Fertilizer-ng

Cross-seeding tool for RED (redacted.sh) ↔ OPS (orpheus.network) torrent trackers.

## Overview

Fertilizer-ng is a lightweight, self-hosted alternative to cross-seed that automatically finds and injects matching torrents between RED and OPS trackers. It's designed to run as a Docker container on a NAS.

## Features

- **Dual-tracker support**: Works with both RED and OPS
- **qBittorrent integration**: Automatically injects matched torrents
- **Docker-ready**: Lightweight container for NAS deployment
- **Configurable**: Environment-based configuration

## Installation

### From Docker (recommended)

```bash
docker pull ghcr.io/wcktklwn/fertilizer-ng:latest
```

### From source

```bash
git clone https://github.com/wcktklwn/fertilizer-ng.git
cd fertilizer-ng
pip install -e ".[dev]"
```

## Configuration

Set environment variables:

- `RED_KEY`: Your RED tracker passkey
- `OPS_KEY`: Your OPS tracker passkey
- `QBITTORRENT_URL`: qBittorrent WebUI URL (e.g., http://qbittorrent:8080)
- `INJECT_TORRENTS`: Enable/disable torrent injection (true/false)
- `INJECTION_LINK_DIRECTORY`: Directory for injected torrents
- `LINK_TYPE`: Link type for cross-seeding

## Usage

```bash
# CLI usage
fertilizer --help

# Docker usage
docker run -d \
  --name fertilizer-ng \
  -e RED_KEY=your_red_key \
  -e OPS_KEY=your_ops_key \
  -e QBITTORRENT_URL=http://qbittorrent:8080 \
  -v /path/to/torrents:/data/torrents \
  ghcr.io/wcktklwn/fertilizer-ng:latest
```

## Development

```bash
# Install dev dependencies
pip install -e ".[dev]"

# Run tests
pytest

# Format code
black src/ tests/
ruff check src/ tests/ --fix
```

## License

MIT License - see LICENSE file for details