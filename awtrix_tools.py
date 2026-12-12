"""The four AWTRIX tools: notify, app, control, info.

Every tool routes through the same transport layer, so HTTP and MQTT behave the
same from the agent's point of view. Unknown payload keys are never forwarded:
AWTRIX NG rejects the whole body on one unknown key, so the schema is the
whitelist.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

from tools.registry import tool_error, tool_result

from .awtrix_transport import (
    AwtrixError,
    Config,
    explain_http_failure,
    http_request,
    load_config,
    mqtt_command,
    mqtt_read_retained,
)

APP_NAME = re.compile(r"^[A-Za-z0-9_-]{1,32}$")

_TOOLSET = "awtrix"


def awtrix_configured() -> bool:
    from .awtrix_transport import _secret
    return bool((_secret("AWTRIX_HOST", "") or "").strip()
                or (_secret("AWTRIX_MQTT_HOST", "") or "").strip())


def _config(args: Dict[str, Any]) -> Config:
    return load_config(args.get("transport"))


def _fail(exc: Exception) -> str:
    return tool_error(str(exc))


def _http_ok(cfg: Config, method: str, path: str, payload: Optional[dict] = None) -> dict:
    status, body = http_request(cfg, method, path, payload)
    if status >= 400:
        raise AwtrixError(explain_http_failure(status, body, path))
    result: Dict[str, Any] = {"ok": True, "transport": "http", "status": status, "path": path}
    if body.strip():
        result["response"] = body
    return result


# -- payload builders ------------------------------------------------------
def _notification(args: Dict[str, Any]) -> dict:
    text = (args.get("text") or "").strip()
    if not text:
        raise AwtrixError("text is required")
    payload: Dict[str, Any] = {"text": text}
    # NG 1.3 renamed the colour field: `color` answers 422 unknown field on a
    # notification, `textColor` is accepted (verified against firmware 1.3.0).
    if args.get("color") is not None:
        payload["textColor"] = args["color"]
    optional = {
        "icon": "icon", "name": "name", "hold": "hold",
        "stack": "stack", "wakeup": "wakeup", "sound": "sound", "repeat": "repeat",
        "effect": "effect", "overlay": "overlay",
    }
    for key, source in optional.items():
        if args.get(source) is not None:
            payload[key] = args[source]
    if args.get("duration_ms") is not None:
        payload["durationMs"] = int(args["duration_ms"])
    return payload


def _app_payload(args: Dict[str, Any]) -> dict:
    optional = ("icon", "text", "effect", "overlay", "palette", "repeat", "lifetimeExpiry")
    payload = {key: args[key] for key in optional if args.get(key) is not None}
    if args.get("color") is not None:
        payload["textColor"] = args["color"]
    if args.get("duration_ms") is not None:
        payload["durationMs"] = int(args["duration_ms"])
    if args.get("lifetime_ms") is not None:
        payload["lifetimeMs"] = int(args["lifetime_ms"])
    if not payload:
        raise AwtrixError("nothing to show: pass at least text, icon, draw or a duration")
    return payload


def _check_name(name: str) -> str:
    if not APP_NAME.match(name or ""):
        raise AwtrixError("app name must match [A-Za-z0-9_-]{1,32}")
    return name


# -- tools -----------------------------------------------------------------
def awtrix_notify(args: Dict[str, Any], **_: Any) -> str:
    """POST /api/v1/notifications, or publish <prefix>/cmd/notify."""
    try:
        cfg = _config(args)
        payload = _notification(args)
        if cfg.transport == "mqtt":
            return tool_result(mqtt_command(cfg, "notify", payload))
        return tool_result(_http_ok(cfg, "POST", "/api/v1/notifications", payload))
    except AwtrixError as exc:
        return _fail(exc)


def awtrix_app(args: Dict[str, Any], **_: Any) -> str:
    """Create, update or delete a pushed app that stays in the rotation."""
    try:
        cfg = _config(args)
        name = _check_name(args.get("name") or "")
        action = (args.get("action") or "set").lower()
        if action not in {"set", "delete"}:
            raise AwtrixError("action must be set or delete")
        if cfg.transport == "mqtt":
            if action == "delete":
                # NG keeps the AWTRIX 3 habit on MQTT: an empty payload removes the app.
                return tool_result(mqtt_command(cfg, f"apps/pushed/{name}", None))
            return tool_result(mqtt_command(cfg, f"apps/pushed/{name}", _app_payload(args)))
        if action == "delete":
            return tool_result(_http_ok(cfg, "DELETE", f"/api/v1/apps/{name}"))
        return tool_result(_http_ok(cfg, "PUT", f"/api/v1/apps/pushed/{name}", _app_payload(args)))
    except AwtrixError as exc:
        return _fail(exc)


_CONTROL_HTTP = {
    "next": ("POST", "/api/v1/apps/next", None),
    "previous": ("POST", "/api/v1/apps/previous", None),
    "dismiss": ("DELETE", "/api/v1/notifications/active", None),
    "reboot": ("POST", "/api/v1/device/reboot", None),
}

_CONTROL_MQTT = {
    "next": "apps/next",
    "previous": "apps/previous",
    "dismiss": "notify/dismiss",
    "reboot": "device/reboot",
}


def awtrix_control(args: Dict[str, Any], **_: Any) -> str:
    """Display, brightness, rotation and notification control."""
    try:
        cfg = _config(args)
        action = (args.get("action") or "").lower()

        if action in _CONTROL_HTTP:
            if cfg.transport == "mqtt":
                return tool_result(mqtt_command(cfg, _CONTROL_MQTT[action]))
            method, path, body = _CONTROL_HTTP[action]
            return tool_result(_http_ok(cfg, method, path, body))

        if action == "power":
            raw = args.get("value")
            if raw is None:
                raise AwtrixError("power needs value true or false")
            enabled = raw if isinstance(raw, bool) else str(raw).strip().lower() in {"1", "true", "yes", "on"}
            body = {"power": enabled}
            if cfg.transport == "mqtt":
                return tool_result(mqtt_command(cfg, "display", body))
            return tool_result(_http_ok(cfg, "PATCH", "/api/v1/display", body))

        if action == "overlay":
            overlay = args.get("value")
            if overlay is None:
                raise AwtrixError('overlay needs a value: a weather name or "" to clear')
            body = {"overlay": str(overlay)}
            if cfg.transport == "mqtt":
                return tool_result(mqtt_command(cfg, "display", body))
            return tool_result(_http_ok(cfg, "PATCH", "/api/v1/display", body))

        if action == "brightness":
            try:
                value = int(args.get("value"))
            except (TypeError, ValueError) as exc:
                raise AwtrixError("brightness needs an integer 0-255") from exc
            if not 0 <= value <= 255:
                raise AwtrixError("brightness must be 0-255")
            body = {"brightness": value}
            if cfg.transport == "mqtt":
                return tool_result(mqtt_command(cfg, "settings", body))
            return tool_result(_http_ok(cfg, "PATCH", "/api/v1/settings", body))

        if action == "switch":
            name = _check_name(args.get("value") or "")
            if cfg.transport == "mqtt":
                return tool_result(mqtt_command(cfg, "apps/switch", {"name": name}))
            return tool_result(_http_ok(cfg, "PUT", "/api/v1/apps/active", {"name": name}))

        raise AwtrixError(
            "action must be one of: power, brightness, overlay, next, previous, switch, dismiss, reboot"
        )
    except AwtrixError as exc:
        return _fail(exc)


def awtrix_info(args: Dict[str, Any], **_: Any) -> str:
    """Read device state. HTTP asks the device; MQTT reads the retained state topic."""
    try:
        cfg = _config(args)
        what = (args.get("what") or "device").lower()
        paths = {
            "device": "/api/v1/device",
            "settings": "/api/v1/settings",
            "capabilities": "/api/v1/capabilities",
            "app": "/api/v1/apps/active",
        }
        if what not in paths:
            raise AwtrixError("what must be device, settings, capabilities or app")
        if cfg.transport == "mqtt":
            subtopic = "apps/active" if what == "app" else what
            return tool_result(mqtt_read_retained(cfg, subtopic))
        return tool_result(_http_ok(cfg, "GET", paths[what]))
    except AwtrixError as exc:
        return _fail(exc)


# -- schemas ---------------------------------------------------------------
def _schema(name: str, description: str, properties: dict, required: list) -> dict:
    return {
        "name": name,
        "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required},
    }


_TRANSPORT = {
    "type": "string",
    "enum": ["http", "mqtt"],
    "description": "Override the configured transport for this call.",
}

NOTIFY_SCHEMA = _schema(
    "awtrix_notify",
    "Show a notification on an AWTRIX NG clock. It interrupts the app rotation and "
    "disappears after its duration unless held.",
    {
        "text": {"type": "string", "description": "Text to show."},
        "color": {"type": "string", "description": 'Colour, e.g. "#FF8800". Sent as textColor: NG 1.3 rejects a bare "color" field.'},
        "icon": {"type": "string", "description": "Icon id from the clock's icon set, e.g. \"2422\"."},
        "duration_ms": {"type": "integer", "description": "Visible duration in milliseconds (default 5000-ish device value)."},
        "hold": {"type": "boolean", "description": "Keep it on screen until dismissed."},
        "stack": {"type": "boolean", "description": "Queue it instead of replacing the current notification."},
        "wakeup": {"type": "boolean", "description": "Wake the display for this notification."},
        "sound": {"type": "string", "description": "Stored sound name, or an RTTTL string handled by the device."},
        "name": {"type": "string", "description": "Notification name, used to dismiss it later."},
        "repeat": {"type": "integer", "description": "0 turns repeating off (AWTRIX 3 used -1)."},
        "effect": {"type": "string", "description": "Background effect name; valid names come from awtrix_info capabilities."},
        "overlay": {"type": "string", "description": "Weather overlay; \"\" clears it."},
        "transport": _TRANSPORT,
    },
    ["text"],
)

APP_SCHEMA = _schema(
    "awtrix_app",
    "Create, update or delete a pushed app: it stays in the rotation instead of interrupting it.",
    {
        "name": {"type": "string", "description": "App name, [A-Za-z0-9_-]{1,32}."},
        "action": {"type": "string", "enum": ["set", "delete"], "description": "Default set."},
        "text": {"type": "string", "description": "Text to show."},
        "color": {"type": "string", "description": "Colour."},
        "icon": {"type": "string", "description": "Icon id."},
        "draw": {"type": "array", "description": "Draw commands as arrays, e.g. [[\"pixel\",3,4,\"#FF0000\"]]."},
        "duration_ms": {"type": "integer", "description": "How long this frame is shown, in milliseconds."},
        "lifetime_ms": {"type": "integer", "description": "How long the app exists, in milliseconds."},
        "lifetimeExpiry": {"type": "string", "enum": ["remove", "mark"], "description": "What happens when the lifetime ends."},
        "effect": {"type": "string", "description": "Background effect name."},
        "overlay": {"type": "string", "description": "Weather overlay."},
        "palette": {"type": "string", "description": "Palette name shared by the app."},
        "repeat": {"type": "integer", "description": "Repeat count; 0 is off."},
        "transport": _TRANSPORT,
    },
    ["name"],
)

CONTROL_SCHEMA = _schema(
    "awtrix_control",
    "Control the clock: power, brightness, weather overlay, app rotation, active app, "
    "dismiss the live notification, or reboot.",
    {
        "action": {
            "type": "string",
            "enum": ["power", "brightness", "overlay", "next", "previous", "switch", "dismiss", "reboot"],
        },
        "value": {"type": "string", "description": "Needed by power (true/false), brightness (0-255), overlay (name or empty) and switch (app name)."},
        "transport": _TRANSPORT,
    },
    ["action"],
)

INFO_SCHEMA = _schema(
    "awtrix_info",
    "Read the clock's state: device, settings, capabilities (valid effect and overlay "
    "names), or the active app.",
    {
        "what": {"type": "string", "enum": ["device", "settings", "capabilities", "app"]},
        "transport": _TRANSPORT,
    },
    [],
)
