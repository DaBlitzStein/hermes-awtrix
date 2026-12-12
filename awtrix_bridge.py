"""Hermes events → the clock, with the preferences as the gate.

Every hook is registered once; the callback reads the preferences on each event,
so toggling a category in the menu takes effect immediately. Sending happens on
a daemon thread with a per-category minimum interval: a slow clock must never
hold the agent, and a busy category must never flood the panel.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from . import awtrix_prefs as prefs_mod
from . import awtrix_tools as T

log = logging.getLogger("hermes.plugins.awtrix")

_last_sent: Dict[str, float] = {}
_lock = threading.Lock()


def _short(value: Any, limit: int = 12) -> str:
    text = str(value or "").strip().replace("\n", " ")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _compose(hook: str, payload: Dict[str, Any]) -> Optional[str]:
    """One short line per event: the panel fits about eight characters comfortably."""
    if hook == "pre_approval_request":
        return "APROBAR " + _short(payload.get("pattern_key") or payload.get("description"), 8)
    if hook == "on_human_input_request":
        return "PIDE " + _short(payload.get("kind"), 8)
    if hook == "on_session_start":
        return "SESION"
    if hook == "on_session_end":
        return "FIN SES."
    if hook == "post_gateway_admission":
        return "MSG " + _short(payload.get("platform"), 8)
    if hook == "post_tool_call":
        return "TOOL " + _short(payload.get("function_name") or payload.get("tool"), 8)
    if hook == "api_request_error":
        return "ERROR " + _short(payload.get("provider") or payload.get("status_code"), 8)
    if hook == "kanban_task_completed":
        return "KANBAN OK"
    if hook == "kanban_task_blocked":
        return "KANBAN !"
    if hook == "subagent_start":
        return "SUBAGENTE"
    if hook == "subagent_stop":
        return "SUBAG. FIN"
    if hook == "agent_loop_stopped":
        return "PARADO"
    if hook == "post_compaction":
        return "COMPACTO"
    if hook == "post_curator_run":
        return "CURADOR"
    return None


def _deliver(category: str, text: str, settings: Dict[str, Any]) -> None:
    args: Dict[str, Any] = {"text": text, "color": settings.get("color") or "#FFFFFF"}
    if settings.get("icon"):
        args["icon"] = settings["icon"]
    if settings.get("hold"):
        args["hold"] = True
    elif settings.get("duration_ms"):
        args["duration_ms"] = int(settings["duration_ms"])
    try:
        out = json.loads(T.awtrix_notify(args))
    except Exception as exc:  # never let a notification break the agent
        log.debug("awtrix %s: send failed: %s", category, exc)
        return
    if isinstance(out, dict) and out.get("error"):
        log.debug("awtrix %s: %s", category, out["error"])


def make_callback(category: str, hook: str, data_dir: Path) -> Callable[..., None]:
    def callback(**payload: Any) -> None:
        try:
            prefs = prefs_mod.load(data_dir)
            if not prefs_mod.enabled(prefs, category):
                return
            now = time.monotonic()
            interval = float(prefs["global"].get("min_interval_s") or 0)
            with _lock:
                if now - _last_sent.get(category, 0.0) < interval:
                    return
                _last_sent[category] = now
            text = _compose(hook, payload)
            if not text:
                return
            settings = prefs["categories"][category]
            threading.Thread(
                target=_deliver, args=(category, text, dict(settings)),
                daemon=True, name=f"awtrix-{category}",
            ).start()
        except Exception as exc:  # fail-open, always
            log.debug("awtrix hook %s failed: %s", hook, exc)

    return callback


def register(ctx, data_dir: Path) -> None:
    """Subscribe every category's hooks. Preferences decide at event time."""
    registered = 0
    for category, meta in prefs_mod.CATEGORIES.items():
        for hook in meta["hooks"]:
            try:
                ctx.register_hook(hook, make_callback(category, hook, data_dir))
                registered += 1
            except Exception as exc:
                log.debug("awtrix: cannot register %s: %s", hook, exc)
    log.debug("awtrix: %d hook(s) registered", registered)
