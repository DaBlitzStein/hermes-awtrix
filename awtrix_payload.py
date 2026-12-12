"""Payload building for AWTRIX NG, in one place.

The firmware rejects the whole body on a single unknown key, so every key the
tools accept is mapped here explicitly: snake_case in the tool schema, camelCase
on the wire. Nothing is forwarded by guessing.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

# tool argument -> wire key
KEYS: Dict[str, str] = {
    # text
    "text": "text",
    "text_case": "textCase",
    "font": "font",
    "color": "textColor",
    "text_color": "textColor",
    "background_color": "backgroundColor",
    "text_blink_ms": "textBlinkMs",
    "text_fade_ms": "textFadeMs",
    "text_align": "textAlign",
    "text_offset_x": "textOffsetX",
    "text_in_front": "textInFront",
    "scroll": "scroll",
    # icon
    "icon": "icon",
    "icons": "icons",
    "icon_mode": "iconMode",
    # palette
    "palette": "palette",
    "palette_blend": "paletteBlend",
    "palette_span": "paletteSpan",
    "palette_speed": "paletteSpeed",
    # effects and overlay
    "effect": "effect",
    "effect_speed": "effectSpeed",
    "overlay": "overlay",
    # graphics
    "draw": "draw",
    "bar_chart": "barChart",
    "chart_color": "chartColor",
    "chart_autoscale": "chartAutoscale",
    "progress": "progress",
    "progress_color": "progressColor",
    "progress_track_color": "progressTrackColor",
    # lifetime
    "lifetime_ms": "lifetimeMs",
    "lifetime_expiry": "lifetimeExpiry",
}

# Keys only a notification accepts.
NOTIFY_ONLY = {
    "duration_ms": "durationMs",
    "hold": "hold",
    "stack": "stack",
    "wakeup": "wakeup",
    "sound": "sound",
    "repeat": "repeat",
    "name": "name",
}

_INT_KEYS = {
    "textBlinkMs", "textFadeMs", "textOffsetX", "paletteSpan", "progress",
    "lifetimeMs", "durationMs", "repeat",
}
_FLOAT_KEYS = {"effectSpeed", "paletteSpeed"}
_BOOL_KEYS = {
    "textInFront", "paletteBlend", "chartAutoscale", "hold", "stack", "wakeup",
}


class PayloadError(ValueError):
    """The arguments cannot be turned into a payload the firmware accepts."""


def build(args: Dict[str, Any], *, notification: bool = False) -> Dict[str, Any]:
    """Map tool arguments onto wire keys, keeping only what was provided."""
    table = dict(KEYS)
    if notification:
        table.update(NOTIFY_ONLY)

    payload: Dict[str, Any] = {}
    for source, wire in table.items():
        value = args.get(source)
        if value is None:
            continue
        if wire in _INT_KEYS:
            try:
                value = int(value)
            except (TypeError, ValueError) as exc:
                raise PayloadError(f"{source} must be a whole number") from exc
        elif wire in _FLOAT_KEYS:
            try:
                value = float(value)
            except (TypeError, ValueError) as exc:
                raise PayloadError(f"{source} must be a number") from exc
        elif wire in _BOOL_KEYS and not isinstance(value, bool):
            value = str(value).strip().lower() in {"1", "true", "yes", "on"}
        elif wire == "palette" and isinstance(value, str) and "," in value:
            # "Lava" stays a palette name; a comma list becomes colour stops.
            value = [part.strip() for part in value.split(",") if part.strip()]
        payload[wire] = value

    if not notification and not payload:
        # An empty PUT is not a delete on HTTP in NG; say so instead of sending it.
        raise PayloadError("nothing to show: pass at least text, icon, draw or a chart")

    if "text" in payload and not isinstance(payload["text"], (str, list)):
        raise PayloadError("text must be a string or a list of coloured fragments")
    return payload


def held(args: Dict[str, Any]) -> bool:
    """A notification stays on screen when hold is true or no duration was given."""
    if args.get("hold") is not None:
        return bool(args["hold"])
    if args.get("duration_ms") not in (None, 0):
        return False
    return True
