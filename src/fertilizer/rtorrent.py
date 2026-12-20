"""rTorrent/ruTorrent client over XML-RPC (SCGI or HTTP).

rTorrent exposes the same RPC commands over SCGI (``network.scgi.open_port``
or ``network.scgi.open_local``) and, behind ruTorrent's Apache, as HTTP
XML-RPC (the ``/RPC2`` endpoint). This module mirrors cross-seed's RTorrent
client:

- Listing: ``download_list`` plus batched ``system.multicall`` of
  ``d.name``/``d.size_bytes``/``d.directory``/``d.is_multi_file``/``d.completed_bytes``/
  ``d.custom1`` — ruTorrent labels live in ``d.custom1``.
- Injection: ``load.raw`` (or ``load.raw_start``) with ``d.directory_base.set=``
  and ``d.custom1.set=`` commands, then — because proxies such as ruTorrent's
  httprpc strip unknown load parameters — a separate ``d.pause`` +
  ``d.check_hash`` recheck, then ``d.start`` + ``d.resume``.

qBittorrent "categories" map onto ruTorrent labels: ``SOURCE_CATEGORIES`` is
matched against label values, and injected torrents get the destination
tracker's label via ``d.custom1.set``.
"""

from __future__ import annotations

import hashlib
import logging
import re
import socket
import time
import xmlrpc.client
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import requests

log = logging.getLogger(__name__)

# cross-seed batches rTorrent multicalls at 500; keep the same ceiling.
MULTICALL_BATCH_SIZE = 500
_SCGI_HEADER_SEP = b"\r\n\r\n"


class RtorrentError(Exception):
    """Connection, protocol, or injection failure against rTorrent."""


class RtorrentFaultError(RtorrentError):
    """An XML-RPC fault returned by rTorrent (e.g. unknown torrent)."""

    def __init__(self, code: int, string: str):
        self.fault_code = code
        self.fault_string = string
        super().__init__(f"rTorrent fault {code}: {string}")


# --- minimal bencode: only needed to derive the infohash from .torrent bytes ---


def bencode(obj: Any) -> bytes:
    if isinstance(obj, int):
        return b"i" + str(obj).encode() + b"e"
    if isinstance(obj, bytes):
        return str(len(obj)).encode() + b":" + obj
    if isinstance(obj, str):
        return bencode(obj.encode())
    if isinstance(obj, list):
        return b"l" + b"".join(bencode(item) for item in obj) + b"e"
    if isinstance(obj, dict):
        # bencode requires dictionary keys in byte-wise sorted order.
        return b"d" + b"".join(bencode(k) + bencode(v) for k, v in sorted(obj.items())) + b"e"
    raise TypeError(f"cannot bencode {type(obj).__name__}")


def bdecode(data: bytes) -> Any:
    value, _ = _bdecode(data, 0)
    return value


def _bdecode(data: bytes, i: int) -> tuple[Any, int]:
    char = data[i : i + 1]
    if char == b"i":
        end = data.index(b"e", i)
        return int(data[i + 1 : end]), end + 1
    if char == b"l":
        i += 1
        items: list[Any] = []
        while data[i : i + 1] != b"e":
            value, i = _bdecode(data, i)
            items.append(value)
        return items, i + 1
    if char == b"d":
        i += 1
        out: dict[Any, Any] = {}
        while data[i : i + 1] != b"e":
            key, i = _bdecode(data, i)
            value, i = _bdecode(data, i)
            out[key] = value
        return out, i + 1
    if char.isdigit():
        colon = data.index(b":", i)
        length = int(data[i:colon])
        start = colon + 1
        return data[start : start + length], start + length
    raise ValueError(f"invalid bencode at offset {i}")


def torrent_info(data: bytes) -> tuple[str, str, bool]:
    """Return (infohash, name, is_multi_file) for raw .torrent bytes.

    The infohash is the SHA-1 of the bencoded ``info`` dictionary, exactly as
    it appears in the file — re-encoding the decoded dict reproduces those
    bytes for well-formed (spec-sorted) torrents.
    """
    torrent = bdecode(data)
    info = torrent[b"info"]
    infohash = hashlib.sha1(bencode(info)).hexdigest()
    name = info[b"name"].decode("utf-8", "replace")
    return infohash, name, b"files" in info


def torrent_files(data: bytes) -> tuple[bool, list[tuple[str, int]]]:
    """Return (is_multi_file, [(relative_path, length), ...]) for .torrent bytes.

    Multi-file: paths are the torrent-internal relative paths (the info
    ``name`` acts as an implicit root folder, so qBittorrent places content
    at ``save_path/<name>/<relative_path>``). Single-file: one entry named
    after the info name.
    """
    torrent = bdecode(data)
    info = torrent[b"info"]
    name = info[b"name"].decode("utf-8", "replace")
    if b"files" in info:
        files = []
        for entry in info[b"files"]:
            # Spec: a file entry's full path is its "path" components plus
            # its "name" (the filename itself). Some real-world torrents
            # (seen on OPS) omit "name" and carry the full path in "path" —
            # handle both shapes.
            parts = [p.decode("utf-8", "replace") for p in entry.get(b"path", [])]
            file_name = entry.get(b"name")
            if file_name is not None:
                parts.append(file_name.decode("utf-8", "replace"))
            if not parts:
                log.warning("skipping torrent file entry without name/path")
                continue
            files.append(("/".join(parts), int(entry[b"length"])))
        return True, files
    return False, [(name, int(info[b"length"]))]


# --- SCGI transport (rTorrent's native RPC) ---


def encode_scgi_request(payload: bytes | str) -> bytes:
    if isinstance(payload, str):
        payload = payload.encode()
    headers = b"".join(
        part + b"\0" for part in (b"CONTENT_LENGTH", str(len(payload)).encode(), b"SCGI", b"1")
    )
    return f"{len(headers)}:".encode() + headers + b"," + payload


def extract_scgi_body(raw: bytes) -> bytes:
    """Split an SCGI response into its XML-RPC body (cross-seed semantics).

    rTorrent answers with HTTP-style headers; a truncated reply (declared
    Content-Length not reached, or an unterminated methodResponse) is an error
    rather than silent garbage.
    """
    sep = raw.find(_SCGI_HEADER_SEP)
    if sep == -1:
        text = raw.decode("utf-8", "replace")
        if not raw or re.match(r"^(?:Status|Content-Type|Content-Length):", text, re.IGNORECASE):
            raise RtorrentError("Incomplete SCGI response")
        raise RtorrentError("Malformed SCGI response")
    headers = raw[:sep].decode("utf-8", "replace")
    body = raw[sep + len(_SCGI_HEADER_SEP) :]
    declared = re.search(r"^Content-Length:\s*(\d+)\s*$", headers, re.IGNORECASE | re.MULTILINE)
    text = body.decode("utf-8", "replace")
    if declared and len(body) < int(declared.group(1)):
        raise RtorrentError("Incomplete SCGI response")
    if not declared and (
        not body
        or (
            re.search(r"<methodResponse(?:\s|>)", text, re.IGNORECASE)
            and not re.search(r"</methodResponse\s*>", text, re.IGNORECASE)
        )
    ):
        raise RtorrentError("Incomplete SCGI response")
    return body


def _xmlrpc_result(body: bytes) -> Any:
    try:
        params, _method = xmlrpc.client.loads(body)
    except xmlrpc.client.Fault as e:
        raise RtorrentFaultError(e.faultCode, e.faultString) from e
    except Exception as e:  # malformed XML, truncated responses, etc.
        raise RtorrentError(f"Unparseable XML-RPC response: {e}") from e
    return params[0] if params else None


class ScgiTransport:
    """XML-RPC over SCGI: TCP ``scgi://host:port`` or a unix socket."""

    def __init__(
        self,
        host: str | None = None,
        port: int | None = None,
        path: str | None = None,
        timeout: float = 120.0,
    ):
        self._host = host
        self._port = port
        self._path = path
        self._timeout = timeout

    def call(self, method: str, params: list[Any]) -> Any:
        payload = xmlrpc.client.dumps((params,), method, allow_none=True)
        sock = self._connect()
        try:
            sock.settimeout(self._timeout)
            sock.sendall(encode_scgi_request(payload))
            raw = self._read_all(sock)
        finally:
            sock.close()
        return _xmlrpc_result(extract_scgi_body(raw))

    def _connect(self) -> socket.socket:
        if self._path:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.connect(self._path)
            return sock
        if not self._host or not self._port:
            raise RtorrentError("SCGI transport needs a host and port, or a socket path")
        return socket.create_connection((self._host, self._port), timeout=self._timeout)

    def _read_all(self, sock: socket.socket) -> bytes:
        chunks: list[bytes] = []
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks)


class HttpXmlRpcTransport:
    """XML-RPC over HTTP, e.g. ruTorrent's Apache ``/RPC2`` endpoint."""

    def __init__(
        self,
        url: str,
        username: str | None = None,
        password: str | None = None,
        timeout: float = 30.0,
    ):
        self._url = url
        self._auth = (username, password) if username and password else None
        self._timeout = timeout

    def call(self, method: str, params: list[Any]) -> Any:
        body = xmlrpc.client.dumps((params,), method, allow_none=True)
        try:
            resp = requests.post(
                self._url,
                data=body,
                headers={"Content-Type": "text/xml"},
                auth=self._auth,
                timeout=self._timeout,
            )
            resp.raise_for_status()
        except requests.RequestException as e:
            raise RtorrentError(f"rTorrent HTTP RPC failed: {e}") from e
        return _xmlrpc_result(resp.content)


def _make_transport(url: str, username: str | None, password: str | None) -> Any:
    parsed = urlparse(url)
    if parsed.scheme == "scgi":
        if not parsed.netloc:
            # scgi:///path/to/socket — rTorrent's network.scgi.open_local.
            path = unquote(parsed.path)
            if not path:
                raise RtorrentError(f"SCGI url {url!r} is missing a socket path")
            return ScgiTransport(path=path)
        if not parsed.port:
            raise RtorrentError(
                "SCGI url needs a port: use scgi://host:port for an rTorrent "
                "network.scgi.open_port, or scgi:///path/to/socket for "
                "network.scgi.open_local"
            )
        return ScgiTransport(host=parsed.hostname, port=parsed.port)
    if parsed.scheme in ("http", "https"):
        return HttpXmlRpcTransport(url, username, password)
    raise RtorrentError(
        f"Unsupported rTorrent url scheme {parsed.scheme!r}: use http(s):// or scgi://"
    )


def _resolve_category_name(target: str, live: list[str]) -> str | None:
    """Resolve a configured category to a live one (case-insensitive).

    Mirrors QbitClient.resolve_category: exact (case-insensitive) match
    first, then a substring match on the tracker keyword.
    """
    target = target.strip().lower()
    for name in live:
        if name.lower() == target:
            return name
    for name in live:
        lowered = name.lower()
        if target in lowered or lowered in target:
            return name
    return None


class RtorrentClient:
    """Daemon-facing rTorrent client (same surface as QbitClient)."""

    def __init__(
        self,
        url: str,
        username: str | None = None,
        password: str | None = None,
        transport: Any = None,
    ):
        self._url = url
        self._transport = (
            transport if transport is not None else _make_transport(url, username, password)
        )

    # --- low-level RPC ---

    def _call(self, method: str, *params: Any) -> Any:
        return self._transport.call(method, list(params))

    def _multicall(self, calls: list[tuple[str, list[Any]]]) -> list[Any]:
        payload = [{"methodName": method, "params": params} for method, params in calls]
        result = self._call("system.multicall", payload)
        return result if isinstance(result, list) else []

    # --- daemon interface ---

    @property
    def version(self) -> str:
        try:
            result = self._call("d.version")
        except RtorrentFaultError:
            # No version command on this build: confirm the session answers.
            self._call("session.name")
            return "unknown"
        return str(result) if result is not None else "unknown"

    def torrents_by_category(self, category: str) -> list[dict[str, Any]]:
        torrents = self._all_torrents()
        live = sorted({label for t in torrents for label in t["labels"]})
        resolved = _resolve_category_name(category, live)
        if resolved is None:
            return []
        target = resolved.lower()
        return [t for t in torrents if any(label.lower() == target for label in t["labels"])]

    def category_names(self) -> list[str]:
        return sorted({label for t in self._all_torrents() for label in t["labels"]})

    def resolve_category(self, category: str) -> str | None:
        try:
            live = self.category_names()
        except RtorrentError:
            return category  # if we can't list, pass through the raw value
        if not live:
            return category
        return _resolve_category_name(category, live)

    def create_category(self, category: str) -> None:
        # rTorrent has no categories; ruTorrent labels (d.custom1) are applied
        # per torrent at injection time. Nothing to pre-create.
        log.debug("rTorrent: category %r maps to a label applied on injection", category)

    def add_torrent(
        self,
        torrent: bytes,
        category: str,
        save_path: str | None = None,
        skip_checking: bool = False,
        paused: bool = False,
    ) -> None:
        infohash, name, is_multi_file = torrent_info(torrent)
        upper = infohash.upper()
        commands: list[str] = []
        if save_path:
            # qBittorrent save_path semantics: parent directory for multi-file
            # torrents, the file's directory for single-file ones — rTorrent's
            # directory_base matches that (cross-seed does the same).
            directory_base = str(Path(save_path) / name) if is_multi_file else save_path
            commands.append(f'd.directory_base.set="{directory_base}"')
        if category:
            commands.append(f'd.custom1.set="{category}"')
        load_type = "load.raw_start" if skip_checking else "load.raw"
        log.info(
            "adding torrent (%d bytes, category=%s save_path=%s) via %s",
            len(torrent),
            category,
            save_path,
            load_type,
        )
        self._call(load_type, "", torrent, *commands)
        self._wait_for_hash(upper)
        if paused:
            self._call("d.pause", upper)
        elif not skip_checking:
            # load.raw leaves the torrent stopped; recheck the linked data,
            # then start seeding. Pause first: rTorrent may auto-resume after
            # a recheck.
            self._call("d.pause", upper)
            self._call("d.check_hash", upper)
            self._wait_for_checking(upper)
            self._call("d.start", upper)
            self._call("d.resume", upper)

    def force_recheck(self, torrent_hash: str) -> None:
        upper = torrent_hash.upper()
        self._call("d.pause", upper)
        self._call("d.check_hash", upper)

    def infohashes(self) -> set[str]:
        """All infohashes currently in the client (lowercase)."""
        try:
            return {str(h).lower() for h in (self._call("download_list") or [])}
        except RtorrentError:
            return set()

    def has_torrent(self, infohash: str) -> bool:
        """True if a torrent with this infohash is already loaded."""
        return infohash.lower() in self.infohashes()

    # --- internals ---

    def _all_torrents(self) -> list[dict[str, Any]]:
        hashes = [str(h) for h in (self._call("download_list") or [])]
        torrents: list[dict[str, Any]] = []
        for start in range(0, len(hashes), MULTICALL_BATCH_SIZE):
            batch = hashes[start : start + MULTICALL_BATCH_SIZE]
            calls: list[tuple[str, list[Any]]] = []
            for h in batch:
                calls += [
                    ("d.name", [h.upper()]),
                    ("d.size_bytes", [h.upper()]),
                    ("d.directory", [h.upper()]),
                    ("d.is_multi_file", [h.upper()]),
                    ("d.custom1", [h.upper()]),
                    ("d.completed_bytes", [h.upper()]),
                ]
            results = self._multicall(calls)
            for i, h in enumerate(batch):
                base = i * 6
                if base + 6 > len(results):
                    log.warning(
                        "rTorrent multicall returned %d rows for %d hashes",
                        len(results),
                        len(hashes),
                    )
                    break
                name = results[base][0]
                directory = results[base + 2][0] or ""
                is_multi = str(results[base + 3][0]) in ("1", "true", "True")
                label_raw = results[base + 4][0] or ""
                size = int(results[base + 1][0] or 0)
                completed = int(results[base + 5][0] or 0)
                labels = [part.strip() for part in unquote(label_raw).split(",") if part.strip()]
                # cross-seed mapping: multi-file torrents keep their root
                # folder inside d.directory; the save path is its parent.
                save_path = str(Path(directory).parent) if is_multi and directory else directory
                torrents.append(
                    {
                        "hash": h.lower(),
                        "name": name,
                        "size": size,
                        "save_path": save_path,
                        "category": ",".join(labels),
                        "labels": labels,
                        # None when size is unknown — the daemon then treats the
                        # torrent as complete rather than skipping everything.
                        "progress": (completed / size) if size > 0 else None,
                    }
                )
        return torrents

    def _wait_for_hash(self, upper: str, retries: int = 5) -> None:
        for attempt in range(retries):
            try:
                hashes = {str(h).upper() for h in (self._call("download_list") or [])}
            except RtorrentError:
                hashes = set()
            if upper in hashes:
                return
            time.sleep(0.1 * 2**attempt)
        raise RtorrentError(f"torrent {upper} did not appear in rTorrent after injection")

    def _wait_for_checking(self, upper: str, timeout: float = 600.0, interval: float = 2.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                value = self._call("d.hashing", upper)
            except RtorrentFaultError:
                return  # torrent gone; nothing left to wait for
            if not value or str(value).strip() == "0":
                return
            time.sleep(interval)
        log.warning("torrent %s still hashing after %.0f s; starting anyway", upper, timeout)
