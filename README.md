# Fertilizer-ng

![fertilizer-ng](assets/logo.svg)

Cross-seeding for RED (redacted.sh) ↔ OPS (orpheus.network): fertilizer-ng watches
your qBittorrent downloads, searches Prowlarr for the same release on the other
tracker, and injects the matched torrent — hardlinking or symlinking the data so
both seeds run off a single copy.

## Features

- **RED ↔ OPS matching** via Prowlarr, with `strict` / `flexible` / `partial`
  match modes and a fuzzy size tolerance
- **qBittorrent or rTorrent/ruTorrent**: monitors your download client's source
  categories/labels, injects matched torrents automatically, and mirrors the
  data with hardlinks or symlinks
- **Web UI**: live stats, recent matches, and logs at `http://<host>:9713`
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
  -e STATE_FILE=/config/fertilizer-state.json \
  -p 9713:9713 \
  -v /data/torrents:/data \
  -v /data/appdata/fertilizer-ng:/config \
  ghcr.io/wcktklwn/fertilizer-ng:latest
```

Images are published to `ghcr.io/wcktklwn/fertilizer-ng` as `latest` and
`sha-<short>` for every build on `main` (semver tags on releases), built for
**linux/amd64** and **linux/arm64**.

### Unraid

The repo ships an Unraid template: [`fertilizer-ng.xml`](fertilizer-ng.xml).

1. Download `fertilizer-ng.xml` from this repo (the GitHub UI — there's no
   public raw URL since the repo is private).
2. Copy it to the server's user template directory:
   `/boot/config/plugins/dockerMan/templates-user/`
   (e.g. via the Unraid web terminal or a tool container with `/boot` access).
   The template also references a local icon, so copy
   [`assets/logo.png`](assets/logo.png) to the same directory as
   `fertilizer-ng.png` — Unraid renders PNG icons from local paths (the repo
   is private, so a public raw URL isn't an option).
3. **Docker tab → Add Container → Template: fertilizer-ng**, fill in the form.

Two things to watch:

- Set **Network Type** to the custom Docker network you share with
  qBittorrent/Prowlarr so their container names resolve — or point
  `QBITTORRENT_URL`/`PROWLARR_URL` at IP-based addresses.
- The torrent share must be mounted at the same path qBittorrent reports; the
  template assumes `/mnt/user/data/torrents` → `/data`.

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
| `CLIENT_TYPE` | `qbittorrent` | `qbittorrent` or `rtorrent` — which client to monitor and inject into |
| `RTORRENT_URL` | — | rTorrent endpoint (**required** when `CLIENT_TYPE=rtorrent`): `http(s)://host/RPC2`, `scgi://host:port`, or `scgi:///path/to/socket` |
| `RTORRENT_USERNAME` | — | Basic-auth user for the HTTP RPC endpoint (if required) |
| `RTORRENT_PASSWORD` | — | Basic-auth password for the HTTP RPC endpoint (if required) |
| `SOURCE_CATEGORIES` | `redacted.sh,orpheus.network` | qBittorrent categories / ruTorrent labels to monitor |
| `INJECT_TORRENTS` | `true` | Inject matched torrents into the download client |
| `LINK_TYPE` | `hardlink` | `hardlink`, `symlink`, or `none` |
| `STATE_FILE` | `fertilizer-state.json` (image default: `/config/fertilizer-state.json`) | Where processed-infohash state is stored; point at a persisted mount in containers |
| `MATCH_MODE` | `flexible` | `strict`, `flexible`, or `partial` |
| `FUZZY_SIZE_THRESHOLD` | `0.05` | Fuzzy size tolerance as a fraction (0.05 = 5%) |
| `POLL_INTERVAL` | `300` | Seconds between polling cycles |
| `SEARCH_DELAY` | `60` | Minimum seconds between Prowlarr searches (protects against tracker rate limits) |
| `DRY_RUN` | `false` | Log matches without injecting or linking |
| `MAX_TORREENTS_PER_CYCLE` | `0` | Cap torrents processed per cycle (0 = unlimited) |
| `WEB_ENABLED` | `true` | Enable the web UI |
| `WEB_HOST` | `0.0.0.0` | Web UI bind address |
| `WEB_PORT` | `9713` | Web UI port |
| `PUID` | `99` | User ID the process runs as (Unraid: `nobody`) |
| `PGID` | `100` | Group ID (Unraid: `users`) |
| `UMASK` | `002` | Umask for files/dirs the container creates |

> **Note on paths:** qBittorrent save paths are used verbatim, so the container
> must see your data at the exact paths qBittorrent reports — mount the NAS data
> directory 1:1 (e.g. `/data/torrents:/data`). Hardlinks require source
> and destination on the same filesystem; use `LINK_TYPE=symlink` across
> filesystems.

> **Container identity:** the image's entrypoint drops privileges to
> `PUID:PGID` (defaults 99:100, umask 002 — the Unraid convention) and chowns
> `/config` to match. `docker run -u <uid>:<gid>` works too; PUID/PGID are
> then reported but not enforced.

## rTorrent / ruTorrent

Set `CLIENT_TYPE=rtorrent` and point `RTORRENT_URL` at rTorrent's RPC:

- `http://rutorrent:80/RPC2` — XML-RPC through ruTorrent's Apache endpoint
  (basic auth via `RTORRENT_USERNAME`/`RTORRENT_PASSWORD` if configured)
- `scgi://rutorrent:5000` — direct SCGI (`network.scgi.open_port`)
- `scgi:///var/run/rtorrent.sock` — direct SCGI unix socket (`network.scgi.open_local`)

ruTorrent has no categories — labels (the `d.custom1` field) play that role:
`SOURCE_CATEGORIES` is matched against label values, injected torrents get the
destination tracker's label, and after injection fertilizer-ng rechecks the
linked data (`d.pause` + `d.check_hash`) before starting the seed. Paths work
like qBittorrent: mount your data at the exact paths rTorrent reports.

## CLI

```bash
fertilizer run      # daemon: poll forever (container default)
fertilizer once     # single polling cycle
fertilizer check    # connectivity check (torrent client + Prowlarr)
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