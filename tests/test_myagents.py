"""Your own agents from disk: register, use everywhere, pick up edits, save copies."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

AGENT = '''
from scml.oneshot.agents import GreedyOneShotAgent


class {cls}(GreedyOneShotAgent):
    """A test agent."""

    VERSION = {version}


class NotAnAgent:
    pass
'''


@pytest.fixture
def env(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("SCML_STUDIO_HOME", str(home))
    monkeypatch.setenv("HOME", str(tmp_path))
    work = tmp_path / "work"
    work.mkdir()
    mod = f"mine_{uuid.uuid4().hex[:8]}"  # a unique module name per test: sys.modules is shared
    f = work / f"{mod}.py"
    f.write_text(AGENT.format(cls="MyAgent", version=1))
    from scml_studio.server import State, create_app

    with TestClient(create_app(State())) as c:
        yield c, f, mod, home
    for m in [m for m in sys.modules if m.startswith(mod)]:
        sys.modules.pop(m, None)


def _register(c, path, classes=None):
    r = c.post("/api/my-agents", json=dict(path=str(path), classes=classes))
    assert r.status_code == 200, r.text
    return r.json()


def test_scan_finds_only_agent_classes_defined_there(env):
    c, f, mod, _ = env
    s = c.post("/api/my-agents/scan", json=dict(path=str(f))).json()
    assert [x["path"] for x in s["classes"]] == [f"{mod}.MyAgent"]
    assert s["classes"][0]["family"] == "oneshot" and not s["clashes"] and not s["errors"]


def test_registered_agent_is_offered_where_it_fits(env):
    c, f, mod, home = env
    e = _register(c, f)
    assert json.loads((home / "my_agents.json").read_text())["agents"][0]["id"] == e["id"]
    one = c.get("/api/agents", params=dict(track="oneshot", year=2025)).json()["my_agents"]
    assert [a["path"] for a in one] == [f"{mod}.MyAgent"]
    assert c.get("/api/agents", params=dict(track="std", year=2025)).json()["my_agents"], "a OneShotAgent plays in 2024+ std worlds"
    assert not c.get("/api/agents", params=dict(track="std", year=2022)).json()["my_agents"], "but not in SCML2020-style worlds"
    c.delete(f"/api/my-agents/{e['id']}")
    assert not c.get("/api/my-agents").json()["agents"]


def test_edits_reach_new_worlds_and_old_worlds_keep_running(env):
    c, f, mod, home = env
    _register(c, f)
    a = c.post("/api/live", json=dict(world="oneshot", agents=[f"{mod}.MyAgent"], n_steps=8, seed=1)).json()
    f.write_text(AGENT.format(cls="MyAgent", version=2))
    b = c.post("/api/live", json=dict(world="oneshot", agents=[f"{mod}.MyAgent"], n_steps=8, seed=1)).json()
    st = c.app.state.studio

    def versions(wid):
        return {getattr(getattr(x, "_obj", x), "VERSION", None) for x in st.live[wid].world.agents.values()} - {None}

    assert versions(a["id"]) == {1} and versions(b["id"]) == {2}
    assert c.post(f"/api/live/{a['id']}/step", json={"n": 3}).json()["current_step"] == 3
    c.post(f"/api/live/{a['id']}/pause")
    fork = c.post(f"/api/live/{a['id']}/fork", json={"step": 3})
    assert fork.status_code == 200, fork.text
    ck = sorted((Path(st.live[a["id"]].folder) / "checkpoints").glob("*.ckpt"))[-1]
    code = f"from pathlib import Path\nfrom scml_studio.live import LiveWorld\nlw = LiveWorld.from_checkpoint(Path({str(ck)!r}))\nlw.step(10)\nprint('steps', lw.current_step)\n"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env={**os.environ, "SCML_STUDIO_HOME": str(home)}, cwd=str(home))
    assert "steps 8" in out.stdout, out.stderr[-2000:]


def test_registered_agent_plays_in_a_tournament(env, tmp_path):
    c, f, mod, _ = env
    _register(c, f)
    r = c.post("/api/tournaments", json=dict(world="oneshot", competitors=[f"{mod}.MyAgent", "RandDistOneShotAgent"], n_configs=1, n_steps=4, parallelism="serial", log_level="summary"))
    assert r.status_code == 200, r.text
    t = c.app.state.studio.tournaments[r.json()["path"]]
    deadline = time.time() + 300
    while t.running and time.time() < deadline:
        time.sleep(1)
    assert t.state()["status"] == "finished", (t.folder / "studio-run.log").read_text()[-2000:]


def test_name_clash_and_broken_file_are_explained(env):
    c, f, mod, _ = env
    clash = f.parent / "enum.py"
    clash.write_text(AGENT.format(cls="X", version=1))
    r = c.post("/api/my-agents", json=dict(path=str(clash)))
    assert r.status_code == 400 and "already importable" in r.json()["detail"]
    broken = f.parent / f"{mod}_broken.py"
    broken.write_text("def oops(:\n")
    r = c.post("/api/my-agents", json=dict(path=str(broken)))
    assert r.status_code == 400 and "SyntaxError" in r.json()["detail"]
    assert c.get("/api/agents", params=dict(track="oneshot")).status_code == 200


def test_package_and_snapshot(env):
    c, f, mod, home = env
    pkg = f.parent / f"{mod}_pkg"
    (pkg / "sub").mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "sub" / "__init__.py").write_text("")
    (pkg / "sub" / "agent.py").write_text(AGENT.format(cls="Deep", version=1))
    e = _register(c, pkg)
    assert [x["path"] for x in e["classes"]] == [f"{mod}_pkg.sub.agent.Deep"]
    s = c.post(f"/api/my-agents/{e['id']}/snapshot").json()
    assert s["snapshot_of"] == str(pkg.resolve()) and Path(s["path"]).parent == home / "agents"
    new_path = s["classes"][0]["path"]
    assert new_path.endswith(".sub.agent.Deep") and new_path != e["classes"][0]["path"]
    w = c.post("/api/live", json=dict(world="oneshot", agents=[new_path], n_steps=3, seed=2))
    assert w.status_code == 200, w.text
