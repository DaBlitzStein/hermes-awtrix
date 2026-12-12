"""The AWTRIX tools: notify, app, control, info, icons and sound.

Every tool goes through the same transport layer, so HTTP and MQTT behave the
same from the agent's point of view. Payload keys are mapped in
``awtrix_payload``: AWTRIX NG rejects the whole body on one unknown key, so the
schema is the whitelist.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, Optional

from tools.registry import tool_error, tool_result

from . import awtrix_canvas as canvas
from . import awtrix_moods
from .awtrix_payload import PayloadError, build, held
from .awtrix_transport import (
    AwtrixError,
    Config,
    explain_http_failure,
    http_request,
    http_upload,
    load_config,
    mqtt_command,
    mqtt_read_retained,
)

APP_NAME = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
ICON_FILE = re.compile(r"^[A-Za-z0-9_-]{1,32}\.(png|gif)$", re.IGNORECASE)

_TOOLSET = "awtrix"


def awtrix_configured() -> bool:
    from .awtrix_transport import _secret
    return bool((_secret("AWTRIX_HOST", "") or "").strip()
                or (_secret("AWTRIX_MQTT_HOST", "") or "").strip())


def _config(args: Dict[str, Any]) -> Config:
    return load_config(args.get("transport"))


def _fail(exc: Exception) -> str:
    return tool_error(str(exc))


def _http(cfg: Config, method: str, path: str, payload: Optional[dict] = None,
          note: Optional[dict] = None) -> dict:
    status, body = http_request(cfg, method, path, payload)
    if status >= 400:
        raise AwtrixError(explain_http_failure(status, body, path))
    result: Dict[str, Any] = {"ok": True, "transport": "http", "status": status, "path": path}
    if body.strip():
        result["response"] = body
    if note:
        result.update(note)
    return result


def _mqtt(cfg: Config, command: str, payload: Optional[dict] = None,
          note: Optional[dict] = None) -> dict:
    result = mqtt_command(cfg, command, payload)
    if note:
        result.update(note)
    return result


def _check_name(name: str, what: str = "app name") -> str:
    if not APP_NAME.match(name or ""):
        raise AwtrixError(f"{what} must match [A-Za-z0-9_-]{{1,32}}")
    return name


def _bool(value: Any, message: str) -> bool:
    if value is None:
        raise AwtrixError(message)
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


# -- notify ----------------------------------------------------------------
def awtrix_notify(args: Dict[str, Any], **_: Any) -> str:
    """Ephemeral message that interrupts the rotation."""
    try:
        cfg = _config(args)
        payload = build(args, notification=True)
        note = {"stays": held(args)}
        if cfg.transport == "mqtt":
            return tool_result(_mqtt(cfg, "notify", payload, note))
        return tool_result(_http(cfg, "POST", "/api/v1/notifications", payload, note))
    except (AwtrixError, PayloadError) as exc:
        return _fail(exc)


# -- apps ------------------------------------------------------------------
def awtrix_app(args: Dict[str, Any], **_: Any) -> str:
    """Pushed app: set, delete, or reorder the rotation."""
    try:
        cfg = _config(args)
        action = (args.get("action") or "set").lower()

        if action == "order":
            names = args.get("order")
            if not isinstance(names, list) or not names:
                raise AwtrixError("order needs a list of app names")
            names = [_check_name(str(n)) for n in names]
            if cfg.transport == "mqtt":
                raise AwtrixError("reordering the rotation has no MQTT topic; use HTTP")
            return tool_result(_http(cfg, "PUT", "/api/v1/apps/order", {"order": names}))

        name = _check_name(str(args.get("name") or ""))
        if action == "delete":
            if cfg.transport == "mqtt":
                # NG keeps the AWTRIX 3 habit on MQTT: an empty payload removes the app.
                return tool_result(_mqtt(cfg, f"apps/pushed/{name}", None))
            return tool_result(_http(cfg, "DELETE", f"/api/v1/apps/{name}"))

        payload = build(args)
        if cfg.transport == "mqtt":
            return tool_result(_mqtt(cfg, f"apps/pushed/{name}", payload))
        return tool_result(_http(cfg, "PUT", f"/api/v1/apps/pushed/{name}", payload))
    except (AwtrixError, PayloadError) as exc:
        return _fail(exc)


# -- control ---------------------------------------------------------------
_SIMPLE = {
    "next": ("POST", "/api/v1/apps/next", "apps/next"),
    "previous": ("POST", "/api/v1/apps/previous", "apps/previous"),
    "reboot": ("POST", "/api/v1/device/reboot", "device/reboot"),
}


def awtrix_control(args: Dict[str, Any], **_: Any) -> str:
    """Display, rotation, notifications, indicators, mood light and power."""
    try:
        cfg = _config(args)
        action = (args.get("action") or "").lower()

        if action in _SIMPLE:
            method, path, topic = _SIMPLE[action]
            if cfg.transport == "mqtt":
                return tool_result(_mqtt(cfg, topic))
            return tool_result(_http(cfg, method, path))

        if action == "power":
            body = {"power": _bool(args.get("value"), "power needs value true or false")}
            return tool_result(_mqtt(cfg, "display", body) if cfg.transport == "mqtt"
                               else _http(cfg, "PATCH", "/api/v1/display", body))

        if action == "overlay":
            overlay = args.get("value")
            if overlay is None:
                raise AwtrixError('overlay needs a value: a name from capabilities.overlays, or "" to clear')
            body = {"overlay": str(overlay)}
            return tool_result(_mqtt(cfg, "display", body) if cfg.transport == "mqtt"
                               else _http(cfg, "PATCH", "/api/v1/display", body))

        if action == "brightness":
            try:
                level = int(args.get("value"))
            except (TypeError, ValueError) as exc:
                raise AwtrixError("brightness needs an integer 0-255") from exc
            if not 0 <= level <= 255:
                raise AwtrixError("brightness must be 0-255")
            body = {"brightness": level}
            return tool_result(_mqtt(cfg, "settings", body) if cfg.transport == "mqtt"
                               else _http(cfg, "PATCH", "/api/v1/settings", body))

        if action == "switch":
            name = _check_name(str(args.get("value") or ""))
            return tool_result(_mqtt(cfg, "apps/switch", {"name": name}) if cfg.transport == "mqtt"
                               else _http(cfg, "PUT", "/api/v1/apps/active", {"name": name}))

        if action == "dismiss":
            name = str(args.get("value") or "active")
            if cfg.transport == "mqtt":
                topic = "notify/dismiss" if name == "active" else f"notify/dismiss/{_check_name(name)}"
                return tool_result(_mqtt(cfg, topic))
            path = "/api/v1/notifications/" + ("active" if name == "active" else _check_name(name))
            return tool_result(_http(cfg, "DELETE", path))

        if action == "sleep":
            try:
                duration = int(args.get("value"))
            except (TypeError, ValueError) as exc:
                raise AwtrixError("sleep needs duration in milliseconds") from exc
            if duration <= 0:
                raise AwtrixError("sleep duration must be positive")
            body = {"durationMs": duration}
            return tool_result(_mqtt(cfg, "device/sleep", body) if cfg.transport == "mqtt"
                               else _http(cfg, "POST", "/api/v1/device/sleep", body))

        if action == "moodlight":
            value = str(args.get("value") or "").strip()
            if value.lower() in {"", "off", "0", "false"}:
                if cfg.transport == "mqtt":
                    return tool_result(_mqtt(cfg, "display/moodlight", None))
                return tool_result(_http(cfg, "DELETE", "/api/v1/display/moodlight"))
            body: Dict[str, Any] = {"color": value}
            if args.get("brightness") is not None:
                body["brightness"] = int(args["brightness"])
            return tool_result(_mqtt(cfg, "display/moodlight", body) if cfg.transport == "mqtt"
                               else _http(cfg, "PUT", "/api/v1/display/moodlight", body))

        if action == "indicator":
            try:
                index = int(args.get("value"))
            except (TypeError, ValueError) as exc:
                raise AwtrixError("indicator needs value 1, 2 or 3") from exc
            if index not in (1, 2, 3):
                raise AwtrixError("indicator id must be 1, 2 or 3")
            if args.get("color") in (None, "", 0, "off"):
                if cfg.transport == "mqtt":
                    return tool_result(_mqtt(cfg, f"indicators/{index}", None))
                return tool_result(_http(cfg, "DELETE", f"/api/v1/indicators/{index}"))
            body = {"color": str(args["color"])}
            if args.get("blink_ms") is not None:
                body["blinkMs"] = int(args["blink_ms"])
            if args.get("fade_ms") is not None:
                body["fadeMs"] = int(args["fade_ms"])
            return tool_result(_mqtt(cfg, f"indicators/{index}", body) if cfg.transport == "mqtt"
                               else _http(cfg, "PUT", f"/api/v1/indicators/{index}", body))

        raise AwtrixError(
            "action must be one of: power, brightness, overlay, next, previous, switch, "
            "dismiss, sleep, reboot, moodlight, indicator"
        )
    except (AwtrixError, PayloadError) as exc:
        return _fail(exc)


# -- info ------------------------------------------------------------------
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
            "apps": "/api/v1/apps",
            "icons": "/api/v1/files?dir=/ICONS",
            "audio": "/api/v1/audio",
        }
        if what not in paths:
            raise AwtrixError("what must be device, settings, capabilities, app, apps, icons or audio")
        if what == "app":
            # There is no GET /api/v1/apps/active (only PUT); device.currentApp is the truth.
            if cfg.transport == "mqtt":
                return tool_result(mqtt_read_retained(cfg, "apps/active"))
            status, body = http_request(cfg, "GET", "/api/v1/device")
            if status >= 400:
                raise AwtrixError(explain_http_failure(status, body, "/api/v1/device"))
            try:
                current = json.loads(body).get("currentApp")
            except json.JSONDecodeError as exc:
                raise AwtrixError("the clock answered with something that is not JSON") from exc
            return tool_result({"ok": True, "transport": "http", "app": current})
        if cfg.transport == "mqtt":
            if what in {"device", "settings", "capabilities"}:
                return tool_result(mqtt_read_retained(cfg, what))
            raise AwtrixError(f"{what} has no MQTT state topic; use HTTP")
        return tool_result(_http(cfg, "GET", paths[what]))
    except AwtrixError as exc:
        return _fail(exc)


# -- icons -----------------------------------------------------------------
def awtrix_icons(args: Dict[str, Any], **_: Any) -> str:
    """List, create, upload, rename or delete icons on the clock."""
    try:
        cfg = _config(args)
        if cfg.transport == "mqtt":
            raise AwtrixError("icons are managed over HTTP only")
        action = (args.get("action") or "list").lower()

        if action == "list":
            return tool_result(_http(cfg, "GET", "/api/v1/files?dir=/ICONS"))

        if action == "generate":
            shape = str(args.get("shape") or "dot").lower()
            frames = max(1, min(int(args.get("frames") or 8), 16))
            delay_ms = max(20, min(int(args.get("delay_ms") or 60), 1000))
            colour = canvas.parse_color(str(args.get("color") or "#FFFFFF"))
            if shape == "flames":
                grids = [canvas.draw_flames(index, frames) for index in range(frames)]
            elif shape == "confetti":
                grids = [canvas.draw_confetti(index, frames) for index in range(frames)]
            else:
                grids = [canvas.draw_shape(shape, colour)]
            content = canvas.encode_gif_frames(grids, delay_cs=max(2, delay_ms // 10))
            name = _check_name(str(args.get("name") or ("gen-" + shape)), "icon name") + ".gif"
            status, body = http_upload(cfg, "/api/v1/files?dir=/ICONS", name, content)
            if status >= 400:
                raise AwtrixError(explain_http_failure(status, body, "/api/v1/files"))
            return tool_result({"ok": True, "transport": "http", "status": status, "name": name,
                                "bytes": len(content), "frames": len(grids),
                                "preview": canvas.preview(grids[0])})

        if action == "upload":
            source = str(args.get("path") or "")
            if not source or not os.path.isfile(source):
                raise AwtrixError("upload needs an existing path to a PNG or GIF")
            with open(source, "rb") as handle:
                content = handle.read()
            name = _check_name(str(args.get("name") or os.path.basename(source)), "icon name")
            if not name.lower().endswith((".png", ".gif")):
                name += ".png"
            ctype = "image/gif" if name.lower().endswith(".gif") else "image/png"
            status, body = http_upload(cfg, "/api/v1/files?dir=/ICONS", name, content, ctype)
            if status >= 400:
                raise AwtrixError(explain_http_failure(status, body, "/api/v1/files"))
            return tool_result({"ok": True, "transport": "http", "status": status,
                                "name": name, "bytes": len(content)})

        if action == "delete":
            name = str(args.get("name") or "")
            if not ICON_FILE.match(name):
                raise AwtrixError("delete needs a file name like alarm.png")
            return tool_result(_http(cfg, "DELETE", f"/api/v1/files?path=/ICONS/{name}"))

        if action == "rename":
            name = str(args.get("name") or "")
            new = str(args.get("new_name") or "")
            if not ICON_FILE.match(name) or not ICON_FILE.match(new):
                raise AwtrixError("rename needs both name and new_name, ending in .png or .gif")
            return tool_result(_http(cfg, "POST", "/api/v1/icons/rename", {"from": name, "to": new}))

        raise AwtrixError("action must be list, generate, upload, delete or rename")
    except (AwtrixError, PayloadError, ValueError) as exc:
        return _fail(exc)


# -- mood ------------------------------------------------------------------
def awtrix_mood(args: Dict[str, Any], **_: Any) -> str:
    """Paint a mood (happy, angry, sad, busy, party, plain) from its template."""
    try:
        from .awtrix_prefs import data_dir as prefs_data_dir
        cfg = _config(args)
        mood = str(args.get("mood") or "plain").lower()
        payload = awtrix_moods.build(
            mood, prefs_data_dir(),
            text=args.get("text"), detail=args.get("detail"),
            source=args.get("source"), template=args.get("template"),
        )
        if args.get("hold") is not None:
            if args["hold"]:
                payload["hold"] = True
                payload.pop("durationMs", None)
            else:
                payload.pop("hold", None)
        if args.get("duration_ms") is not None:
            payload.pop("hold", None)
            payload["durationMs"] = int(args["duration_ms"])
        note = {"mood": mood, "stays": bool(payload.get("hold"))}
        if cfg.transport == "mqtt":
            return tool_result(_mqtt(cfg, "notify", payload, note))
        return tool_result(_http(cfg, "POST", "/api/v1/notifications", payload, note))
    except (AwtrixError, PayloadError, ValueError) as exc:
        return _fail(exc)


# -- sound -----------------------------------------------------------------
def awtrix_sound(args: Dict[str, Any], **_: Any) -> str:
    """Play or stop audio: stored MP3, melody, RTTTL, speech or radio."""
    try:
        cfg = _config(args)
        action = (args.get("action") or "play").lower()

        if action == "list":
            if cfg.transport == "mqtt":
                raise AwtrixError("the audio inventory has no MQTT topic; use HTTP")
            return tool_result(_http(cfg, "GET", "/api/v1/audio"))

        if action == "stop":
            if cfg.transport == "mqtt":
                raise AwtrixError("stopping audio has no MQTT topic; use HTTP")
            return tool_result(_http(cfg, "POST", "/api/v1/audio/stop"))

        if action != "play":
            raise AwtrixError("action must be play, stop or list")

        sound: Dict[str, Any] = {}
        for key in ("file", "rtttl", "song", "speech", "station"):
            if args.get(key):
                sound[key] = args[key]
        if args.get("loop"):
            sound["loop"] = True
        if not sound:
            raise AwtrixError("play needs one of: file, rtttl, song, speech, station")

        if cfg.transport == "mqtt":
            return tool_result(_mqtt(cfg, "audio/play", sound))
        return tool_result(_http(cfg, "POST", "/api/v1/audio/play", sound))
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

_DISPLAY_KEYS = {
    "text": {"type": "string", "description": "Text, or a list of {\"text\",\"color\"} fragments."},
    "text_case": {"type": "string", "enum": ["inherit", "upper", "asTyped"]},
    "font": {"type": "string", "description": "small, large, matrix-light6 or matrix-chunky8x6."},
    "color": {"type": "string", "description": 'Colour, e.g. "#FF8800"; sent as textColor because NG 1.3 rejects a bare color field.'},
    "text_color": {"type": "string", "description": 'Alias of color; also accepts "palette".'},
    "background_color": {"type": "string", "description": "Background colour."},
    "text_blink_ms": {"type": "integer", "description": "Blink period in ms; 0 is off."},
    "text_fade_ms": {"type": "integer", "description": "Fade period in ms; 0 is off."},
    "text_align": {"type": "string", "enum": ["start", "center", "end"]},
    "text_offset_x": {"type": "integer", "description": "Shift the text in pixels."},
    "text_in_front": {"type": "boolean", "description": "Draw text over charts and drawings."},
    "icon": {"type": "string", "description": "Icon file name or id, e.g. \"2422\" or gate-brown-anim.gif."},
    "icons": {"type": "array", "items": {"type": "string"}, "description": "Several icons."},
    "icon_mode": {"type": "string", "enum": ["fixed", "push", "pushOnce"]},
    "scroll": {"type": "object", "description": "Scroll object, e.g. {\"mode\":\"bounce\",\"speed\":50}."},
    "palette": {"type": "string", "description": "1-16 colours comma separated, or a palette name such as Lava or Rainbow."},
    "palette_blend": {"type": "boolean"},
    "palette_span": {"type": "integer", "description": "Pixels per palette run."},
    "palette_speed": {"type": "number", "description": "Palette runs per second."},
    "effect": {"type": "string", "description": "Background effect; names come from awtrix_info capabilities."},
    "effect_speed": {"type": "number", "description": "0.1-10.0 multiplier."},
    "overlay": {"type": "string", "description": "rain, snow, drizzle, storm, thunder or frost."},
    "draw": {"type": "array", "description": "Draw commands, e.g. [[\"rect\",0,0,32,8,\"#202020\"]].", "items": {"type": "array"}},
    "bar_chart": {"type": "array", "items": {"type": "number"}, "description": "Bar chart values."},
    "chart_color": {"type": "string"},
    "chart_autoscale": {"type": "boolean"},
    "progress": {"type": "integer", "description": "Progress bar 0-100."},
    "progress_color": {"type": "string"},
    "progress_track_color": {"type": "string"},
    "lifetime_ms": {"type": "integer", "description": "How long the app exists, in ms."},
    "lifetime_expiry": {"type": "string", "enum": ["remove", "mark"]},
}

_NOTIFY_KEYS = {
    "duration_ms": {"type": "integer", "description": "How long it stays on screen, in ms. Omit it with hold false for the firmware default."},
    "hold": {"type": "boolean", "description": "true keeps it until dismissed; false lets it expire."},
    "stack": {"type": "boolean", "description": "true queues it; false interrupts what is on screen."},
    "wakeup": {"type": "boolean", "description": "Wake the display for this message."},
    "sound": {"type": "object", "description": "Sound object: {\"file\"|\"rtttl\"|\"song\"|\"speech\"|\"station\"}."},
    "repeat": {"type": "integer", "description": "Repeat count; 0 is off."},
    "name": {"type": "string", "description": "Name, so it can be dismissed later."},
}

NOTIFY_SCHEMA = _schema(
    "awtrix_notify",
    "Show a notification on an AWTRIX NG clock: text, colour, icon, effect, chart, drawing, "
    "sound, and whether it stays on screen (hold) or expires (duration_ms).",
    {**_DISPLAY_KEYS, **_NOTIFY_KEYS, "transport": _TRANSPORT}, ["text"])

APP_SCHEMA = _schema(
    "awtrix_app",
    "Manage pushed apps: set one that stays in the rotation with every display key, delete it, "
    "or reorder the rotation.",
    {"name": {"type": "string", "description": "App name, [A-Za-z0-9_-]{1,32}."},
     "action": {"type": "string", "enum": ["set", "delete", "order"], "description": "Default set."},
     "order": {"type": "array", "items": {"type": "string"}, "description": "For action=order: app names in order."},
     **_DISPLAY_KEYS, "transport": _TRANSPORT}, ["action"])

CONTROL_SCHEMA = _schema(
    "awtrix_control",
    "Control the clock: power, brightness, overlay, rotation, active app, dismiss, sleep, "
    "reboot, mood light and the three indicators.",
    {"action": {"type": "string", "enum": ["power", "brightness", "overlay", "next", "previous",
                                           "switch", "dismiss", "sleep", "reboot", "moodlight", "indicator"]},
     "value": {"type": "string", "description": "power true/false · brightness 0-255 · overlay name or empty · switch app name · dismiss name or active · sleep ms · moodlight colour or off · indicator 1-3"},
     "color": {"type": "string", "description": "For indicator: colour, or off."},
     "blink_ms": {"type": "integer", "description": "For indicator: blink period."},
     "fade_ms": {"type": "integer", "description": "For indicator: fade period."},
     "brightness": {"type": "integer", "description": "For moodlight: 0-255."},
     "transport": _TRANSPORT}, ["action"])

INFO_SCHEMA = _schema(
    "awtrix_info",
    "Read the clock: device, settings, capabilities (valid effects, overlays, palettes, fonts), "
    "active app, app list, icons or audio.",
    {"what": {"type": "string", "enum": ["device", "settings", "capabilities", "app", "apps", "icons", "audio"]},
     "transport": _TRANSPORT}, [])

ICONS_SCHEMA = _schema(
    "awtrix_icons",
    "Icons on the clock: list them, generate one from a shape (check, cross, alert, heart, dot, "
    "arrows, border, barsN), upload a PNG/GIF, rename or delete.",
    {"action": {"type": "string", "enum": ["list", "generate", "upload", "delete", "rename"]},
     "shape": {"type": "string", "description": "For generate: check, cross, alert, heart, dot, arrow_up/down/left/right, border, barsN, or the animated flames and confetti."},
     "frames": {"type": "integer", "description": "For animated shapes: number of frames (default 8, max 16)."},
     "delay_ms": {"type": "integer", "description": "For animated shapes: frame delay in ms (default 60)."},
     "color": {"type": "string", "description": "For generate: colour, e.g. #FF0000."},
     "name": {"type": "string", "description": "Icon file name (generate adds .png); current name for delete and rename."},
     "new_name": {"type": "string", "description": "For rename."},
     "path": {"type": "string", "description": "For upload: local path to a PNG or GIF."}}, ["action"])

SOUND_SCHEMA = _schema(
    "awtrix_sound",
    "Audio: play a stored MP3, a melody, an RTTTL string, speech or a radio station; stop; list.",
    {"action": {"type": "string", "enum": ["play", "stop", "list"]},
     "file": {"type": "string", "description": "Stored MP3 or melody name."},
     "rtttl": {"type": "string", "description": "RTTTL string, up to 512 chars."},
     "song": {"type": "string", "description": "Synth song text."},
     "speech": {"type": "string", "description": "Text to read aloud (needs a voice)."},
     "station": {"type": "string", "description": "Radio station name, index or stream URL."},
     "loop": {"type": "boolean", "description": "Repeat until stopped."},
     "transport": _TRANSPORT}, ["action"])

MOOD_SCHEMA = _schema(
    "awtrix_mood",
    "Paint a mood on the clock from its configured template: happy (success), angry "
    "(failure, holds until dismissed), sad (warning), busy, party or plain. Wording, "
    "colour, icon and timing come from templates.json.",
    {"mood": {"type": "string", "enum": ["happy", "angry", "sad", "busy", "party", "plain"]},
     "text": {"type": "string", "description": "Main word; fills {{text}}."},
     "detail": {"type": "string", "description": "Detail; fills {{detail}}."},
     "source": {"type": "string", "description": "Who reports it (ci, monitor, plugin); fills {{source}}."},
     "template": {"type": "string", "description": "Override the stored template for this call, e.g. \"{{source}} {{text}}\"."},
     "hold": {"type": "boolean", "description": "Force staying or force expiring, overriding the mood."},
     "duration_ms": {"type": "integer", "description": "Force a duration, overriding the mood."},
     "transport": _TRANSPORT}, ["mood"])
