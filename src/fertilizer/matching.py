"""Torrent matching logic, modelled on cross-seed's match modes.

Given a source torrent (from qBittorrent) and a list of Prowlarr search
results (releases), find the best cross-tracker match.

Match modes (same semantics as cross-seed):
- strict:   size must match exactly; title must match closely
- flexible: size within fuzzy_size_threshold; title fuzzy-matched above a
            minimum similarity (size-only agreement is not a match)
- partial:  size-based matching only (title ignored)

Matching is deliberately conservative: a false positive injects a duplicate
torrent and wastes ratio; a false negative just means no cross-seed.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass

log = logging.getLogger(__name__)

# Common release-name noise stripped before comparison.
_NOISE_PATTERNS = [
    re.compile(
        r"\b(1080p|2160p|720p|480p|4k|hdr|dv|x264|x265|h264|h265|hevc|"
        r"web-?dl|webrip|bluray|remux|proper|repack|internal|extended|"
        r"remastered|unrated|complete)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b[Ss]\d{1,2}[Ee]\d{1,4}\b"),  # S01E02
    # Audio format/quality tags: trackers label the same album differently
    # (RED "[FLAC 24-192]" vs OPS "[Album] [FLAC Lossless / WEB]"). Stripping
    # them keeps title similarity focused on the actual title. Ranges/bitrates
    # come first so "24-192" isn't half-eaten by the bare-number patterns.
    re.compile(r"\b\d{2,3}bit\b"),  # 24bit, 16bit
    re.compile(r"\b\d{2,3}(?:\.\d)?khz\b"),  # 44.1khz, 48khz
    re.compile(r"\b\d{2,3}-\d{2,3}\b"),  # bitrate ranges: 16-44, 24-96, 24-192
    re.compile(
        r"\b(flac|mp3|aac|alac|ogg|wma|dsd|sacd|lossless|web|vinyl|cd|320|"
        r"256|192|128|hi-?res|log|cue|cued|album)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b\d{4}\b"),  # year
    re.compile(r"[\[\](){}\-_./ ]+"),  # separators (incl. OPS's " / ")
]


# Minimum title similarity for flexible matches. Size agreement alone is not
# evidence of the same release — different albums by the same artist often
# land within a few percent of each other. Measured on real RED↔OPS pairs:
# true matches with heavy format-tag noise score 0.5+, while unrelated titles
# share at most artist tokens (~0.25).
_MIN_FLEXIBLE_TITLE_SIM = 0.35


@dataclass
class MatchResult:
    """Outcome of matching a source torrent against search results."""

    matched: bool
    release: dict | None = None  # the Prowlarr ReleaseResource dict
    score: float = 0.0  # 0..1 confidence
    reason: str = ""


def normalize_title(title: str) -> str:
    """Normalize a release title for fuzzy comparison.

    Strips common noise (resolution, codec, season/episode, year, separators)
    and lowercases. This is intentionally loose; size matching does the heavy
    lifting.
    """
    if not title:
        return ""
    t = unicodedata.normalize("NFKC", title)
    for pat in _NOISE_PATTERNS:
        t = pat.sub(" ", t)
    t = re.sub(r"\s+", " ", t).strip().lower()
    return t


def search_query(name: str) -> str:
    """Clean a torrent name into a Prowlarr-friendly search query.

    Prowlarr's search returns zero hits for full release/scene names that carry
    bracketed tags, years, or format labels (e.g. "X (2008) [FLAC]"), so we
    strip those groups and normalize separators, leaving the core title. The
    match step (size + fuzzy title) then narrows candidates to the right release.
    """
    q = re.sub(r"\[[^\]]*\]", " ", name)  # [FLAC], [WEB FLAC]
    q = re.sub(r"\{[^}]*\}", " ", q)  # {label, catalog #}
    q = re.sub(r"\([^)]*\)", " ", q)  # (2008), (Deluxe Edition)
    q = q.replace("_", " ")  # scene-style underscores
    q = re.sub(r"\s+", " ", q).strip()
    return q


def _size_within_threshold(source_size: int, release_size: int, threshold: float) -> bool:
    """True if release_size is within `threshold` (fraction) of source_size."""
    if source_size <= 0 or release_size <= 0:
        return False
    ratio = abs(source_size - release_size) / source_size
    return ratio <= threshold


def _title_similarity(a: str, b: str) -> float:
    """Simple token-overlap similarity in 0..1 (Jaccard on normalized tokens)."""
    if not a or not b:
        return 0.0
    ta = set(a.split())
    tb = set(b.split())
    if not ta or not tb:
        return 0.0
    inter = ta & tb
    union = ta | tb
    return len(inter) / len(union)


def match_release(
    source_name: str,
    source_size: int,
    releases: list[dict],
    mode: str = "flexible",
    fuzzy_size_threshold: float = 0.05,
    source_infohash: str | None = None,
) -> MatchResult:
    """Match a source torrent against Prowlarr search results.

    Args:
        source_name: the qBittorrent torrent name
        source_size: total bytes of the source torrent
        releases: Prowlarr search results (ReleaseResource dicts)
        mode: strict | flexible | partial
        fuzzy_size_threshold: fraction for flexible size tolerance
        source_infohash: source torrent infohash (to exclude self-matches)

    Returns:
        MatchResult with the best candidate (or matched=False).
    """
    if not releases:
        return MatchResult(matched=False, reason="no search results")

    src_norm = normalize_title(source_name)
    best: dict | None = None
    best_score = 0.0
    best_reason = ""

    for rel in releases:
        # Skip the source itself if it somehow appears in results.
        rel_hash = rel.get("infoHash") or rel.get("releaseHash") or ""
        if source_infohash and rel_hash and rel_hash.lower() == source_infohash.lower():
            continue

        rel_size = int(rel.get("size") or 0)
        rel_title = rel.get("title") or ""
        rel_norm = normalize_title(rel_title)

        size_ok = _size_within_threshold(source_size, rel_size, fuzzy_size_threshold)

        if mode == "strict":
            # strict: exact size match required
            if rel_size != source_size:
                continue
            # title must overlap heavily
            sim = _title_similarity(src_norm, rel_norm)
            if sim < 0.6:
                continue
            score = 0.5 + 0.5 * sim
            reason = f"strict size match, title sim {sim:.2f}"
        elif mode == "partial":
            # partial: size only
            if not size_ok:
                continue
            score = 0.5
            reason = f"partial size match (threshold {fuzzy_size_threshold})"
        else:  # flexible
            if not size_ok:
                continue
            sim = _title_similarity(src_norm, rel_norm)
            if sim < _MIN_FLEXIBLE_TITLE_SIM:
                continue  # size-only agreement is not a match
            score = 0.5 + 0.5 * sim
            reason = f"flexible size match, title sim {sim:.2f}"

        if score > best_score:
            best_score = score
            best = rel
            best_reason = reason

    if best is None:
        return MatchResult(matched=False, reason="no candidate passed match rules")

    return MatchResult(matched=True, release=best, score=best_score, reason=best_reason)
