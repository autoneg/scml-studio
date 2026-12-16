"""Worker processes and shared files, the same way on Windows, macOS and Linux."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

__all__ = ["start_module", "stop_tree", "write_json"]

WINDOWS = sys.platform == "win32"


def start_module(module: str, *args: str, log: Path, append: bool = True) -> subprocess.Popen:
    """Run `python -m module args` in the background, apart from this process, with its output in `log`."""
    from .agents import child_env

    how: dict[str, Any] = dict(creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW) if sys.platform == "win32" else dict(start_new_session=True)
    with open(log, "a" if append else "w", encoding="utf-8") as f:  # the child keeps its own handle
        return subprocess.Popen([sys.executable, "-X", "utf8", "-m", module, *args], stdout=f, stderr=subprocess.STDOUT, env=child_env(), **how)


def stop_tree(proc: subprocess.Popen, timeout: float = 10) -> None:
    """Stop a process started by `start_module` and everything it started (it may run worlds in a pool)."""
    if proc.poll() is not None:
        return
    if sys.platform == "win32":  # no process groups to signal: taskkill follows the tree
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=timeout)
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=timeout)
    except ProcessLookupError:
        pass
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)


def write_json(path: Path, data: Any, **kwargs) -> None:
    """Write a file others may be reading: whole or not at all.

    Windows refuses to replace a file while someone has it open, so try again for a while.
    """
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, **kwargs), encoding="utf-8")
    for i in range(50):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if i == 49:
                raise
            time.sleep(0.1)
