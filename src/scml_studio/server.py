"""The local web server: a JSON API plus the static frontend.

Everything is addressed by folder path (worlds, tournaments, experiments) except
live worlds, which have an id while they are held in memory. The server binds to
127.0.0.1 by default: it runs agent code and loads checkpoints, so it must not be
exposed to a network.
"""

from __future__ import annotations

import asyncio
import json
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, loglevel, myagents, params, views
from .agents import DEFAULT_YEAR, WORLDS, builtin_agents, new_year, track_info, tracks, user_path_setup
from .catalog import AgentCatalog
from .data import WorldData, load_world_folder
from .experiments import CONTEXTS, ExperimentRun, context_takes_year, experiment_summary
from .library import Library, classify
from .live import LiveWorld, RunSpec, SwitchRefused, snapshot_world
from .ufuns import capture, recorded
from .tournaments import TournamentRun, tournament_args, tournament_summary

STATIC = Path(__file__).parent / "static"

__all__ = ["create_app", "State"]


class ExternalWorld:
    """A world stepped by the user's own code (see `scml_studio.watch`)."""

    def __init__(self, world, wid: str):
        self.world = world
        self.id = wid

    def snapshot(self) -> WorldData:
        # the user steps this world: record the ufuns of each step we get to see
        step = int(self.world.current_step) - 1
        rec = recorded(self.world)
        if step >= 0 and step not in rec:
            rec[step] = capture(self.world)
        return snapshot_world(self.world)

    def state(self) -> dict[str, Any]:
        step = int(self.world.current_step)
        done = step >= int(self.world.n_steps)
        return dict(id=self.id, name=self.world.name, status="finished" if done else "external", current_step=step, n_steps=int(self.world.n_steps), delay=0, version=step, error=None, checkpoints=[], spec=None)


class State:
    """What the server holds in memory."""

    def __init__(self, extra_roots: list[Path] | None = None):
        self.library = Library(extra_roots)
        self.home = self.library.home
        self.live: dict[str, LiveWorld | ExternalWorld] = {}
        self.tournaments: dict[str, TournamentRun] = {}
        self.experiments: dict[str, ExperimentRun] = {}
        self._world_cache: dict[str, tuple[float, WorldData]] = {}
        self.lock = threading.Lock()
        self.catalog = AgentCatalog(self.home / "cache")

    def world(self, path: str) -> WorldData:
        """A world folder, cached until a file in it changes."""
        p = Path(path)
        if not p.is_dir():
            raise HTTPException(404, f"{path} does not exist")
        m = max((f.stat().st_mtime for f in p.iterdir() if f.is_file()), default=0)
        hit = self._world_cache.get(path)
        if hit and hit[0] == m:
            return hit[1]
        try:
            d = load_world_folder(p)
        except FileNotFoundError as e:
            raise HTTPException(404, str(e)) from e
        self._world_cache[path] = (m, d)
        return d

    def get_live(self, wid: str) -> LiveWorld | ExternalWorld:
        lw = self.live.get(wid)
        if lw is None:
            raise HTTPException(404, f"No live world {wid}")
        return lw

    def tournament(self, path: str) -> TournamentRun | None:
        p = Path(path)
        if not (p / "studio-tournament.json").exists():
            return None
        key = str(p)
        if key not in self.tournaments:
            self.tournaments[key] = TournamentRun.load(p)
        return self.tournaments[key]

    def experiment(self, path: str) -> ExperimentRun:
        p = Path(path)
        if not (p / "studio-experiment.json").exists():
            raise HTTPException(404, f"{path} is not an experiment")
        key = str(p)
        if key not in self.experiments:
            self.experiments[key] = ExperimentRun.load(p)
        return self.experiments[key]

    def shutdown(self) -> None:
        for lw in self.live.values():
            if isinstance(lw, LiveWorld) and lw.status == "running":  # pause => checkpoint
                lw.pause()
        for t in self.tournaments.values():
            t.stop()
        for x in self.experiments.values():
            x.stop()
        self.catalog.shutdown()


def create_app(state: State | None = None) -> FastAPI:
    st = state or State()
    @asynccontextmanager
    async def lifespan(_app):
        yield
        st.shutdown()

    app = FastAPI(title="scml-studio", version=__version__, lifespan=lifespan)
    app.state.studio = st

    # ---- meta & library ----------------------------------------------------
    @app.get("/api/meta")
    def meta():
        return dict(
            version=__version__,
            home=str(st.home),
            worlds=sorted(WORLDS),
            agents={k: builtin_agents(k) for k in WORLDS},
            default_year=DEFAULT_YEAR,  # what a saved spec without a year means
            new_year={k: new_year(k) for k in WORLDS},  # what a new run uses unless told otherwise
            log_levels=list(loglevel.LEVELS),
            tracks=[{k: t[k] for k in ("track", "year", "label", "style", "defaults")} for t in tracks()],
            contexts={k: [dict(name=n, cls=c, any_year=context_takes_year(k, c)) for n, c in v] for k, v in CONTEXTS.items()},
        )

    @app.get("/api/agents")
    def agents(track: str = "oneshot", year: int | None = None, retry: bool = False):
        """The agents that can play in this track and year: scml's own and scml-agents'.

        scml-agents' list is built in the background the first time (status "loading")."""
        try:
            t = track_info(track, year)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        if retry:
            st.catalog.retry()
        return dict(track=track, year=t["year"], label=t["label"], style=t["style"], defaults=t["defaults"],
                    builtin=builtin_agents(track, t["year"]), scml_agents=st.catalog.for_track(track, t["style"]),
                    my_agents=myagents.agents_for(t["style"]))

    @app.get("/api/params")
    def parameters(track: str = "oneshot", year: int | None = None):
        """Every parameter scml accepts for this track and year: of a world, a tournament, and a tournament's worlds."""
        try:
            return params.describe(track, year if year is not None else new_year(track))
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    def _new_spec(spec: dict[str, Any]) -> dict[str, Any]:
        """A spec for a new run: its year filled in and typed parameter values read."""
        spec = dict(spec)
        kind = spec.setdefault("world", "oneshot")
        if spec.get("year") in (None, ""):
            spec["year"] = new_year(kind)
        d = params.describe(kind, spec["year"])
        for key, known in (("extra", d["world"]), ("tournament_params", d["tournament"])):
            if spec.get(key):
                spec[key] = params.clean(known, spec[key])
        return spec

    # ---- named view presets of the World graph --------------------------------
    @app.get("/api/view-presets")
    def view_presets():
        return dict(presets=views.load())

    @app.put("/api/view-presets/{name}")
    def view_preset_save(name: str, settings: dict[str, Any] = Body(...)):
        try:
            return dict(presets=views.save(name, settings))
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    @app.delete("/api/view-presets/{name}")
    def view_preset_delete(name: str):
        return dict(presets=views.remove(name))

    # ---- your own agents on disk -------------------------------------------
    @app.get("/api/my-agents")
    def my_agents_list():
        return dict(agents=[dict(e, exists=Path(e["path"]).exists()) for e in myagents.load()], home=str(myagents.registry_path()))

    @app.post("/api/my-agents/scan")
    def my_agents_scan(path: str = Body(..., embed=True)):
        try:
            return myagents.scan(path)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    @app.post("/api/my-agents")
    def my_agents_add(path: str = Body(..., embed=True), classes: list[str] | None = Body(None, embed=True)):
        try:
            e = myagents.register(path, classes)
        except ValueError as ex:
            raise HTTPException(400, str(ex)) from ex
        myagents.refresh()
        user_path_setup()
        return e

    @app.delete("/api/my-agents/{entry_id}")
    def my_agents_remove(entry_id: str):
        myagents.remove(entry_id)
        return dict(ok=True)

    @app.post("/api/my-agents/{entry_id}/{action}")
    def my_agents_action(entry_id: str, action: str):
        try:
            if action == "rescan":
                e = myagents.rescan(entry_id)
                myagents.refresh()
                return e
            if action == "snapshot":
                e = myagents.snapshot(entry_id)
                user_path_setup()
                return e
        except KeyError as ex:
            raise HTTPException(404, str(ex)) from ex
        except ValueError as ex:
            raise HTTPException(400, str(ex)) from ex
        raise HTTPException(404, f"Unknown action {action}")

    @app.get("/api/library")
    def library(refresh: bool = False):
        items = st.library.items(refresh=refresh)
        live = []
        for wid, lw in st.live.items():
            s = lw.state()
            live.append(dict(id=wid, name=s["name"], kind="live", status=s["status"], current_step=s["current_step"], n_steps=s["n_steps"]))
        return dict(roots=[str(r) for r in st.library.roots], live=live, items=items)

    @app.post("/api/library/roots")
    def add_root(path: str = Body(..., embed=True)):
        p = Path(path).expanduser()
        if not p.is_dir():
            raise HTTPException(400, f"{path} is not a folder")
        st.library.add_root(p)
        return dict(ok=True, path=str(p.resolve()), kind=classify(p))

    @app.get("/api/classify")
    def classify_path(path: str):
        p = Path(path).expanduser()
        if not p.exists():
            raise HTTPException(404, f"{path} does not exist")
        return dict(path=str(p.resolve()), kind=classify(p))

    # ---- worlds on disk ----------------------------------------------------
    @app.get("/api/world")
    def world(path: str):
        s = st.world(path).summary()
        s["path"] = path
        s["checkpoints"] = _checkpoints(Path(path))
        return s

    @app.get("/api/world/negotiations")
    def world_negotiations(path: str, step: int | None = None, agent: str | None = None):
        return st.world(path).negotiations_at(step, agent)

    @app.get("/api/world/negotiation")
    def world_negotiation(path: str, id: str):
        n = st.world(path).negotiation(id)
        if n is None:
            raise HTTPException(404, "No such negotiation")
        return n

    @app.get("/api/world/negotiation/utility")
    def world_negotiation_utility(path: str, id: str):
        return _utility(st.world(path), id)

    # ---- live worlds -------------------------------------------------------
    @app.post("/api/live")
    def live_create(spec: dict[str, Any] = Body(...)):
        myagents.refresh()  # read your agents' files again: new worlds use your latest edits
        try:
            spec = _new_spec(spec)
            spec["agents"] = spec.get("agents") or track_info(spec["world"], spec["year"])["defaults"]
            spec = dict(spec, log_level=loglevel.check(spec.get("log_level")))
            lw = LiveWorld.create(RunSpec.from_dict(spec), st.home / "runs")
        except Exception as e:
            raise HTTPException(400, f"Could not create the world: {e}") from e
        st.live[lw.id] = lw
        return lw.state()

    @app.post("/api/live/resume")
    def live_resume(path: str = Body(..., embed=True), step: int | None = Body(None, embed=True), fork: bool = Body(False, embed=True)):
        """Continue a saved run from its latest checkpoint (or the last one at or before `step`)."""
        myagents.refresh()
        p = Path(path)
        ck = p if p.suffix == ".ckpt" else _pick_checkpoint(p, step)
        if ck is None:
            raise HTTPException(404, "This run has no checkpoint to continue from")
        run_folder = ck.parent.parent
        if not fork:
            for lw in st.live.values():
                if isinstance(lw, LiveWorld) and lw.folder == run_folder:
                    return lw.state()
        try:
            lw = LiveWorld.from_checkpoint(ck, st.home / "runs", fork=fork, at_step=step if fork else None)
        except Exception as e:
            raise HTTPException(400, f"Could not load the checkpoint: {e}") from e
        st.live[lw.id] = lw
        return lw.state()

    @app.get("/api/live/{wid}")
    def live_state(wid: str):
        return st.get_live(wid).state()

    @app.get("/api/live/{wid}/summary")
    def live_summary(wid: str):
        lw = st.get_live(wid)
        s = lw.snapshot().summary()
        s["live"] = lw.state()
        return s

    @app.get("/api/live/{wid}/negotiations")
    def live_negotiations(wid: str, step: int | None = None, agent: str | None = None):
        return st.get_live(wid).snapshot().negotiations_at(step, agent)

    @app.get("/api/live/{wid}/negotiation/{nid}")
    def live_negotiation(wid: str, nid: str):
        n = st.get_live(wid).snapshot().negotiation(nid)
        if n is None:
            raise HTTPException(404, "No such negotiation")
        return n

    @app.get("/api/live/{wid}/negotiation/{nid}/utility")
    def live_negotiation_utility(wid: str, nid: str):
        return _utility(st.get_live(wid).snapshot(), nid)

    @app.get("/api/live/{wid}/events")
    async def live_events(wid: str):
        lw = st.get_live(wid)

        async def gen():
            last = None
            idle = 0
            while True:
                s = lw.state()
                key = (s["version"], s["status"], s["current_step"])
                if key != last:
                    last = key
                    idle = 0
                    yield f"data: {json.dumps(dict(status=s['status'], current_step=s['current_step'], n_steps=s['n_steps'], version=s['version']))}\n\n"
                else:
                    idle += 1
                    if idle % 60 == 0:
                        yield ": keep-alive\n\n"
                await asyncio.sleep(0.25)

        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.post("/api/live/{wid}/{action}")
    def live_action(wid: str, action: str, body: dict[str, Any] = Body(default={})):
        lw = st.get_live(wid)
        if not isinstance(lw, LiveWorld):
            raise HTTPException(400, "This world is stepped by your own code")
        if action == "play":
            lw.play(until=body.get("until"))
        elif action == "pause":
            lw.pause()
        elif action == "step":
            lw.step(int(body.get("n", 1)))
        elif action == "checkpoint":
            lw.checkpoint()
        elif action == "speed":
            lw.delay = max(0.0, float(body.get("delay", 0.3)))
        elif action == "switch":
            # {agent, to} switches one factory; {type, to} (or {agent, to, all: true}) every
            # factory now using that type
            to = str(body.get("to") or "").strip()
            if not to:
                raise HTTPException(400, "Say which agent type to switch to")
            try:
                old_type = body.get("type")
                if not old_type and body.get("all"):
                    old_type = next((a["type"] for a in lw._agents() if a["id"] == body.get("agent")), None)
                    if old_type is None:
                        raise ValueError(f"No agent {body.get('agent')!r} in this world")
                if old_type:
                    lw.switch_type(str(old_type), to)
                else:
                    lw.switch(str(body.get("agent") or ""), to)
            except SwitchRefused as e:
                raise HTTPException(409, str(e)) from e
            except Exception as e:
                raise HTTPException(400, f"Could not switch to {to}: {e}") from e
        elif action == "fork":
            at = int(body.get("step", lw.current_step))
            ck = lw.checkpoint_at(at)
            if ck is None:
                raise HTTPException(404, "No checkpoint at or before that step")
            nw = LiveWorld.from_checkpoint(ck, st.home / "runs", fork=True, at_step=at)
            st.live[nw.id] = nw
            return nw.state()
        else:
            raise HTTPException(404, f"Unknown action {action}")
        return lw.state()

    # ---- tournaments -------------------------------------------------------
    @app.post("/api/tournaments")
    def tournament_create(spec: dict[str, Any] = Body(...)):
        myagents.refresh()  # names are checked here: see the classes now in your files
        comps = spec.get("competitors") or []
        if spec.get("self_play"):
            if len(comps) != 1:
                raise HTTPException(400, "A self-play tournament has exactly one agent")
        elif len(comps) < 2:
            raise HTTPException(400, "Choose at least two competitors (or run a self-play tournament)")
        try:  # fail fast on an unknown year, agent or parameter, before a process is started
            spec = _new_spec(spec)
            loglevel.check(spec.get("log_level"))
            tournament_args(spec)
        except Exception as e:
            raise HTTPException(400, str(e)) from e
        t = TournamentRun.create(spec, st.home / "tournaments")
        st.tournaments[str(t.folder)] = t
        t.start()
        return t.state()

    @app.get("/api/tournament")
    def tournament(path: str):
        t = st.tournament(path)
        try:
            s = tournament_summary(path)
        except FileNotFoundError:
            s = dict(name=Path(path).name, path=path, complete=False, leaderboard=[], points={}, by_level={}, by_config={}, configs=[], worlds=[], n_done=0, n_expected=None)
        s["run"] = t.state() if t else None
        return s

    @app.post("/api/tournament/{action}")
    def tournament_action(action: str, path: str = Body(..., embed=True)):
        t = st.tournament(path)
        if t is None:
            raise HTTPException(400, "Only tournaments started from scml-studio can be stopped and resumed")
        if action == "start":
            t.start()
        elif action == "stop":
            t.stop()
        else:
            raise HTTPException(404, action)
        return t.state()

    # ---- experiments -------------------------------------------------------
    @app.post("/api/experiments")
    def experiment_create(spec: dict[str, Any] = Body(...)):
        myagents.refresh()
        for k in ("test", "baseline"):
            if not spec.get(k):
                raise HTTPException(400, f"Missing the {k} agent")
        # fail fast on bad agent names, before a process is started
        from .agents import resolve
        from .experiments import check_params, check_year

        try:
            loglevel.check(spec.get("log_level"))
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

        try:
            spec = _new_spec(spec)
            check_year(spec)
            check_params(spec)
            for k in ("test", "baseline"):
                resolve(spec[k], spec.get("world", "oneshot"), spec.get("year"))
            for o in spec.get("opponents") or []:
                resolve(o, spec.get("world", "oneshot"), spec.get("year"))
        except Exception as e:
            raise HTTPException(400, str(e)) from e
        x = ExperimentRun.create(spec, st.home / "experiments")
        st.experiments[str(x.folder)] = x
        x.start()
        return x.state()

    @app.get("/api/experiment")
    def experiment(path: str):
        x = st.experiment(path)
        s = experiment_summary(path)
        s["run"] = x.state()
        return s

    @app.post("/api/experiment/{action}")
    def experiment_action(action: str, path: str = Body(..., embed=True)):
        x = st.experiment(path)
        if action == "start":
            x.start()
        elif action == "stop":
            x.stop()
        else:
            raise HTTPException(404, action)
        return x.state()

    # ---- frontend ------------------------------------------------------------
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/vendor/plotly.min.js")
    def plotly_js():
        # the copy shipped inside the plotly Python package (a negmas dependency)
        import plotly

        return FileResponse(Path(plotly.__file__).parent / "package_data" / "plotly.min.js", media_type="text/javascript", headers={"Cache-Control": "max-age=86400"})

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    return app


def _utility(d: WorldData, nid: str) -> dict[str, Any]:
    try:
        return dict(figure=d.utility_figure(nid))
    except KeyError as e:
        raise HTTPException(404, "No such negotiation") from e
    except LookupError as e:
        raise HTTPException(409, str(e)) from e


def _checkpoints(folder: Path) -> list[int]:
    ck = folder / "checkpoints"
    if not ck.is_dir():
        return []
    return sorted(int(p.stem.split("-")[1]) for p in ck.glob("step-*.ckpt"))


def _pick_checkpoint(folder: Path, step: int | None) -> Path | None:
    steps = _checkpoints(folder)
    if step is not None:
        steps = [s for s in steps if s <= step]
    if not steps:
        return None
    return folder / "checkpoints" / f"step-{steps[-1]:05d}.ckpt"
