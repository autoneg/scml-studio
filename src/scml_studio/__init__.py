"""scml-studio: watch, run and experiment with SCML worlds and tournaments."""

__version__ = "0.1.0"

__all__ = ["__version__", "watch", "save_world"]


def watch(world, port: int = 8742, browser: bool = True) -> str:
    """Show a world you step yourself (for example in a notebook). Returns its URL."""
    from .cli import watch as _watch

    return _watch(world, port=port, browser=browser)


def save_world(world, folder) -> None:
    """Save a world you ran yourself so scml-studio can open it later.

    scml writes full logs only for worlds run inside tournaments; call this after
    (or during) your own run, then `scml-studio open FOLDER`.
    """
    from pathlib import Path

    from .live import save_world as _save

    _save(world, Path(folder))
