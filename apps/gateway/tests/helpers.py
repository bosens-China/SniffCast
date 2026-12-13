"""Shared loopback HTTP test server helper for proxy and YouTube relay tests."""

from __future__ import annotations

import http.server
import socketserver
import threading
from typing import Any


class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        return


def start_loopback_server(
    handler_cls: type[http.server.BaseHTTPRequestHandler],
) -> tuple[ThreadingHTTPServer, str]:
    """Start a daemonized 127.0.0.1 ephemeral-port HTTP server and return `(server, base_url)`."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}"
