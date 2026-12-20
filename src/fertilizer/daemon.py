"""fertilizer-ng daemon.

Monitors your download client (qBittorrent or rTorrent/ruTorrent) for new
torrents in the configured source categories (redacted.sh, orpheus.network),
searches Prowlarr for the same release on the *other* tracker, and injects +
links it so cross-seeding happens automatically.

Flow per new torrent:
1. Detect a torrent in a monitored category that hasn't been processed.
2. Determine source tracker (RED or OPS) from the torrent's category.
3. Search Prowlarr on the *destination* indexer for the release name.
4. Match the best cross-tracker release (size + fuzzy title).
5. Download the .torrent from Prowlarr (kept in memory — never staged on disk).
6. Create the link tree (symlink/hardlink/none) at the destination save path.
7. Add the torrent to the client with the destination category/label + save path.
8. Recheck so the client validates the linked data.

State (which torrents were already processed) is kept in a small JSON file so
restarts don't reprocess everything.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

from .clients import create_torrent_client
from .config import Config
from .linking import create_links_for_torrent
from .matching import MatchResult, match_release, search_query
from .prowlarr import ProwlarrClient, ProwlarrError, ProwlarrIndexerError
from .rtorrent import torrent_info
from .status import STATUS

log = logging.getLogger(__name__)


@dataclass
class ProcessedState:
    """Tracks which torrents have already been handled."""

    hashes: dict[str, float] = field(default_factory=dict)  # infohash -> timestamp

    @classmethod
    def load(cls, path: Path) -> ProcessedState:
        if path.exists():
            try:
                data = json.loads(path.read_text())
                return cls(hashes=data.get("hashes", {}))
            except (json.JSONDecodeError, OSError) as e:
                log.warning("could not load state %s: %s", path, e)
        return cls()

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"hashes": self.hashes}, indent=2))

    def mark(self, infohash: str) -> None:
        self.hashes[infohash.lower()] = time.time()

    def is_processed(self, infohash: str) -> bool:
        return infohash.lower() in self.hashes


class FertilizerDaemon:
    """The cross-seeding daemon."""

    def __init__(self, config: Config, state_path: Path | None = None):
        self.config = config
        self.client = create_torrent_client(config)
        self.prowlarr = ProwlarrClient(
            base_url=config.prowlarr_url,
            api_key=config.prowlarr_api_key,
        )
        self.state = ProcessedState.load(state_path or Path("state.json"))
        # Infohashes present in the client, refreshed each cycle (run_once) so
        # matched releases that are already seeding can be skipped.
        self._client_hashes: set[str] = set()
        # Monotonic timestamp of the last Prowlarr search (search throttling).
        self._last_search_at: float | None = None
        # Share the daemon's counters with the web UI's status object.
        self._stats = STATUS.stats

    # --- tracker <-> category mapping ---
    def _tracker_for_category(self, category: str) -> str | None:
        """Map a client category/label to a tracker name."""
        cat = category.lower()
        if "redacted" in cat or cat == "red":
            return "RED"
        if "orpheus" in cat or cat == "ops" or cat == "orp":
            return "OPS"
        return None

    def _destination_indexer_id(self, source_tracker: str) -> int:
        """Prowlarr indexer id for the *other* tracker."""
        if source_tracker == "RED":
            return self.config.ops_index_id
        return self.config.red_index_id

    def _destination_category(self, source_category: str) -> str:
        """Destination category/label for the *other* tracker.

        Derived from the monitored source categories so it matches the actual
        category names in use (e.g. 'Orpheus' vs 'orpheus.network').
        """
        cats = self.config.source_category_list
        others = [c for c in cats if c.lower() != source_category.lower()]
        if others:
            return others[0]
        # Fallback when only one source category is configured.
        if "redacted" in source_category.lower():
            return "Orpheus"
        return "Redacted"

    def _throttle_search(self) -> None:
        """Wait so consecutive Prowlarr searches stay >= search_delay apart.

        Trackers rate-limit aggressively (OPS answers with balance-based
        429s), so a burst of matches must not fire back-to-back searches.
        The timestamp survives across cycles, so even back-to-back polling
        cycles stay covered. search_delay <= 0 disables throttling.
        """
        delay = self.config.search_delay
        if delay <= 0:
            return
        now = time.monotonic()
        if self._last_search_at is not None:
            wait = delay - (now - self._last_search_at)
            if wait > 0:
                log.debug("throttling: waiting %.0fs before the next Prowlarr search", wait)
                time.sleep(wait)
        self._last_search_at = time.monotonic()

    # --- core per-torrent processing ---
    def process_torrent(self, torrent: dict) -> None:
        """Process a single torrent dict from the download client."""
        infohash = torrent.get("hash", "")
        name = torrent.get("name", "")
        category = torrent.get("category", "")
        size = int(torrent.get("size") or 0)
        save_path = torrent.get("save_path", "")

        self._stats["checked"] += 1

        tracker = self._tracker_for_category(category)
        if tracker is None:
            log.debug("skipping torrent %s (category %r not monitored)", name, category)
            return

        if self.state.is_processed(infohash):
            log.debug("already processed: %s", name)
            return

        # Only cross-seed torrents that are already complete: linking partial
        # data would make the injected torrent download the missing pieces
        # (ratio burn). A missing progress field (client didn't report one)
        # is treated as complete.
        progress = torrent.get("progress")
        if progress is not None and float(progress) < 1.0:
            log.info("skipping %s (not complete yet: %.1f%%)", name, float(progress) * 100)
            return

        log.info("processing %s (tracker=%s size=%d)", name, tracker, size)
        dest_tracker = "OPS" if tracker == "RED" else "RED"
        dest_category = self._destination_category(category)

        try:
            # 1. Search Prowlarr on the destination indexer (throttled:
            #    search_delay seconds between searches so we don't hammer
            #    the indexers into rate-limiting us).
            self._throttle_search()
            releases = self.prowlarr.search(
                query=search_query(name),
                indexer_ids=[self._destination_indexer_id(tracker)],
            )
            if not releases:
                log.info("no Prowlarr results for %s", name)
                self._stats["no_match"] += 1
                STATUS.add_event(name, tracker, category, "no_results", dest_tracker=dest_tracker)
                self.state.mark(infohash)
                self.state.save(self._state_path())
                return

            # 2. Match.
            result: MatchResult = match_release(
                source_name=name,
                source_size=size,
                releases=releases,
                mode=self.config.match_mode,
                fuzzy_size_threshold=self.config.fuzzy_size_threshold,
                source_infohash=infohash,
            )
            if not result.matched:
                log.info("no match for %s: %s", name, result.reason)
                self._stats["no_match"] += 1
                STATUS.add_event(
                    name,
                    tracker,
                    category,
                    "no_match",
                    dest_tracker=dest_tracker,
                    detail=result.reason,
                )
                self.state.mark(infohash)
                self.state.save(self._state_path())
                return

            self._stats["matched"] += 1
            rel = result.release
            if rel is None:  # defensive; match_release guarantees this is set
                log.warning("matched but release is None for %s", name)
                self.state.mark(infohash)
                self.state.save(self._state_path())
                return
            matched_title = rel.get("title")
            log.info(
                "matched %s -> %s (score=%.2f, %s)",
                name,
                matched_title,
                result.score,
                result.reason,
            )

            # Already seeding this release? Its infohash is already in the
            # client, so fetching the .torrent and injecting again would be a
            # duplicate — and a pointless tracker grab. This also makes
            # processing idempotent after a state-file loss.
            release_hash = (rel.get("infoHash") or "").lower()
            if release_hash and release_hash in self._client_hashes:
                log.info("release for %s already in client (seeding); skipping", name)
                STATUS.add_event(
                    name,
                    tracker,
                    category,
                    "already_present",
                    matched_title=matched_title,
                    dest_tracker=dest_tracker,
                    dest_category=dest_category,
                    score=result.score,
                    detail=result.reason,
                )
                self.state.mark(infohash)
                self.state.save(self._state_path())
                return

            # Dry-run: report the match but don't download, link, or inject.
            if self.config.dry_run:
                log.info("[dry-run] would cross-seed %s as %s", name, matched_title)
                STATUS.add_event(
                    name,
                    tracker,
                    category,
                    "dry_run",
                    matched_title=matched_title,
                    dest_tracker=dest_tracker,
                    dest_category=dest_category,
                    score=result.score,
                    detail="[dry-run] " + result.reason,
                )
                self.state.mark(infohash)
                self.state.save(self._state_path())
                return

            # 3. Download the .torrent from Prowlarr. The bytes stay in memory —
            #    nothing is staged on disk; they go straight to qBittorrent.
            #    The search result's downloadUrl is Prowlarr's proxy link
            #    (apikey + encrypted link + file) — GET it as-is; it cannot be
            #    re-assembled from parts.
            download_url = rel.get("downloadUrl")
            if not download_url:
                raise ProwlarrError(f"search result has no downloadUrl (guid={rel.get('guid')!r})")
            torrent_bytes = self.prowlarr.download_torrent(download_url)

            # 4. Link the data (symlink/hardlink/none). qBittorrent places a
            #    torrent's content at save_path/<content-root>, so the link
            #    tree goes one level below the injection save path — the
            #    per-tracker folder's <content-root> subfolder (cross-seed's
            #    flatLinking=false layout: linkDir/<tracker>/<torrent-root>).
            #    Inside it, the tree follows the NEW torrent's own file list
            #    (trackers rename files between releases), mapping each file
            #    back to the source data.
            _, new_root, _ = torrent_info(torrent_bytes)
            dest_save_path = self._destination_save_path(save_path, dest_category)
            if self.config.link_type != "none" and save_path:
                # Link this torrent's own content — its save path may be a
                # shared category root holding every torrent's data.
                source_content = Path(save_path) / name
                if not source_content.exists():
                    # Rootless torrent: files sit directly in the save path.
                    source_content = Path(save_path)
                files, dirs, errs = create_links_for_torrent(
                    torrent_bytes=torrent_bytes,
                    source_path=str(source_content),
                    dest_path=str(Path(dest_save_path) / new_root),
                    link_type=self.config.link_type,
                )
                log.info("linked %d files (%d dirs, %d errors)", files, dirs, errs)

            # 5. Inject into the torrent client — never double-load: verify
            #    the release isn't already loaded (fresh lookup; the cycle
            #    snapshot can be stale by now).
            injected = False
            if self.config.inject_torrents:
                release_hash = (rel.get("infoHash") or "").lower()
                if release_hash and self.client.has_torrent(release_hash):
                    log.info("release for %s already loaded in client; skipping injection", name)
                    STATUS.add_event(
                        name,
                        tracker,
                        category,
                        "already_present",
                        matched_title=matched_title,
                        dest_tracker=dest_tracker,
                        dest_category=dest_category,
                        score=result.score,
                        detail="already loaded in client at injection time",
                    )
                    self.state.mark(infohash)
                    self.state.save(self._state_path())
                    return
                self.client.create_category(dest_category)
                self.client.add_torrent(
                    torrent=torrent_bytes,
                    category=dest_category,
                    save_path=dest_save_path,
                    skip_checking=False,
                )
                self._stats["injected"] += 1
                injected = True
                log.info("injected %s into category %s", name, dest_category)

            STATUS.add_event(
                name,
                tracker,
                category,
                "injected" if injected else "matched",
                matched_title=matched_title,
                dest_tracker=dest_tracker,
                dest_category=dest_category,
                score=result.score,
                detail=result.reason,
            )

            # 6. Mark processed.
            self.state.mark(infohash)
            self.state.save(self._state_path())

        except ProwlarrIndexerError:
            # Cycle-level condition (indexer rate-limited/blocked): let
            # run_once decide whether to end the cycle early.
            raise
        except ProwlarrError as e:
            log.error("Prowlarr error processing %s: %s", name, e)
            self._stats["errors"] += 1
            STATUS.add_event(
                name, tracker, category, "error", dest_tracker=dest_tracker, detail=str(e)
            )
        except Exception as e:
            log.exception("error processing %s: %s", name, e)
            self._stats["errors"] += 1
            STATUS.add_event(
                name, tracker, category, "error", dest_tracker=dest_tracker, detail=str(e)
            )

    def _destination_save_path(self, source_save_path: str, dest_category: str) -> str:
        """Compute the injection save path for the destination torrent.

        Mirrors cross-seed's flatLinking=false: the per-tracker folder under
        the same parent as the source. qBittorrent places content at
        save_path/<content-root>, so the link tree is built at
        <save-path>/<content-root> — one level below this (process_torrent
        step 4); that is also where cross-seed puts its links.
        """
        if not source_save_path:
            return ""
        return str(Path(source_save_path).parent / dest_category)

    def _state_path(self) -> Path:
        return Path(self.config.state_file)

    # --- main loop ---
    def run_once(self) -> None:
        """One polling cycle: check all monitored categories."""
        processed_this_cycle = 0
        limit = self.config.max_torrents_per_cycle
        indexer_unavailable = False
        # Snapshot the client's infohashes once per cycle so matched releases
        # that are already present can be skipped without re-grabbing them.
        try:
            self._client_hashes = self.client.infohashes()
        except Exception as e:
            log.warning("could not list client torrents for dedupe: %s", e)
            self._client_hashes = set()
        for category in self.config.source_category_list:
            if indexer_unavailable:
                break
            if limit and processed_this_cycle >= limit:
                break
            try:
                torrents = self.client.torrents_by_category(category)
            except Exception as e:
                log.error("could not list torrents for category %s: %s", category, e)
                continue
            log.info("category %s: %d torrents", category, len(torrents))
            for t in torrents:
                if limit and processed_this_cycle >= limit:
                    log.info("reached max_torrents_per_cycle=%d; ending cycle", limit)
                    break
                try:
                    self.process_torrent(t)
                except ProwlarrIndexerError as e:
                    log.warning(
                        "Prowlarr indexer unavailable (rate-limited or blocked): %s"
                        " — ending cycle early instead of hammering it",
                        e,
                    )
                    indexer_unavailable = True
                    break
                processed_this_cycle += 1

        STATUS.end_cycle()
        log.info(
            "cycle complete: checked=%d matched=%d injected=%d no_match=%d errors=%d",
            self._stats["checked"],
            self._stats["matched"],
            self._stats["injected"],
            self._stats.get("no_match", 0),
            self._stats["errors"],
        )

    def _start_web_server(self) -> None:
        """Start the web UI in a background thread (if enabled)."""
        if not self.config.web_enabled:
            return
        try:
            import threading

            import uvicorn

            from .webui import app
        except ImportError:
            log.warning("web UI disabled: install fastapi/uvicorn to enable it")
            return
        uv_config = uvicorn.Config(
            app,
            host=self.config.web_host,
            port=self.config.web_port,
            log_level="warning",
            access_log=False,
        )
        server = uvicorn.Server(uv_config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        log.info("web UI listening on http://%s:%d", self.config.web_host, self.config.web_port)

    def run_forever(self) -> None:
        """Poll the torrent client every poll_interval seconds."""
        client_url = self.config.rtorrent_url or self.config.qbittorrent_url
        log.info(
            "starting daemon: client=%s url=%s prowlarr=%s categories=%s link=%s match=%s",
            self.config.client_type,
            client_url,
            self.config.prowlarr_url,
            self.config.source_category_list,
            self.config.link_type,
            self.config.match_mode,
        )
        self._start_web_server()
        STATUS.start()
        try:
            while True:
                try:
                    self.run_once()
                except KeyboardInterrupt:
                    log.info("stopped by user")
                    break
                except Exception as e:
                    log.exception("cycle failed: %s", e)
                time.sleep(self.config.poll_interval)
        finally:
            STATUS.stop()
