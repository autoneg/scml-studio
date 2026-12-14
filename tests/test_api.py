"""The HTTP API, driven the way the browser drives it."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SCML_STUDIO_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HOME", str(tmp_path))  # keep the library away from real logs
    from scml_studio.server import State, create_app

    with TestClient(create_app(State())) as c:
        yield c


def test_meta_lists_agents_and_contexts(client):
    m = client.get("/api/meta").json()
    names = [a["name"] for a in m["agents"]["oneshot"]]
    assert "GreedyOneShotAgent" in names
    assert any(c["cls"] == "StrongSupplierContext" for c in m["contexts"]["oneshot"])


def test_live_world_flow(client):
    s = client.post("/api/live", json=dict(world="oneshot", agents=["GreedyOneShotAgent", "RandDistOneShotAgent"], n_steps=6, seed=4)).json()
    wid = s["id"]
    assert s["status"] == "paused" and s["current_step"] == 0
    s = client.post(f"/api/live/{wid}/step", json={"n": 3}).json()
    assert s["current_step"] == 3
    summary = client.get(f"/api/live/{wid}/summary").json()
    assert summary["steps_done"] == 3
    negs = client.get(f"/api/live/{wid}/negotiations", params=dict(step=1)).json()
    assert negs and all(n["step"] == 1 for n in negs)
    nid = negs[0]["id"]
    assert client.get(f"/api/live/{wid}/negotiation/{nid}").status_code == 200
    s = client.post(f"/api/live/{wid}/checkpoint").json()
    assert [c["step"] for c in s["checkpoints"]] == [0, 3]
    fork = client.post(f"/api/live/{wid}/fork", json={"step": 2}).json()
    assert fork["id"] != wid and fork["current_step"] == 2, "a fork starts at the requested step"
    assert fork["forked_from"]["step"] == 2
    lib = client.get("/api/library", params=dict(refresh=True)).json()
    assert {x["id"] for x in lib["live"]} >= {wid, fork["id"]}
    folder = [i for i in lib["items"] if i["name"] == wid][0]["path"]
    w = client.get("/api/world", params=dict(path=folder)).json()
    assert w["steps_done"] == 3 and w["checkpoints"] == [0, 3]


def test_bad_inputs_are_explained(client):
    r = client.post("/api/live", json=dict(agents=["no.such.Agent"]))
    assert r.status_code == 400 and "Could not create" in r.json()["detail"]
    r = client.post("/api/experiments", json=dict(test="NotAnAgent", baseline="GreedyOneShotAgent"))
    assert r.status_code == 400
    assert client.get("/api/world", params=dict(path="/nonexistent")).status_code == 404


def test_frontend_is_served(client):
    assert "scml-studio" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200


@pytest.mark.parametrize("world,agents,levels", [("oneshot", ["GreedyOneShotAgent", "RandDistOneShotAgent"], 2), ("std", ["GreedyStdAgent", "RandomStdAgent"], 3)])
def test_negotiation_in_utility_space(client, world, agents, levels):
    s = client.post("/api/live", json=dict(world=world, agents=agents, n_steps=4, n_processes=levels, seed=5)).json()
    wid = s["id"]
    client.post(f"/api/live/{wid}/step", json={"n": 2})
    negs = client.get(f"/api/live/{wid}/negotiations", params=dict(step=1)).json()
    n = client.get(f"/api/live/{wid}/negotiation/{negs[0]['id']}").json()
    assert n["has_utility"]
    # offers are credited to the agents that made them (negotiators are named after the partner)
    assert {t["by"] for t in n["trace"]} <= {n["buyer"], n["seller"]}
    r = client.get(f"/api/live/{wid}/negotiation/{negs[0]['id']}/utility")
    assert r.status_code == 200 and r.json()["figure"]["data"]
    # the saved folder keeps the ufuns, so the plot works after reopening it
    client.post(f"/api/live/{wid}/checkpoint")
    lib = client.get("/api/library", params=dict(refresh=True)).json()
    folder = [i for i in lib["items"] if i["name"] == wid][0]["path"]
    r = client.get("/api/world/negotiation/utility", params=dict(path=folder, id=negs[0]["id"]))
    assert r.status_code == 200 and r.json()["figure"]["data"]
    assert client.get("/vendor/plotly.min.js").status_code == 200


@pytest.mark.parametrize("world,agents,levels", [("oneshot", ["GreedyOneShotAgent", "RandDistOneShotAgent"], 2), ("std", ["GreedyStdAgent", "RandomStdAgent"], 3)])
def test_trace_carries_both_utilities(client, world, agents, levels):
    s = client.post("/api/live", json=dict(world=world, agents=agents, n_steps=4, n_processes=levels, seed=5)).json()
    wid = s["id"]
    client.post(f"/api/live/{wid}/step", json={"n": 2})
    negs = client.get(f"/api/live/{wid}/negotiations", params=dict(step=1)).json()
    # the longest negotiation: most offers to compare
    nid = max(negs, key=lambda x: x["rounds"])["id"]
    n = client.get(f"/api/live/{wid}/negotiation/{nid}").json()
    assert "utility_note" not in n
    u = n["utility"]
    assert u["seller"]["id"] == n["seller"] and u["buyer"]["id"] == n["buyer"]
    assert u["seller"]["reserved"] is not None and u["buyer"]["reserved"] is not None
    offered = [t for t in n["trace"] if t["offer"]]
    assert offered and all(isinstance(t["u_seller"], float) and isinstance(t["u_buyer"], float) for t in offered)
    if not n["failed"]:
        last = [t for t in offered if tuple(t["offer"]) == tuple(n["agreement_tuple"])][-1]
        assert u["seller"]["agreement"] == pytest.approx(last["u_seller"]) and u["buyer"]["agreement"] == pytest.approx(last["u_buyer"])
    # each agent's offers in the utility-space plot sit at (u_seller, u_buyer) of the same offers
    fig = client.get(f"/api/live/{wid}/negotiation/{nid}/utility").json()["figure"]
    for who, role in ((n["seller"], "seller"), (n["buyer"], "buyer")):
        mine = [t for t in offered if t["by"] == who]
        plotted = [d for d in fig["data"] if d.get("name") == f"{who} ({role})" and d.get("xaxis", "x") == "x"]
        assert len(plotted) == 1
        assert plotted[0]["x"] == pytest.approx([t["u_seller"] for t in mine])
        assert plotted[0]["y"] == pytest.approx([t["u_buyer"] for t in mine])
        # and the sender's own utility is the one on its own axis
        own = "u_seller" if role == "seller" else "u_buyer"
        assert [t[own] for t in mine] == pytest.approx(plotted[0]["x" if role == "seller" else "y"])
    # reopened from disk the utilities are still there
    client.post(f"/api/live/{wid}/checkpoint")
    lib = client.get("/api/library", params=dict(refresh=True)).json()
    folder = [i for i in lib["items"] if i["name"] == wid][0]["path"]
    saved = client.get("/api/world/negotiation", params=dict(path=folder, id=nid)).json()
    assert [t.get("u_seller") for t in saved["trace"]] == pytest.approx([t.get("u_seller") for t in n["trace"]])


def test_trace_without_recorded_ufuns_explains_why():
    from scml_studio.data import WorldData

    n = dict(step=0, seller="a", buyer="b", trace=[dict(round=0, by="a", offer=[1, 0, 10])])
    w = WorldData.__new__(WorldData)
    w.ufuns = {}
    w._add_utilities(n)
    assert "utility" not in n and "not recorded" in n["utility_note"] and "u_seller" not in n["trace"][0]
