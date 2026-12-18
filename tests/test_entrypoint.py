"""Tests for the container entrypoint (hermetic: no real uid/umask changes)."""

import os

from fertilizer import entrypoint


def _patch_os(monkeypatch, calls, euid=0, egid=0):
    """Record os calls instead of performing them."""
    monkeypatch.setattr(os, "umask", lambda m: calls.setdefault("umask", m))
    monkeypatch.setattr(os, "setgid", lambda g: calls.setdefault("setgid", g))
    monkeypatch.setattr(os, "setuid", lambda u: calls.setdefault("setuid", u))
    monkeypatch.setattr(os, "chown", lambda *a: calls.setdefault("chown", a))
    monkeypatch.setattr(os.path, "isdir", lambda p: True)
    monkeypatch.setattr(os, "execvp", lambda prog, args: calls.setdefault("execvp", (prog, args)))
    monkeypatch.setattr(os, "geteuid", lambda: euid)
    monkeypatch.setattr(os, "getegid", lambda: egid)


def test_defaults_drop_to_99_100_with_umask_002(monkeypatch):
    calls = {}
    _patch_os(monkeypatch, calls)
    monkeypatch.delenv("PUID", raising=False)
    monkeypatch.delenv("PGID", raising=False)
    monkeypatch.delenv("UMASK", raising=False)
    monkeypatch.setattr("sys.argv", ["fertilizer-entrypoint"])
    entrypoint.main()
    assert calls["umask"] == 0o002
    assert calls["setgid"] == 100
    assert calls["setuid"] == 99
    assert calls["chown"] == ("/config", 99, 100)
    assert calls["execvp"] == ("fertilizer", ["fertilizer", "run"])


def test_env_overrides(monkeypatch):
    calls = {}
    _patch_os(monkeypatch, calls)
    monkeypatch.setenv("PUID", "1000")
    monkeypatch.setenv("PGID", "1000")
    monkeypatch.setenv("UMASK", "022")
    monkeypatch.setattr("sys.argv", ["fertilizer-entrypoint", "once"])
    entrypoint.main()
    assert calls["umask"] == 0o022
    assert calls["setgid"] == 1000
    assert calls["setuid"] == 1000
    assert calls["execvp"] == ("fertilizer", ["fertilizer", "once"])


def test_root_request_keeps_root(monkeypatch):
    calls = {}
    _patch_os(monkeypatch, calls)
    monkeypatch.setenv("PUID", "0")
    monkeypatch.setenv("PGID", "0")
    monkeypatch.setattr("sys.argv", ["fertilizer-entrypoint"])
    entrypoint.main()
    assert "setuid" not in calls
    assert "setgid" not in calls


def test_non_root_keeps_identity(monkeypatch):
    calls = {}
    _patch_os(monkeypatch, calls, euid=1000, egid=1000)
    monkeypatch.setenv("PUID", "99")
    monkeypatch.setenv("PGID", "100")
    monkeypatch.setattr("sys.argv", ["fertilizer-entrypoint"])
    entrypoint.main()
    assert "setuid" not in calls
    assert calls["execvp"] == ("fertilizer", ["fertilizer", "run"])


def test_invalid_umask_falls_back(monkeypatch):
    calls = {}
    _patch_os(monkeypatch, calls)
    monkeypatch.setenv("UMASK", "not-an-octal")
    monkeypatch.setattr("sys.argv", ["fertilizer-entrypoint"])
    entrypoint.main()
    assert calls["umask"] == 0o002
