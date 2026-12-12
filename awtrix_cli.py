"""The notification menu: `hermes awtrix` and `/awtrix` in any chat.

Both surfaces share one implementation so the CLI and the chat cannot drift.
The menu is a plain list with a checkbox per category; `on`/`off` toggle,
`set` changes how a category looks, `test` sends a sample to the clock.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from . import awtrix_moods
from . import awtrix_prefs as prefs_mod
from . import awtrix_tools as T

USAGE = (
    "awtrix list | on <category> | off <category> | mute | unmute | "
    "set <category> key=value ... | test <category> | mood [name] [text] | "
    "template <mood> <template> | icons"
)

SETTABLE = {"color", "icon", "hold", "duration_ms"}


def _prefs() -> Dict[str, Any]:
    return prefs_mod.load(prefs_mod.data_dir())


def _known(category: str) -> str:
    if category not in prefs_mod.CATEGORIES:
        raise SystemExit(f"unknown category: {category}. Known: {', '.join(prefs_mod.CATEGORIES)}")
    return category


def menu_text() -> str:
    return "\n".join(prefs_mod.menu_lines(_prefs()))


def set_enabled(category: str, value: bool) -> str:
    _known(category)
    prefs = _prefs()
    prefs["categories"][category]["enabled"] = value
    prefs_mod.save(prefs_mod.data_dir(), prefs)
    return f"{category}: {'on' if value else 'off'}"


def set_global(key: str, value: bool) -> str:
    prefs = _prefs()
    prefs["global"][key] = value
    prefs_mod.save(prefs_mod.data_dir(), prefs)
    return f"{key}: {'on' if value else 'off'}"


def set_values(category: str, pairs: List[str]) -> str:
    _known(category)
    prefs = _prefs()
    entry = prefs["categories"][category]
    applied = []
    for pair in pairs:
        if "=" not in pair:
            raise SystemExit(f"expected key=value, got {pair}")
        key, _, raw = pair.partition("=")
        key = key.strip()
        if key not in SETTABLE:
            raise SystemExit(f"can set: {', '.join(sorted(SETTABLE))}")
        if key == "hold":
            value: Any = raw.strip().lower() in {"1", "true", "yes", "on"}
        elif key == "duration_ms":
            value = int(raw)
        else:
            value = raw
        entry[key] = value
        applied.append(f"{key}={value}")
    prefs_mod.save(prefs_mod.data_dir(), prefs)
    return f"{category}: " + ", ".join(applied)


def test_category(category: str) -> str:
    _known(category)
    prefs = _prefs()
    entry = prefs["categories"][category]
    args: Dict[str, Any] = {
        "text": category.upper()[:10],
        "color": entry.get("color") or "#FFFFFF",
        "duration_ms": int(entry.get("duration_ms") or 4000),
    }
    if entry.get("icon"):
        args["icon"] = entry["icon"]
    if entry.get("hold"):
        args["hold"] = True
        args.pop("duration_ms", None)
    out = json.loads(T.awtrix_notify(args))
    if out.get("error"):
        return f"test {category}: {out['error']}"
    return f"test {category}: enviado ({out.get('transport')}, ok={bool(out.get('ok') or out.get('confirmed'))})"


def test_mood(mood: str, text: Optional[str] = None) -> str:
    out = json.loads(T.awtrix_mood({"mood": mood, "text": text}))
    if out.get("error"):
        return f"mood {mood}: {out['error']}"
    return f"mood {mood}: {out.get('text', '')} ({out.get('transport')})"


def set_template(mood: str, template: str) -> str:
    from . import awtrix_config
    data = awtrix_moods.load(prefs_mod.data_dir())
    if mood not in data["moods"]:
        return f"unknown mood: {mood}. Known: {', '.join(sorted(data['moods']))}"
    try:
        awtrix_config.set(f"mood_{mood}_template", template)
        return f"{mood} template: {template} (Hermes config)"
    except Exception:
        data["moods"][mood]["template"] = template
        awtrix_moods.save(prefs_mod.data_dir(), data)
        return f"{mood} template: {template} (templates.json)"


def list_icons() -> str:
    out = json.loads(T.awtrix_info({"what": "icons"}))
    if out.get("error"):
        return f"icons: {out['error']}"
    try:
        files = json.loads(out.get("response", "{}")).get("files", [])
    except json.JSONDecodeError:
        return "icons: respuesta inesperada del reloj"
    usable = [f for f in files if str(f.get("name", "")).lower().endswith((".gif", ".jpg", ".jpeg"))]
    if not usable:
        return "no hay iconos .gif/.jpg en el reloj; genera uno con `awtrix_moods` o awtrix_icons"
    lines = ["iconos compatibles en /ICONS:"]
    for entry in usable:
        lines.append(f"  {entry['name']:<30} {entry.get('size', 0):>7} B")
    return "\n".join(lines)


def run(raw: str) -> str:
    """One entry point for the CLI and the chat command."""
    parts = (raw or "").strip().split()
    if not parts:
        return menu_text()
    action, rest = parts[0].lower(), parts[1:]

    try:
        if action in {"list", "menu"}:
            return menu_text()
        if action in {"on", "off"}:
            if not rest:
                return USAGE
            return set_enabled(rest[0].lower(), action == "on")
        if action == "mute":
            return set_global("quiet", True)
        if action == "unmute":
            return set_global("quiet", False)
        if action == "set":
            if len(rest) < 2:
                return USAGE
            return set_values(rest[0].lower(), rest[1:])
        if action == "test":
            if not rest:
                return USAGE
            return test_category(rest[0].lower())
        if action == "mood":
            if not rest:
                return "\n".join(awtrix_moods.menu_lines(prefs_mod.data_dir()))
            return test_mood(rest[0].lower(), " ".join(rest[1:]) or None)
        if action == "icons":
            return list_icons()
        if action == "template":
            if len(rest) < 2:
                return "usage: awtrix template <mood> <template with {{text}}>"
            return set_template(rest[0].lower(), " ".join(rest[1:]))
        return USAGE
    except SystemExit as exc:  # argparse-style errors read as text here
        return str(exc)


# -- CLI -------------------------------------------------------------------
def setup_cli(parser) -> None:
    parser.add_argument("action", nargs="?", default="list",
                        choices=["list", "on", "off", "set", "test", "mute", "unmute",
                                 "mood", "template", "icons"])
    parser.add_argument("category", nargs="?", help="category name (see `hermes awtrix list`)")
    parser.add_argument("values", nargs="*", help="for set: key=value pairs")


def handle_cli(args) -> None:
    action = getattr(args, "action", "list") or "list"
    pieces = [action]
    if getattr(args, "category", None):
        pieces.append(args.category)
    pieces.extend(getattr(args, "values", []) or [])
    print(run(" ".join(pieces)))


# -- chat command ----------------------------------------------------------
def awtrix_command(raw_args: str = "") -> str:
    return run(raw_args)
