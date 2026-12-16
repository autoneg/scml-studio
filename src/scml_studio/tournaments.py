"""Reading tournament folders and running tournaments that can be stopped and resumed.

A tournament is run in a separate process (`python -m scml_studio.tournaments
<spec.json>`). It is created once with scml's `anac<year>_<track>(configs_only=True)`, then
run with negmas' `run_tournament`, which skips worlds whose results already exist.
Stopping kills the process; starting again continues where it stopped.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .agents import child_env
from .data import is_world_folder, read_table, short_type
from .params import apply_world, split, split_tournament

__all__ = ["find_stage", "find_stages", "is_finished", "is_tournament_folder", "tournament_summary", "TournamentRun", "world_folders"]


# ---------------------------------------------------------------------------
# reading
# ---------------------------------------------------------------------------


def _is_stage(p: Path) -> bool:
    return (p / "assigned_configs.json").exists() or (p / "scores.csv").exists() or (p / "base_configs.json").exists()


def find_stage(folder: Path) -> Path | None:
    """The folder holding a tournament's configs and scores (it may be a child)."""
    folder = Path(folder)
    if _is_stage(folder):
        return folder
    try:
        kids = sorted((c for c in folder.iterdir() if c.is_dir()), key=lambda c: c.name)
    except OSError:
        return None
    for c in kids:
        if _is_stage(c):
            return c
    return None


KNOCKOUT = "studio-knockout.json"  # what a knockout tournament has played so far (see _knockout)


def _knockout_state(folder: Path) -> dict[str, Any] | None:
    try:
        with open(Path(folder) / KNOCKOUT) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def find_stages(folder: Path) -> list[Path]:
    """All folders with configs and scores: one, or one for every match of a knockout tournament."""
    folder = Path(folder)
    if _knockout_state(folder) is not None:
        return sorted((c for c in folder.iterdir() if c.is_dir() and _is_stage(c)), key=lambda c: c.name)
    stage = find_stage(folder)
    return [stage] if stage else []


def is_finished(folder: Path) -> bool:
    k = _knockout_state(folder)
    if k is not None:
        return k.get("winner") is not None
    return any((s / "scores.csv").exists() for s in find_stages(folder))


def is_tournament_folder(folder: Path) -> bool:
    return find_stage(folder) is not None


def world_folders(stage: Path) -> dict[str, Path]:
    """world name -> folder holding its logs (looked up two levels deep)."""
    out: dict[str, Path] = {}
    for c in stage.iterdir():
        if not c.is_dir() or c.name in ("configs", "attempts"):
            continue
        if is_world_folder(c):
            out[c.name] = c
            continue
        try:
            for g in c.iterdir():
                if g.is_dir() and is_world_folder(g):
                    out[g.name] = g
        except OSError:
            pass
    return out


def _expected_worlds(stage: Path) -> int | None:
    p = stage / "assigned_configs.json"
    if not p.exists():
        return None
    try:
        with open(p) as f:
            d = json.load(f)
        return len(d)
    except Exception:
        return None


def _scores_from_worlds(stage: Path) -> pd.DataFrame:
    """For running tournaments, before scores.csv exists: read each finished world's results."""
    rows = []
    for res in stage.glob("*/results.json"):
        try:
            with open(res) as f:
                r = json.load(f)
        except Exception:
            continue
        sc = r.get("scores")
        if isinstance(sc, list):
            for x in sc:
                if isinstance(x, dict):
                    rows.append(x)
        elif isinstance(sc, dict):
            try:
                rows.extend(pd.DataFrame(sc).to_dict("records"))
            except Exception:
                pass
    return pd.DataFrame(rows)


def _welch_p(a: np.ndarray, b: np.ndarray) -> float | None:
    if len(a) < 2 or len(b) < 2:
        return None
    from scipy.stats import ttest_ind

    p = float(ttest_ind(a, b, equal_var=False).pvalue)
    return None if np.isnan(p) else p


def tournament_summary(folder: Path | str) -> dict[str, Any]:
    folder = Path(folder)
    stage = find_stage(folder)
    if stage is None:
        raise FileNotFoundError(f"{folder} is not a tournament folder")
    stages = find_stages(folder)
    knockout = _knockout_state(folder)
    parts, complete = [], bool(stages)
    for x in stages:
        part = read_table(x, "scores")
        if part is None or not len(part):
            part, complete = _scores_from_worlds(x), False
        parts.append(part)
    if knockout is not None:
        complete = is_finished(folder)
    scores = pd.concat(parts, ignore_index=True) if len(parts) > 1 else parts[0]
    worlds = {k: v for x in stages for k, v in world_folders(x).items()}
    counts = [_expected_worlds(x) for x in stages]
    expected = None if None in counts else sum(c or 0 for c in counts)
    if scores is None or not len(scores) or "score" not in scores.columns:
        return dict(name=folder.name, path=str(folder), stage=str(stage), complete=False, n_done=len(worlds), n_expected=expected, leaderboard=[], points={}, by_level={}, by_config={}, configs=[], worlds=[])
    s = scores.copy()
    if "base_stats_folder" in s.columns:
        # worlds run after a resume are recorded under the stage's name: recover the world's own
        bad = ~s["world"].astype(str).isin(worlds.keys()) & s["base_stats_folder"].notna()
        s.loc[bad, "world"] = s.loc[bad, "base_stats_folder"].map(lambda p: Path(str(p)).name)
    s["type"] = s["agent_type"].map(short_type)
    # the controller class, without negmas' adapter prefix, so it can be resolved again
    full = {short_type(t): str(t).split(":")[-1] for t in s["agent_type"].unique()}
    spec = _studio_spec(folder, stage)
    kind = spec.get("world") or ("std" if any(".std." in v or ".scml2020." in v for v in full.values()) else "oneshot")
    name_col = "agent_name" if "agent_name" in s.columns else "agent_id"
    s["level"] = s[name_col].astype(str).str.extract(r"@(\d+)$")[0]
    if spec.get("self_play"):
        # scml's score calculators are consolidated: each competitor row holds the *sum* over all
        # factories of its type that compete in the world. Self-play enters the agent twice, so keep
        # one row per world with the mean of those factories (their levels differ, so drop the level).
        n = s.groupby(["world", "type"])["score"].transform("size")
        s = s.assign(score=s["score"] / n).drop_duplicates(subset=["world", "type"]).assign(level=None)
    s["config"] = s["world"].astype(str).str.split("_").str[0]
    configs = sorted(s["config"].unique())
    cfg_label = {c: f"Config {i + 1}" for i, c in enumerate(configs)}

    g = s.groupby("type")["score"]
    board = pd.DataFrame(dict(mean=g.mean(), median=g.median(), std=g.std(), min=g.min(), max=g.max(), n=g.count())).sort_values("mean", ascending=False)
    if knockout is not None:  # the order of a knockout is how far each agent got, then its mean score
        rounds = {short_type(t): n for t, n in knockout.get("rounds", {}).items()}
        board = board.loc[sorted(board.index, key=lambda t: (-rounds.get(t, 0), -board.loc[t, "mean"]))]
    leader = board.index[0]
    lead_pts = s.loc[s["type"] == leader, "score"].to_numpy()
    leaderboard = []
    for t, r in board.iterrows():
        p = None if t == leader else _welch_p(lead_pts, s.loc[s["type"] == t, "score"].to_numpy())
        leaderboard.append(dict(type=t, full_type=full.get(t, t), mean=r["mean"], median=r["median"], std=None if pd.isna(r["std"]) else r["std"], min=r["min"], max=r["max"], n=int(r["n"]), p_vs_leader=p))

    by_level = s.dropna(subset=["level"]).groupby(["type", "level"])["score"].mean().unstack()
    by_cfg = s.groupby(["type", "config"])["score"].mean().unstack()
    per_world = s.groupby(["world", "type"])["score"].mean().unstack()
    wl = []
    for w, row in per_world.iterrows():
        folder_ = worlds.get(str(w))
        wl.append(dict(world=str(w), config=cfg_label.get(str(w).split("_")[0], "?"), path=str(folder_) if folder_ else None, scores={k: (None if pd.isna(v) else float(v)) for k, v in row.items()}))
    return dict(
        name=folder.name if folder != stage else stage.name,
        path=str(folder),
        stage=str(stage),
        world=kind,
        year=spec.get("year"),
        self_play=bool(spec.get("self_play")),
        knockout=knockout,
        complete=complete,
        n_done=sum(len(list(x.glob("*/results.json"))) for x in stages) or len(worlds),
        n_expected=expected,
        leaderboard=leaderboard,
        points={t: sorted(float(v) for v in vals) for t, vals in g},
        by_level={t: {f"Level {lv}": float(v) for lv, v in row.items() if not pd.isna(v)} for t, row in by_level.iterrows()},
        by_config={t: {cfg_label[c]: float(v) for c, v in row.items() if not pd.isna(v)} for t, row in by_cfg.iterrows()},
        configs=[cfg_label[c] for c in configs],
        worlds=wl,
    )


# ---------------------------------------------------------------------------
# running
# ---------------------------------------------------------------------------

def _studio_spec(folder: Path, stage: Path) -> dict[str, Any]:
    """The spec scml-studio saved when it started this tournament (empty for others)."""
    for d in (folder, stage, stage.parent):
        p = d / "studio-tournament.json"
        if p.exists():
            try:
                with open(p) as f:
                    return json.load(f)
            except Exception:
                return {}
    return {}


def runner_args(spec: dict[str, Any]) -> dict[str, Any]:
    """Competitors (and background agents) for scml's `anac<year>_<track>` runner.

    A self-play tournament has one agent in every factory. negmas' `tournament` only
    runs while there are at least two competitors, so the agent competes against
    itself as two competitors, with itself as the only non-competitor too.
    """
    from .agents import resolve

    kind, year = spec.get("world", "oneshot"), spec.get("year")
    comps = [resolve(c, kind, year) for c in spec["competitors"]]
    if spec.get("self_play"):
        if len(comps) != 1:
            raise ValueError("A self-play tournament has exactly one agent")
        # negmas then runs two worlds per configuration (both orders of [A, A]), which it needs for fairness
        return dict(competitors=[comps[0], comps[0]], non_competitors=[comps[0]], n_competitors_per_world=2)
    return dict(competitors=comps)


def tournament_args(spec: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """The checked arguments of a tournament: (runner arguments, generation and constructor parameters of its worlds)."""
    kind, year = spec.get("world", "oneshot"), spec.get("year")
    gen, init = split(kind, year, spec.get("extra"), tournament=True)
    if spec.get("n_steps") is not None:
        gen.setdefault("n_steps", int(spec["n_steps"]))
    given = split_tournament(kind, year, spec.get("tournament_params"))
    args = dict(n_configs=int(spec.get("n_configs") or 2), n_runs_per_world=int(spec.get("n_runs_per_world") or 1), parallelism=spec.get("parallelism") or "parallel", compact=True)
    args |= given
    if spec.get("self_play"):
        for k in ("non_competitors", "non_competitor_params", "n_competitors_per_world", "dynamic_non_competitors", "dynamic_non_competitor_params"):
            if given.get(k) is not None:
                raise ValueError(f"A self-play tournament decides {k} itself: every factory runs the same agent")
            args.pop(k, None)
    players = runner_args(spec)
    n = len(players["competitors"])
    params = args.get("competitor_params")
    if params is not None:
        own = 1 if spec.get("self_play") else n
        each = [params] * own if isinstance(params, dict) else list(params)
        if len(each) != own:
            raise ValueError(f"competitor_params needs one object per competitor: {own} (got {len(each)})")
        if spec.get("self_play"):
            each = each * n
            args["non_competitor_params"] = [dict(each[0])]
        args["competitor_params"] = [dict(x) for x in each]
    k = args.get("n_competitors_per_world")
    if k is not None and not 1 <= k <= n:
        raise ValueError(f"n_competitors_per_world must be between 1 and the number of competitors, {n} (got {k})")
    return args | players, gen, init


def _with_world_params(tournament, gen: dict[str, Any], init: dict[str, Any]):
    """negmas' `tournament`, with world parameters given to each world as it is generated.

    scml's runners take some world parameters as keywords, but set others themselves (the levels
    of a OneShot world, what is published) and cannot pass on the ones `generate` makes. So the
    parameters go in where scml generates a world's configuration. It is saved exactly as
    generated (`__exact_params`), and worlds are built from that, also after a resume.
    """
    import inspect

    import scml.utils as su

    named = set(inspect.signature(su.anac_config_generator).parameters)

    def run(**kwargs):
        generate = kwargs["config_generator"]

        def generate_with_params(**kw):
            configs = generate(**(kw | gen))
            for c in configs:
                wp = c["world_params"]
                # scml calls `generate` again for each world, only to place the agents: JSON would turn our
                # ranges into lists there, so leave them to the exact configuration
                for k in gen:
                    if k not in named:
                        wp.pop(k, None)
                        c.pop(k, None)
                if init:
                    exact = apply_world(su.deserialize(wp["__exact_params"]), init)
                    wp["__exact_params"] = su.serialize(exact, deep=True, ignore_lambda=True)
                    wp.update({k: v for k, v in init.items() if k in wp})
            return configs

        return tournament(**(kwargs | dict(config_generator=generate_with_params)))

    return run


class TournamentRun:
    """A tournament running in its own process, observed through its folder."""

    def __init__(self, folder: Path, spec: dict[str, Any]):
        self.folder = Path(folder)
        self.spec = spec
        self.id = self.folder.name
        self.proc: subprocess.Popen | None = None

    @classmethod
    def create(cls, spec: dict[str, Any], tournaments_dir: Path) -> "TournamentRun":
        name = spec.get("name")
        if not name:  # two tournaments started within a second get different folders
            base = f"t-{time.strftime('%Y%m%d-%H%M%S')}"
            name, i = base, 2
            while (tournaments_dir / name).exists():
                name, i = f"{base}-{i}", i + 1
        folder = tournaments_dir / name
        folder.mkdir(parents=True, exist_ok=False)
        spec = dict(spec, name=name)
        with open(folder / "studio-tournament.json", "w") as f:
            json.dump(spec, f, indent=1)
        return cls(folder, spec)

    @classmethod
    def load(cls, folder: Path) -> "TournamentRun":
        with open(folder / "studio-tournament.json") as f:
            return cls(folder, json.load(f))

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self) -> None:
        if self.running:
            return
        self._drop_unfinished_worlds()
        log = open(self.folder / "studio-run.log", "a")
        self.proc = subprocess.Popen([sys.executable, "-m", "scml_studio.tournaments", str(self.folder)], stdout=log, stderr=subprocess.STDOUT, start_new_session=True, env=child_env())

    def _drop_unfinished_worlds(self) -> None:
        """A world killed mid-run leaves a folder without results.json, and negmas then
        skips it on resume. Remove such folders (only in tournaments we created) so they run again."""
        import shutil

        for c in [c for stage in find_stages(self.folder) for c in stage.iterdir()]:
            if c.is_dir() and c.name not in ("configs", "attempts") and not (c / "results.json").exists():
                shutil.rmtree(c, ignore_errors=True)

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
        stages = find_stages(self.folder)
        done = sum(len(list(x.glob("*/results.json"))) for x in stages)
        counts = [_expected_worlds(x) for x in stages]
        expected = sum(c or 0 for c in counts) if counts and None not in counts else None
        status = "running" if self.running else ("finished" if is_finished(self.folder) else ("stopped" if stages else "new"))
        return dict(id=self.id, name=self.spec.get("name"), status=status, n_done=done, n_expected=expected, spec=self.spec, path=str(self.folder))


def _find_spec(start: Path) -> tuple[dict[str, Any], Path] | None:
    """The studio spec of the tournament a world folder belongs to (walking up from it)."""
    for d in [start, *start.parents]:
        p = d / "studio-tournament.json"
        if p.exists():
            with open(p) as f:
                return json.load(f), d
    return None


def studio_world_generator(**kwargs):
    """The world generator scml-studio hands to negmas: the year's own generator, then the log level.

    A plain module-level function, so negmas (and its worker processes) can find it by name.
    It reads the level from the tournament's `studio-tournament.json`, found from the world's
    log folder. At `full` it records every factory's ufun after each step and writes them
    into the world's folder as it goes (negmas has no end-of-world hook, and stops worlds
    early at their time limit).
    """
    import scml.utils as su

    from .agents import track_info
    from .loglevel import TOURNAMENT_DEFAULT, apply, check, write_level

    log_folder = (kwargs.get("world_params") or {}).get("log_folder")
    found = _find_spec(Path(log_folder)) if log_folder else None
    spec = found[0] if found else {}
    info = track_info(spec.get("world", "oneshot"), spec.get("year"))
    world = getattr(su, info["generator"])(**kwargs)
    level = check(spec.get("log_level"), TOURNAMENT_DEFAULT)
    apply(world, level)
    folder = Path(world.log_folder or log_folder or ".")
    try:
        write_level(folder, level)
    except OSError:
        pass
    if level == "full":
        _record_ufuns(world, folder)
    return world


def _record_ufuns(world, folder: Path) -> None:
    from .ufuns import record_step, save_ufuns

    step = world.step

    def recording_step(*args, **kwargs):
        go_on = step(*args, **kwargs)
        record_step(world)
        n = int(world.current_step)
        if not go_on or n >= int(world.n_steps) or n % 5 == 0:
            try:
                save_ufuns(world, folder)
            except OSError:
                pass
        return go_on

    world.step = recording_step


def _worker(folder: Path) -> None:
    """Runs inside the child process."""
    from negmas.tournaments import evaluate_tournament, run_tournament
    import scml.utils as su

    with open(folder / "studio-tournament.json") as f:
        spec = json.load(f)
    from .agents import track_info

    info = track_info(spec.get("world", "oneshot"), spec.get("year"))
    fn, calc = info["runner"], info["calculator"]
    args, gen, init = tournament_args(spec)
    su.tournament = _with_world_params(su.tournament, gen, init)  # this process runs nothing else
    how = {k: args[k] for k in ("parallelism", "total_timeout", "scheduler_ip", "scheduler_port", "verbose", "compact") if k in args}

    def play(args: dict[str, Any], name: str, stage: Path | None) -> Path:
        """Create the worlds unless `stage` has them, run those without results, and evaluate."""
        if stage is None:
            stage = Path(getattr(su, fn)(**args, tournament_path=str(folder), name=name, configs_only=True))
            if stage.name == "configs":  # configs_only returns the configs folder inside the stage
                stage = stage.parent
            print("created", stage, flush=True)
        # studio_world_generator calls the year's generator and applies the log level
        run_tournament(stage, world_generator=studio_world_generator, score_calculator=getattr(su, calc), print_exceptions=True, **how)
        print("ran", flush=True)
        evaluate_tournament(stage, recursive=True, metric="mean")
        print("evaluated", flush=True)
        return stage

    if args.get("round_robin") is False and not spec.get("self_play"):
        _knockout(folder, args, play)
    else:
        play(args, "t", find_stage(folder))


def _knockout(folder: Path, args: dict[str, Any], play) -> None:
    """A tournament with `round_robin=False`: matches of `n_competitors_per_world` agents, the best of each going on.

    negmas does this in one go, without a way to continue after a stop (and fails when the
    agents do not divide evenly into matches), so the matches are tournaments of their own here,
    with what was played so far in `studio-knockout.json`. A left-over agent skips a round.
    """
    import random

    from negmas.helpers import get_full_type_name

    comps = list(args["competitors"])
    names = [get_full_type_name(c) for c in comps]
    if len(set(names)) != len(names):
        raise ValueError("A knockout tournament (round_robin=False) needs different competitors")
    params = args.get("competitor_params")
    size = args.get("n_competitors_per_world") or len(comps)
    if size < 2:
        raise ValueError("A knockout tournament (round_robin=False) needs at least 2 competitors per world")
    k = _knockout_state(folder) or dict(order=random.sample(range(len(comps)), len(comps)), matches={}, rounds={n: 0 for n in names}, winner=None)

    def save() -> None:
        tmp = folder / (KNOCKOUT + ".tmp")
        tmp.write_text(json.dumps(k, indent=1))
        tmp.replace(folder / KNOCKOUT)

    save()
    left, level = list(k["order"]), 1
    while len(left) > 1:
        ahead = []
        for i in range(0, len(left), size):
            group = left[i : i + size]
            if len(group) == 1:
                ahead += group
                continue
            name = f"match-{level:02}-{i // size + 1:02}"
            if name not in k["matches"]:
                mine = args | dict(competitors=[comps[j] for j in group], n_competitors_per_world=len(group), round_robin=True)
                if params is not None:
                    mine["competitor_params"] = [params[j] for j in group]
                started = next((c for c in find_stages(folder) if c.name.startswith(name)), None)
                stage = play(mine, name, started)
                scores = read_table(stage, "scores")
                if scores is None or not len(scores):
                    raise RuntimeError(f"No world of {name} gave scores")
                mean = scores.groupby(scores["agent_type"].map(lambda t: str(t).split(":")[-1]))["score"].mean()
                best = max(group, key=lambda j: mean.get(names[j], float("-inf")))
                k["matches"][name] = dict(agents=[names[j] for j in group], winner=names[best])
                save()
            ahead.append(names.index(k["matches"][name]["winner"]))
        k["rounds"].update({names[j]: level for j in ahead})
        left, level = ahead, level + 1
    k["winner"] = names[left[0]]
    save()


if __name__ == "__main__":
    from . import patches

    patches.apply()
    _worker(Path(sys.argv[1]))
