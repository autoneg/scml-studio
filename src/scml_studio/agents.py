"""Finding agent classes: the built-in scml agents plus anything importable by name."""

from __future__ import annotations

import importlib
import inspect
import pkgutil
from functools import lru_cache
from typing import Any

__all__ = ["builtin_agents", "resolve", "world_class", "WORLDS", "DEFAULT_YEAR", "NEW_YEAR", "new_year", "tracks", "track_info", "years", "user_path_setup", "child_env"]


def user_path_setup() -> None:
    """Make agents importable: the launch directory first, then your registered agents' folders.

    Console scripts do not add the launch directory. Registered folders are appended, so they
    never shadow an installed package of the same name.
    """
    import os
    import sys

    from .myagents import roots

    cwd = os.getcwd()
    if cwd not in sys.path:
        sys.path.insert(0, cwd)
    for r in roots():
        if r not in sys.path:
            sys.path.append(r)


def child_env() -> dict[str, str]:
    """Environment for worker processes: the launch directory and registered agents on PYTHONPATH."""
    import os

    from .myagents import roots

    env = dict(os.environ)
    parts = [os.getcwd()] + [x for x in env.get("PYTHONPATH", "").split(os.pathsep) if x] + roots()
    env["PYTHONPATH"] = os.pathsep.join(dict.fromkeys(parts))
    return env

# short name -> (world class import path, agent module, agent base class): the SCML 2024
# worlds. A spec without a year means these (saved specs, checkpoints and old links).
WORLDS: dict[str, tuple[str, str, str]] = {
    "oneshot": ("scml.oneshot.world.SCML2024OneShotWorld", "scml.oneshot.agents", "scml.oneshot.agent.OneShotAgent"),
    "std": ("scml.std.world.SCML2024StdWorld", "scml.std.agents", "scml.std.agent.StdAgent"),
}
DEFAULT_YEAR = 2024
NEW_YEAR = 2027  # what a new world, tournament or experiment uses when no year is chosen


def new_year(kind: str) -> int:
    """The year of a new run when none is given: SCML 2027 (the newest one if the installed scml lacks it)."""
    ys = years(kind)
    return NEW_YEAR if NEW_YEAR in ys or not ys else ys[-1]


TRACK_LABELS = {"oneshot": "OneShot", "std": "Standard"}


def _import(path: str) -> Any:
    user_path_setup()
    mod, _, name = path.rpartition(".")
    return getattr(importlib.import_module(mod), name)


def _runner_parts(fn) -> tuple[str | None, str | None]:
    """The world generator and score calculator an `anacYYYY_*` runner passes to negmas."""
    import re

    try:
        src = inspect.getsource(fn)
    except (OSError, TypeError):
        return None, None
    g = re.findall(r"world_generator=(\w+)", src)
    c = re.findall(r"score_calculator=(\w+)", src)
    return (g[0] if g else None), (c[0] if c else None)


@lru_cache
def tracks() -> tuple[dict[str, Any], ...]:
    """Every (track, year) the installed scml can run as a world *and* a tournament.

    Found by looking at scml itself: a world class `SCML<year>OneShotWorld` /
    `SCML<year>StdWorld` (or, for the 2020-2023 standard track, the older
    `scml.scml2020.SCML<year>World`) together with an `anac<year>_<track>` runner in
    `scml.utils` whose world generator and score calculator exist.
    """
    import scml.oneshot.world as ow
    import scml.scml2020.world as w20
    import scml.std.world as sw
    import scml.utils as su

    out = []
    years = sorted({int(n[4:8]) for n in dir(su) if n.startswith("anac") and n[4:8].isdigit()})
    for y in years:
        for track in ("oneshot", "std"):
            runner = getattr(su, f"anac{y}_{track}", None)
            if runner is None:
                continue
            gen, calc = _runner_parts(runner)
            if not gen or not calc or not hasattr(su, gen) or not hasattr(su, calc):
                continue
            if track == "oneshot":
                if not hasattr(ow, f"SCML{y}OneShotWorld"):
                    continue
                world, style = f"scml.oneshot.world.SCML{y}OneShotWorld", "oneshot"
                module, base = "scml.oneshot.agents", "scml.oneshot.agent.OneShotAgent"
                defaults = su.default_non_competitors(y, oneshot=True)
            elif hasattr(sw, f"SCML{y}StdWorld"):
                world, style = f"scml.std.world.SCML{y}StdWorld", "std"
                module, base = "scml.std.agents", "scml.std.agent.StdAgent"
                defaults = su.default_non_competitors(y, oneshot=False)
            elif hasattr(w20, f"SCML{y}World"):
                world, style = f"scml.scml2020.world.SCML{y}World", "scml2020"
                module, base = "scml.scml2020.agents", "scml.scml2020.agent.SCML2020Agent"
                defaults = getattr(su, f"DefaultAgents{y}", su.DefaultAgents)
            else:
                continue
            label = f"{TRACK_LABELS[track]} · SCML {y}" + (" (SCML2020-style world)" if style == "scml2020" else "")
            out.append(dict(track=track, year=y, label=label, style=style, world=world, module=module, base=base,
                            runner=runner.__name__, generator=gen, calculator=calc,
                            defaults=[d.__name__ for d in defaults]))
    return tuple(out)


def track_info(kind: str, year: int | None = None) -> dict[str, Any]:
    """The world, runner and agent base of a track in a year (no year: SCML 2024)."""
    y = int(year) if year not in (None, "") else DEFAULT_YEAR
    for t in tracks():
        if t["track"] == kind and t["year"] == y:
            return t
    if kind not in WORLDS:
        raise ValueError(f"Unknown world kind {kind!r}; use one of {sorted(WORLDS)}")
    raise ValueError(f"The installed scml has no {kind} track for {y}; available years: {years(kind)}")


def years(kind: str) -> list[int]:
    return [t["year"] for t in tracks() if t["track"] == kind]


def world_class(kind: str, year: int | None = None):
    return _import(track_info(kind, year)["world"])


@lru_cache
def builtin_agents(kind: str, year: int | None = None) -> list[dict[str, str]]:
    """The agents shipped with scml for this track (and year), as {name, path}."""
    t = track_info(kind, year)
    mod = importlib.import_module(t["module"])
    # 2024+ std worlds run any OneShotAgent, and scml exports some of those among its std agents
    base = _import("scml.oneshot.agent.OneShotAgent" if t["style"] != "scml2020" else t["base"])
    found: dict[str, type] = {}
    for name in getattr(mod, "__all__", dir(mod)):
        found[name] = getattr(mod, name, None)  # type: ignore[assignment]
    if t["style"] != "scml2020":
        # agents defined in the package but not exported (e.g. the pretrained RL agent, imported on demand)
        for m in pkgutil.iter_modules(getattr(mod, "__path__", []), mod.__name__ + "."):
            try:
                sub = importlib.import_module(m.name)
            except ImportError:  # needs an optional package
                continue
            for name, obj in vars(sub).items():
                if inspect.isclass(obj) and obj.__module__ == m.name and not name.startswith("_"):
                    found.setdefault(name, obj)
    out = []
    for name, obj in found.items():
        if inspect.isclass(obj) and issubclass(obj, base) and obj is not base and not inspect.isabstract(obj):
            if name.startswith(("Placeholder", "StdPlaceholder", "Test")):  # they raise when called: not for playing
                continue
            out.append(dict(name=name, path=f"{obj.__module__}.{obj.__qualname__}"))
    return sorted(out, key=lambda d: d["name"])


def resolve(name: str, kind: str = "oneshot", year: int | None = None) -> type:
    """A class from a full import path, or a built-in agent's short name."""
    name = name.strip()
    if "." in name:
        return _import(name)
    for a in builtin_agents(kind, year):
        if a["name"] == name:
            return _import(a["path"])
    raise ValueError(f"Cannot find agent {name!r}. Use a built-in name or a full import path like mypkg.MyAgent")
