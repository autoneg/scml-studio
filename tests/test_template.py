"""docs/custom-agents.md, done for real: download the official template, fill it in, and run it in the three ways."""

from __future__ import annotations

import functools
import io
import os
import re
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

DOC = Path(__file__).parent.parent / "docs" / "custom-agents.md"
EMPTY = re.compile(r"    def first_proposals\(.*?return dict\(\)\n.*?    def counter_all\(.*?return dict\(\)\n", re.DOTALL)


@functools.lru_cache
def _download(track: str) -> bytes:
    """The newest template among those the docs link to."""
    urls = re.findall(rf"\((https://\S+/{track}\.zip)\)", DOC.read_text(encoding="utf-8"))
    assert len(urls) == 2
    problem: Exception | None = None
    for url in urls:
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return r.read()
        except (urllib.error.URLError, TimeoutError) as e:
            problem = e
    if os.environ.get("CI"):
        pytest.fail(f"no {track} template could be downloaded: {problem}")
    pytest.skip(f"no {track} template could be downloaded: {problem}")


@pytest.fixture(params=["oneshot", "std"])
def studio(request, tmp_path: Path, monkeypatch):
    """A studio with the filled-in template added to My agents."""
    monkeypatch.setenv("SCML_STUDIO_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HOME", str(tmp_path))
    folder = tmp_path / "template"
    zipfile.ZipFile(io.BytesIO(_download(request.param))).extractall(folder)
    f = folder / "myagent" / "myagent.py"
    code = re.search(r"```python\n(.*?)```", DOC.read_text(encoding="utf-8"), re.DOTALL)
    assert code
    filled, n = EMPTY.subn(lambda _: code.group(1), f.read_text(encoding="utf-8"))
    assert n == 1, "the template changed: update docs/custom-agents.md"
    f.write_text(filled, encoding="utf-8")
    from scml_studio.server import State, create_app

    with TestClient(create_app(State())) as c:
        r = c.post("/api/my-agents", json=dict(path=str(folder / "myagent")))
        assert r.status_code == 200, r.text
        assert [x["path"] for x in r.json()["classes"]] == ["myagent.myagent.MyAgent"]
        yield c, request.param
    for m in [m for m in sys.modules if m.split(".")[0] == "myagent"]:
        sys.modules.pop(m)


ME = "myagent.myagent.MyAgent"


def _play(c: TestClient, **spec):
    r = c.post("/api/live", json=dict(n_steps=8, seed=1, **spec))
    assert r.status_code == 200, r.text
    wid = r.json()["id"]
    assert c.post(f"/api/live/{wid}/step", json={"n": 8}).json()["current_step"] == 8
    w = c.app.state.studio.live[wid].world  # type: ignore[attr-defined]
    assert type(w).__name__.startswith("SCML2027")
    types = {w.agents[a].short_type_name for a in w.agents if a not in ("SELLER", "BUYER")}
    mine = [k for k, a in w.agents.items() if "MyAgent" in a.type_name]
    deals = [x for x in w.saved_contracts if not {x["seller_name"], x["buyer_name"]} & {"SELLER", "BUYER"}]
    return types, mine, [x for x in deals if {x["seller_name"], x["buyer_name"]} & set(mine)]


def test_whole_world(studio):
    c, track = studio
    types, mine, deals = _play(c, world=track, agents=[ME])
    assert len(types) == 1 and mine, types
    assert deals, "MyAgent should trade"


def test_normal_world(studio):
    c, track = studio
    other = "GreedyOneShotAgent" if track == "oneshot" else "GreedyStdAgent"
    types, mine, deals = _play(c, world=track, agents=[ME, other])
    assert len(types) == 2 and mine, types
    assert deals, "MyAgent should trade with other agents"


def test_tournament(studio):
    c, track = studio
    other = "RandDistOneShotAgent" if track == "oneshot" else "RandomStdAgent"
    r = c.post("/api/tournaments", json=dict(world=track, competitors=[ME, other], n_configs=1, n_steps=8))
    assert r.status_code == 200, r.text
    path, end = r.json()["path"], time.time() + 400
    while time.time() < end:
        d = c.get("/api/tournament", params=dict(path=path)).json()
        if d["run"]["status"] != "running":
            break
        time.sleep(2)
    assert d["run"]["status"] == "finished", (Path(path) / "studio-run.log").read_text(encoding="utf-8", errors="replace")[-2000:]
    assert {x["type"] for x in d["leaderboard"]} == {"MyAgent", other} and d["year"] == 2027
