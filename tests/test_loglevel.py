"""Log levels: what worlds, tournaments and experiments save, and how the views cope."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scml_studio.data import load_world_folder
from scml_studio.tournaments import TournamentRun, find_stage, world_folders


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SCML_STUDIO_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HOME", str(tmp_path))
    from scml_studio.server import State, create_app

    with TestClient(create_app(State())) as c:
        yield c


def _live(client, level, steps=3):
    s = client.post("/api/live", json=dict(world="oneshot", year=2025, agents=["GreedyOneShotAgent", "RandDistOneShotAgent"], n_steps=6, seed=3, log_level=level)).json()
    wid = s["id"]
    client.post(f"/api/live/{wid}/step", json={"n": steps})
    return wid, client.get(f"/api/live/{wid}/summary").json()


def test_world_at_summary_level_opens_without_negotiations(client):
    wid, s = _live(client, "summary")
    assert s["log_level"] == "summary" and s["n_negotiations"] == 0 and not s["has_ufuns"]
    assert s["edges"] or s["glob"], "the production graph and stats are still there"
    client.post(f"/api/live/{wid}/pause")
    folder = client.get(f"/api/live/{wid}").json()["checkpoints"][0]["path"].rsplit("/checkpoints/", 1)[0]
    on_disk = client.get("/api/world", params=dict(path=folder)).json()
    assert on_disk["log_level"] == "summary" and on_disk["n_negotiations"] == 0


def test_world_at_negotiations_level_explains_missing_utilities(client):
    wid, s = _live(client, "negotiations")
    assert s["log_level"] == "negotiations" and s["n_negotiations"] > 0 and not s["has_ufuns"]
    nid = client.get(f"/api/live/{wid}/negotiations", params=dict(step=1)).json()[0]["id"]
    n = client.get(f"/api/live/{wid}/negotiation/{nid}").json()
    assert n["trace"] and not n["has_utility"] and "log level" in n["utility_note"]
    r = client.get(f"/api/live/{wid}/negotiation/{nid}/utility")
    assert r.status_code == 409 and "log level" in r.json()["detail"]


def test_world_at_full_level_has_utilities(client):
    wid, s = _live(client, "full")
    assert s["has_ufuns"]
    nid = client.get(f"/api/live/{wid}/negotiations", params=dict(step=1)).json()[0]["id"]
    assert client.get(f"/api/live/{wid}/negotiation/{nid}/utility").status_code == 200


def test_unknown_level_is_refused(client):
    r = client.post("/api/live", json=dict(world="oneshot", agents=["GreedyOneShotAgent"], log_level="everything"))
    assert r.status_code == 400
    r = client.post("/api/tournaments", json=dict(world="oneshot", competitors=["GreedyOneShotAgent", "RandDistOneShotAgent"], log_level="everything"))
    assert r.status_code == 400


def test_tournament_at_full_level_records_ufuns_in_every_world(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SCML_STUDIO_HOME", str(tmp_path / "home"))
    t = TournamentRun.create(dict(world="oneshot", year=2025, competitors=["GreedyOneShotAgent", "RandDistOneShotAgent"], n_configs=1, n_steps=6, parallelism="parallel", log_level="full"), tmp_path / "t")
    t.start()
    deadline = time.time() + 300
    while t.running and time.time() < deadline:
        time.sleep(1)
    assert t.state()["status"] == "finished", (t.folder / "studio-run.log").read_text(encoding="utf-8", errors="replace")[-2000:]
    worlds = world_folders(find_stage(t.folder) or t.folder)
    assert worlds
    from scml_studio.server import State, create_app

    with TestClient(create_app(State())) as c:
        for folder in worlds.values():
            w = load_world_folder(folder)
            assert w.log_level == "full" and len(w.ufuns) == 6, f"every step's ufuns in {folder.name}"
            nid = str(w.negotiations["id"].iloc[0])
            r = c.get("/api/world/negotiation/utility", params=dict(path=str(folder), id=nid))
            assert r.status_code == 200, r.text


def test_tournament_at_summary_level_saves_no_negotiations(tmp_path: Path):
    t = TournamentRun.create(dict(world="oneshot", competitors=["GreedyOneShotAgent", "RandDistOneShotAgent"], n_configs=1, n_steps=4, parallelism="serial", log_level="summary"), tmp_path)
    t.start()
    deadline = time.time() + 300
    while t.running and time.time() < deadline:
        time.sleep(1)
    assert t.state()["status"] == "finished"
    for folder in world_folders(find_stage(t.folder) or t.folder).values():
        w = load_world_folder(folder)
        assert w.log_level == "summary" and len(w.negotiations) == 0 and not w.ufuns
        assert w.summary()["steps_done"] == 4


@pytest.mark.parametrize("level,ufuns", [("summary", False), ("full", True)])
def test_experiment_follows_the_level(level, ufuns):
    from scml_studio.experiments import make_jobs, run_job

    spec = dict(world="oneshot", test="EqualDistOneShotAgent", baseline="GreedyOneShotAgent", context="StrongSupplierContext", n_steps=4, seeds=1, log_level=level)
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        r = run_job(spec, make_jobs(spec)[0], d)
        w = load_world_folder(r["test_path"])
        assert w.log_level == level and bool(w.ufuns) is ufuns
        assert (len(w.negotiations) > 0) is (level != "summary")
