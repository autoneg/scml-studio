"""Finding agent classes: the built-in scml agents plus anything importable by name."""

from __future__ import annotations

import importlib
import inspect
from functools import lru_cache
from typing import Any

__all__ = ["builtin_agents", "resolve", "world_class", "WORLDS", "user_path_setup", "child_env"]


def user_path_setup() -> None:
    """Make agents in the launch directory importable (console scripts do not add it)."""
    import os
    import sys

    cwd = os.getcwd()
    if cwd not in sys.path:
        sys.path.insert(0, cwd)


def child_env() -> dict[str, str]:
    """Environment for worker processes: the launch directory on PYTHONPATH."""
    import os

    env = dict(os.environ)
    parts = [os.getcwd()] + [x for x in env.get("PYTHONPATH", "").split(os.pathsep) if x]
    env["PYTHONPATH"] = os.pathsep.join(dict.fromkeys(parts))
    return env

# short name -> (world class import path, agent module, agent base class)
WORLDS: dict[str, tuple[str, str, str]] = {
    "oneshot": ("scml.oneshot.world.SCML2024OneShotWorld", "scml.oneshot.agents", "scml.oneshot.agent.OneShotAgent"),
    "std": ("scml.std.world.SCML2024StdWorld", "scml.std.agents", "scml.std.agent.StdAgent"),
}


def _import(path: str) -> Any:
    user_path_setup()
    mod, _, name = path.rpartition(".")
    return getattr(importlib.import_module(mod), name)


def world_class(kind: str):
    if kind not in WORLDS:
        raise ValueError(f"Unknown world kind {kind!r}; use one of {sorted(WORLDS)}")
    return _import(WORLDS[kind][0])


@lru_cache
def builtin_agents(kind: str) -> list[dict[str, str]]:
    """The agents shipped with scml for this world kind, as {name, path}."""
    _, modname, basename = WORLDS[kind]
    mod = importlib.import_module(modname)
    base = _import(basename)
    out = []
    for name in getattr(mod, "__all__", dir(mod)):
        obj = getattr(mod, name, None)
        if inspect.isclass(obj) and issubclass(obj, base) and obj is not base and not inspect.isabstract(obj):
            if name.startswith(("Placeholder", "Test")):
                continue
            out.append(dict(name=name, path=f"{obj.__module__}.{obj.__qualname__}"))
    return sorted(out, key=lambda d: d["name"])


def resolve(name: str, kind: str = "oneshot") -> type:
    """A class from a full import path, or a built-in agent's short name."""
    name = name.strip()
    if "." in name:
        return _import(name)
    for a in builtin_agents(kind):
        if a["name"] == name:
            return _import(a["path"])
    raise ValueError(f"Cannot find agent {name!r}. Use a built-in name or a full import path like mypkg.MyAgent")
