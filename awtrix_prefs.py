"""Which Hermes events reach the clock, and how each one looks.

One JSON file per profile in the plugin's data directory. Categories are fixed
here; the bridge registers every hook once and consults these preferences on
each event, so a change applies without restarting the gateway.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

# category -> display metadata. `hooks` is what the bridge subscribes to.
CATEGORIES: Dict[str, Dict[str, Any]] = {
    "attention": {
        "label": "Attention and approvals",
        "hooks": ["pre_approval_request", "on_human_input_request"],
        "default": True,
        "color": "#FFB000",
        "icon": "alert.gif",
        "hold": False,
        "duration_ms": 8000,
    },
    "session": {
        "label": "Sessions starting and ending",
        "hooks": ["on_session_start", "on_session_end"],
        "default": False,
        "color": "#00AAFF",
        "icon": "",
        "hold": False,
        "duration_ms": 4000,
    },
    "message": {
        "label": "Incoming messages from channels",
        "hooks": ["post_gateway_admission"],
        "default": False,
        "color": "#00FF88",
        "icon": "",
        "hold": False,
        "duration_ms": 4000,
    },
    "tools": {
        "label": "Tool calls (noisy)",
        "hooks": ["post_tool_call"],
        "default": False,
        "color": "#888888",
        "icon": "",
        "hold": False,
        "duration_ms": 3000,
    },
    "errors": {
        "label": "Provider and API errors",
        "hooks": ["api_request_error"],
        "default": False,
        "color": "#FF4040",
        "icon": "",
        "hold": True,
        "duration_ms": 0,
    },
    "kanban": {
        "label": "Kanban tasks completed or blocked",
        "hooks": ["kanban_task_completed", "kanban_task_blocked"],
        "default": False,
        "color": "#B9A16B",
        "icon": "",
        "hold": False,
        "duration_ms": 6000,
    },
    "subagent": {
        "label": "Subagents starting and stopping",
        "hooks": ["subagent_start", "subagent_stop"],
        "default": False,
        "color": "#AA88FF",
        "icon": "",
        "hold": False,
        "duration_ms": 4000,
    },
    "interrupt": {
        "label": "Turns interrupted",
        "hooks": ["agent_loop_stopped"],
        "default": False,
        "color": "#FF8800",
        "icon": "",
        "hold": False,
        "duration_ms": 4000,
    },
    "compact": {
        "label": "Context compression",
        "hooks": ["post_compaction"],
        "default": False,
        "color": "#666666",
        "icon": "",
        "hold": False,
        "duration_ms": 3000,
    },
    "curator": {
        "label": "Curator runs",
        "hooks": ["post_curator_run"],
        "default": False,
        "color": "#666666",
        "icon": "",
        "hold": False,
        "duration_ms": 3000,
    },
}

GLOBAL_DEFAULTS = {
    "enabled": True,
    "min_interval_s": 3.0,
    "quiet": False,          # mute everything without losing the per-category choice
}


def defaults() -> Dict[str, Any]:
    return {
        "global": dict(GLOBAL_DEFAULTS),
        "categories": {
            key: {
                "enabled": meta["default"],
                "color": meta["color"],
                "icon": meta["icon"],
                "hold": meta["hold"],
                "duration_ms": meta["duration_ms"],
            }
            for key, meta in CATEGORIES.items()
        },
    }


def config_path(data_dir: Path) -> Path:
    return Path(data_dir) / "notifications.json"


def data_dir() -> Path:
    """Profile-scoped directory, the same one the CLI and the bridge agree on."""
    from hermes_constants import get_hermes_home
    path = get_hermes_home() / "plugin-data" / "awtrix"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _load_file(data_dir: Path) -> Dict[str, Any]:
    """Defaults merged with whatever the file has, so new categories appear."""
    prefs = defaults()
    path = config_path(data_dir)
    if not path.exists():
        return prefs
    try:
        stored = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return prefs
    if isinstance(stored.get("global"), dict):
        prefs["global"].update({k: stored["global"][k] for k in GLOBAL_DEFAULTS if k in stored["global"]})
    for key, values in (stored.get("categories") or {}).items():
        if key in prefs["categories"] and isinstance(values, dict):
            prefs["categories"][key].update(values)
    return prefs


def load(data_dir: Path) -> Dict[str, Any]:
    """File + Hermes config: the settings editor wins over the JSON."""
    prefs = _load_file(data_dir)
    from . import awtrix_config
    muted = awtrix_config.get("notifications_muted", None)
    if muted is not None:
        prefs["global"]["quiet"] = bool(muted)
    interval = awtrix_config.get("notifications_min_interval_s", None)
    if interval is not None:
        try:
            prefs["global"]["min_interval_s"] = float(interval)
        except (TypeError, ValueError):
            pass
    for key in prefs["categories"]:
        value = awtrix_config.get(f"notify_{key}", None)
        if value is not None:
            prefs["categories"][key]["enabled"] = bool(value)
    return prefs


def save(data_dir: Path, prefs: Dict[str, Any]) -> None:
    path = config_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(prefs, indent=2) + "\n")


def enabled(prefs: Dict[str, Any], category: str) -> bool:
    if not prefs["global"].get("enabled", True) or prefs["global"].get("quiet"):
        return False
    entry = prefs["categories"].get(category)
    return bool(entry and entry.get("enabled"))


def menu_lines(prefs: Dict[str, Any]) -> List[str]:
    lines = []
    state = "on" if prefs["global"].get("enabled") and not prefs["global"].get("quiet") else "off"
    lines.append(f"system notifications: {state} · min interval {prefs['global'].get('min_interval_s')}s")
    width = max(len(k) for k in CATEGORIES)
    for key, meta in CATEGORIES.items():
        entry = prefs["categories"][key]
        mark = "x" if entry.get("enabled") else " "
        hold = " hold" if entry.get("hold") else ""
        lines.append(f"  [{mark}] {key.ljust(width)}  {meta['label']}{hold}")
    return lines
