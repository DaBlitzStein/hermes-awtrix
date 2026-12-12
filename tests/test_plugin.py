"""End-to-end tests for the awtrix plugin against local mocks.

No clock and no broker are needed: an HTTP server records what the plugin sends,
and a small MQTT broker speaks just enough of the protocol to accept CONNECT,
SUBSCRIBE and PUBLISH and to answer on `<topic>/result`, which is what the clock
does. Run with:

    python3 tests/test_plugin.py
"""

from __future__ import annotations

import json
import os
import socket
import struct
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, HTTPServer

PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))          # .../awtrix/tests
PLUGIN_ROOT = os.path.dirname(PLUGIN_DIR)                        # .../awtrix
sys.path.insert(0, os.path.dirname(PLUGIN_ROOT))                 # .../plugins, so `awtrix` imports

# The plugin registers through tools.registry; stub it so the handlers can run
# outside a live gateway. The stub keeps the real JSON contract.
if "tools.registry" not in sys.modules:
    tools_pkg = types.ModuleType("tools")
    registry = types.ModuleType("tools.registry")
    registry.tool_result = lambda data=None, **kw: json.dumps(data if data is not None else kw)
    registry.tool_error = lambda message, **extra: json.dumps({"error": str(message), **extra})
    tools_pkg.registry = registry
    sys.modules["tools"] = tools_pkg
    sys.modules["tools.registry"] = registry

import awtrix.awtrix_tools as T  # noqa: E402

FAILURES = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"ok   {name}")
    else:
        print(f"FAIL {name} {detail}")
        FAILURES.append(name)


# -- HTTP mock -------------------------------------------------------------
class RecordingHandler(BaseHTTPRequestHandler):
    def _handle(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode() if length else ""
        self.server.calls.append({
            "method": self.command,
            "path": self.path,
            "content_type": self.headers.get("Content-Type"),
            "body": body,
            "auth": self.headers.get("Authorization"),
        })
        self.send_response(self.server.status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(self.server.reply.encode())

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _handle

    def log_message(self, *args) -> None:
        pass


def start_http(status: int = 200, reply: str = '{"ok":true}') -> HTTPServer:
    server = HTTPServer(("127.0.0.1", 0), RecordingHandler)
    server.calls = []
    server.status = status
    server.reply = reply
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# -- MQTT broker mock ------------------------------------------------------
def encode_length(n: int) -> bytes:
    out = bytearray()
    while True:
        byte = n % 128
        n //= 128
        out.append(byte | 0x80 if n else byte)
        if not n:
            return bytes(out)


def read_packet(conn: socket.socket):
    head = conn.recv(1)
    if not head:
        return None
    multiplier, length = 1, 0
    while True:
        byte = conn.recv(1)[0]
        length += (byte & 0x7F) * multiplier
        if not byte & 0x80:
            break
        multiplier *= 128
    body = b""
    while len(body) < length:
        chunk = conn.recv(length - len(body))
        if not chunk:
            return None
        body += chunk
    return head[0] >> 4, head[0] & 0x0F, body


def send(conn: socket.socket, packet_type: int, flags: int, body: bytes) -> None:
    conn.sendall(bytes([(packet_type << 4) | flags]) + encode_length(len(body)) + body)


def mqtt_broker(server: socket.socket, log: list, retained: dict) -> None:
    while True:
        try:
            conn, _ = server.accept()
        except OSError:
            return
        threading.Thread(target=mqtt_connection, args=(conn, log, retained), daemon=True).start()


def mqtt_connection(conn: socket.socket, log: list, retained: dict) -> None:
    try:
        while True:
            packet = read_packet(conn)
            if packet is None:
                return
            packet_type, flags, body = packet
            if packet_type == 1:                      # CONNECT
                send(conn, 2, 0, b"\x00\x00")          # CONNACK accepted
            elif packet_type == 8:                     # SUBSCRIBE
                packet_id = body[:2]
                (tlen,) = struct.unpack_from("!H", body, 2)
                topic = body[4:4 + tlen].decode()      # 2 bytes id + 2 bytes length
                send(conn, 9, 0, packet_id + b"\x00")  # SUBACK qos0
                if topic in retained:
                    payload = retained[topic].encode()
                    send(conn, 3, 0, struct.pack("!H", len(topic)) + topic.encode() + payload)
            elif packet_type == 3:                     # PUBLISH
                (tlen,) = struct.unpack_from("!H", body, 0)
                topic = body[2:2 + tlen].decode()
                offset = 2 + tlen
                qos = (flags >> 1) & 0x03
                if qos:
                    packet_id = body[offset:offset + 2]
                    offset += 2
                    send(conn, 4, 0, packet_id)        # PUBACK
                payload = body[offset:].decode()
                log.append({"topic": topic, "payload": payload})
                if "/cmd/" in topic:                   # the clock answers
                    answer_topic = topic + "/result"
                    blob = b'{"ok":true}'
                    send(conn, 3, 0, struct.pack("!H", len(answer_topic)) + answer_topic.encode() + blob)
            elif packet_type == 14:                    # DISCONNECT
                return
    finally:
        conn.close()


def start_broker(retained: dict | None = None):
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    log: list = []
    threading.Thread(target=mqtt_broker, args=(server, log, retained or {}), daemon=True).start()
    return server, log


# -- tests -----------------------------------------------------------------
def set_env(**values) -> None:
    for key in list(os.environ):
        if key.startswith("AWTRIX_"):
            del os.environ[key]
    os.environ.update({k: str(v) for k, v in values.items()})


def json_of(result: str) -> dict:
    return json.loads(result)


def test_http_notify() -> None:
    server = start_http()
    set_env(AWTRIX_HOST=f"127.0.0.1:{server.server_port}")
    out = json_of(T.awtrix_notify({"text": "Build OK", "color": "#00FF00",
                                   "icon": "2422", "duration_ms": 4000}))
    call = server.calls[-1]
    check("http notify: ok", out.get("ok") is True, str(out))
    check("http notify: route", call["method"] == "POST" and call["path"] == "/api/v1/notifications", str(call))
    body = json.loads(call["body"])
    check("http notify: payload", body == {"text": "Build OK", "textColor": "#00FF00",
                                           "icon": "2422", "durationMs": 4000}, str(body))
    check("http notify: no bare color key", "color" not in body, str(body))
    check("http notify: content-type", call["content_type"] == "application/json")
    server.shutdown()


def test_http_rejection() -> None:
    server = start_http(422, '{"ok":false,"error":{"code":"validationFailed","message":"unknown key","field":"duration"}}')
    set_env(AWTRIX_HOST=f"127.0.0.1:{server.server_port}")
    out = json_of(T.awtrix_notify({"text": "hola", "duration_ms": 100}))
    check("http 422: reports field", "field: duration" in out.get("error", ""), str(out))
    server.shutdown()


def test_http_legacy_route() -> None:
    server = start_http(404, "")
    set_env(AWTRIX_HOST=f"127.0.0.1:{server.server_port}")
    # A legacy path is never built by the tools, so the mapper is checked directly.
    from awtrix.awtrix_transport import explain_http_failure
    message = explain_http_failure(404, "", "/api/notify")
    check("legacy route: named", "/api/v1/notifications" in message, message)
    check("legacy 415: named", "Content-Type" in explain_http_failure(415, "", "/api/v1/notifications"))
    server.shutdown()


def test_http_app_and_control() -> None:
    server = start_http()
    set_env(AWTRIX_HOST=f"127.0.0.1:{server.server_port}")
    T.awtrix_app({"name": "weather", "text": "21.5C", "icon": "2422"})
    call = server.calls[-1]
    check("http app set: route", call["method"] == "PUT" and call["path"] == "/api/v1/apps/pushed/weather", str(call))
    T.awtrix_app({"name": "weather", "action": "delete"})
    call = server.calls[-1]
    check("http app delete: route", call["method"] == "DELETE" and call["path"] == "/api/v1/apps/weather", str(call))
    out = json_of(T.awtrix_control({"action": "brightness", "value": "120"}))
    call = server.calls[-1]
    check("http brightness: route", call["path"] == "/api/v1/settings" and json.loads(call["body"]) == {"brightness": 120}, str(call))
    out = json_of(T.awtrix_control({"action": "power", "value": "false"}))
    call = server.calls[-1]
    check("http power: body", json.loads(call["body"]) == {"power": False}, str(call))
    out = json_of(T.awtrix_app({"name": "bad name!", "text": "x"}))
    check("app name: rejected", "error" in out, str(out))
    server.shutdown()


def test_mqtt_notify() -> None:
    broker, log = start_broker()
    set_env(AWTRIX_MQTT_HOST="127.0.0.1", AWTRIX_MQTT_PORT=broker.getsockname()[1],
            AWTRIX_MQTT_PREFIX="awtrixNG")
    out = json_of(T.awtrix_notify({"text": "Hola", "color": "#FF0000"}))
    check("mqtt notify: published", out.get("published") is True, str(out))
    check("mqtt notify: confirmed", out.get("confirmed") is True, str(out))
    check("mqtt notify: topic", log and log[-1]["topic"] == "awtrixNG/cmd/notify", str(log))
    check("mqtt notify: payload", log and json.loads(log[-1]["payload"]) == {"text": "Hola", "textColor": "#FF0000"}, str(log))
    broker.close()


def test_mqtt_app_delete_and_retained() -> None:
    broker, log = start_broker(retained={"awtrixNG/state/device": '{"battery":88,"power":true}'})
    set_env(AWTRIX_MQTT_HOST="127.0.0.1", AWTRIX_MQTT_PORT=broker.getsockname()[1],
            AWTRIX_MQTT_PREFIX="awtrixNG")
    T.awtrix_app({"name": "weather", "action": "delete"})
    check("mqtt delete: empty payload", log and log[-1]["topic"] == "awtrixNG/cmd/apps/pushed/weather"
          and log[-1]["payload"] == "", str(log))
    out = json_of(T.awtrix_info({"what": "device"}))
    check("mqtt retained: read", out.get("found") is True and out["value"]["battery"] == 88, str(out))
    broker.close()


def test_config_errors() -> None:
    set_env()
    out = json_of(T.awtrix_notify({"text": "x"}))
    check("no config: explained", "No AWTRIX transport configured" in out.get("error", ""), str(out))
    set_env(AWTRIX_MQTT_HOST="127.0.0.1")
    out = json_of(T.awtrix_notify({"text": "x", "transport": "mqtt"}))
    check("mqtt without prefix: explained", "AWTRIX_MQTT_PREFIX" in out.get("error", ""), str(out))
    set_env(AWTRIX_HOST="192.0.2.30")
    check("http transport wins by default", T._config({}).transport == "http")
    set_env(AWTRIX_HOST="192.0.2.30", AWTRIX_MQTT_HOST="127.0.0.1", AWTRIX_MQTT_PREFIX="awtrixNG")
    check("explicit transport wins", T._config({"transport": "mqtt"}).transport == "mqtt")


def test_hold_and_lifetime() -> None:
    server = start_http()
    set_env(AWTRIX_HOST=f"127.0.0.1:{server.server_port}")
    out = json_of(T.awtrix_notify({"text": "sticky", "hold": True}))
    body = json.loads(server.calls[-1]["body"])
    check("hold: sent", body.get("hold") is True, str(body))
    check("hold: stays", out.get("stays") is True, str(out))
    out = json_of(T.awtrix_notify({"text": "brief", "duration_ms": 3000}))
    body = json.loads(server.calls[-1]["body"])
    check("duration: sent", body.get("durationMs") == 3000, str(body))
    check("duration: does not stay", out.get("stays") is False, str(out))
    server.shutdown()


def test_palette_and_effects() -> None:
    server = start_http()
    set_env(AWTRIX_HOST=f"127.0.0.1:{server.server_port}")
    T.awtrix_app({"name": "hot", "text": "OVERHEAT", "palette": "#FFFF00,#FF0000",
                  "effect": "Matrix", "effect_speed": 0.5, "text_color": "palette",
                  "progress": 72, "bar_chart": [3, 5, 2]})
    body = json.loads(server.calls[-1]["body"])
    check("palette: comma list becomes stops", body.get("palette") == ["#FFFF00", "#FF0000"], str(body))
    check("effect: sent", body.get("effect") == "Matrix" and body.get("effectSpeed") == 0.5, str(body))
    check("progress: sent", body.get("progress") == 72, str(body))
    check("chart: sent", body.get("barChart") == [3, 5, 2], str(body))
    server.shutdown()


def test_canvas_png() -> None:
    from awtrix import awtrix_canvas as c
    grid = c.draw_shape("check", (255, 0, 0))
    png = c.encode_png(grid)
    check("png: signature", png.startswith(b"\x89PNG\r\n\x1a\n"))
    check("png: has payload", len(png) > 60, str(len(png)))
    lit = sum(1 for row in grid for pixel in row if pixel[3])
    check("check shape: draws", lit > 5, str(lit))
    check("preview: 8 rows", len(c.preview(grid).splitlines()) == 8)
    try:
        c.draw_shape("nope", (0, 0, 0))
        rejected = False
    except ValueError:
        rejected = True
    check("shape: unknown rejected", rejected)


def test_notification_menu() -> None:
    import tempfile
    from pathlib import Path
    from awtrix import awtrix_cli, awtrix_prefs

    original = awtrix_prefs.data_dir
    with tempfile.TemporaryDirectory() as tmp:
        awtrix_prefs.data_dir = lambda: Path(tmp)  # type: ignore[assignment]
        try:
            menu = awtrix_cli.run("")
            check("menu: lists categories", "attention" in menu and "session" in menu, menu[:80])
            check("menu: attention on by default", "[x] attention" in menu, menu[:120])
            check("menu: tools off by default", "[ ] tools" in menu)
            awtrix_cli.run("on tools")
            check("menu: on toggles", "[x] tools" in awtrix_cli.run("list"))
            awtrix_cli.run("off tools")
            check("menu: off toggles", "[ ] tools" in awtrix_cli.run("list"))
            awtrix_cli.run("set session color=#00FF00 duration_ms=2000")
            awtrix_cli.run("on session")
            stored = awtrix_prefs.load(Path(tmp))
            check("menu: set persists", stored["categories"]["session"]["color"] == "#00FF00"
                  and stored["categories"]["session"]["duration_ms"] == 2000, str(stored["categories"]["session"]))
            awtrix_cli.run("mute")
            prefs = awtrix_prefs.load(Path(tmp))
            check("menu: mute silences everything", not awtrix_prefs.enabled(prefs, "session"))
            awtrix_cli.run("unmute")
            prefs = awtrix_prefs.load(Path(tmp))
            check("menu: unmute restores", awtrix_prefs.enabled(prefs, "session"))
        finally:
            awtrix_prefs.data_dir = original  # type: ignore[assignment]


def test_bridge_compose() -> None:
    from awtrix import awtrix_bridge
    check("bridge: approval text", (awtrix_bridge._compose("pre_approval_request", {"pattern_key": "rm"}) or "").startswith("APROBAR"))
    check("bridge: message text", (awtrix_bridge._compose("post_gateway_admission", {"platform": "telegram"}) or "").startswith("MSG"))
    check("bridge: unknown hook", awtrix_bridge._compose("nothing_here", {}) is None)
    check("bridge: short truncates", len(awtrix_bridge._short("x" * 40)) == 12)


def test_moods() -> None:
    import tempfile
    from pathlib import Path
    from awtrix import awtrix_moods

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        angry = awtrix_moods.build("angry", base)
        check("mood angry: text", angry["text"] == "FALLO", str(angry))
        check("mood angry: holds on screen", angry.get("hold") is True, str(angry))
        happy = awtrix_moods.build("happy", base, text="BUILD")
        check("mood happy: text and no hold", happy["text"] == "BUILD" and not happy.get("hold"), str(happy))
        custom = awtrix_moods.build("happy", base, text="OK", source="CI",
                                    template="{{source}} {{text}}")
        check("mood: placeholders", custom["text"] == "CI OK", str(custom))
        long = awtrix_moods.build("plain", base, text="x" * 50)
        check("mood: truncates to max_chars", len(long["text"]) <= 20, long["text"])
        try:
            awtrix_moods.build("nope", base)
            rejected = False
        except ValueError:
            rejected = True
        check("mood: unknown rejected", rejected)


def test_webhook() -> None:
    import tempfile
    import threading
    import urllib.error
    import urllib.request
    from pathlib import Path
    from awtrix import awtrix_webhook

    original = awtrix_webhook.T.awtrix_notify
    awtrix_webhook.T.awtrix_notify = lambda args: json.dumps({"ok": True, "text": args.get("text")})
    try:
        with tempfile.TemporaryDirectory() as tmp:
            server = awtrix_webhook.MoodServer(("127.0.0.1", 0), awtrix_webhook.MoodHandler)
            server.awtrix_token = "secret"
            server.awtrix_data_dir = Path(tmp)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            port = server.server_address[1]

            def post(payload: dict, token: str | None = "secret"):
                headers = {"Content-Type": "application/json"}
                if token:
                    headers["Authorization"] = f"Bearer {token}"
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/mood", data=json.dumps(payload).encode(),
                    headers=headers, method="POST")
                try:
                    with urllib.request.urlopen(request, timeout=5) as response:
                        return response.status, response.read().decode()
                except urllib.error.HTTPError as exc:
                    return exc.code, exc.read().decode()

            status, body = post({"mood": "angry", "text": "BUILD"})
            check("webhook: accepts a mood", status == 202 and "accepted" in body, f"{status} {body}")
            status, _ = post({"mood": "happy"}, token=None)
            check("webhook: 401 without token", status == 401, str(status))
            status, _ = post({"mood": "nope"})
            check("webhook: 400 on unknown mood", status == 400, str(status))
            server.shutdown()
    finally:
        awtrix_webhook.T.awtrix_notify = original


def test_config_overrides() -> None:
    import tempfile
    from pathlib import Path
    from awtrix import awtrix_config, awtrix_moods, awtrix_prefs

    values = {"notifications_muted": True, "max_chars": 8,
              "mood_angry_template": "X{{text}}", "notify_session": True}
    awtrix_config._get = lambda key, default=None: values.get(key, default)  # type: ignore[assignment]
    try:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prefs = awtrix_prefs.load(base)
            check("config: mute silences", not awtrix_prefs.enabled(prefs, "attention"))
            check("config: notify_session turns it on", prefs["categories"]["session"]["enabled"] is True)
            data = awtrix_moods.load(base)
            check("config: max_chars wins", data["global"]["max_chars"] == 8, str(data["global"]))
            out = awtrix_moods.build("angry", base, text="ABCDEFGH")
            check("config: template wins", out["text"].startswith("X"), out["text"])
            check("config: truncated to 8", len(out["text"]) <= 8, out["text"])
    finally:
        awtrix_config._get = None  # type: ignore[assignment]


def main() -> int:
    for test in (test_http_notify, test_http_rejection, test_http_legacy_route,
                 test_http_app_and_control, test_mqtt_notify, test_mqtt_app_delete_and_retained,
                 test_config_errors, test_hold_and_lifetime, test_palette_and_effects,
                 test_canvas_png, test_notification_menu, test_bridge_compose,
                 test_moods, test_webhook, test_config_overrides):
        print(f"\n== {test.__name__}")
        test()
    print("\n%d failure(s)" % len(FAILURES))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
