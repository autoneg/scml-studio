"""End-to-end checks of the data layer, live runs, checkpoints, experiments and tournaments.

Every test builds its own small worlds, so nothing depends on logs elsewhere.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from scml_studio.data import load_world_folder
from scml_studio.experiments import experiment_summary, make_jobs, run_job
from scml_studio.live import LiveWorld, RunSpec
from scml_studio.tournaments import TournamentRun, tournament_summary

AGENTS = ["GreedyOneShotAgent", "RandDistOneShotAgent"]


@pytest.fixture
def runs(tmp_path: Path) -> Path:
    d = tmp_path / "runs"
    d.mkdir()
    return d


def test_live_world_records_and_saves(runs: Path):
    lw = LiveWorld.create(RunSpec(agents=AGENTS, n_steps=8, seed=1), runs)
    lw.step(3)
    s = lw.snapshot().summary()
    assert s["steps_done"] == 3
    assert s["edges"], "contracts between factories should be recorded"
    assert all(len(p["score"]) == 3 for p in s["per"].values())
    lw.step(10)
    assert lw.status == "finished"
    d = load_world_folder(lw.folder)
    assert d.steps_done == 8
    assert d.scores == pytest.approx(lw.snapshot().scores)
    neg = d.negotiations_at(step=2)[0]
    assert d.negotiation(neg["id"])["trace"], "offer traces survive the round trip to disk"


@pytest.mark.parametrize("world,agents", [("oneshot", AGENTS), ("std", ["GreedyStdAgent", "RandomStdAgent"])])
def test_checkpoint_resume_matches_uninterrupted_run(runs: Path, world: str, agents: list[str]):
    """A world resumed from a checkpoint in a fresh process ends with the same scores."""
    full = LiveWorld.create(RunSpec(world=world, agents=agents, n_steps=12, seed=7, name="full"), runs)
    full.step(12)
    part = LiveWorld.create(RunSpec(world=world, agents=agents, n_steps=12, seed=7, name="part"), runs)
    part.step(5)
    ck = part.checkpoint()
    code = (
        "import json\n"
        "from pathlib import Path\n"
        "from scml_studio.live import LiveWorld\n"
        f"lw = LiveWorld.from_checkpoint(Path({str(ck)!r}))\n"
        "lw.step(100)\n"
        "print(json.dumps(lw.snapshot().scores))\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, env={**os.environ, "PYTHONHASHSEED": "0"})
    resumed = json.loads(out.stdout.strip().splitlines()[-1])
    assert resumed == pytest.approx(full.snapshot().scores)


def test_fork_starts_at_the_step_and_takes_its_own_path(runs: Path):
    lw = LiveWorld.create(RunSpec(agents=AGENTS, n_steps=15, seed=3), runs)
    lw.step(6)
    # no checkpoint at 4: the fork replays from step 0 up to 4, then reseeds
    fork = LiveWorld.from_checkpoint(lw.checkpoint_at(4), runs, fork=True, at_step=4, fork_seed=99)
    assert fork.folder != lw.folder and fork.current_step == 4
    assert fork.snapshot().scores == pytest.approx(_scores_at(lw, 4)), "the fork's past is the original's past"
    fork.step(100)
    lw.step(100)
    assert fork.snapshot().scores != pytest.approx(lw.snapshot().scores), "after the fork point the copy diverges"


def _scores_at(lw: LiveWorld, step: int) -> dict[str, float]:
    st = lw.snapshot().stats
    return {c[len("score_"):]: float(st[c].iloc[step - 1]) for c in st.columns if c.startswith("score_")}


def test_paused_run_opens_from_its_folder(runs: Path):
    lw = LiveWorld.create(RunSpec(agents=AGENTS, n_steps=10, seed=2), runs)
    lw.step(3)
    lw.checkpoint()
    assert load_world_folder(lw.folder).steps_done == 3


def test_experiment_pair_with_context_and_profile(tmp_path: Path):
    spec = dict(world="oneshot", test="EqualDistOneShotAgent", baseline="GreedyOneShotAgent", context="StrongSupplierContext", n_steps=8, seeds=1, profile=dict(shortfall_penalty=2.0, exo_quantity=0.5))
    folder = tmp_path / "x"
    folder.mkdir()
    (folder / "studio-experiment.json").write_text(json.dumps(spec), encoding="utf-8")
    r = run_job(spec, make_jobs(spec)[0], str(folder))
    slot = lambda names: [(n[:2], n.split("@")[-1]) for n in names]  # "00Eq@0" -> ("00", "0")
    assert slot(r["test_agents"]) == slot(r["baseline_agents"]), "both runs use the same slot"
    assert r["diff"] == pytest.approx(r["test_score"] - r["baseline_score"])
    (folder / "results.jsonl").write_text(json.dumps(r) + "\n", encoding="utf-8")
    s = experiment_summary(folder)
    assert s["n_done"] == 1 and s["cells"][0]["mean_diff"] == pytest.approx(r["diff"])
    assert load_world_folder(r["test_path"]).steps_done == 8


def test_experiment_custom_placement():
    spec = dict(world="oneshot", test="EqualDistOneShotAgent", baseline="GreedyOneShotAgent", opponents=["RandDistOneShotAgent"], placement={"0": ["random", "test", "random"], "1": ["baseline", "random", "random"]}, n_steps=6, seeds=1)
    r = run_job(spec, make_jobs(spec)[0], None)
    assert len(r["test_agents"]) == 1 and r["test_agents"][0].endswith("@0")


def test_tournament_runs_and_summarizes(tmp_path: Path):
    t = TournamentRun.create(dict(world="oneshot", competitors=AGENTS, n_configs=1, n_steps=5, parallelism="serial"), tmp_path)
    t.start()
    deadline = time.time() + 300
    while t.running and time.time() < deadline:
        time.sleep(1)
    assert t.state()["status"] == "finished", (t.folder / "studio-run.log").read_text(encoding="utf-8", errors="replace")[-2000:]
    s = tournament_summary(t.folder)
    assert s["complete"] and len(s["leaderboard"]) == 2
    assert all(w["path"] for w in s["worlds"]), "every world links to its logs"


def test_tournament_stop_and_resume_keeps_every_world(tmp_path: Path):
    t = TournamentRun.create(dict(world="oneshot", competitors=AGENTS + ["EqualDistOneShotAgent"], n_configs=2, n_steps=25, parallelism="parallel"), tmp_path)
    t.start()
    deadline = time.time() + 300
    while t.state()["n_done"] < 2 and t.running and time.time() < deadline:
        time.sleep(0.3)
    t.stop()
    assert t.state()["status"] in ("stopped", "finished")
    t2 = TournamentRun.load(t.folder)
    t2.start()
    while t2.running and time.time() < deadline + 300:
        time.sleep(1)
    st = t2.state()
    assert st["status"] == "finished" and st["n_done"] == st["n_expected"]
    s = tournament_summary(t.folder)
    counts = {r["type"]: r["n"] for r in s["leaderboard"]}
    assert len(set(counts.values())) == 1, f"every type plays the same number of worlds: {counts}"
    assert len(s["worlds"]) == st["n_expected"], "every world is listed under its own name"
    assert all(w["path"] for w in s["worlds"])


@pytest.mark.parametrize(
    "world,agents,procs",
    [("oneshot", AGENTS, 2), ("std", ["GreedyStdAgent", "RandomStdAgent"], 3)],
)
def test_summary_has_exogenous_values(runs: Path, world: str, agents: list[str], procs: int):
    """Exogenous value per side = quantity x unit price; std middle levels get none."""
    lw = LiveWorld.create(RunSpec(world=world, agents=agents, n_steps=6, n_processes=procs, seed=3), runs)
    lw.step(4)
    d = lw.snapshot()
    s = d.summary()
    for k in ("exo_in", "exo_out"):
        assert set(s[f"{k}_value"]) == set(s[k])
        for aid, qs in s[k].items():
            vs = s[f"{k}_value"][aid]
            assert len(vs) == len(qs) == 4
            assert all((q > 0) == (v > 0) for q, v in zip(qs, vs))
    assert sum(map(sum, s["exo_in_value"].values())) > 0
    assert sum(map(sum, s["exo_out_value"].values())) > 0
    # values match the contracts table
    c = d.contracts
    supply = c[c.seller.astype(str).str.startswith("SELLER")]
    expected = (supply.quantity * supply.unit_price).sum()
    assert sum(map(sum, s["exo_in_value"].values())) == pytest.approx(expected)
    # a world opened from its log folder gives the same values
    lw.step(10)
    live, disk = lw.snapshot().summary(), load_world_folder(lw.folder).summary()
    for k in ("exo_in_value", "exo_out_value"):
        assert disk[k] == live[k]
        assert sum(map(sum, disk[k].values())) > 0
    if procs > 2:
        middle = [a["id"] for a in s["agents"] if a.get("level") == 1]
        assert middle
        assert all(not any(s["exo_in_value"][m]) and not any(s["exo_out_value"][m]) for m in middle)


def test_factory_profiles_are_recorded_and_saved(runs: Path):
    lw = LiveWorld.create(RunSpec(agents=AGENTS, n_steps=4, seed=3), runs)
    lw.step(2)
    factories = [a for a in lw.snapshot().summary()["agents"] if not a["system"]]
    assert factories and all("shortfall_penalty_mean" in a["profile"] and a["profile"]["n_lines"] > 0 for a in factories)
    s = lw.snapshot().summary()
    assert set(s["edge_value"]) == set(s["edges"]) == set(s["edge_count"]), "every traded pair has a value and a count"
    k = next(iter(s["edges"]))
    assert sum(s["edge_count"][k]) >= 1 and sum(s["edge_value"][k]) > 0
    assert s["neg_edges"] and all(sum(s["neg_edges"].get(k, [0])) >= sum(v) for k, v in s["neg_failed"].items())
    lw.save()
    saved = [a for a in load_world_folder(lw.folder).agents if not a["system"]]
    assert [a["profile"] for a in saved] == [a["profile"] for a in factories]


def test_known_winners_fill_only_years_scml_agents_leaves_empty():
    from scml_studio.catalog import KNOWN_WINNERS, with_known_winners

    path = next(iter(KNOWN_WINNERS[(2026, "std")]))
    agents = [
        dict(path=path, year=2026, track="std", winner=False, finalist=True),
        dict(path="x.Other", year=2026, track="std", winner=False, finalist=False),
        dict(path=path, year=2026, track="oneshot", winner=False, finalist=False),  # not a oneshot winner
    ]
    out = with_known_winners(agents)
    assert out[0]["winner"] and out[0]["place"] == 1
    assert not out[1]["winner"] and not out[2]["winner"]
    # once scml-agents flags a winner for that year and track, the table is not used
    flagged = with_known_winners([dict(agents[1], winner=True), agents[0]])
    assert not flagged[1]["winner"]
