"""The `scml-studio` command."""

from __future__ import annotations

import threading
import time
import webbrowser
from pathlib import Path
from typing import Optional

import typer

app = typer.Typer(add_completion=False, no_args_is_help=False, help="Watch, run and experiment with SCML worlds and tournaments.")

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
    agents: str = typer.Option("GreedyOneShotAgent,RandDistOneShotAgent", help="Comma-separated agent names or import paths"),
    steps: int = typer.Option(50),
    seed: Optional[int] = typer.Option(None),
    port: int = typer.Option(DEFAULT_PORT),
    no_browser: bool = typer.Option(False, "--no-browser"),
):
    """Create a world and open it, paused at step 0."""
    from .library import home
    from .live import LiveWorld, RunSpec
    from .server import State, create_app

    import uvicorn

    state = State()
    lw = LiveWorld.create(RunSpec(world=world, agents=[a.strip() for a in agents.split(",") if a.strip()], n_steps=steps, seed=seed), home() / "runs")
    state.live[lw.id] = lw
    url = f"http://127.0.0.1:{port}/#/live?id={lw.id}"
    if not no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    typer.echo(f"scml-studio running at {url}  (Ctrl+C to stop)")
    uvicorn.run(create_app(state), host="127.0.0.1", port=port, log_level="warning")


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
