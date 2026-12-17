# Fertilizer-ng

Cross-seeding for RED (redacted.sh) ↔ OPS (orpheus.network): fertilizer-ng watches
your qBittorrent downloads, searches Prowlarr for the same release on the other
tracker, and injects the matched torrent — hardlinking or symlinking the data so
both seeds run off a single copy.

## Features

- **RED ↔ OPS matching** via Prowlarr, with `strict` / `flexible` / `partial`
  match modes and a fuzzy size tolerance
- **qBittorrent integration**: monitors your source categories, injects matched
  torrents automatically, and mirrors the data with hardlinks or symlinks
- **Web UI**: live stats, recent matches, and logs at `http://<host>:8181`
- **Dry-run mode**: report what would be cross-seeded without touching anything
- **Multi-arch Docker image**: `linux/amd64` and `linux/arm64` on GHCR

## Quick start

### Docker Compose (recommended)

Keep `docker-compose.yml` next to a `.env` file with your settings (see
[Configuration](#configuration)), then:

```bash
docker compose up -d
```

Example `.env`:

```bash
PROWLARR_URL=http://prowlarr:9696
PROWLARR_API_KEY=***
RED_INDEX_ID=<your-red-indexer-id>
OPS_INDEX_ID=<your-ops-indexer-id>
QBITTORRENT_URL=http://qbittorrent:8080
LINK_TYPE=hardlink
```

### Plain Docker

```bash
docker pull ghcr.io/wcktklwn/fertilizer-ng:latest
docker run -d \
  --name fertilizer-ng \
  --env-file .env \
  -e STATE_FILE=/data/fertilizer/fertilizer-state.json \
  -p 8181:8181 \
  -v /data/torrents:/data/torrents \
  -v /data/fertilizer:/data/fertilizer \
  ghcr.io/wcktklwn/fertilizer-ng:latest
```

Images are published to `ghcr.io/wcktklwn/fertilizer-ng` as `latest` and
`sha-<short>` for every build on `main` (semver tags on releases), built for
**linux/amd64** and **linux/arm64**.

### From source

```bash
git clone https://github.com/wcktklwn/fertilizer-ng.git
cd fertilizer-ng
pip install -e ".[dev]"
```

## Configuration

Everything is configured through environment variables (a `.env` file in the
working directory works too), so secrets never need to be baked into the image.

| Variable | Default | Description |
| --- | --- | --- |
| `PROWLARR_URL` | `http://prowlarr:9696` | Prowlarr base URL |
| `PROWLARR_API_KEY` | — | Prowlarr API key (**required**) |
| `RED_INDEX_ID` | — | Prowlarr indexer id for RED (**required** — varies per installation) |
| `OPS_INDEX_ID` | — | Prowlarr indexer id for OPS (**required** — varies per installation) |
| `QBITTORRENT_URL` | `http://qbittorrent:8080` | qBittorrent WebUI URL |
| `QBITTORRENT_USERNAME` | — | qBittorrent username (optional when WebUI auth is off) |
| `QBITTORRENT_PASSWORD` | — | qBittorrent password |
| `SOURCE_CATEGORIES` | `redacted.sh,orpheus.network` | qBittorrent categories to monitor |
| `INJECT_TORRENTS` | `true` | Inject matched torrents into qBittorrent |
| `LINK_TYPE` | `hardlink` | `hardlink`, `symlink`, or `none` |
| `STATE_FILE` | `fertilizer-state.json` | Where processed-infohash state is stored; point at a persisted mount in containers |
| `MATCH_MODE` | `flexible` | `strict`, `flexible`, or `partial` |
| `FUZZY_SIZE_THRESHOLD` | `0.05` | Fuzzy size tolerance as a fraction (0.05 = 5%) |
| `POLL_INTERVAL` | `300` | Seconds between qBittorrent polling cycles |
| `DRY_RUN` | `false` | Log matches without injecting or linking |
| `MAX_TORREENTS_PER_CYCLE` | `0` | Cap torrents processed per cycle (0 = unlimited) |
| `WEB_ENABLED` | `true` | Enable the web UI |
| `WEB_HOST` | `0.0.0.0` | Web UI bind address |
| `WEB_PORT` | `8181` | Web UI port |

> **Note on paths:** qBittorrent save paths are used verbatim, so the container
> must see your data at the exact paths qBittorrent reports — mount the NAS data
> directory 1:1 (e.g. `/data/torrents:/data/torrents`). Hardlinks require source
> and destination on the same filesystem; use `LINK_TYPE=symlink` across
> filesystems.

## CLI

```bash
fertilizer run      # daemon: poll forever (container default)
fertilizer once     # single polling cycle
fertilizer check    # connectivity check (qBittorrent + Prowlarr)
fertilizer --version
```

## Development

```bash
# Install dev dependencies
pip install -e ".[dev]"

# Run tests
pytest

# Lint / format
ruff check src tests
black --check src tests
```

## License

MIT License