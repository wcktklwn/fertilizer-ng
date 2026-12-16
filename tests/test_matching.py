"""Tests for the matching module."""

from fertilizer.matching import match_release, normalize_title, search_query


def _rel(title, size, infohash=""):
    return {"title": title, "size": size, "infoHash": infohash, "guid": "g1"}


def test_normalize_title_strips_noise():
    a = normalize_title("Show.S01E02.1080p.WEB-DL.x264-GROUP")
    b = normalize_title("Show GROUP")
    assert a == b == "show group"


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
