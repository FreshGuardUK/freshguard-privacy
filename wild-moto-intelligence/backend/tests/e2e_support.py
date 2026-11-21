"""Processes used by the Playwright end-to-end tests (frontend/e2e).

    python -m tests.e2e_support fixtures 8799   # serves saved real pages, switchable variants
    python -m tests.e2e_support app 8766        # runs the app on a fresh temporary database

The fixture server serves the saved Honda UK range page. ``GET /__variant/modified``
switches it to a copy with one price changed (CBR650R £8,799 → £8,999), so the
tests exercise real change detection against clearly identified TEST sources.
"""

from __future__ import annotations

import os
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"
STATE = {"variant": "base"}


class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # quiet
        pass

    def _send(self, status: int, body: bytes, ctype: str = "text/html; charset=utf-8") -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        if self.path.startswith("/__variant/"):
            STATE["variant"] = self.path.rsplit("/", 1)[-1]
            return self._send(200, f"variant={STATE['variant']}".encode(), "text/plain")
        if self.path == "/honda_range.html":
            html = (FIXTURES / "honda_range.html").read_text(encoding="utf-8")
            if STATE["variant"] == "modified":
                html = html.replace("£8,799", "£8,999", 1)
            return self._send(200, html.encode("utf-8"))
        return self._send(404, b"not found", "text/plain")  # includes robots.txt → no restrictions


def run_fixtures(port: int) -> None:
    ThreadingHTTPServer(("127.0.0.1", port), FixtureHandler).serve_forever()


def run_app(port: int) -> None:
    data = tempfile.mkdtemp(prefix="wmi-e2e-")
    os.environ.update({
        "WMI_DATA_DIR": data, "WMI_PORT": str(port), "WMI_ALLOW_PRIVATE_HOSTS": "true",
        "WMI_SCHEDULER_ENABLED": "false", "WMI_DEFAULT_MIN_INTERVAL_SECONDS": "0",
    })
    import uvicorn

    print(f"E2E app using temporary data directory {data}", flush=True)
    uvicorn.run("wmi.main:app", host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    mode, port = sys.argv[1], int(sys.argv[2])
    run_fixtures(port) if mode == "fixtures" else run_app(port)
