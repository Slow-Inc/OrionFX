"""The shared HTTP fetch (#128) against a real local server: the security controls every
source relies on, which the injected transports of the source tests never exercise."""

import socket
import socketserver
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from app.market_data._http import http_request, write_atomic

Handler = Callable[[BaseHTTPRequestHandler], None]


def _serve(handle: Handler) -> Iterator[str]:
    class _H(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            handle(self)

        def log_message(self, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), _H)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def redirecting() -> Iterator[str]:
    def handle(h: BaseHTTPRequestHandler) -> None:
        if h.path == "/target":
            h.send_response(200)
            h.end_headers()
            h.wfile.write(b"followed")
            return
        h.send_response(302)
        h.send_header("Location", "/target")
        h.end_headers()

    yield from _serve(handle)


@pytest.fixture
def big() -> Iterator[str]:
    def handle(h: BaseHTTPRequestHandler) -> None:
        h.send_response(200)
        h.end_headers()
        h.wfile.write(b"x" * 100)

    yield from _serve(handle)


@pytest.fixture
def garbage() -> Iterator[str]:
    """A server that answers with no valid HTTP status line."""

    class _T(socketserver.BaseRequestHandler):
        def handle(self) -> None:
            self.request.recv(4096)
            self.request.sendall(b"NOT HTTP AT ALL\r\n\r\n")

    server = socketserver.TCPServer(("127.0.0.1", 0), _T)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def _get(url: str, cap: int = 1000) -> tuple[int, bytes]:
    return http_request("GET", url, {}, None, cap=cap, timeout=5)


def test_a_redirect_is_returned_never_followed(redirecting: str) -> None:
    assert _get(redirecting + "/start") == (302, b"")


def test_the_body_is_read_to_the_cap_plus_one_so_the_caller_can_refuse_it(big: str) -> None:
    status, body = _get(big, cap=10)
    assert status == 200 and len(body) == 11


def test_a_refused_connection_is_status_zero() -> None:
    with socket.socket() as s:  # a port nothing listens on
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert _get(f"http://127.0.0.1:{port}/") == (0, b"")


def test_a_malformed_answer_is_status_zero_not_an_exception(garbage: str) -> None:
    """http.client raises its own HTTPException for a bad status line: a retry, not a crash."""
    assert _get(garbage) == (0, b"")


def test_write_atomic_replaces_the_file_and_leaves_no_temporary(tmp_path: Path) -> None:
    path = tmp_path / "a" / "day.bi5"
    write_atomic(path, b"one")
    write_atomic(path, b"two")
    assert path.read_bytes() == b"two"
    assert [p.name for p in path.parent.iterdir()] == ["day.bi5"]
