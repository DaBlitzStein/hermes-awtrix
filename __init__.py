"""awtrix — notifications and pushed apps for an AWTRIX NG clock.

Four tools over one transport layer: `awtrix_notify`, `awtrix_app`,
`awtrix_control` and `awtrix_info`. HTTP and MQTT are both supported, and the
tools report whether the clock answered (`confirmed`) instead of assuming a
publish landed.
"""

from __future__ import annotations

from . import awtrix_tools as _t

TOOLSET = "awtrix"

_TOOLS = (
    ("awtrix_notify", _t.NOTIFY_SCHEMA, _t.awtrix_notify, "📟"),
    ("awtrix_app", _t.APP_SCHEMA, _t.awtrix_app, "🧩"),
    ("awtrix_control", _t.CONTROL_SCHEMA, _t.awtrix_control, "🎛️"),
    ("awtrix_info", _t.INFO_SCHEMA, _t.awtrix_info, "ℹ️"),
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
