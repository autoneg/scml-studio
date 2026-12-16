"""Every parameter scml accepts can be set, in worlds and in tournaments, and nothing set means SCML 2027."""

from __future__ import annotations

import json
import time
import warnings
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from scml_studio.agents import track_info, world_class
from scml_studio.live import RunSpec, build_world
from scml_studio.params import NOT_WORKING, describe, parse_text, tournament_params, world_params
from scml_studio.tournaments import TournamentRun, tournament_args, tournament_summary

warnings.filterwarnings("ignore")

# Values for the parameters where "something other than the default" needs to know what it is.
# Worlds here have 2 levels of 3 factories (6 factories, 3 products) and 3 steps.
SPECIAL: dict[str, list[Any]] = {
    "n_steps": [2, {"range": [2, 3]}],
    "n_processes": [2, 3, {"range": [2, 3]}],
    "n_agents_per_process": [4, {"range": [2, 4]}, [2, 3]],
    "n_lines": [5, {"range": [5, 8]}],
    "process_inputs": [1, [1, 1]],
    "process_outputs": [1, [1, 1]],
    "initial_balance": [5000, {"range": [4000, 5000]}, [5000] * 6],
    "catalog_prices": [[10, 20, 35]],
    "agent_processes": [[0, 1]],
    "agent_params": [{}, [{}, {}]],
    "n_concurrent_negs_between_partners": [3],
    "horizon": [2],
    "quantity_multiplier": [2],
    "price_band": [2],
    "bankruptcy_limit": [0.5],
    "time_limit": [600, None],
    "log_stats_every": [1],
    "log_file_name": ["mylog.txt"],
    "event_file_name": ["ev.json"],
    "event_types": [["contract-signed"]],
    "profiles": [{"shortfall_penalty_mean": 0.33}, [{"n_lines": 10}] + [{}] * 5],
    "exogenous_contracts": [[dict(product=0, quantity=3, unit_price=10, time=0, revelation_time=0, seller=-1, buyer=0)]],
    "info": [{"note": "mine"}], "annotation": [{"note": "mine"}], "extra_checkpoint_info": [{"note": "mine"}],
    "mechanisms": [{"negmas.sao.SAOMechanism": {}}],
    "checkpoint_filename": ["ck"], "name": ["my-world"], "id": ["my-id"],
    "exogenous_horizon": [2], "negotiation_quota_per_step": [100], "negotiation_quota_per_simulation": [1000],
    "negotiation_breakdown_probability": [0.2],
}
# SCML2020-style worlds
OLD = {"horizon": [0.3, {"range": [0.2, 0.4]}], "max_productivity": [{"range": [0.5, 0.6]}], "profiles": [{"costs": [[2, "inf"]] * 10}], "n_steps": [8, {"range": [8, 9]}],
       "n_lines": [5]}  # in scml itself a range of lines and one max_productivity below 1 fail there


def samples(p: dict[str, Any], tmp: Path, style: str) -> list[Any]:
    """Values to try for a parameter: all of its choices, or one of each form it takes."""
    name, d = p["name"], p["default"]
    if p["kind"] == "choice":
        return [c["value"] for c in p["choices"]]
    if name in ("log_folder", "checkpoint_folder"):
        return [str(tmp / name)]
    table = SPECIAL | OLD if style == "scml2020" else SPECIAL
    if name in table:
        return table[name]
    assert p["kind"] == "number", f"say what to try for {name}"
    top = d["range"][1] if isinstance(d, dict) else d[0] if isinstance(d, list) else d
    one = 5 if not isinstance(top, (int, float)) else top * 0.5 if top else 0.1
    one = max(1, round(one)) if p["integer"] or isinstance(top, int) and top else one
    return [one] + ([{"range": [one, one * 2]}] if p.get("range") else [])


@pytest.mark.parametrize("track,year", [("oneshot", 2027), ("std", 2027), ("oneshot", 2024), ("std", 2022)])
def test_every_world_parameter_works(tmp_path: Path, monkeypatch, track: str, year: int):
    monkeypatch.chdir(tmp_path)
    style = track_info(track, year)["style"]
    agents = (track_info(track, year)["defaults"] * 2)[:2]
    if style != "scml2020":
        agents = ["RandDistOneShotAgent"] * 2 if track == "oneshot" else agents
    steps = 8 if style == "scml2020" else 3
    failed, works_now = {}, []
    for p in world_params(track, year):
        if p["fixed"]:
            continue
        tries = samples(p, tmp_path, style)
        if style == "scml2020" and p["name"] == "profiles":
            tries = []  # costs depend on where each factory is: see test_profiles_in_old_worlds
        for v in tries:
            extra = {"n_steps": steps, "n_processes": 2, "n_agents_per_process": 3, p["name"]: v}
            if p["name"] == "agent_processes":
                extra.pop("n_agents_per_process")
            broken = p["name"] in NOT_WORKING and NOT_WORKING[p["name"]][0] == v
            try:
                w = build_world(RunSpec(world=track, year=year, agents=agents, extra=json.loads(json.dumps(extra)), seed=1))
                for _ in range(2):
                    w.step()
                assert w.current_step == 2
                if broken:
                    works_now.append(p["name"])
            except Exception as e:  # collect them all: one run shows every parameter that does not work
                if broken:
                    continue
                failed[f"{p['name']}={v}"] = f"{type(e).__name__}: {e}"[:160]
    assert not failed, json.dumps(failed, indent=1)
    if style != "scml2020":
        assert not works_now, "scml can run these now: remove them from params.NOT_WORKING"


def _profile(w):
    return next(a.awi.profile for k, a in w.agents.items() if k not in ("SELLER", "BUYER"))


def test_old_worlds_reject_unknown_profile_fields():
    with pytest.raises(ValueError, match="no field 'n_lines'"):
        build_world(RunSpec(world="std", year=2022, agents=["DecentralizingAgent"], extra={"n_steps": 10, "profiles": {"n_lines": 5}}))


@pytest.mark.parametrize("track", ["oneshot", "std"])
def test_values_reach_the_world(track: str):
    """Reading values back: ones made into profiles, ones the year sets a rule for, choices and constructor ones."""
    extra = {"n_steps": 7, "n_processes": 3, "n_agents_per_process": 4, "n_lines": 6, "production_costs": 5, "shortfall_penalty": 0.7, "shortfall_penalty_dev": 0,
             "quantity_multiplier": 2, "neg_n_steps": 11, "publish_trading_prices": False, "agent_name_reveals_type": True}
    w = build_world(RunSpec(world=track, year=2027, agents=track_info(track, 2027)["defaults"], extra=extra, seed=3))
    assert (w.n_steps, w.n_processes, w.neg_n_steps) == (7, 3, 11)
    assert [len([a for a in c if a not in ("SELLER", "BUYER")]) for c in w.suppliers[1:]] == [4, 4, 4]
    f = _profile(w)
    assert f.n_lines == 6 and f.cost == 5 * (1 + f.level) or f.cost == 5  # scml scales costs by level
    assert f.shortfall_penalty_mean == pytest.approx(0.7)
    assert w.publish_trading_prices is False


def test_nothing_set_means_2027():
    """A world with no parameters is what scml's own 2027 class makes from the same seed."""
    from scml_studio.live import _seed

    for track in ("oneshot", "std"):
        agents = track_info(track, 2027)["defaults"]
        w = build_world(RunSpec(world=track, year=2027, agents=agents, seed=5))
        W = world_class(track, 2027)
        assert type(w) is W
        from scml_studio.agents import resolve

        _seed(5)
        ref = W(**W.generate(agent_types=[resolve(a, track, 2027) for a in agents]), no_logs=True)
        assert 50 <= w.n_steps <= 200 and w.n_steps == ref.n_steps and w.n_processes == ref.n_processes
        assert len(w.agents) == len(ref.agents) and np.allclose(w.catalog_prices, ref.catalog_prices)
        for n in ("price_band", "idle_line_cost_fraction", "price_range_anchor", "price_range_fraction", "cap_exogenous_quantities", "private_scoring_ufun", "perishable", "one_offer_per_step"):
            assert getattr(w, n, None) == getattr(ref, n, None), n


def test_new_runs_are_2027_by_default(tmp_path: Path, client: TestClient):
    meta = client.get("/api/meta").json()
    assert meta["new_year"] == {"oneshot": 2027, "std": 2027}
    r = client.post("/api/live", json={"world": "std"}).json()
    w = client.app.state.studio.live[r["id"]].world
    assert type(w).__name__ == "SCML2027StdWorld" and 50 <= w.n_steps <= 200


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SCML_STUDIO_HOME", str(tmp_path / "home"))
    from scml_studio.server import State, create_app

    app = create_app(State())
    return TestClient(app)


def test_parameters_are_listed_with_choices(client: TestClient):
    d = client.get("/api/params", params={"track": "std"}).json()
    by = {p["name"]: p for p in d["world"]}
    assert d["year"] == 2027
    assert by["price_range_anchor"]["default"] == "catalog" and "trading" in [c["value"] for c in by["price_range_anchor"]["choices"]]
    assert by["idle_line_cost_fraction"]["default"] == 0.2
    assert by["perishable"]["kind"] == "choice"
    assert client.get("/api/params", params={"track": "std", "year": 1999}).status_code == 400


def test_typed_text_and_clear_errors(client: TestClient):
    assert parse_text("0.2..0.5") == {"range": [0.2, 0.5]} and parse_text("1, 2") == [1, 2]
    r = client.post("/api/live", json={"world": "oneshot", "extra": {"n_lines": {"text": "4..4"}, "n_steps": {"text": "6"}}})
    assert r.status_code == 200 and client.app.state.studio.live[r.json()["id"]].world.n_steps == 6
    for extra in ({"nonsense": 1}, {"price_range_anchor": "moon"}, {"n_steps": {"text": "many"}}):
        r = client.post("/api/live", json={"world": "oneshot", "extra": extra})
        assert r.status_code == 400 and next(iter(extra)) in r.text


# ---------------------------------------------------------------------------
# tournaments
# ---------------------------------------------------------------------------


def _first_world(monkeypatch, folder: Path, spec: dict[str, Any]):
    """Create a tournament as the studio does and build its first world, without running it."""
    import scml.utils as su

    from scml_studio import tournaments as T

    folder.mkdir()
    (folder / "studio-tournament.json").write_text(json.dumps(spec), encoding="utf-8")
    args, gen, init = tournament_args(spec)
    with monkeypatch.context() as m:
        m.setattr(su, "tournament", T._with_world_params(su.tournament, gen, init))
        getattr(su, track_info(spec["world"], spec["year"])["runner"])(**args, tournament_path=str(folder), name="t", configs_only=True)
    stage = T.find_stage(folder)
    assert stage is not None
    from negmas.tournaments.tournaments import load

    first = load(stage / "assigned_configs.pickle")[0][0]
    first = {k: v for k, v in first.items() if not k.startswith("__")}  # as negmas does before it calls the generator
    return T.studio_world_generator(**first)


@pytest.mark.parametrize("track", ["oneshot", "std"])
def test_every_parameter_works_in_tournaments(tmp_path: Path, monkeypatch, track: str):
    monkeypatch.chdir(tmp_path)
    agents = ["RandDistOneShotAgent", "EqualDistOneShotAgent"] if track == "oneshot" else ["GreedyStdAgent", "RandomStdAgent"]
    base = dict(world=track, year=2027, competitors=agents, n_configs=1, n_runs_per_world=1, log_level="summary", parallelism="serial")
    failed, i = {}, 0
    for p in describe(track, 2027)["tournament_world"]:
        if p["fixed"]:
            continue
        for v in samples(p, tmp_path, track)[: 1 if p["name"] == "profiles" else 2]:  # a list of profiles needs a known number of factories
            if p["name"] in NOT_WORKING and NOT_WORKING[p["name"]][0] == v:
                continue
            i += 1
            extra = {"n_steps": 4, "n_processes": 2, p["name"]: v}
            try:
                w = _first_world(monkeypatch, tmp_path / f"w{i}", dict(base, extra=json.loads(json.dumps(extra))))
                w.step()
            except Exception as e:
                failed[f"{p['name']}={v}"] = f"{type(e).__name__}: {e}"[:160]
    assert not failed, json.dumps(failed, indent=1)


@pytest.mark.parametrize("track", ["oneshot", "std"])
def test_values_reach_tournament_worlds(tmp_path: Path, monkeypatch, track: str):
    agents = ["RandDistOneShotAgent", "EqualDistOneShotAgent"] if track == "oneshot" else ["GreedyStdAgent", "RandomStdAgent"]
    base = dict(world=track, year=2027, competitors=agents, n_configs=1, log_level="summary", parallelism="serial")
    extra = {"n_steps": 9, "n_processes": 3, "n_lines": 6, "neg_n_steps": 11, "shortfall_penalty": 0.7, "shortfall_penalty_dev": 0, "publish_trading_prices": False}
    w = _first_world(monkeypatch, tmp_path / "a", dict(base, extra=extra))
    assert (w.n_steps, w.n_processes, w.neg_n_steps, w.publish_trading_prices) == (9, 3, 11, False)
    assert _profile(w).n_lines == 6 and _profile(w).shortfall_penalty_mean == pytest.approx(0.7)
    w = _first_world(monkeypatch, tmp_path / "b", base)
    assert type(w) is world_class(track, 2027) and 50 <= w.n_steps <= 200


def test_tournament_parameters(tmp_path: Path, monkeypatch):
    """Every parameter of the tournament itself is accepted by scml's runner."""
    base = dict(world="oneshot", year=2027, competitors=["RandDistOneShotAgent", "EqualDistOneShotAgent"], n_configs=1, parallelism="serial", log_level="summary", extra={"n_steps": 4})
    table: dict[str, list[Any]] = {"competitor_params": [{}], "non_competitors": [["GreedyOneShotAgent"]], "dynamic_non_competitors": [["GreedyOneShotAgent"]], "total_timeout": [100], "n_competitors_per_world": [1], "n_configs": [2], "max_worlds_per_config": [2],
                                   "n_runs_per_world": [2], "min_factories_per_level": [2], "max_factories_per_level": [5], "scheduler_ip": ["127.0.0.1"], "scheduler_port": ["8786"], "parallelism": ["serial"]}
    failed, i = {}, 0
    for p in tournament_params("oneshot", 2027):
        values = table.get(p["name"]) or ([c["value"] for c in p["choices"]] if p["kind"] == "choice" else None)
        given: dict[str, Any] = {}
        if p["name"] in ("non_competitor_params", "dynamic_non_competitor_params"):
            values, given = [[{}]], {p["name"].replace("_params", "s"): ["GreedyOneShotAgent"]}
        if values is None:
            values = [p["default"] or 2]
        for v in values:
            if p["name"] == "round_robin" and not v:
                continue  # see test_knockout_tournament
            i += 1
            try:
                _first_world(monkeypatch, tmp_path / f"t{i}", dict(base, tournament_params={**given, p["name"]: v}))
            except Exception as e:
                failed[f"{p['name']}={v}"] = f"{type(e).__name__}: {e}"[:160]
    assert not failed, json.dumps(failed, indent=1)


def test_a_tournament_with_parameters_runs(tmp_path: Path):
    spec = dict(world="oneshot", year=2027, competitors=["RandDistOneShotAgent", "EqualDistOneShotAgent"], n_configs=1, parallelism="serial", extra={"n_steps": 5, "n_lines": {"range": [5, 6]}}, tournament_params={"n_competitors_per_world": 2})
    t = TournamentRun.create(spec, tmp_path)
    t.start()
    end = time.time() + 240
    while t.running and time.time() < end:
        time.sleep(1)
    assert t.state()["status"] == "finished", (t.folder / "studio-run.log").read_text(encoding="utf-8", errors="replace")[-2000:]
    assert len(tournament_summary(t.folder)["leaderboard"]) == 2


def test_knockout_tournament_stops_and_continues(tmp_path: Path):
    """`round_robin=False`: five agents in pairs, so one waits a round; it continues after a stop."""
    agents = ["RandDistOneShotAgent", "EqualDistOneShotAgent", "GreedyOneShotAgent", "SyncRandomOneShotAgent", "RandomOneShotAgent"]
    spec = dict(world="oneshot", year=2027, competitors=agents, n_configs=1, parallelism="serial", log_level="summary", extra={"n_steps": 4}, tournament_params={"round_robin": False, "n_competitors_per_world": 2})
    t = TournamentRun.create(spec, tmp_path)

    def wait(until):
        end = time.time() + 240
        while t.running and time.time() < end and not until():
            time.sleep(0.5)

    def matches():
        f = t.folder / "studio-knockout.json"
        return json.loads(f.read_text(encoding="utf-8"))["matches"] if f.exists() else {}

    t.start()
    wait(lambda: len(matches()) >= 1)
    t.stop()
    before = matches()
    assert before and t.state()["status"] == "stopped"
    t.start()
    wait(lambda: False)
    log = (t.folder / "studio-run.log").read_text(encoding="utf-8", errors="replace")[-2000:]
    assert t.state()["status"] == "finished", log
    d = tournament_summary(t.folder)
    k = d["knockout"]
    assert len(k["matches"]) == 4 and all(k["matches"][n] == m for n, m in before.items())
    assert k["winner"].endswith(d["leaderboard"][0]["type"])
    assert len(d["leaderboard"]) == 5 and d["n_done"] == d["n_expected"] == len(d["worlds"])


def test_experiments_take_parameters(tmp_path: Path):
    from scml_studio.experiments import _base_config, check_params

    spec = dict(world="std", year=2027, test="GreedyStdAgent", baseline="RandomStdAgent", placement={"0": ["test", "random"], "1": ["random", "random"]}, opponents=["GreedyStdAgent"], n_steps=6, seeds=1, extra={"n_lines": 4}, sweep=dict(var="price_range_anchor", values=["trading"]))
    check_params(spec)
    _base_config(spec, "trading")
    with pytest.raises(ValueError, match="cannot be set here"):
        check_params(dict(spec, extra={"n_processes": 3}))
