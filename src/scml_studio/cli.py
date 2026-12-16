"""The `scml-studio` command."""

from __future__ import annotations

import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Optional

import typer

app = typer.Typer(add_completion=False, no_args_is_help=False, help="Watch, run and experiment with SCML worlds and tournaments.")

for _out in (sys.stdout, sys.stderr):  # Windows consoles and pipes may lack some characters: print "?" instead of failing
    if hasattr(_out, "reconfigure"):
        _out.reconfigure(errors="replace")  # type: ignore[union-attr]

DEFAULT_PORT = 8742


def _serve(port: int, open_path: str = "", browser: bool = True, roots: list[Path] | None = None, host: str = "127.0.0.1") -> None:
    import uvicorn

    from .server import State, create_app

    state = State(extra_roots=roots)
    url = f"http://{host}:{port}/{open_path}"
    if browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    typer.echo(f"scml-studio running at {url}  (Ctrl+C to stop)")
    uvicorn.run(create_app(state), host=host, port=port, log_level="warning")


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    port: int = typer.Option(DEFAULT_PORT, help="Port to serve on"),
    no_browser: bool = typer.Option(False, "--no-browser", help="Do not open a browser"),
):
    """Open the library (the default when no command is given)."""
    if ctx.invoked_subcommand is None:
        _serve(port, browser=not no_browser)


@app.command()
def open(
    path: Path = typer.Argument(..., exists=True, help="A world, tournament or experiment folder"),
    port: int = typer.Option(DEFAULT_PORT),
    no_browser: bool = typer.Option(False, "--no-browser"),
):
    """Open a folder of scml logs directly."""
    from urllib.parse import quote

    from .library import classify

    path = path.resolve()
    kind = classify(path)
    if kind is None:
        typer.echo(f"{path} does not look like an SCML world, tournament or experiment folder", err=True)
        raise typer.Exit(1)
    _serve(port, open_path=f"#/{kind}?path={quote(str(path))}", browser=not no_browser, roots=[path.parent])


@app.command()
def run(
    world: str = typer.Option("oneshot", help="oneshot or std"),
    agents: str = typer.Option("", help="Comma-separated agent names or import paths (default: the year's background agents)"),
    year: Optional[int] = typer.Option(None, help="SCML year (default: 2027)"),
    steps: Optional[int] = typer.Option(None, help="Number of steps (default: the year's own, a random 50 to 200)"),
    param: list[str] = typer.Option([], "--param", "-p", help="Any scml world parameter, as NAME=VALUE (repeatable): -p n_lines=5 -p shortfall_penalty=0.2..0.5 -p profit_means=0.1,0.3. See `scml-studio params`."),
    seed: Optional[int] = typer.Option(None),
    port: int = typer.Option(DEFAULT_PORT),
    no_browser: bool = typer.Option(False, "--no-browser"),
):
    """Create a world and open it, paused at step 0."""
    from .agents import new_year, track_info
    from .library import home
    from .live import LiveWorld, RunSpec
    from .server import State, create_app

    import uvicorn

    from .params import clean, world_params

    state = State()
    try:
        y = year or new_year(world)
        names = [a.strip() for a in agents.split(",") if a.strip()] or track_info(world, y)["defaults"]
        bad = next((p for p in param if "=" not in p), None)
        if bad:
            raise ValueError(f"--param takes NAME=VALUE (got {bad!r})")
        extra = clean(world_params(world, y), {k.strip(): {"text": v} for k, v in (p.split("=", 1) for p in param)})
        lw = LiveWorld.create(RunSpec(world=world, year=y, agents=names, n_steps=steps, seed=seed, extra=extra), home() / "runs")
    except ValueError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(1) from e
    state.live[lw.id] = lw
    url = f"http://127.0.0.1:{port}/#/live?id={lw.id}"
    if not no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    typer.echo(f"scml-studio running at {url}  (Ctrl+C to stop)")
    uvicorn.run(create_app(state), host="127.0.0.1", port=port, log_level="warning")


@app.command()
def params(
    world: str = typer.Option("oneshot", help="oneshot or std"),
    year: Optional[int] = typer.Option(None, help="SCML year (default: 2027)"),
    tournament: bool = typer.Option(False, "--tournament", help="The parameters of a tournament instead of a world"),
):
    """List every parameter scml accepts, with the year's defaults and the values to choose from."""
    import json

    from .agents import new_year
    from .params import describe

    for p in describe(world, year or new_year(world))["tournament" if tournament else "world"]:
        d = p["default"]
        text = "..".join(map(str, d["range"])) if isinstance(d, dict) and set(d) == {"range"} else json.dumps(d)
        values = " [" + "|".join(json.dumps(c["value"]).strip('"') for c in p["choices"]) + "]" if p["kind"] == "choice" else ""
        typer.echo(f"{p['name']} = {text}{values}" + ("  (fixed by this year's rules)" if p["fixed"] else "") + (f"\n    {p['help']}" if p["help"] else ""))


_server_thread: threading.Thread | None = None
_server_state = None


def watch(world, port: int = DEFAULT_PORT, browser: bool = True) -> str:
    """Show a world you are stepping yourself (e.g. in a notebook). Returns its URL.

    The server runs in a background thread; call `world.step()` as usual and the page
    follows along.
    """
    global _server_thread, _server_state
    import uvicorn

    from .server import ExternalWorld, State, create_app

    if _server_state is None:
        _server_state = State()
        server = uvicorn.Server(uvicorn.Config(create_app(_server_state), host="127.0.0.1", port=port, log_level="warning"))
        _server_thread = threading.Thread(target=server.run, daemon=True, name="scml-studio")
        _server_thread.start()
        time.sleep(1.0)
    wid = f"watch-{len(_server_state.live) + 1}"
    _server_state.live[wid] = ExternalWorld(world, wid)
    url = f"http://127.0.0.1:{port}/#/live?id={wid}"
    if browser:
        webbrowser.open(url)
    return url
