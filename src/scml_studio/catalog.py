"""The strategies in the `scml-agents` package: every year's ANAC submissions.

Importing them all loads heavy libraries (torch, tensorflow, ...) and takes about a
minute, so the list is built once in a separate process (`python -m
scml_studio.catalog <out.json>`) and cached as JSON next to the studio's other data,
keyed by the installed scml-agents version. The server never imports an agent from
this package until a world actually uses it.

Each entry records where the agent was submitted (year, track) and which scml base
class it derives from (`family`), which decides the worlds it can play in:

- OneShot worlds (any year): agents of a oneshot track that are `OneShotAgent`s
- Standard worlds from 2024: agents of a std track that are `OneShotAgent`s (the
  2024+ std world runs `OneShotAgent`s; `StdAgent` derives from it)
- Standard worlds 2020-2023 (`SCML2020World` style): `SCML2020Agent`s of a std track
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

__all__ = ["KNOWN_WINNERS", "AgentCatalog", "build", "compatible", "installed_version", "with_known_winners"]

CACHE_SCHEMA = 3  # bump when the fields of an entry change (or the notes below), so older caches are rebuilt

# Agents that raised when run for 3 steps in the oldest and newest world of their style, checked
# with scml-agents 0.6.0, scml 0.9.0 and negmas 0.18.0 (every other listed agent ran cleanly).
# They stay listed, marked "known issue", as do the agents scml-agents' FAILING_AGENTS names.
_OLD_NEGMAS = "fails with the installed negmas"
OBSERVED_FAILING: dict[str, str] = {
    "scml_agents.scml2020.a_sengupta.Merchant": f"{_OLD_NEGMAS}: propose() got an unexpected keyword argument 'dest'",
    "scml_agents.scml2020.past_frauds.MhiranoAgent": f"{_OLD_NEGMAS}: propose() got an unexpected keyword argument 'dest'",
    "scml_agents.scml2020.team_may.MMM": f"{_OLD_NEGMAS}: respond_() got an unexpected keyword argument 'source'",
    "scml_agents.scml2020.threadfield.GreedyFactoryManager2": f"{_OLD_NEGMAS}: unexpected keyword argument 'issue_names'",
    "scml_agents.scml2020.team_10.UnicornAgent": f"{_OLD_NEGMAS}: Preferences are not for type BaseUtilityFunction",
    "scml_agents.scml2020.monty_hall.MontyHall": "its uncertainty-model data file is missing from the scml-agents package",
    "scml_agents.scml2020.team_29.BIUDODY": "raises an exception in its first steps",
    "scml_agents.scml2021.standard.bossagent.CharliesAgent": "TypeError: 'float' object cannot be interpreted as an integer (2020 world)",
    "scml_agents.scml2022.standard.bossagent.CharliesAgent": "TypeError: 'float' object cannot be interpreted as an integer (2020 world)",
}


# Winners that the installed scml-agents does not flag (its `winners_only` list for the year is empty),
# taken from the official results: https://anac.cs.brown.edu/scml2026 ("Final Standings").
# Keyed by (year, track); value: {class path: place}. Used only when scml-agents names no winner.
KNOWN_WINNERS: dict[tuple[int, str], dict[str, int]] = {
    (2026, "oneshot"): {
        "scml_agents.scml2026.oneshot.team_21484.latice_oneshot_agent.LatticeOneShotAgent": 1,
        "scml_agents.scml2026.oneshot.team_21813.sbdoneshot_agent.SBDOneShot": 2,
        "scml_agents.scml2026.oneshot.team_21155.time_weighted_agent2.TimeWeightedAgent": 2,
    },
    (2026, "std"): {
        "scml_agents.scml2026.standard.team_21653.horizon_aware_agent.HorizonAwareAgent": 1,
        "scml_agents.scml2026.standard.team_21650.sbd_agent.SBD": 2,
        "scml_agents.scml2026.standard.team_21282.taka_link_agent.TakaLinkAgent": 3,
    },
}


def with_known_winners(agents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Mark the winners scml-agents misses (see KNOWN_WINNERS); years it already flags stay as they are."""
    flagged = {(a["year"], a["track"]) for a in agents if a.get("winner")}
    out = []
    for a in agents:
        place = KNOWN_WINNERS.get((a["year"], a["track"]), {}).get(a["path"]) if (a["year"], a["track"]) not in flagged else None
        out.append(dict(a, winner=True, finalist=True, place=place) if place else a)
    return out


def installed_version() -> str | None:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("scml-agents")
    except PackageNotFoundError:
        return None


def _team(path: str) -> str:
    """The team folder of an agent: the module part after `scmlYYYY[.track]`."""
    parts = path.split(".")
    for i, p in enumerate(parts):
        if p.startswith("scml") and p[4:].isdigit():
            rest = parts[i + 1 : -1]
            if rest and rest[0] in ("oneshot", "standard", "std", "collusion"):
                rest = rest[1:]
            return rest[0] if rest else ""
        if p == "contrib":
            return parts[i + 1] if i + 1 < len(parts) - 1 else ""
    return ""


def build() -> dict[str, Any]:
    """Import every scml-agents strategy (each on its own: one failure skips one agent)."""
    import warnings

    warnings.filterwarnings("ignore")
    from negmas.helpers import get_class
    from scml.oneshot.agent import OneShotAgent
    from scml.scml2020.agent import SCML2020Agent
    from scml.std.agent import StdAgent

    import scml_agents

    agents: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    failing: dict[str, str] = dict(getattr(sys.modules["scml_agents.agents"], "FAILING_AGENTS", {}) or {})
    versions: list[int | str] = list(range(2019, 2040)) + ["contrib"]
    for v in versions:
        for track in ("oneshot", "std"):
            try:
                names = scml_agents.get_agents(v, track=track, as_class=False)
            except Exception as e:  # a year the package does not know, or a team module that fails
                if not isinstance(v, int) or v <= 2026:
                    errors.append(dict(path=f"{v}/{track}", error=f"{type(e).__name__}: {e}"[:300]))
                continue
            if not names:
                continue
            flags: dict[str, set[str]] = {}
            for flag in ("winners_only", "finalists_only"):
                try:
                    flags[flag] = set(scml_agents.get_agents(v, track=track, as_class=False, **{flag: True}))
                except Exception:
                    flags[flag] = set()
            for path in dict.fromkeys(names):
                try:
                    cls = get_class(path)
                except BaseException as e:  # noqa: BLE001 - agents may raise anything (even SystemExit) on import
                    errors.append(dict(path=path, error=f"{type(e).__name__}: {e}"[:300]))
                    continue
                if not isinstance(cls, type):
                    continue
                if issubclass(cls, OneShotAgent):
                    family = "oneshot"
                elif issubclass(cls, SCML2020Agent):
                    family = "scml2020"
                else:
                    family = "other"  # e.g. SCML 2019 factory managers: no world runs them now
                agents.append(
                    dict(
                        path=path,
                        name=cls.__name__,
                        year=v,
                        track=track,
                        team=_team(path),
                        family=family,
                        std_agent=bool(isinstance(cls, type) and issubclass(cls, StdAgent)),
                        winner=path in flags["winners_only"],
                        finalist=path in flags["finalists_only"] or path in flags["winners_only"],
                        failing=failing.get(path) or OBSERVED_FAILING.get(path),  # why it is known not to run now
                    )
                )
    return dict(version=installed_version(), agents=agents, errors=errors)


def compatible(agents: list[dict[str, Any]], track: str, style: str) -> list[dict[str, Any]]:
    """The catalog entries that can play in a world of this track and style."""
    family = "scml2020" if style == "scml2020" else "oneshot"
    out = [a for a in agents if a["track"] == track and a["family"] == family]
    if style == "std":  # the 2024+ standard world (2020-2023 std submissions are SCML2020Agents)
        out = [a for a in out if not isinstance(a["year"], int) or a["year"] >= 2024]
    return out


class AgentCatalog:
    """The scml-agents list for the server: read from the cache or built in the background."""

    def __init__(self, cache_dir: Path):
        self.cache_dir = Path(cache_dir)
        self.version = installed_version()
        self._data: dict[str, Any] | None = None
        self._error: str | None = None
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    @property
    def path(self) -> Path:
        return self.cache_dir / f"scml-agents-{self.version}-{CACHE_SCHEMA}.json"

    def status(self) -> str:
        """missing | loading | ready | error (and starts building when needed)."""
        if self.version is None:
            return "missing"
        with self._lock:
            if self._data is not None:
                return "ready"
            if self.path.exists():
                try:
                    with open(self.path) as f:
                        self._data = json.load(f)
                    return "ready"
                except Exception:
                    self.path.unlink(missing_ok=True)
            if self._proc is None:
                if self._error is not None:
                    return "error"
                self._start()
                return "loading"
            code = self._proc.poll()
            if code is None:
                return "loading"
            self._proc = None
            if code != 0 or not self.path.exists():
                log = self.cache_dir / "scml-agents-build.log"
                tail = log.read_text()[-2000:] if log.exists() else ""
                self._error = f"Building the scml-agents list failed (exit {code}). {tail}"
                return "error"
        return self.status()

    def _start(self) -> None:
        from .agents import child_env

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        log = open(self.cache_dir / "scml-agents-build.log", "w")
        self._proc = subprocess.Popen([sys.executable, "-m", "scml_studio.catalog", str(self.path)], stdout=log, stderr=subprocess.STDOUT, env=child_env(), start_new_session=True)

    def retry(self) -> None:
        with self._lock:
            self._error = None

    def agents(self) -> list[dict[str, Any]]:
        return with_known_winners(list((self._data or {}).get("agents", [])))

    def errors(self) -> list[dict[str, str]]:
        return list((self._data or {}).get("errors", []))

    def for_track(self, track: str, style: str) -> dict[str, Any]:
        st = self.status()
        return dict(status=st, version=self.version, error=self._error if st == "error" else None, agents=compatible(self.agents(), track, style) if st == "ready" else [], n_broken=len(self.errors()))

    def shutdown(self) -> None:
        p = self._proc
        if p is not None and p.poll() is None:
            p.kill()


if __name__ == "__main__":
    from . import patches

    patches.apply()
    out = Path(sys.argv[1])
    data = build()
    tmp = out.with_suffix(".tmp")
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1)
    tmp.replace(out)
    print(f"{len(data['agents'])} agents, {len(data['errors'])} failed", flush=True)
