"""The webhook: one POST paints a mood on the clock.

It runs on its own thread, bound to loopback by default and refusing to start
without a token. Anything that can make an HTTP request — CI, a monitor, a
script — can report success or failure without going through an agent turn.
"""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

from . import awtrix_moods
from . import awtrix_tools as T

log = logging.getLogger("hermes.plugins.awtrix")

PATHS = {"/mood", "/awtrix/mood", "/webhook", "/"}


class MoodServer(ThreadingHTTPServer):
    """Typed attributes so the handler reads them without setattr tricks."""

    awtrix_token: str = ""
    awtrix_data_dir: Path = Path(".")


class MoodHandler(BaseHTTPRequestHandler):
    server_version = "hermes-awtrix"

    def log_message(self, format: str, *args) -> None:  # keep the gateway log clean
        pass

    def _reply(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorised(self) -> bool:
        token = getattr(self.server, "awtrix_token", "")
        if not token:
            return False
        header = self.headers.get("Authorization", "")
        if header.startswith("Bearer ") and header[7:].strip() == token:
            return True
        if self.path.endswith("?token=" + token) or f"token={token}" in self.path:
            return True
        return False

    def do_GET(self) -> None:
        if self.path.split("?")[0] in {"/health", "/awtrix/health"}:
            self._reply(200, {"ok": True, "plugin": "awtrix"})
            return
        self._reply(404, {"error": "not found"})

    def do_POST(self) -> None:
        path = self.path.split("?")[0]
        if path not in PATHS:
            self._reply(404, {"error": "not found"})
            return
        if not self._authorised():
            self._reply(401, {"error": "unauthorised"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > 4096:
            self._reply(413, {"error": "body too large"})
            return
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._reply(400, {"error": "body must be JSON"})
            return
        if not isinstance(body, dict):
            self._reply(400, {"error": "body must be a JSON object"})
            return

        mood = str(body.get("mood") or body.get("status") or "").lower()
        if not mood:
            self._reply(400, {"error": "mood is required"})
            return
        try:
            args = awtrix_moods.build(
                mood,
                self.server.awtrix_data_dir,
                text=body.get("text"),
                detail=body.get("detail"),
                source=body.get("source"),
                template=body.get("template"),
            )
        except ValueError as exc:
            self._reply(400, {"error": str(exc)})
            return

        try:
            out = json.loads(T.awtrix_notify(args))
        except Exception as exc:  # never crash the listener
            self._reply(502, {"error": f"send failed: {exc}"})
            return
        if isinstance(out, dict) and out.get("error"):
            self._reply(502, {"error": out["error"]})
            return
        self._reply(202, {"accepted": True, "mood": mood, "text": args.get("text")})


def start(port: int, bind: str, token: str, data_dir: Path) -> Optional[ThreadingHTTPServer]:
    """Start the listener; None when it is not configured."""
    if port <= 0:
        return None
    if not token:
        log.warning("awtrix: AWTRIX_WEBHOOK_PORT is set but AWTRIX_WEBHOOK_TOKEN is empty; not starting")
        return None
    server = MoodServer((bind, port), MoodHandler)
    server.awtrix_token = token
    server.awtrix_data_dir = data_dir
    thread = threading.Thread(target=server.serve_forever, daemon=True, name="awtrix-webhook")
    thread.start()
    log.info("awtrix: webhook on http://%s:%d/mood", bind, port)
    return server
