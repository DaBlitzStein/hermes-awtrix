"""Transport layer for the AWTRIX plugin: configuration, HTTP and MQTT.

AWTRIX NG exposes the same JSON shape over two transports. This module picks
one from the environment, sends the request, and turns whatever comes back into
a dict the tools can report without dressing up a failure as a success.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from .mqtt_client import MQTTClient, MQTTError

DEFAULT_HTTP_PORT = 80
DEFAULT_MQTT_PORT = 1883

# AWTRIX 3 routes that no longer exist. Naming them here turns the most common
# mistake (an old snippet) into a sentence instead of a bare 404.
_LEGACY_ROUTES = {
    "/api/notify": "/api/v1/notifications",
    "/api/notify/dismiss": "DELETE /api/v1/notifications/active",
    "/api/custom": "PUT /api/v1/apps/pushed/<name>",
    "/api/switch": "PUT /api/v1/apps/active",
    "/api/nextapp": "/api/v1/apps/next",
    "/api/previousapp": "/api/v1/apps/previous",
}


class AwtrixError(RuntimeError):
    """Configuration or transport failure, already phrased for the user."""


try:  # Hermes resolves declared secrets through the active profile scope.
    from agent.secret_scope import get_secret as _hermes_get_secret
except ImportError:  # standalone use (tests): plain environment
    _hermes_get_secret = None


def _secret(name: str, default: Optional[str] = None) -> Optional[str]:
    """Read a configuration value through Hermes's secret route.

    A plugin listed in the catalog must not read `.env` itself: Hermes binds the
    active profile's scope, and under multiplexing a bare `os.environ` read can
    pick up another agent's key. Outside Hermes (the test suite) the environment
    is all there is.
    """
    if _hermes_get_secret is None:
        return os.getenv(name, default)
    try:
        return _hermes_get_secret(name, default)
    except Exception as exc:  # UnscopedSecretError and friends
        raise AwtrixError(f"cannot read {name} in this context: {exc}") from exc


@dataclass
class Config:
    transport: str
    http_base: Optional[str] = None
    http_user: Optional[str] = None
    http_pass: Optional[str] = None
    mqtt_host: Optional[str] = None
    mqtt_port: int = DEFAULT_MQTT_PORT
    mqtt_user: Optional[str] = None
    mqtt_pass: Optional[str] = None
    mqtt_prefix: Optional[str] = None
    mqtt_tls: bool = False
    mqtt_ca: Optional[str] = None


def _flag(name: str) -> bool:
    return (_secret(name, "") or "").strip().lower() in {"1", "true", "yes", "on"}


def load_config(transport: Optional[str] = None) -> Config:
    """Read the profile environment and settle on one transport.

    AWTRIX_HOST may be a bare host, host:port or a full URL. AWTRIX_TRANSPORT
    forces http or mqtt; otherwise http wins when a host is configured, because
    it needs no broker.
    """
    http_host = (_secret("AWTRIX_HOST", "") or "").strip()
    http_base = _normalise_base(http_host) if http_host else None

    mqtt_host = (_secret("AWTRIX_MQTT_HOST", "") or "").strip() or None
    try:
        mqtt_port = int(_secret("AWTRIX_MQTT_PORT", "") or DEFAULT_MQTT_PORT)
    except ValueError as exc:
        raise AwtrixError("AWTRIX_MQTT_PORT is not a number") from exc

    choice = (transport or _secret("AWTRIX_TRANSPORT", "") or "auto").strip().lower()
    if choice == "auto":
        choice = "http" if http_base else ("mqtt" if mqtt_host else "")

    cfg = Config(
        transport=choice,
        http_base=http_base,
        http_user=_secret("AWTRIX_USER") or None,
        http_pass=_secret("AWTRIX_PASS") or None,
        mqtt_host=mqtt_host,
        mqtt_port=mqtt_port,
        mqtt_user=_secret("AWTRIX_MQTT_USER") or None,
        mqtt_pass=_secret("AWTRIX_MQTT_PASS") or None,
        mqtt_prefix=(_secret("AWTRIX_MQTT_PREFIX", "") or "").strip().rstrip("/") or None,
        mqtt_tls=_flag("AWTRIX_MQTT_TLS"),
        mqtt_ca=_secret("AWTRIX_MQTT_CA") or None,
    )
    _validate(cfg)
    return cfg


def _normalise_base(value: str) -> str:
    if "://" not in value:
        value = "http://" + value
    parsed = urllib.parse.urlsplit(value)
    if not parsed.hostname:
        raise AwtrixError("AWTRIX_HOST is not a usable address: %s" % value)
    path = parsed.path.rstrip("/")
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def _validate(cfg: Config) -> None:
    if cfg.transport == "http":
        if not cfg.http_base:
            raise AwtrixError("AWTRIX_HOST is not set; add the clock's address to the profile .env")
        return
    if cfg.transport == "mqtt":
        if not cfg.mqtt_host:
            raise AwtrixError("AWTRIX_MQTT_HOST is not set; add the broker's address to the profile .env")
        if not cfg.mqtt_prefix:
            # An empty prefix makes the device fall back to its uid, which cannot be
            # guessed from here — so asking for it beats publishing into the void.
            raise AwtrixError(
                "AWTRIX_MQTT_PREFIX is required: set the same prefix on the clock and in the .env"
            )
        return
    raise AwtrixError(
        "No AWTRIX transport configured: set AWTRIX_HOST (HTTP) or AWTRIX_MQTT_HOST (MQTT)"
    )


# -- HTTP ------------------------------------------------------------------
def http_request(cfg: Config, method: str, path: str, payload: Optional[dict] = None,
                 timeout: float = 5.0) -> Tuple[int, str]:
    assert cfg.http_base
    url = cfg.http_base + path
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if cfg.http_user:
        token = base64.b64encode(f"{cfg.http_user}:{cfg.http_pass or ''}".encode()).decode()
        headers["Authorization"] = "Basic " + token

    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except urllib.error.URLError as exc:
        raise AwtrixError(f"cannot reach the clock at {cfg.http_base}: {exc.reason}") from exc
    except TimeoutError as exc:
        raise AwtrixError(f"the clock at {cfg.http_base} did not answer in {timeout:.0f}s") from exc


def http_upload(cfg: Config, path: str, filename: str, content: bytes,
                content_type: str = "image/png", timeout: float = 25.0) -> Tuple[int, str]:
    """POST one file as multipart/form-data. The firmware ignores the field name."""
    assert cfg.http_base
    boundary = "----hermesawtrix" + os.urandom(8).hex()
    body = bytearray()
    body += b"--" + boundary.encode() + b"\r\n"
    body += f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode()
    body += f"Content-Type: {content_type}\r\n\r\n".encode()
    body += content + b"\r\n"
    body += b"--" + boundary.encode() + b"--\r\n"

    headers = {
        "Accept": "application/json",
        "Content-Type": f"multipart/form-data; boundary={boundary}",
    }
    if cfg.http_user:
        token = base64.b64encode(f"{cfg.http_user}:{cfg.http_pass or ''}".encode()).decode()
        headers["Authorization"] = "Basic " + token

    request = urllib.request.Request(cfg.http_base + path, data=bytes(body),
                                     headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except urllib.error.URLError as exc:
        raise AwtrixError(f"cannot reach the clock at {cfg.http_base}: {exc.reason}") from exc


def explain_http_failure(status: int, body: str, path: str) -> str:
    """Turn a status + body into one sentence that names the real cause."""
    legacy = _LEGACY_ROUTES.get(path.split("?")[0])
    if status == 404 and legacy:
        return f"{path} is an AWTRIX 3 route; NG answers on {legacy}"
    if status == 404:
        return f"{path} does not exist on this firmware; NG routes live under /api/v1/"
    if status == 415:
        return "the clock rejected the request for lacking Content-Type: application/json"
    if status in (401, 403):
        return "the clock refused the credentials (HTTP Basic is off by default as authEnabled)"
    parsed = _json_or_none(body)
    if isinstance(parsed, dict):
        error = parsed.get("error")
        if isinstance(error, dict):
            field = error.get("field")
            message = error.get("message") or error.get("code") or "rejected"
            return f"{message}" + (f" (field: {field})" if field else "")
    return f"HTTP {status}: {body[:200]}" if body else f"HTTP {status}"


def _json_or_none(text: str) -> Any:
    try:
        return json.loads(text) if text else None
    except json.JSONDecodeError:
        return None


# -- MQTT ------------------------------------------------------------------
def mqtt_client(cfg: Config, timeout: Optional[float] = None) -> MQTTClient:
    assert cfg.mqtt_host
    return MQTTClient(
        cfg.mqtt_host,
        cfg.mqtt_port,
        username=cfg.mqtt_user,
        password=cfg.mqtt_pass,
        use_tls=cfg.mqtt_tls,
        ca_file=cfg.mqtt_ca,
        timeout=timeout or 5.0,
    )


def mqtt_command(cfg: Config, command: str, payload: Optional[dict] = None,
                 wait: float = 2.0) -> Dict[str, Any]:
    """Publish to `<prefix>/cmd/<command>` and wait for the clock's `<topic>/result`.

    The device answers every command it recognises; a misspelled topic gets no
    answer at all. So `confirmed` is the difference between "the broker took it"
    and "the clock saw it", and both are reported rather than assumed.
    """
    assert cfg.mqtt_prefix
    topic = f"{cfg.mqtt_prefix}/cmd/{command}"
    body = "" if payload is None else json.dumps(payload)
    client = mqtt_client(cfg)
    try:
        client.connect()
    except MQTTError as exc:
        raise AwtrixError(f"cannot reach the broker {cfg.mqtt_host}:{cfg.mqtt_port}: {exc}") from exc
    try:
        client.subscribe(topic + "/result")
        client.publish(topic, body, qos=0)
        answers = client.wait_for([topic + "/result"], wait)
    finally:
        client.disconnect()

    result = {"published": True, "topic": topic, "payload": body, "confirmed": bool(answers)}
    if answers:
        raw = answers[-1][1]
        parsed = _json_or_none(raw)
        result["result"] = parsed if parsed is not None else raw
    return result


def mqtt_read_retained(cfg: Config, subtopic: str, wait: float = 2.0) -> Dict[str, Any]:
    """AWTRIX publishes state as retained topics, so a fresh subscribe gets the last value."""
    assert cfg.mqtt_prefix
    topic = f"{cfg.mqtt_prefix}/state/{subtopic}"
    client = mqtt_client(cfg)
    try:
        client.connect()
    except MQTTError as exc:
        raise AwtrixError(f"cannot reach the broker {cfg.mqtt_host}:{cfg.mqtt_port}: {exc}") from exc
    try:
        client.subscribe(topic)
        answers = client.wait_for([topic], wait)
    finally:
        client.disconnect()
    if not answers:
        return {"topic": topic, "found": False}
    raw = answers[-1][1]
    parsed = _json_or_none(raw)
    return {"topic": topic, "found": True, "value": parsed if parsed is not None else raw}
