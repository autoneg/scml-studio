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
    f.write_text(AGENT.format(cls="MyAgent", version=1), encoding="utf-8")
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
    assert json.loads((home / "my_agents.json").read_text(encoding="utf-8"))["agents"][0]["id"] == e["id"]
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
    f.write_text(AGENT.format(cls="MyAgent", version=2), encoding="utf-8")
    b = c.post("/api/live", json=dict(world="oneshot", agents=[f"{mod}.MyAgent"], n_steps=8, seed=1)).json()
    st = c.app.state.studio

    def versions(wid):
        return {getattr(getattr(x, "_obj", x), "VERSION", None) for x in st.live[wid].world.agents.values()} - {None}

    assert versions(a["id"]) == {1} and versions(b["id"]) == {2}
    assert c.post(f"/api/live/{a['id']}/step", json={"n": 3}).json()["current_step"] == 3
    assert c.post(f"/api/live/{a['id']}/pause").status_code == 200, "a world still pickles after its agent's file changed"
    assert versions(a["id"]) == {1}
    fork = c.post(f"/api/live/{a['id']}/fork", json={"step": 3})
    assert fork.status_code == 200, fork.text
    assert versions(fork.json()["id"]) == {1}, "a fork continues the world as it was"
    ck = Path(st.live[a["id"]].folder) / "checkpoints" / "step-00003.ckpt"
    assert ck.exists()
    code = (f"from pathlib import Path\nfrom scml_studio.live import LiveWorld\nlw = LiveWorld.from_checkpoint(Path({str(ck)!r}))\n"
            "v = {getattr(getattr(x, '_obj', x), 'VERSION', None) for x in lw.world.agents.values()} - {None}\n"
            "lw.step(10)\nprint('steps', lw.current_step, 'versions', sorted(v))\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env={**os.environ, "SCML_STUDIO_HOME": str(home)}, cwd=str(home))
    assert "steps 8 versions [1]" in out.stdout, out.stdout + out.stderr[-2000:]


def test_registered_agent_plays_in_a_tournament(env, tmp_path):
    c, f, mod, _ = env
    _register(c, f)
    r = c.post("/api/tournaments", json=dict(world="oneshot", competitors=[f"{mod}.MyAgent", "RandDistOneShotAgent"], n_configs=1, n_steps=4, parallelism="serial", log_level="summary"))
    assert r.status_code == 200, r.text
    t = c.app.state.studio.tournaments[r.json()["path"]]
    deadline = time.time() + 300
    while t.running and time.time() < deadline:
        time.sleep(1)
    assert t.state()["status"] == "finished", (t.folder / "studio-run.log").read_text(encoding="utf-8", errors="replace")[-2000:]


def test_name_clash_and_broken_file_are_explained(env):
    c, f, mod, _ = env
    clash = f.parent / "enum.py"
    clash.write_text(AGENT.format(cls="X", version=1), encoding="utf-8")
    r = c.post("/api/my-agents", json=dict(path=str(clash)))
    assert r.status_code == 400 and "already importable" in r.json()["detail"]
    broken = f.parent / f"{mod}_broken.py"
    broken.write_text("def oops(:\n", encoding="utf-8")
    r = c.post("/api/my-agents", json=dict(path=str(broken)))
    assert r.status_code == 400 and "SyntaxError" in r.json()["detail"]
    assert c.get("/api/agents", params=dict(track="oneshot")).status_code == 200


def test_package_and_snapshot(env):
    c, f, mod, home = env
    pkg = f.parent / f"{mod}_pkg"
    (pkg / "sub").mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "sub" / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "sub" / "agent.py").write_text(AGENT.format(cls="Deep", version=1), encoding="utf-8")
    e = _register(c, pkg)
    assert [x["path"] for x in e["classes"]] == [f"{mod}_pkg.sub.agent.Deep"]
    s = c.post(f"/api/my-agents/{e['id']}/snapshot").json()
    assert s["snapshot_of"] == str(pkg.resolve()) and Path(s["path"]).parent == home / "agents"
    new_path = s["classes"][0]["path"]
    assert new_path.endswith(".sub.agent.Deep") and new_path != e["classes"][0]["path"]
    w = c.post("/api/live", json=dict(world="oneshot", agents=[new_path], n_steps=3, seed=2))
    assert w.status_code == 200, w.text


def test_a_class_added_to_the_file_is_accepted_without_restarting(env):
    c, f, mod, _ = env
    e = _register(c, f)
    assert c.post("/api/live", json=dict(world="oneshot", agents=[f"{mod}.MyAgent"], n_steps=3)).status_code == 200  # imports the module
    f.write_text(AGENT.format(cls="MyAgent", version=2) + AGENT.format(cls="Newer", version=3).split("\n\n\nclass NotAnAgent")[0].replace("from scml.oneshot.agents import GreedyOneShotAgent\n", ""), encoding="utf-8")
    r = c.post(f"/api/my-agents/{e['id']}/rescan").json()
    assert r["new"] == [f"{mod}.Newer"]
    _register(c, f)  # keep both
    r = c.post("/api/tournaments", json=dict(world="oneshot", competitors=[f"{mod}.Newer", "RandDistOneShotAgent"], n_configs=1, n_steps=3, parallelism="serial", log_level="summary"))
    assert r.status_code == 200, r.text
    c.app.state.studio.tournaments[r.json()["path"]].stop()


def test_registered_agent_in_an_experiment(env, tmp_path):
    c, f, mod, _ = env
    _register(c, f)
    r = c.post("/api/experiments", json=dict(world="oneshot", test=f"{mod}.MyAgent", baseline="GreedyOneShotAgent", context="StrongSupplierContext", n_steps=4, seeds=1, jobs=1, log_level="summary"))
    assert r.status_code == 200, r.text
    x = c.app.state.studio.experiment(r.json()["path"])
    deadline = time.time() + 300
    while x.running and time.time() < deadline:
        time.sleep(1)
    s = c.get("/api/experiment", params=dict(path=r.json()["path"])).json()
    assert s["run"]["status"] == "finished", (Path(r.json()["path"]) / "studio-run.log").read_text(encoding="utf-8", errors="replace")[-2000:]
    assert s["cells"] and s["cells"][0]["n"] == 1


def test_folder_of_modules(env):
    c, f, mod, _ = env
    d = f.parent / f"{mod}_dir"
    d.mkdir()
    (d / f"{mod}_a.py").write_text(AGENT.format(cls="A", version=1), encoding="utf-8")
    (d / f"{mod}_b.py").write_text(AGENT.format(cls="B", version=1), encoding="utf-8")
    (d / f"{mod}_tool.py").write_text("print('a helper script')\nVALUE = 1\n", encoding="utf-8")
    (d / "json.py").write_text("raise SystemExit('never imported')\n", encoding="utf-8")  # name taken by the standard library
    (d / "setup.py").write_text("raise SystemExit('never imported')\n", encoding="utf-8")
    e = _register(c, d)
    assert sorted(x["path"] for x in e["classes"]) == [f"{mod}_a.A", f"{mod}_b.B"]
    assert "json" not in e["modules"] and "setup" not in e["modules"] and not e["errors"]
    assert c.post("/api/live", json=dict(world="oneshot", agents=[f"{mod}_a.A", f"{mod}_b.B"], n_steps=3)).status_code == 200
    import json as stdlib_json

    assert sys.modules["json"] is stdlib_json, "refresh never drops a module the folder does not own"
