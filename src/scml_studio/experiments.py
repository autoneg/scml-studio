"""Controlled experiments: put an agent in a chosen situation and compare it with a baseline.

For every (sweep value, seed) one world configuration is generated, then run twice:
once with the agent under test in the chosen slots and once with the baseline in the
same slots. Everything else (partners, profiles, exogenous contracts, random seed)
is identical, so the score difference is a paired measurement.

Situations come either from an scml context (`StrongSupplierContext`, ...), which
decides where the tested agent sits, or from an explicit placement per level.
Experiments run in their own process and record one line per finished pair in
`results.jsonl`; starting a stopped experiment skips the pairs already done.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import math
import os
import random
import signal
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from .agents import child_env
from .params import apply_world, official_name_types

__all__ = ["ExperimentRun", "experiment_summary", "make_jobs", "run_job", "CONTEXTS"]

CONTEXTS = {
    "oneshot": [
        ("Standard ANAC world", "ANACOneShotContext"),
        ("Strong supplier", "StrongSupplierContext"),
        ("Weak supplier", "WeakSupplierContext"),
        ("Strong consumer", "StrongConsumerContext"),
        ("Weak consumer", "WeakConsumerContext"),
        ("Only seller to its buyers (monopoly)", "MonopolicContext"),
        ("Fixed partner numbers", "FixedPartnerNumbersOneShotContext"),
    ],
    "std": [
        ("Standard ANAC world", "ANACStdContext"),
        ("Strong supplier", "StrongSupplierStdContext"),
        ("Weak supplier", "WeakSupplierStdContext"),
        ("Strong middle man", "StrongMiddleManStdContext"),
        ("Strong consumer", "StrongConsumerStdContext"),
        ("Weak consumer", "WeakConsumerStdContext"),
    ],
}


def make_jobs(spec: dict[str, Any]) -> list[dict[str, Any]]:
    sweep = spec.get("sweep") or {}
    values = sweep.get("values") or [None]
    seeds = int(spec.get("seeds", 3))
    base = int(spec.get("base_seed", 1000))
    return [dict(value=v, seed=base + s, cell=i) for i, v in enumerate(values) for s in range(seeds)]


def _context_class(kind: str, name: str):
    import importlib

    mod = importlib.import_module("scml.oneshot.context" if kind == "oneshot" else "scml.std.context")
    return getattr(mod, name)


@lru_cache
def context_takes_year(kind: str, name: str) -> bool:
    """Whether an scml context can build the worlds of another ANAC year (most can)."""
    try:
        _context_class(kind, name)(n_steps=2, year=2024)
        return True
    except TypeError:
        return False


def check_year(spec: dict[str, Any]) -> None:
    """Raise a ValueError if experiments cannot use this spec's track and year."""
    from .agents import track_info

    kind, year = spec.get("world", "oneshot"), spec.get("year")
    t = track_info(kind, year)
    if t["style"] == "scml2020":
        raise ValueError(f"Experiments need a OneShot world or a Standard world from 2024 on; SCML {t['year']} Standard uses the older SCML2020 world")
    if spec.get("context") and year not in (None, 2024) and not context_takes_year(kind, spec["context"]):
        raise ValueError(f"{spec['context']} only builds SCML 2024 worlds; choose 2024 or another situation")


# decided by where the agents are placed
_PLACED = ("agent_params", "agent_processes", "random_agent_types", "n_agents_per_process", "n_processes", "name", "id")


def _world_args(spec: dict[str, Any], value: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """World parameters of one sweep value: (for `generate` or the scml context, for the constructor)."""
    from .params import split, world_params

    kind, year = spec.get("world", "oneshot"), spec.get("year")
    extra = dict(spec.get("extra") or {})
    var = (spec.get("sweep") or {}).get("var")
    context_only = {}
    if var and value is not None:
        if spec.get("context") and var not in {p["name"] for p in world_params(kind, year)}:
            context_only[var] = value  # a parameter of the context itself
        else:
            extra[var] = value
    placed = [k for k in extra if k in _PLACED and not (spec.get("context") and k in ("n_processes", "n_agents_per_process"))]
    if placed:
        raise ValueError(f"{placed[0]} cannot be set here: an experiment decides it from the situation or the placement")
    gen, init = split(kind, year, extra)
    return gen | context_only, init


def _context(spec: dict[str, Any], value: Any):
    kind = spec.get("world", "oneshot")
    overrides, _ = _world_args(spec, value)
    if spec.get("year") is not None and spec.get("year") != 2024:
        overrides["year"] = int(spec["year"])
    C = _context_class(kind, spec["context"])
    try:
        return C(**(dict(n_steps=int(spec.get("n_steps", 50))) | overrides))
    except TypeError as e:
        raise ValueError(f"The situation {spec['context']} does not accept these parameters: {e}") from e


def check_params(spec: dict[str, Any]) -> None:
    """Raise a ValueError if the world parameters, or a swept value, cannot be used."""
    for v in (spec.get("sweep") or {}).get("values") or [None]:
        _context(spec, v) if spec.get("context") else _world_args(spec, v)


def _base_config(spec: dict[str, Any], value: Any) -> tuple[dict[str, Any], list[int]]:
    """A generated config plus the indices of the factories that will run the tested agent."""
    from .agents import resolve, world_class

    kind, year = spec.get("world", "oneshot"), spec.get("year")
    overrides, _ = _world_args(spec, value)
    n_steps = int(spec.get("n_steps", 50))
    if spec.get("context"):
        ctx = _context(spec, value)
        config = ctx.make_config()
        idx = list((config.get("info") or {}).get("placeholder_indices") or [])
        if not idx:
            raise ValueError(f"{spec['context']} did not record where its tested agent sits")
        return config, idx
    W = world_class(kind, year)
    placement: dict[str, list[str]] = spec.get("placement") or {"0": ["test", "random", "random", "random"], "1": ["random", "random", "random", "random"]}
    levels = sorted(int(k) for k in placement)
    opponents = [resolve(a, kind, year) for a in (spec.get("opponents") or [])] or [resolve(spec["baseline"], kind, year)]
    config = W.generate(agent_types=opponents, n_processes=len(levels), n_agents_per_process=[len(placement[str(l)]) for l in levels], random_agent_types=True, **(dict(n_steps=n_steps) | overrides))
    # factories in config order; profile.input_product is the level
    by_level: dict[int, list[int]] = {}
    for i, p in enumerate(config["profiles"]):
        by_level.setdefault(int(p.input_product), []).append(i)
    test_idx, baseline_idx = [], []
    for l in levels:
        for slot, role in enumerate(placement[str(l)]):
            if slot >= len(by_level.get(l, [])):
                continue
            i = by_level[l][slot]
            if role == "test":
                test_idx.append(i)
            elif role == "baseline":
                baseline_idx.append(i)
    if not test_idx:
        raise ValueError("Place the tested agent in at least one slot")
    if baseline_idx:
        config = _replace(config, baseline_idx, spec["baseline"], kind, year)
    return config, test_idx


def _replace(config: dict[str, Any], indices: list[int], agent: str, kind: str, year: int | None = None) -> dict[str, Any]:
    from negmas.helpers import get_full_type_name

    from .agents import resolve, world_class

    W = world_class(kind, year)
    t = resolve(agent, kind, year)
    old = [config["agent_params"][i]["controller_type"] for i in indices]
    old = [o if isinstance(o, str) else get_full_type_name(o) for o in old]
    return W.replace_agents(config, old, [t] * len(indices), indices=indices)


def _evolve(obj: Any, **changes: Any) -> Any:
    """A changed copy of a profile or contract, whatever kind of class it is."""
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return dataclasses.replace(obj, **changes)
    try:
        import attrs

        if attrs.has(type(obj)):
            return attrs.evolve(obj, **changes)
    except ImportError:
        pass
    new = copy.copy(obj)
    for k, v in changes.items():
        setattr(new, k, v)
    return new


def _adjust_profiles(config: dict[str, Any], idx: list[int], profile: dict[str, float]) -> dict[str, Any]:
    """Scale the tested factories' penalties and their exogenous contracts."""
    if not profile:
        return config
    config = copy.deepcopy(config)
    fields = {"shortfall_penalty": "shortfall_penalty_mean", "disposal_cost": "disposal_cost_mean", "storage_cost": "storage_cost_mean"}
    for i in idx:
        p = config["profiles"][i]
        changes = {}
        for k, f in fields.items():
            if k in profile and hasattr(p, f):
                changes[f] = getattr(p, f) * float(profile[k])
        if changes:
            config["profiles"][i] = _evolve(p, **changes)
    fq, fp = float(profile.get("exo_quantity", 1)), float(profile.get("exo_price", 1))
    if fq != 1 or fp != 1:
        ex = []
        for c in config.get("exogenous_contracts", []):
            if c.buyer in idx or c.seller in idx:
                c = _evolve(c, quantity=max(0, int(round(c.quantity * fq))), unit_price=max(1, int(round(c.unit_price * fp))))
            ex.append(c)
        config["exogenous_contracts"] = ex
    return config


def run_job(spec: dict[str, Any], job: dict[str, Any], folder: str | None = None) -> dict[str, Any]:
    """Run one paired comparison. Executed in a worker process."""
    from . import patches
    from .agents import world_class
    from .live import save_world

    patches.apply()
    kind, year = spec.get("world", "oneshot"), spec.get("year")
    W = world_class(kind, year)
    random.seed(job["seed"])
    np.random.seed(job["seed"] % (2**32))
    config, idx = _base_config(spec, job["value"])
    _, init = _world_args(spec, job["value"])
    config = apply_world(config, init)
    if year is not None and official_name_types(kind, year) is False:
        config.setdefault("agent_name_reveals_type", False)
    config = _adjust_profiles(config, idx, spec.get("profile") or {})
    out: dict[str, Any] = dict(job)
    for role in ("test", "baseline"):
        cfg = _replace(config, idx, spec[role], kind, year)
        random.seed(job["seed"] + 1)
        np.random.seed((job["seed"] + 1) % (2**32))
        name = f"c{job['cell']}-s{job['seed']}-{role}"
        cfg.pop("name", None)
        if spec.get("context"):
            # exactly as BaseContext.make_world builds it
            ctx = _context(spec, job["value"])
            w = ctx.world_type(**(dict(no_logs=True) | ctx.world_params | cfg | dict(name=name)))
        else:
            w = W(**(dict(no_logs=True) | cfg | dict(name=name)))
        from .loglevel import apply as apply_level

        apply_level(w, spec.get("log_level"))
        from .ufuns import record_step

        # World.run(), recording each step's ufuns
        w._start_time = time.perf_counter()
        try:
            for _ in range(w.n_steps):
                if w.time >= w.time_limit or not w.step():
                    break
                record_step(w)
        finally:
            w.on_simulation_end()
        scores = w.scores()
        ids = [aid for aid in w.agents if not aid.startswith(("SELLER", "BUYER"))]
        mine = [ids[i] for i in idx]
        out[f"{role}_score"] = float(np.mean([scores[a] for a in mine]))
        out[f"{role}_agents"] = mine
        if folder:
            wf = Path(folder) / "worlds" / name
            save_world(w, wf, extra_meta=dict(experiment=Path(folder).name, role=role, focus=mine))
            out[f"{role}_path"] = str(wf)
    out["diff"] = out["test_score"] - out["baseline_score"]
    return out


def _done(folder: Path) -> list[dict[str, Any]]:
    p = folder / "results.jsonl"
    if not p.exists():
        return []
    rows = []
    for line in p.read_text().splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return rows


def _t95(n: int) -> float:
    if n < 2:
        return float("nan")
    from scipy.stats import t

    return float(t.ppf(0.975, n - 1))


def experiment_summary(folder: Path | str) -> dict[str, Any]:
    folder = Path(folder)
    with open(folder / "studio-experiment.json") as f:
        spec = json.load(f)
    rows = _done(folder)
    jobs = make_jobs(spec)
    values = (spec.get("sweep") or {}).get("values") or [None]
    cells = []
    for i, v in enumerate(values):
        rs = [r for r in rows if r.get("cell") == i]
        d = np.array([r["diff"] for r in rs], dtype=float)
        n = len(d)
        mean = float(d.mean()) if n else None
        half = float(_t95(n) * d.std(ddof=1) / math.sqrt(n)) if n >= 2 else None
        cells.append(
            dict(
                cell=i,
                value=v,
                n=n,
                mean_diff=mean,
                ci_low=None if half is None or mean is None else mean - half,
                ci_high=None if half is None or mean is None else mean + half,
                test=float(np.mean([r["test_score"] for r in rs])) if n else None,
                baseline=float(np.mean([r["baseline_score"] for r in rs])) if n else None,
                runs=sorted(rs, key=lambda r: r["seed"]),
            )
        )
    return dict(name=folder.name, path=str(folder), spec=spec, n_done=len(rows), n_jobs=len(jobs), cells=cells)


class ExperimentRun:
    def __init__(self, folder: Path, spec: dict[str, Any]):
        self.folder = Path(folder)
        self.spec = spec
        self.id = self.folder.name
        self.proc: subprocess.Popen | None = None

    @classmethod
    def create(cls, spec: dict[str, Any], experiments_dir: Path) -> "ExperimentRun":
        name = spec.get("name") or f"x-{time.strftime('%Y%m%d-%H%M%S')}"
        folder = experiments_dir / name
        folder.mkdir(parents=True, exist_ok=False)
        spec = dict(spec, name=name)
        with open(folder / "studio-experiment.json", "w") as f:
            json.dump(spec, f, indent=1)
        return cls(folder, spec)

    @classmethod
    def load(cls, folder: Path) -> "ExperimentRun":
        with open(folder / "studio-experiment.json") as f:
            return cls(folder, json.load(f))

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self) -> None:
        if self.running:
            return
        log = open(self.folder / "studio-run.log", "a")
        self.proc = subprocess.Popen([sys.executable, "-m", "scml_studio.experiments", str(self.folder)], stdout=log, stderr=subprocess.STDOUT, start_new_session=True, env=child_env())

    def stop(self) -> None:
        if self.running:
            assert self.proc is not None
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(self.proc.pid, signal.SIGKILL)

    def state(self) -> dict[str, Any]:
        n_done, n_jobs = len(_done(self.folder)), len(make_jobs(self.spec))
        status = "running" if self.running else ("finished" if n_done >= n_jobs else ("stopped" if n_done else "new"))
        err = None
        log = self.folder / "studio-run.log"
        if not self.running and log.exists() and "Traceback" in log.read_text()[-4000:]:
            err = log.read_text()[-2000:]
        return dict(id=self.id, name=self.spec.get("name"), status=status, n_done=n_done, n_jobs=n_jobs, error=err, path=str(self.folder))


def _worker(folder: Path) -> None:
    with open(folder / "studio-experiment.json") as f:
        spec = json.load(f)
    done = {(r["cell"], r["seed"]) for r in _done(folder)}
    todo = [j for j in make_jobs(spec) if (j["cell"], j["seed"]) not in done]
    n_jobs = int(spec.get("jobs") or max(1, (os.cpu_count() or 2) - 1))
    print(f"{len(todo)} pairs to run with {n_jobs} processes", flush=True)
    out = folder / "results.jsonl"
    if n_jobs == 1:
        for j in todo:
            r = run_job(spec, j, str(folder))
            with open(out, "a") as f:
                f.write(json.dumps(r) + "\n")
        return
    with ProcessPoolExecutor(max_workers=n_jobs) as ex:
        futs = [ex.submit(run_job, spec, j, str(folder)) for j in todo]
        for fu in as_completed(futs):
            r = fu.result()
            with open(out, "a") as f:
                f.write(json.dumps(r) + "\n")
            print("done", r["cell"], r["seed"], round(r["diff"], 4), flush=True)


if __name__ == "__main__":
    _worker(Path(sys.argv[1]))
