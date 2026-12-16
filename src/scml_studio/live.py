"""Running a world inside the server: play, pause, step, checkpoint, resume and fork.

A `LiveWorld` owns one SCML world and steps it in a background thread. Every step is
recorded straight from the world object (`world.stats`, `saved_contracts`,
`saved_negotiations`), so nothing has to be compiled before it can be shown.

Checkpoints are cloudpickle files holding the world together with Python's and
numpy's random states, so a resumed world continues exactly as an uninterrupted one
would (verified to give identical scores across a process restart).
"""

from __future__ import annotations

import json
import random
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cloudpickle
import numpy as np
import pandas as pd

from . import patches
from .agents import resolve, user_path_setup, world_class
from .loglevel import apply as apply_level, level_of as log_level_of
from .params import apply_world, official_name_types, split
from .ufuns import load_ufuns, record_step, recorded, save_ufuns
from .data import WorldData, _normalize_contracts, is_system_agent, level_of, short_type

patches.apply()

__all__ = ["RunSpec", "LiveWorld", "build_world", "save_world", "world_agents", "world_kind", "switch_strategy", "switches_of", "SwitchRefused"]


@dataclass
class RunSpec:
    """What to run. Everything is plain data so it can be saved and shown."""

    world: str = "oneshot"  # the track: oneshot | std
    agents: list[str] = field(default_factory=lambda: ["GreedyOneShotAgent", "RandDistOneShotAgent"])
    n_steps: int | None = None  # None: the year's own (a random 50 to 200)
    n_processes: int | None = None  # None: the year's own
    seed: int | None = None
    name: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)  # any other parameter of the world (see params.py)
    year: int | None = None  # the SCML year; None (older specs) means 2024
    log_level: str = "full"  # summary | negotiations | full (see loglevel.py)

    def to_dict(self) -> dict[str, Any]:
        return dict(world=self.world, year=self.year, log_level=self.log_level, agents=self.agents, n_steps=self.n_steps, n_processes=self.n_processes, seed=self.seed, name=self.name, extra=self.extra)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "RunSpec":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


def _seed(seed: int | None) -> None:
    if seed is not None:
        random.seed(seed)
        np.random.seed(seed % (2**32))


def build_world(spec: RunSpec, config: dict[str, Any] | None = None):
    """A fresh world from a spec, or from an already generated config."""
    W = world_class(spec.world, spec.year)
    gen, init = split(spec.world, spec.year, spec.extra)
    _seed(spec.seed)
    if config is None:
        types = [resolve(a, spec.world, spec.year) for a in spec.agents]
        gen = {k: v for k, v in (("n_steps", spec.n_steps), ("n_processes", spec.n_processes)) if v is not None} | gen
        params = gen.get("agent_params")
        if isinstance(params, dict):  # one object for all agents
            gen["agent_params"] = [dict(params) for _ in types]
        elif params is not None and len(params) != len(types):
            raise ValueError(f"agent_params needs one object per chosen agent: {len(types)} (got {len(params)})")
        config = W.generate(agent_types=types, **gen)
    tag = spec.world if spec.year is None else f"{spec.world}{spec.year}"
    name = spec.name or f"{tag}-{time.strftime('%Y%m%d-%H%M%S')}"
    # what the studio sets, unless you do: no scml log files, no limit on real time (a world you play by hand would
    # stop after scml's 15 minutes, pauses included), and agent types hidden in names when the year hides them
    own: dict[str, Any] = dict(name=name, no_logs=True, time_limit=None)
    if spec.year is not None and official_name_types(spec.world, spec.year) is False:
        own["agent_name_reveals_type"] = False
    w = W(**(own | apply_world(config, init)))
    apply_level(w, spec.log_level)
    return w


class SwitchRefused(RuntimeError):
    """A strategy switch asked for while the world cannot take one (running, finished, failed)."""


def world_kind(world) -> str:
    """oneshot | std, from the world's class (a resumed world may have no spec)."""
    from .agents import WORLDS

    for kind, (path, _, _) in WORLDS.items():
        try:
            if isinstance(world, world_class(kind)):
                return kind
        except Exception:
            pass
    return "std" if "std" in type(world).__name__.lower() else "oneshot"


def switches_of(world) -> list[dict[str, Any]]:
    """The strategy switches made on this world (kept on the world, so checkpoints keep them)."""
    return list(getattr(world, "_studio_switches", None) or [])


def _new_strategy(cls: type, adapter):
    """A strategy object wired to an existing factory exactly as the world wires one at creation."""
    from scml.oneshot.agent import OneShotAgent

    if not (isinstance(cls, type) and issubclass(cls, OneShotAgent)):
        raise ValueError(f"{getattr(cls, '__name__', cls)} is not an SCML agent (a OneShotAgent or StdAgent subclass)")
    obj = cls()
    obj.id = adapter.id
    obj.name = adapter.name
    obj.connect_to_oneshot_adapter(adapter)
    return obj


def _open_commitments(adapter) -> dict[str, int]:
    try:
        return {"future_sales": int(adapter.awi.total_future_sales), "future_supplies": int(adapter.awi.total_future_supplies)}
    except Exception:
        return {}


def switch_strategy(world, changes: list[tuple[str, type]]) -> list[dict[str, Any]]:
    """Give some factories new strategies, between steps.

    Each factory keeps its adapter (so its id, awi, ufun, contracts and stats stay), and
    only the wrapped strategy (`adapter._obj`) is replaced, wired the way scml does it in
    `SCMLBaseWorld.__init__` (id/name copied, `connect_to_oneshot_adapter`), then
    initialised the way the world initialises it (`adapter.init()`) if the world has
    already started. No negotiation spans a step boundary in SCML 2024 worlds, so nothing
    still refers to the old strategy. All or nothing: on any error the old ones come back.
    """
    agents = world.agents
    prepared = []
    for aid, cls in changes:
        if aid not in agents:
            raise ValueError(f"No agent {aid!r} in this world")
        ad = agents[aid]
        if is_system_agent(aid) or getattr(ad, "_obj", None) is None:
            raise ValueError(f"{aid} is a system agent; only factories can switch strategy")
        prepared.append((aid, ad, ad._obj, _new_strategy(cls, ad)))
    befores = [ad.type_name for _, ad, _, _ in prepared]
    swapped = []
    try:
        for aid, ad, old, new in prepared:
            ad._obj = new
            swapped.append((ad, old))
            if ad.initialized:
                ad.init()  # connects the strategy again and calls its init()
    except Exception:
        for ad, old in swapped:
            ad._obj = old
            old.connect_to_oneshot_adapter(ad)
        raise
    ids = list(agents)
    step = int(world.current_step)
    log = getattr(world, "_studio_switches", None)
    if log is None:
        log = world._studio_switches = []
    out = []
    for (aid, ad, old, new), before in zip(prepared, befores):
        i = ids.index(aid)
        for attr, value in (("agent_types", ad.type_name), ("controller_types", type(new)._type_name()), ("agent_unique_types", ad.type_name)):
            lst = getattr(world, attr, None)
            if isinstance(lst, list) and i < len(lst):
                lst[i] = value
        rec = {"step": step, "agent": aid, "from": short_type(before), "to": short_type(ad.type_name), "from_full": before, "to_full": ad.type_name, "time": time.time()}
        # std: signed contracts still to be delivered stay with the factory; the new strategy
        # sees them through its awi but never negotiated them (oneshot: always zero)
        rec.update(_open_commitments(ad))
        log.append(rec)
        out.append(rec)
    return out


def _jsonable(x: Any) -> Any:
    try:
        json.dumps(x)
        return x
    except TypeError:
        return str(x)


class LiveWorld:
    """One running world, controlled from the browser."""

    def __init__(self, world, folder: Path, spec: RunSpec | None = None, checkpoint_every: int = 10):
        self.world = world
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "checkpoints").mkdir(exist_ok=True)
        self.spec = spec
        self.id = self.folder.name
        self.status = "paused"
        self.error: str | None = None
        self.delay = 0.3  # seconds between steps while playing
        self.checkpoint_every = checkpoint_every
        self.version = 0  # bumps after every change the browser should see
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._stop_at: int | None = None
        self._cache: tuple[int, WorldData] | None = None
        self.forked_from: dict[str, Any] | None = None
        # a run saved before it recorded on the world object: take what its folder has
        rec = recorded(world)
        for k, v in load_ufuns(self.folder).items():
            if k < self.current_step:
                rec.setdefault(k, v)
        self._write_meta()

    # ---- construction ---------------------------------------------------
    @classmethod
    def create(cls, spec: RunSpec, runs_dir: Path) -> "LiveWorld":
        world = build_world(spec)
        folder = runs_dir / _unique(runs_dir, world.name)
        lw = cls(world, folder, spec)
        lw.checkpoint()  # step 0, so a fork can start from any step
        return lw

    @classmethod
    def from_checkpoint(cls, path: Path, runs_dir: Path | None = None, fork: bool = False, at_step: int | None = None, fork_seed: int | None = None) -> "LiveWorld":
        """Continue a run from a checkpoint.

        With `fork`, the copy goes to a new folder. It first replays (deterministically)
        up to `at_step` if that is later than the checkpoint, then reseeds the random
        generators so the copy takes its own path from there.
        """
        user_path_setup()
        with open(path, "rb") as f:
            d = cloudpickle.load(f)
        random.setstate(d["random"])
        np.random.set_state(d["numpy"])
        world = d["world"]
        spec = RunSpec.from_dict(d["spec"]) if d.get("spec") else None
        folder = Path(path).parent.parent
        rec = recorded(world)
        for k, v in load_ufuns(folder).items():
            if k < world.current_step:
                rec.setdefault(k, v)
        if not fork:
            return cls(world, folder, spec)
        assert runs_dir is not None
        if at_step is not None:
            while world.current_step < min(at_step, world.n_steps) and world.step():
                record_step(world)
        seed = fork_seed if fork_seed is not None else random.SystemRandom().randrange(2**31)
        random.seed(seed)
        np.random.seed(seed)
        folder = runs_dir / _unique(runs_dir, f"{folder.name}-fork{world.current_step}")
        lw = cls(world, folder, spec)
        lw.forked_from = dict(run=Path(path).parent.parent.name, step=int(world.current_step), seed=seed)
        lw.checkpoint()
        return lw

    # ---- controls -------------------------------------------------------
    @property
    def current_step(self) -> int:
        return int(self.world.current_step)

    @property
    def n_steps(self) -> int:
        return int(self.world.n_steps)

    @property
    def finished(self) -> bool:
        return self.current_step >= self.n_steps

    def play(self, until: int | None = None) -> None:
        with self._lock:
            if self.finished or self.status == "running":
                return
            self._stop_at = until
            self.status = "running"
            self._thread = threading.Thread(target=self._loop, name=f"live-{self.id}", daemon=True)
            self._thread.start()
            self._bump()

    def pause(self) -> None:
        with self._lock:
            if self.status == "running":
                self.status = "paused"
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=30)
        self.checkpoint()
        self._bump()

    def step(self, n: int = 1) -> None:
        if self.status == "running":
            return
        for _ in range(n):
            if not self._step_once():
                break
        self._bump()

    def _step_once(self) -> bool:
        with self._lock:
            if self.finished:
                return False
            try:
                self.world.step()
                record_step(self.world)
            except Exception:
                self.status = "error"
                self.error = traceback.format_exc()
                return False
            self._cache = None
            if self.checkpoint_every and self.current_step % self.checkpoint_every == 0:
                self.checkpoint()
            if self.finished:
                self.status = "finished"
                self.save()
        return True

    def _loop(self) -> None:
        while self.status == "running":
            if self._stop_at is not None and self.current_step >= self._stop_at:
                self.status = "paused"
                self.checkpoint()
                break
            if not self._step_once():
                break
            self._bump()
            time.sleep(self.delay)
        self._bump()

    def _bump(self) -> None:
        self.version += 1

    # ---- strategy switching ---------------------------------------------
    @property
    def kind(self) -> str:
        return self.spec.world if self.spec else world_kind(self.world)

    @property
    def switches(self) -> list[dict[str, Any]]:
        return switches_of(self.world)

    @property
    def year(self) -> int | None:
        return self.spec.year if self.spec else None

    @property
    def switchable(self) -> bool:
        """Strategies can be switched in OneShot/Std-style worlds, not SCML2020-style ones."""
        try:
            from .agents import track_info

            return track_info(self.kind, self.year)["style"] != "scml2020"
        except Exception:
            return False

    def _switch(self, changes: list[tuple[str, type]]) -> list[dict[str, Any]]:
        with self._lock:
            if self.status == "running":
                raise SwitchRefused("Pause the world before switching strategies")
            if self.status == "error":
                raise SwitchRefused("This world stopped with an error")
            if self.finished:
                raise SwitchRefused("This world has finished; there is nothing left to switch")
            if not self.switchable:
                raise SwitchRefused("Strategies can be switched only in OneShot worlds and in Std worlds of SCML 2024 or later (this is an SCML2020-style world)")
            if not changes:
                raise ValueError("No factory to switch")
            out = switch_strategy(self.world, changes)
            self._cache = None
            self.checkpoint()  # a stop-and-continue (or a fork from here) keeps the switch
            self._bump()
            return out

    def switch(self, agent_id: str, new_type: str | type) -> list[dict[str, Any]]:
        """Give one factory a new strategy (an agent class, a built-in name or an import path)."""
        cls = resolve(new_type, self.kind, self.year) if isinstance(new_type, str) else new_type
        return self._switch([(agent_id, cls)])

    def switch_type(self, old_type: str, new_type: str | type) -> list[dict[str, Any]]:
        """Give every factory now using `old_type` (short or full type name) a new strategy."""
        cls = resolve(new_type, self.kind, self.year) if isinstance(new_type, str) else new_type
        with self._lock:
            ids = [a["id"] for a in world_agents(self.world) if not a["system"] and old_type in (a["type"], a["full_type"])]
            if not ids:
                raise ValueError(f"No factory uses {old_type}")
            return self._switch([(aid, cls) for aid in ids])

    # ---- persistence ----------------------------------------------------
    def checkpoint(self) -> Path:
        with self._lock:
            p = self.folder / "checkpoints" / f"step-{self.current_step:05d}.ckpt"
            payload = dict(world=self.world, random=random.getstate(), numpy=np.random.get_state(), spec=self.spec.to_dict() if self.spec else None, step=self.current_step)
            tmp = p.with_suffix(".tmp")
            with open(tmp, "wb") as f:
                cloudpickle.dump(payload, f)
            tmp.replace(p)
            self._prune_checkpoints()
            # keep the tables current too, so a paused run opens from the library
            save_world(self.world, self.folder, snapshot=self.snapshot())
            self._write_meta()
            return p

    def _prune_checkpoints(self, keep_last: int = 3, keep_every: int = 50) -> None:
        """Checkpoints are large (megabytes). Keep step 0, every `keep_every`-th step and the
        last few; a fork from any other step replays from the nearest earlier one."""
        steps = sorted(c["step"] for c in self.checkpoints())
        keep = set(steps[-keep_last:]) | {s for s in steps if s == 0 or s % keep_every == 0}
        # a fork replays from the nearest earlier checkpoint: keep the ones taken at a strategy
        # switch, or a fork past the switch would replay with the old strategy
        keep |= {int(x["step"]) for x in self.switches}
        for s in steps:
            if s not in keep:
                (self.folder / "checkpoints" / f"step-{s:05d}.ckpt").unlink(missing_ok=True)

    def checkpoints(self) -> list[dict[str, Any]]:
        out = []
        for p in sorted((self.folder / "checkpoints").glob("step-*.ckpt")):
            out.append(dict(step=int(p.stem.split("-")[1]), path=str(p), kb=p.stat().st_size // 1024))
        return out

    def checkpoint_at(self, step: int) -> Path | None:
        best = None
        for c in self.checkpoints():
            if c["step"] <= step:
                best = c
        return Path(best["path"]) if best else None

    def _write_meta(self) -> None:
        meta = dict(
            kind="world",
            name=self.world.name,
            world_type=type(self.world).__name__,
            n_steps=self.n_steps,
            current_step=self.current_step,
            status=self.status,
            spec=self.spec.to_dict() if self.spec else None,
            forked_from=getattr(self, "forked_from", None),
            agents=self._agents(),
            switches=self.switches,
            updated=time.time(),
        )
        with open(self.folder / "studio.json", "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=1, default=str)

    def save(self) -> None:
        """Write the same tables a scml tournament writes, so the run reopens as a folder."""
        with self._lock:
            save_world(self.world, self.folder, snapshot=self.snapshot())
            self._write_meta()

    # ---- recording ------------------------------------------------------
    def _agents(self) -> list[dict[str, Any]]:
        return world_agents(self.world)

    def snapshot(self) -> WorldData:
        with self._lock:
            step = self.current_step
            if self._cache and self._cache[0] == step:
                return self._cache[1]
            d = snapshot_world(self.world, self.folder)
            self._cache = (step, d)
            return d

    def state(self) -> dict[str, Any]:
        return dict(
            id=self.id,
            name=self.world.name,
            status=self.status,
            current_step=self.current_step,
            n_steps=self.n_steps,
            delay=self.delay,
            version=self.version,
            error=self.error,
            checkpoints=self.checkpoints(),
            spec=self.spec.to_dict() if self.spec else None,
            forked_from=self.forked_from,
            kind=self.kind,
            year=self.year,
            switchable=self.switchable,
            switches=self.switches,
        )


# The fields of a factory's profile (scml OneShotProfile, also used by the 2024+ std world) the studio shows.
PROFILE_FIELDS = (
    "cost",
    "n_lines",
    "input_product",
    "shortfall_penalty_mean",
    "shortfall_penalty_dev",
    "disposal_cost_mean",
    "disposal_cost_dev",
    "storage_cost_mean",
    "storage_cost_dev",
    "idle_line_cost",
)


def agent_profile(agent) -> dict[str, float] | None:
    """A factory's profile as plain numbers (None when the agent has none, e.g. SCML2020-style worlds)."""
    try:
        p = agent.awi.profile
    except Exception:
        return None
    out: dict[str, float] = {}
    for k in PROFILE_FIELDS:
        v = getattr(p, k, None)
        if v is None:
            continue
        try:
            out[k] = int(v) if k in ("n_lines", "input_product") else float(v)
        except (TypeError, ValueError):
            continue
    return out or None


def world_agents(world) -> list[dict[str, Any]]:
    out = []
    for aid, a in world.agents.items():
        sysa = is_system_agent(aid)
        lvl = level_of(aid)
        if lvl is None and not sysa:
            try:
                lvl = int(a.awi.level)
            except Exception:
                lvl = None
        d = dict(id=aid, type="System" if sysa else short_type(a.type_name), full_type=a.type_name, level=lvl, system=sysa)
        prof = None if sysa else agent_profile(a)
        if prof:
            d["profile"] = prof
        out.append(d)
    out.sort(key=lambda x: (x["system"], x["level"] if x["level"] is not None else 99, x["id"]))
    return out


def snapshot_world(world, folder: Path | None = None) -> WorldData:
    """Everything recorded so far by a world object, as WorldData."""
    step = int(world.current_step)
    stats = pd.DataFrame({k: list(v)[:step] for k, v in world.stats.items() if len(v) >= step})
    contracts = _normalize_contracts(pd.DataFrame(list(world.saved_contracts)))
    negs = pd.DataFrame(list(world.saved_negotiations))
    scores = {}
    try:
        scores = {k: float(v) for k, v in world.scores().items()}
    except Exception:
        pass
    return WorldData(
        name=world.name,
        world_type=type(world).__name__,
        n_steps=int(world.n_steps),
        agents=world_agents(world),
        stats=stats,
        contracts=contracts,
        negotiations=negs,
        ufuns=dict(recorded(world)),
        log_level=log_level_of(world),
        switches=switches_of(world),
        info=dict(world.info or {}),
        scores=scores,
        path=str(folder) if folder else None,
    )


def save_world(world, folder: Path, snapshot: WorldData | None = None, extra_meta: dict[str, Any] | None = None) -> None:
    """Write a world's tables (stats, contracts, negotiations, info) and studio.json."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    d = snapshot or snapshot_world(world, folder)
    d.stats.to_parquet(folder / "stats.parquet")
    _flat(d.contracts).to_parquet(folder / "contracts.parquet")
    _flat(d.negotiations).to_parquet(folder / "negotiations.parquet")
    save_ufuns(world, folder)
    with open(folder / "info.json", "w", encoding="utf-8") as f:
        json.dump({k: _jsonable(v) for k, v in (world.info or {}).items()}, f, default=str)
    meta_path = folder / "studio.json"
    if extra_meta is not None or not meta_path.exists():
        meta = dict(kind="world", log_level=log_level_of(world), name=world.name, world_type=type(world).__name__, n_steps=int(world.n_steps), current_step=int(world.current_step), status="finished" if world.current_step >= world.n_steps else "paused", agents=d.agents, switches=switches_of(world), updated=time.time())
        meta.update(extra_meta or {})
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=1, default=str)


def _flat(df: pd.DataFrame) -> pd.DataFrame:
    """Parquet needs plain columns: stringify anything nested or mixed."""
    df = df.copy()
    for c in df.columns:
        if df[c].dtype == object:
            df[c] = df[c].map(lambda v: v if v is None or isinstance(v, str) else str(v))
    return df


def _unique(folder: Path, name: str) -> str:
    base = "".join(ch if ch.isalnum() or ch in "-_." else "-" for ch in name)
    cand, i = base, 1
    while (folder / cand).exists():
        i += 1
        cand = f"{base}-{i}"
    return cand
