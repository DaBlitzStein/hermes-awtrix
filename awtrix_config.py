"""Bridge to Hermes's own plugin settings.

The settings editor (`hermes plugins config awtrix`) writes
`plugins.entries.awtrix.settings.*` in config.yaml. Those values win over the
JSON files, so the editor and the CLI cannot disagree: the JSON stays as the
place for the finer knobs the manifest does not declare.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

_get: Optional[Callable[..., Any]] = None


def bind(ctx) -> None:
    """Called once from register(); afterwards get() reads Hermes's config."""
    global _get
    try:
        _get = ctx.get_config
    except Exception:
        _get = None


def get(key: str, default: Any = None) -> Any:
    if _get is None:
        return default
    try:
        return _get(key, default)
    except Exception:
        return default


def set(key: str, value: Any) -> None:
    """Write one flat setting into the plugin's config subtree."""
    from hermes_cli.plugins_state import save_plugin_setting
    save_plugin_setting("awtrix", (key,), value)


def bound() -> bool:
    return _get is not None
