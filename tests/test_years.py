"""SCML years and tracks, scml-agents strategies and self-play."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scml_studio.agents import DEFAULT_YEAR, builtin_agents, resolve, track_info, tracks, world_class
from scml_studio.catalog import _team, compatible
from scml_studio.live import LiveWorld, RunSpec, world_agents
from scml_studio.tournaments import TournamentRun, runner_args, tournament_summary


def test_tracks_come_from_the_installed_scml():
    ts = {(t["track"], t["year"]): t for t in tracks()}
    assert ("oneshot", 2024) in ts and ("std", 2024) in ts
    assert ("oneshot", 2020) not in ts, "scml has no 2020 oneshot runner"
    import scml.utils as su

    for t in ts.values():
        assert hasattr(su, t["runner"]) and hasattr(su, t["generator"]) and hasattr(su, t["calculator"])
        assert t["defaults"], "every track has background agents"
    if ("std", 2022) in ts:
        assert ts[("std", 2022)]["style"] == "scml2020" and ts[("std", 2022)]["calculator"] == "balance_calculator2022"


def test_no_year_means_2024():
    assert DEFAULT_YEAR == 2024
    assert world_class("oneshot").__name__ == "SCML2024OneShotWorld"
    assert world_class("std").__name__ == "SCML2024StdWorld"
    assert builtin_agents("oneshot") == builtin_agents("oneshot", 2024)
    assert RunSpec.from_dict(dict(world="std", agents=["GreedyStdAgent"])).year is None
    with pytest.raises(ValueError):
        track_info("oneshot", 1999)


def _other_year(track: str) -> int:
    ys = [t["year"] for t in tracks() if t["track"] == track and t["year"] != 2024 and t["style"] != "scml2020"]
    if not ys:
        pytest.skip(f"no {track} year besides 2024 in this scml")
    return ys[-1]


@pytest.mark.parametrize("track", ["oneshot", "std"])
def test_live_world_of_another_year_checkpoints_and_forks(tmp_path: Path, track: str):
    year = _other_year(track)
    agents = [a["name"] for a in builtin_agents(track, year)][:1]
    lw = LiveWorld.create(RunSpec(world=track, year=year, agents=agents, n_steps=6, seed=3), tmp_path)
    assert type(lw.world).__name__ == f"SCML{year}{'OneShot' if track == 'oneshot' else 'Std'}World"
    lw.step(3)
    ck = lw.checkpoint()
    fork = LiveWorld.from_checkpoint(ck, tmp_path, fork=True)
    assert fork.spec is not None and fork.spec.year == year
    fork.step(10)
    assert fork.current_step == 6


def test_old_style_std_world_runs(tmp_path: Path):
    old = [t for t in tracks() if t["style"] == "scml2020"]
    if not old:
        pytest.skip("no SCML2020-style std track in this scml")
    year = old[-1]["year"]
    lw = LiveWorld.create(RunSpec(world="std", year=year, agents=old[-1]["defaults"][:2], n_steps=5, seed=1), tmp_path)
    lw.step(3)
    s = lw.snapshot().summary()
    assert s["agents"] and lw.current_step == 3
    assert resolve("DecentralizingAgent", "std", year).__name__ == "DecentralizingAgent"


def test_self_play_world_has_one_agent_type(tmp_path: Path):
    lw = LiveWorld.create(RunSpec(world="oneshot", year=_other_year("oneshot"), agents=["GreedyOneShotAgent"], n_steps=4, seed=2), tmp_path)
    types = {a["full_type"].split(":")[-1].split(".")[-1] for a in world_agents(lw.world) if not a["system"]}
    assert types == {"GreedyOneShotAgent"}


def test_self_play_runner_args():
    a = runner_args(dict(world="oneshot", year=2024, competitors=["GreedyOneShotAgent"], self_play=True))
    assert a["competitors"][0] is a["competitors"][1] is a["non_competitors"][0]
    assert a["n_competitors_per_world"] == 2
    with pytest.raises(ValueError):
        runner_args(dict(world="oneshot", competitors=["GreedyOneShotAgent", "RandDistOneShotAgent"], self_play=True))


def test_self_play_tournament_of_another_year(tmp_path: Path):
    year = _other_year("oneshot")
    t = TournamentRun.create(dict(world="oneshot", year=year, self_play=True, competitors=["GreedyOneShotAgent"], n_configs=1, n_steps=5, parallelism="serial"), tmp_path)
    t.start()
    deadline = time.time() + 300
    while t.running and time.time() < deadline:
        time.sleep(1)
    assert t.state()["status"] == "finished", (t.folder / "studio-run.log").read_text(encoding="utf-8", errors="replace")[-2000:]
    s = tournament_summary(t.folder)
    assert s["year"] == year and s["self_play"] and s["world"] == "oneshot"
    assert len(s["leaderboard"]) == 1 and "Greedy" in s["leaderboard"][0]["type"]
    stage = Path(s["stage"])
    import pandas as pd

    raw = pd.read_csv(stage / "scores.csv")
    n_worlds = raw["world"].nunique()
    assert s["leaderboard"][0]["n"] == n_worlds, "one score per world"
    assert s["leaderboard"][0]["mean"] == pytest.approx((raw.groupby("world")["score"].first() / raw.groupby("world").size()).mean())


def test_catalog_filtering():
    agents = [
        dict(path="a.A", track="oneshot", family="oneshot", year=2022),
        dict(path="b.B", track="std", family="oneshot", year=2024),
        dict(path="c.C", track="std", family="scml2020", year=2021),
        dict(path="d.D", track="std", family="other", year=2019),
        dict(path="e.E", track="std", family="oneshot", year=2021),  # not a 2024+ std submission
    ]
    assert [a["path"] for a in compatible(agents, "oneshot", "oneshot")] == ["a.A"]
    assert [a["path"] for a in compatible(agents, "std", "std")] == ["b.B"]
    assert [a["path"] for a in compatible(agents, "std", "scml2020")] == ["c.C"]
    assert _team("scml_agents.scml2026.oneshot.team_21022.efr_dist.agent.EFRDistOneShotAgent") == "team_21022"
    assert _team("scml_agents.scml2020.team_may.MMM") == "team_may"


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SCML_STUDIO_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HOME", str(tmp_path))
    from scml_studio.server import State, create_app

    st = State()
    # no scml-agents import in tests: serve a small fake list from the cache
    import json

    st.catalog.version = "test"
    st.catalog.cache_dir.mkdir(parents=True, exist_ok=True)
    with open(st.catalog.path, "w", encoding="utf-8") as f:
        json.dump(dict(version="test", errors=[], agents=[
            dict(path="scml.oneshot.agents.GreedySyncAgent", name="GreedySyncAgent", year=2023, track="oneshot", team="t1", family="oneshot", std_agent=False, winner=True, finalist=True),
            dict(path="x.y.OldAgent", name="OldAgent", year=2021, track="std", family="scml2020", team="t2", std_agent=False, winner=False, finalist=False),
        ]), f)
    with TestClient(create_app(st)) as c:
        yield c


def test_api_tracks_and_agents(client):
    m = client.get("/api/meta").json()
    assert set(m["worlds"]) == {"oneshot", "std"} and m["default_year"] == 2024
    assert any(t["track"] == "oneshot" and t["year"] == 2024 for t in m["tracks"])
    a = client.get("/api/agents", params=dict(track="oneshot", year=2025)).json()
    assert a["year"] == 2025 and a["scml_agents"]["status"] == "ready"
    assert [x["name"] for x in a["scml_agents"]["agents"]] == ["GreedySyncAgent"]
    assert any(b["name"] == "GreedyOneShotAgent" for b in a["builtin"])
    assert client.get("/api/agents", params=dict(track="oneshot", year=1999)).status_code == 400


def test_api_world_with_year_and_self_play_validation(client):
    s = client.post("/api/live", json=dict(world="oneshot", year=_other_year("oneshot"), agents=["scml.oneshot.agents.GreedySyncAgent"], n_steps=4)).json()
    assert s["spec"]["year"] == _other_year("oneshot")
    r = client.post("/api/tournaments", json=dict(world="oneshot", competitors=["GreedyOneShotAgent"]))
    assert r.status_code == 400
    r = client.post("/api/tournaments", json=dict(world="oneshot", self_play=True, competitors=["GreedyOneShotAgent", "RandDistOneShotAgent"]))
    assert r.status_code == 400
    r = client.post("/api/tournaments", json=dict(world="oneshot", year=1999, competitors=["GreedyOneShotAgent", "RandDistOneShotAgent"]))
    assert r.status_code == 400


@pytest.mark.parametrize("track,test,baseline,context", [
    ("oneshot", "EqualDistOneShotAgent", "GreedyOneShotAgent", "StrongSupplierContext"),
    ("oneshot", "EqualDistOneShotAgent", "GreedyOneShotAgent", None),
    ("std", "RandomStdAgent", "GreedyStdAgent", "StrongSupplierStdContext"),
    ("std", "RandomStdAgent", "GreedyStdAgent", None),
])
def test_experiment_in_another_year(track, test, baseline, context):
    from scml_studio.experiments import make_jobs, run_job

    year = _other_year(track)
    spec = dict(world=track, year=year, test=test, baseline=baseline, context=context, n_steps=5, seeds=1,
                opponents=None if context else [baseline], placement=None if context else {"0": ["test", "random"], "1": ["random", "random"]})
    r = run_job(spec, make_jobs(spec)[0], None)
    assert r["test_agents"] and r["diff"] == pytest.approx(r["test_score"] - r["baseline_score"])


def test_experiment_years_that_cannot_work_are_explained():
    from scml_studio.experiments import check_year

    old = [t for t in tracks() if t["style"] == "scml2020"]
    if old:
        with pytest.raises(ValueError, match="SCML2020"):
            check_year(dict(world="std", year=old[-1]["year"]))
    with pytest.raises(ValueError, match="2024"):
        check_year(dict(world="oneshot", year=_other_year("oneshot"), context="MonopolicContext"))
    check_year(dict(world="oneshot", year=_other_year("oneshot"), context="StrongSupplierContext"))
