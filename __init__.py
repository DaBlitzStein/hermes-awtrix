"""awtrix — the clock as part of Hermes: tools, system notifications and a menu.

Six tools (`awtrix_notify`, `awtrix_app`, `awtrix_control`, `awtrix_info`,
`awtrix_icons`, `awtrix_sound`), a bridge that turns chosen Hermes events into
panel messages, and `/awtrix` (plus `hermes awtrix`) to choose which ones.
"""

from __future__ import annotations

import logging

from . import awtrix_tools as _t

TOOLSET = "awtrix"
log = logging.getLogger("hermes.plugins.awtrix")

_TOOLS = (
    ("awtrix_notify", _t.NOTIFY_SCHEMA, _t.awtrix_notify, "📟"),
    ("awtrix_app", _t.APP_SCHEMA, _t.awtrix_app, "🧩"),
    ("awtrix_control", _t.CONTROL_SCHEMA, _t.awtrix_control, "🎛️"),
    ("awtrix_info", _t.INFO_SCHEMA, _t.awtrix_info, "ℹ️"),
    ("awtrix_icons", _t.ICONS_SCHEMA, _t.awtrix_icons, "🎨"),
    ("awtrix_sound", _t.SOUND_SCHEMA, _t.awtrix_sound, "🔔"),
    ("awtrix_mood", _t.MOOD_SCHEMA, _t.awtrix_mood, "🙂"),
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

    from . import awtrix_bridge, awtrix_cli, awtrix_config, awtrix_prefs

    awtrix_config.bind(ctx)

    try:
        awtrix_bridge.register(ctx, awtrix_prefs.data_dir())
    except Exception as exc:  # a broken hook must not stop the tools loading
        log.warning("awtrix: hooks not registered: %s", exc)

    try:
        ctx.register_cli_command(
            name="awtrix",
            help="Choose which Hermes events reach the clock",
            description="Notification menu for the awtrix plugin: list, on, off, set, test, mute.",
            setup_fn=awtrix_cli.setup_cli,
            handler_fn=awtrix_cli.handle_cli,
        )
    except Exception as exc:
        log.debug("awtrix: CLI not registered: %s", exc)

    try:
        ctx.register_command(
            "awtrix",
            handler=awtrix_cli.awtrix_command,
            description="Which Hermes events reach the clock: list, on <cat>, off <cat>, set, test, mute, mood, template",
            args_hint="list | on <cat> | off <cat> | set <cat> key=value | test <cat> | mute | mood <name> | template <mood> <text>",
        )
    except Exception as exc:
        log.debug("awtrix: chat command not registered: %s", exc)

    try:
        from .awtrix_transport import _secret
        port = int(_secret("AWTRIX_WEBHOOK_PORT", "") or 0)
        if port > 0:
            from . import awtrix_webhook
            awtrix_webhook.start(
                port,
                _secret("AWTRIX_WEBHOOK_BIND", "") or "127.0.0.1",
                _secret("AWTRIX_WEBHOOK_TOKEN", "") or "",
                awtrix_prefs.data_dir(),
            )
    except Exception as exc:
        log.warning("awtrix: webhook not started: %s", exc)


__all__ = ["register"]
