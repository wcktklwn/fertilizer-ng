"""Tests for the matching module."""

from fertilizer.matching import match_release, normalize_title, search_query


def _rel(title, size, infohash=""):
    return {"title": title, "size": size, "infoHash": infohash, "guid": "g1"}


def test_normalize_title_strips_noise():
    a = normalize_title("Show.S01E02.1080p.WEB-DL.x264-GROUP")
    b = normalize_title("Show GROUP")
    assert a == b == "show group"


def test_normalize_title_strips_audio_format_noise():
    # Format/quality tags differ between trackers' releases of the same album.
    a = normalize_title("Artist - Greatest Hits (2008) [FLAC 24-192]")
    b = normalize_title("Artist - Greatest Hits (2008) [Album] [FLAC Lossless / WEB]")
    assert a == b == "artist greatest hits"


def test_match_flexible_size_and_title():
    source_name = "Show.S01E02.1080p.WEB-DL.x264-GRP"
    source_size = 1_000_000
    releases = [
        _rel("Show.S01E02.2160p.WEB-DL.x265-OTHER", 50_000_000),  # way bigger
        _rel("Show.S01E02.1080p.WEB-DL.x264-GRP", 1_000_000),  # exact
        _rel("Totally.Different.Release.2020", 999),  # unrelated
    ]
    result = match_release(source_name, source_size, releases, mode="flexible")
    assert result.matched
    assert result.release["title"] == "Show.S01E02.1080p.WEB-DL.x264-GRP"


def test_match_strict_requires_exact_size():
    source_name = "Show.S01E02"
    source_size = 1_000_000
    releases = [_rel("Show.S01E02", 1_000_500)]  # close but not exact
    result = match_release(source_name, source_size, releases, mode="strict")
    assert not result.matched


def test_match_excludes_self_by_infohash():
    source_name = "Show"
    source_size = 1_000
    my_hash = "abc123"
    releases = [_rel("Show", 1_000, infohash=my_hash)]
    result = match_release(source_name, source_size, releases, source_infohash=my_hash)
    assert not result.matched


def test_match_no_results():
    result = match_release("Show", 1000, [], mode="flexible")
    assert not result.matched


def test_partial_mode_ignores_title():
    source_name = "Show"
    source_size = 1_000_000
    releases = [_rel("Completely.Unrelated.Title", 1_000_000)]
    result = match_release(source_name, source_size, releases, mode="partial")
    assert result.matched  # size matches, title irrelevant in partial mode


def test_flexible_rejects_low_title_similarity():
    # Size-only agreement must not match: different albums by the same artist
    # often land within a few percent of each other.
    source_name = "Weezer - The Rat Race [FLAC]"
    releases = [_rel("Weezer - Hurley (2010) [Album] [FLAC Lossless / WEB]", 17_800_000)]
    result = match_release(source_name, 17_797_676, releases, mode="flexible")
    assert not result.matched


def test_flexible_accepts_real_cross_tracker_pair():
    # Real RED↔OPS pair shape: different format tags, same album, ~same size.
    source_name = "Bullet for My Valentine - Scream Aim Fire (2008) [FLAC]"
    releases = [
        _rel(
            "Bullet For My Valentine - Scream Aim Fire (2008) [Album] [FLAC Lossless / WEB]",
            586_470_000,
        ),
    ]
    result = match_release(source_name, 586_472_000, releases, mode="flexible")
    assert result.matched
    assert result.score >= 0.6


def test_search_query_strips_tags_and_normalizes():
    # Full release names with bracketed tags/years return 0 Prowlarr hits, so the
    # search query must be cleaned down to the core title.
    assert (
        search_query("Bullet for My Valentine - Scream Aim Fire (2008) [FLAC]")
        == "Bullet for My Valentine - Scream Aim Fire"
    )
    assert search_query("The Prodigy - Breathe (1996) [WEB FLAC]") == "The Prodigy - Breathe"
    # Scene-style underscores normalize to spaces.
    assert search_query("Artist_Name_Song_2020") == "Artist Name Song 2020"
    # Curly-brace label/catalog tags are stripped.
    assert search_query("Album {Some Records, 123456}") == "Album"
