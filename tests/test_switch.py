"""Hot-switching a factory's strategy in a live world."""

from __future__ import annotations

import gc
import weakref
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scml_studio.data import load_world_folder
from scml_studio.live import LiveWorld, RunSpec, SwitchRefused

KINDS = [
    ("oneshot", ["GreedyOneShotAgent", "RandDistOneShotAgent"], "SyncRandomOneShotAgent"),
    ("std", ["GreedyStdAgent", "RandomStdAgent"], "SyncRandomStdAgent"),
]


@pytest.fixture
def runs(tmp_path: Path) -> Path:
    d = tmp_path / "runs"
    d.mkdir()
    return d


def _factories(lw: LiveWorld) -> list[dict]:
    return [a for a in lw._agents() if not a["system"]]


@pytest.mark.parametrize("world,agents,new", KINDS)
def test_switch_one_factory(runs: Path, world: str, agents: list[str], new: str):
    lw = LiveWorld.create(RunSpec(world=world, agents=agents, n_steps=10, seed=5), runs)
    lw.step(4)
    target = _factories(lw)[0]
    old_obj = weakref.ref(lw.world.agents[target["id"]]._obj)
    recs = lw.switch(target["id"], new)
    assert [(r["step"], r["agent"], r["from"], r["to"]) for r in recs] == [(4, target["id"], target["type"], new)]
    assert recs[0]["future_sales"] >= 0 and recs[0]["future_supplies"] >= 0, "the switch records the commitments it inherits"
    if world == "oneshot":
        assert recs[0]["future_sales"] == recs[0]["future_supplies"] == 0, "nothing outlives a step in oneshot"
    after = {a["id"]: a for a in _factories(lw)}
    assert after[target["id"]]["type"] == new, "the reported type follows the new strategy"
    assert sum(a["type"] == new for a in after.values()) == 1, "only the chosen factory changed"
    adapter = lw.world.agents[target["id"]]
    assert adapter._obj._owner is adapter and adapter._obj.awi is adapter.awi and adapter._obj.id == target["id"]
    # nothing in the world still holds (and could call) the old strategy
    gc.collect()
    assert old_obj() is None
    s = lw.snapshot().summary()
    assert s["switches"][0]["agent"] == target["id"] and s["switches"][0]["to"] == new
    assert lw.state()["switches"][0]["to"] == new
    meta = json.loads((lw.folder / "studio.json").read_text(encoding="utf-8"))
    assert meta["switches"][0]["to"] == new, "studio.json records the switch"
    lw.step(100)
    assert lw.status == "finished", lw.error
    scores = lw.snapshot().scores
    assert target["id"] in scores and all(v == v for v in scores.values())
    d = load_world_folder(lw.folder)
    assert d.switches[0]["agent"] == target["id"]
    assert {a["id"]: a["type"] for a in d.agents}[target["id"]] == new


@pytest.mark.parametrize("world,agents,new", KINDS)
def test_switch_all_of_a_type(runs: Path, world: str, agents: list[str], new: str):
    lw = LiveWorld.create(RunSpec(world=world, agents=agents, n_steps=8, seed=6), runs)
    lw.step(2)
    old = agents[0]
    ids = [a["id"] for a in _factories(lw) if a["type"] == old]
    others = {a["id"]: a["type"] for a in _factories(lw) if a["type"] != old}
    assert ids
    recs = lw.switch_type(old, new)
    assert sorted(r["agent"] for r in recs) == sorted(ids)
    now = {a["id"]: a["type"] for a in _factories(lw)}
    assert all(now[i] == new for i in ids)
    assert all(now[i] == t for i, t in others.items()), "factories of other types keep their strategy"
    lw.step(100)
    assert lw.status == "finished", lw.error


def test_switch_at_step_zero_and_bad_requests(runs: Path):
    lw = LiveWorld.create(RunSpec(agents=["GreedyOneShotAgent"], n_steps=5, seed=1), runs)
    aid = _factories(lw)[0]["id"]
    lw.switch(aid, "RandDistOneShotAgent")  # before the world started: the world initialises it
    with pytest.raises(ValueError):
        lw.switch("SELLER", "GreedyOneShotAgent")
    with pytest.raises(ValueError):
        lw.switch("nobody", "GreedyOneShotAgent")
    with pytest.raises(ValueError):
        lw.switch_type("NoSuchType", "GreedyOneShotAgent")
    with pytest.raises(Exception):
        lw.switch(aid, "no.such.Agent")
    with pytest.raises(ValueError):
        lw.switch(aid, "scml_studio.live.RunSpec")  # not an agent
    assert len(lw.switches) == 1, "failed switches are not recorded"
    lw.step(100)
    assert lw.status == "finished", lw.error
    with pytest.raises(SwitchRefused):
        lw.switch(aid, "GreedyOneShotAgent")


def test_switch_is_refused_while_running(runs: Path):
    lw = LiveWorld.create(RunSpec(agents=["GreedyOneShotAgent", "RandDistOneShotAgent"], n_steps=200, seed=2), runs)
    lw.delay = 0.05
    aid = _factories(lw)[0]["id"]
    lw.play()
    try:
        assert lw.status == "running"
        with pytest.raises(SwitchRefused):
            lw.switch(aid, "SyncRandomOneShotAgent")
    finally:
        lw.pause()
    assert not lw.switches
    lw.switch(aid, "SyncRandomOneShotAgent")  # fine once paused
    assert len(lw.switches) == 1


@pytest.mark.parametrize("world,agents,new", KINDS)
def test_checkpoint_round_trip_after_switch(runs: Path, world: str, agents: list[str], new: str):
    """Continuing from the checkpoint taken at a switch, in a fresh process, matches the
    uninterrupted run, and keeps the switch."""
    full = LiveWorld.create(RunSpec(world=world, agents=agents, n_steps=12, seed=7, name="full"), runs)
    full.step(4)
    target = _factories(full)[0]["id"]
    full.switch(target, new)
    full.step(12)
    part = LiveWorld.create(RunSpec(world=world, agents=agents, n_steps=12, seed=7, name="part"), runs)
    part.step(4)
    part.switch(target, new)
    ck = part.checkpoint_at(4)
    assert ck is not None and ck.name == "step-00004.ckpt"
    code = (
        "import json\n"
        "from pathlib import Path\n"
        "from scml_studio.live import LiveWorld\n"
        f"lw = LiveWorld.from_checkpoint(Path({str(ck)!r}))\n"
        f"t = {{a['id']: a['type'] for a in lw._agents()}}[{target!r}]\n"
        "sw = lw.switches\n"
        "lw.step(100)\n"
        "print(json.dumps(dict(type=t, switches=sw, status=lw.status, scores=lw.snapshot().scores)))\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, env={**os.environ, "PYTHONHASHSEED": "0"})
    r = json.loads(out.stdout.strip().splitlines()[-1])
    assert r["type"] == new and r["switches"][0]["agent"] == target
    assert r["status"] == "finished"
    assert r["scores"] == pytest.approx(full.snapshot().scores)


def test_fork_after_pruning_keeps_the_switch(runs: Path):
    lw = LiveWorld.create(RunSpec(agents=["GreedyOneShotAgent", "RandDistOneShotAgent"], n_steps=60, seed=3), runs)
    lw.checkpoint_every = 1  # make pruning kick in
    lw.step(3)
    aid = _factories(lw)[0]["id"]
    lw.switch(aid, "SyncRandomOneShotAgent")
    lw.step(10)
    assert 3 in [c["step"] for c in lw.checkpoints()], "the checkpoint at the switch is never pruned"
    ck = lw.checkpoint_at(8)
    assert ck is not None
    fork = LiveWorld.from_checkpoint(ck, runs, fork=True, at_step=8, fork_seed=1)
    assert {a["id"]: a["type"] for a in fork._agents()}[aid] == "SyncRandomOneShotAgent"
    assert fork.switches and fork.switches[0]["step"] == 3


def test_switch_through_the_api(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SCML_STUDIO_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HOME", str(tmp_path))
    from scml_studio.server import State, create_app

    with TestClient(create_app(State())) as c:
        s = c.post("/api/live", json=dict(world="std", agents=["GreedyStdAgent", "RandomStdAgent"], n_steps=6, seed=4)).json()
        wid = s["id"]
        assert s["kind"] == "std"
        c.post(f"/api/live/{wid}/step", json={"n": 2})
        summ = c.get(f"/api/live/{wid}/summary").json()
        f = [a for a in summ["agents"] if not a["system"]]
        one = f[0]["id"]
        r = c.post(f"/api/live/{wid}/switch", json=dict(agent=one, to="SyncRandomStdAgent"))
        assert r.status_code == 200 and r.json()["switches"][0]["agent"] == one
        r = c.post(f"/api/live/{wid}/switch", json=dict(agent=one, to="RandomStdAgent", all=True))
        assert r.status_code == 200
        summ = c.get(f"/api/live/{wid}/summary").json()
        assert {a["id"]: a["type"] for a in summ["agents"]}[one] == "RandomStdAgent"
        assert len(summ["switches"]) == 2
        greedy = [a["id"] for a in f if a["type"] == "GreedyStdAgent"]
        r = c.post(f"/api/live/{wid}/switch", json=dict(type="GreedyStdAgent", to="scml.std.agents.SyncRandomStdAgent"))
        assert r.status_code == 200
        assert {x["agent"] for x in r.json()["switches"][2:]} == set(greedy) - {one}
        assert c.post(f"/api/live/{wid}/switch", json=dict(agent=one, to="nope.Agent")).status_code == 400
        assert c.post(f"/api/live/{wid}/switch", json=dict(agent=one)).status_code == 400
        c.post(f"/api/live/{wid}/step", json={"n": 100})
        assert c.post(f"/api/live/{wid}/switch", json=dict(agent=one, to="GreedyStdAgent")).status_code == 409


@pytest.mark.parametrize("world,year,agents,new", [
    ("oneshot", 2022, ["GreedyOneShotAgent", "RandDistOneShotAgent"], "SyncRandomOneShotAgent"),
    ("oneshot", 2025, ["GreedyOneShotAgent", "RandDistOneShotAgent"], "SyncRandomOneShotAgent"),
    ("std", 2025, ["GreedyStdAgent", "RandomStdAgent"], "SyncRandomStdAgent"),
])
def test_switch_in_other_years(runs: Path, world: str, year: int, agents: list[str], new: str):
    lw = LiveWorld.create(RunSpec(world=world, year=year, agents=agents, n_steps=6, seed=2), runs)
    assert lw.state()["switchable"]
    lw.step(2)
    aid = _factories(lw)[0]["id"]
    lw.switch(aid, new)
    assert {a["id"]: a["type"] for a in _factories(lw)}[aid] == new
    lw.step(100)
    assert lw.status == "finished", lw.error


def test_scml2020_style_worlds_refuse_switching(runs: Path):
    from scml_studio.agents import builtin_agents

    names = [a["name"] for a in builtin_agents("std", 2023)][:2]
    lw = LiveWorld.create(RunSpec(world="std", year=2023, agents=names, n_steps=4, seed=1), runs)
    assert not lw.state()["switchable"]
    aid = _factories(lw)[0]["id"]
    with pytest.raises(SwitchRefused):
        lw.switch(aid, names[-1])
