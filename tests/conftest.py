"""A local stand-in for the ITOC360 Events API.

Every test runs against a real HTTP server on loopback, so the client's own
transport is exercised rather than mocked out. No test ever contacts ITOC360.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, cast

import pytest

TEST_TOKEN = "itoc-test-token-do-not-use"

# The event row ITOC360 returns on a successful send.
SUCCESS_BODY: dict[str, Any] = {
    "id": "3f0a1c2e-1111-4222-8333-444455556666",
    "tenant_id": "aaaa1111-2222-3333-4444-555566667777",
    "provider_id": 21,
    "source_id": "bbbb1111-2222-3333-4444-555566667777",
    "type": "ALERT",
    "fingerprint": "9c1185a5c5e9fc54612808977ee8f548",
    "payload": {"status": "firing"},
    "created_at": "2026-09-07T11:04:22.123456+00:00",
}


@dataclass
class Recorded:
    """What the server saw for one request."""

    method: str
    path: str
    query: str
    headers: dict[str, str]
    body: bytes

    @property
    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8"))


class FakeEventsAPI(ThreadingHTTPServer):
    """An HTTP server that answers with whatever the test sets."""

    daemon_threads = True

    requests: list[Recorded]
    status: int
    body: Any

    @property
    def url(self) -> str:
        host, port = self.server_address[0], self.server_address[1]
        return f"http://{host}:{port}"


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self) -> None:
        server = cast(FakeEventsAPI, self.server)

        path, _, query = self.path.partition("?")
        length = int(self.headers.get("Content-Length") or 0)
        server.requests.append(
            Recorded(
                method=self.command,
                path=path,
                query=query,
                headers={k.lower(): v for k, v in self.headers.items()},
                body=self.rfile.read(length),
            )
        )

        raw = (
            server.body
            if isinstance(server.body, bytes)
            else json.dumps(server.body).encode("utf-8")
        )
        self.send_response(server.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, format: str, *args: Any) -> None:
        """Keep the test output clean."""


@pytest.fixture
def server() -> Iterator[FakeEventsAPI]:
    """Start the stand-in API and tear it down after the test."""
    srv = FakeEventsAPI(("127.0.0.1", 0), _Handler)
    srv.requests = []
    srv.status = 200
    srv.body = SUCCESS_BODY

    # A short poll interval keeps shutdown from waiting out a full cycle,
    # which the default of half a second would do once per test.
    thread = threading.Thread(
        target=srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    )
    thread.start()
    try:
        yield srv
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=5)
