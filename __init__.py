"""awtrix — notifications, apps, icons and control for an AWTRIX NG clock.

Six tools over one transport layer: `awtrix_notify`, `awtrix_app`,
`awtrix_control`, `awtrix_info`, `awtrix_icons` and `awtrix_sound`. HTTP and
MQTT are both supported; the MQTT path reports whether the clock itself answered.
"""

from __future__ import annotations

from . import awtrix_tools as _t

TOOLSET = "awtrix"

_TOOLS = (
    ("awtrix_notify", _t.NOTIFY_SCHEMA, _t.awtrix_notify, "📟"),
    ("awtrix_app", _t.APP_SCHEMA, _t.awtrix_app, "🧩"),
    ("awtrix_control", _t.CONTROL_SCHEMA, _t.awtrix_control, "🎛️"),
    ("awtrix_info", _t.INFO_SCHEMA, _t.awtrix_info, "ℹ️"),
    ("awtrix_icons", _t.ICONS_SCHEMA, _t.awtrix_icons, "🎨"),
    ("awtrix_sound", _t.SOUND_SCHEMA, _t.awtrix_sound, "🔔"),
)


def register(ctx) -> None:
    """Plugin entry point — called by the Hermes plugin loader."""
    for name, schema, handler, emoji in _TOOLS:
        ctx.register_tool(
            name=name,
            toolset=TOOLSET,
            schema=schema,
            handler=handler,
            check_fn=_t.awtrix_configured,
            emoji=emoji,
            description=schema["description"],
        )


__all__ = ["register"]
