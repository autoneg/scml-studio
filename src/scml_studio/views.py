"""Named view presets for the World graph: what drives node colour, size, label, rings and bars,
and edge width and colour. Kept in `<studio home>/view_presets.json` as {name: settings}."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .library import home

__all__ = ["load", "save", "remove", "path"]

FILE = "view_presets.json"


def path() -> Path:
    return home() / FILE


def load() -> dict[str, dict[str, Any]]:
    try:
        with open(path()) as f:
            data = json.load(f)
        return {str(k): v for k, v in (data.get("presets") or {}).items() if isinstance(v, dict)}
    except Exception:
        return {}


def _write(presets: dict[str, dict[str, Any]]) -> None:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with open(tmp, "w") as f:
        json.dump(dict(presets=presets), f, indent=1)
    tmp.replace(p)


def save(name: str, settings: dict[str, Any]) -> dict[str, dict[str, Any]]:
    name = name.strip()
    if not name:
        raise ValueError("A preset needs a name")
    presets = load()
    presets[name] = settings
    _write(presets)
    return presets


def remove(name: str) -> dict[str, dict[str, Any]]:
    presets = load()
    presets.pop(name, None)
    _write(presets)
    return presets
