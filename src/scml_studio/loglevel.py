"""How much a world records, so it can be visualized later.

- `summary`: stats and contracts (the production graph, scores, prices, insights)
- `negotiations`: + every negotiation with its offers (the negotiation list and traces)
- `full`: + each factory's utility function per step (utility plots, offer utilities)

Live worlds and experiments default to `full`. A tournament spec without a level means
`negotiations`, which is what scml tournaments saved before levels existed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

__all__ = ["LEVELS", "DEFAULT", "TOURNAMENT_DEFAULT", "apply", "level_of", "check", "LEVEL_FILE", "write_level", "read_level"]

LEVELS = ("summary", "negotiations", "full")
DEFAULT = "full"
TOURNAMENT_DEFAULT = "negotiations"
LEVEL_FILE = "studio-level.json"  # in world folders written by tournaments
_ATTR = "_studio_log_level"


def check(level: Any, default: str = DEFAULT) -> str:
    """A valid level (None means the default); raises ValueError otherwise."""
    if level in (None, ""):
        return default
    if level not in LEVELS:
        raise ValueError(f"Unknown log level {level!r}; use one of {', '.join(LEVELS)}")
    return str(level)


def apply(world, level: str | None) -> None:
    """Make a freshly built world record at this level."""
    level = check(level)
    setattr(world, _ATTR, level)
    if level == "summary":
        world.save_negotiations = False


def level_of(world) -> str:
    return getattr(world, _ATTR, DEFAULT)


def write_level(folder: Path, level: str) -> None:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / LEVEL_FILE, "w", encoding="utf-8") as f:
        json.dump(dict(log_level=level), f)


def read_level(folder: Path) -> str | None:
    try:
        with open(Path(folder) / LEVEL_FILE, encoding="utf-8") as f:
            return json.load(f).get("log_level")
    except Exception:
        return None
