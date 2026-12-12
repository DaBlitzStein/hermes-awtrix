"""Moods and message templates.

One vocabulary for both the tool and the webhook: a mood (`happy`, `angry`,
`sad`, `busy`, `party`, `plain`) carries a template, a colour, an icon and how
long it stays. Everything is editable in `templates.json`, so the wording lives
in configuration, not in code.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Optional

PLACEHOLDER = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")

DEFAULT_MOODS: Dict[str, Dict[str, Any]] = {
    "happy": {
        "template": "{{text}}",
        "text": "OK",
        "color": "#00FF00",
        "icon": "gen-check.gif",
        "hold": False,
        "duration_ms": 4000,
        "effect": "",
        "sound": "",
    },
    "angry": {
        "template": "{{text}}",
        "text": "FALLO",
        "color": "#FF2020",
        "icon": "gen-cross.gif",
        "hold": True,
        "duration_ms": 0,
        "effect": "",
        "sound": "",
    },
    "sad": {
        "template": "{{text}}",
        "text": "AVISO",
        "color": "#FFB000",
        "icon": "gen-alert.gif",
        "hold": False,
        "duration_ms": 6000,
        "effect": "",
        "sound": "",
    },
    "busy": {
        "template": "{{text}}",
        "text": "TRABAJANDO",
        "color": "#00AAFF",
        "icon": "",
        "hold": False,
        "duration_ms": 3000,
        "effect": "Matrix",
        "sound": "",
    },
    "party": {
        "template": "{{text}}",
        "text": "GENIAL",
        "color": "#FFD700",
        "icon": "gen-heart.gif",
        "hold": False,
        "duration_ms": 6000,
        "effect": "Fireworks",
        "sound": "",
    },
    "plain": {
        "template": "{{text}}",
        "text": "",
        "color": "#FFFFFF",
        "icon": "",
        "hold": False,
        "duration_ms": 4000,
        "effect": "",
        "sound": "",
    },
}

GLOBAL_DEFAULTS = {"max_chars": 20}


def config_path(data_dir: Path) -> Path:
    return Path(data_dir) / "templates.json"


def defaults() -> Dict[str, Any]:
    return {"global": dict(GLOBAL_DEFAULTS),
            "moods": {key: dict(value) for key, value in DEFAULT_MOODS.items()}}


def load(data_dir: Path) -> Dict[str, Any]:
    data = defaults()
    path = config_path(data_dir)
    if not path.exists():
        return data
    try:
        stored = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return data
    if isinstance(stored.get("global"), dict):
        data["global"].update({k: stored["global"][k] for k in GLOBAL_DEFAULTS if k in stored["global"]})
    for key, value in (stored.get("moods") or {}).items():
        if isinstance(value, dict):
            data["moods"].setdefault(key, {}).update(value)
    return data


def save(data_dir: Path, data: Dict[str, Any]) -> None:
    path = config_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")


def render(template: str, variables: Dict[str, Any]) -> str:
    """Substitute {{name}}; unknown names collapse to empty rather than literal braces."""
    def replace(match: "re.Match[str]") -> str:
        value = variables.get(match.group(1))
        return "" if value is None else str(value)

    return PLACEHOLDER.sub(replace, template or "").strip()


def build(mood: str, data_dir: Path, *, text: Optional[str] = None,
          detail: Optional[str] = None, source: Optional[str] = None,
          template: Optional[str] = None) -> Dict[str, Any]:
    """Turn a mood plus context into arguments for awtrix_notify."""
    data = load(data_dir)
    entry = data["moods"].get(mood)
    if entry is None:
        raise ValueError(f"unknown mood: {mood}. Known: {', '.join(sorted(data['moods']))}")

    chosen = template or entry.get("template") or "{{text}}"
    rendered = render(chosen, {
        "text": text if text is not None else entry.get("text", ""),
        "detail": detail or "",
        "source": source or "",
        "mood": mood,
    })

    limit = int(data["global"].get("max_chars") or 20)
    if len(rendered) > limit:
        rendered = rendered[: max(limit - 1, 1)] + "…"
    if not rendered:
        rendered = entry.get("text") or mood.upper()

    # The wire key is textColor: NG 1.3 rejects a bare `color` (verified on 1.3.0).
    args: Dict[str, Any] = {"text": rendered, "textColor": entry.get("color") or "#FFFFFF"}
    if entry.get("icon"):
        args["icon"] = entry["icon"]
    if entry.get("hold"):
        args["hold"] = True
    elif entry.get("duration_ms"):
        args["durationMs"] = int(entry["duration_ms"])
    if entry.get("effect"):
        args["effect"] = entry["effect"]
    if entry.get("sound"):
        args["sound"] = {"file": entry["sound"]}
    return args


def menu_lines(data_dir: Path) -> list:
    data = load(data_dir)
    lines = []
    for key, entry in sorted(data["moods"].items()):
        hold = " hold" if entry.get("hold") else ""
        lines.append(f"  {key.ljust(7)} {entry.get('color'):<8} {entry.get('template')!r}{hold}")
    return lines
