"""Finding worlds, tournaments and experiments on disk, without compiling anything.

Folders are only listed and classified; their data is read when one is opened.
Large log roots (~/negmas/logs can hold tens of thousands of entries) are scanned
shallowly and only the most recent entries are classified.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from .data import is_world_folder
from .tournaments import find_stage

__all__ = ["home", "Library", "classify"]


def home() -> Path:
    h = Path(os.environ.get("SCML_STUDIO_HOME", Path.home() / ".scml-studio")).expanduser()
    for sub in ("runs", "tournaments", "experiments"):
        (h / sub).mkdir(parents=True, exist_ok=True)
    return h


def classify(p: Path) -> str | None:
    """world | tournament | experiment | None."""
    try:
        if (p / "studio-experiment.json").exists():
            return "experiment"
        if (p / "studio-tournament.json").exists():
            return "tournament"
        if (p / "studio.json").exists() or is_world_folder(p):
            return "world"
        if find_stage(p) is not None:
            return "tournament"
    except OSError:
        return None
    return None


def _read(p: Path) -> dict[str, Any]:
    try:
        with open(p) as f:
            return json.load(f)
    except Exception:
        return {}


def describe(p: Path, kind: str) -> dict[str, Any]:
    item: dict[str, Any] = dict(name=p.name, kind=kind, path=str(p), mtime=p.stat().st_mtime)
    if kind == "world":
        m = _read(p / "studio.json")
        if m:
            item.update(detail=f"{m.get('world_type', '?')} · {sum(1 for a in m.get('agents', []) if not a.get('system'))} factories", progress=f"{m.get('current_step', '?')} / {m.get('n_steps', '?')} steps", status=m.get("status", "?"))
        else:
            item.update(detail="scml log folder", status="finished")
    elif kind == "tournament":
        spec = _read(p / "studio-tournament.json")
        stage = find_stage(p)
        done = len(list(stage.glob("*/results.json"))) if stage else 0
        exp = None
        if stage and (stage / "assigned_configs.json").exists():
            try:
                exp = len(_read(stage / "assigned_configs.json"))
            except Exception:
                exp = None
        finished = bool(stage and (stage / "scores.csv").exists())
        item.update(detail=(f"{spec.get('world', '')} · {len(spec.get('competitors', []))} competitors" if spec else "scml tournament"), progress=f"{done} / {exp if exp is not None else '?'} worlds", status="finished" if finished else "stopped")
    elif kind == "experiment":
        spec = _read(p / "studio-experiment.json")
        try:
            n = sum(1 for _ in open(p / "results.jsonl"))
        except OSError:
            n = 0
        from .experiments import make_jobs

        total = len(make_jobs(spec)) if spec else 0
        item.update(detail=f"{spec.get('test', '?')} vs {spec.get('baseline', '?')} · {spec.get('context') or 'custom placement'}", progress=f"{n} / {total} pairs", status="finished" if total and n >= total else ("stopped" if n else "new"))
    return item


class Library:
    def __init__(self, extra_roots: list[Path] | None = None, max_per_root: int = 150):
        self.home = home()
        self.max_per_root = max_per_root
        self.config_path = self.home / "config.json"
        cfg = _read(self.config_path)
        self.roots: list[Path] = [self.home / "runs", self.home / "tournaments", self.home / "experiments"]
        for r in cfg.get("roots", []) + [str(Path.home() / "negmas" / "tournaments"), str(Path.home() / "negmas" / "logs")]:
            rp = Path(r).expanduser()
            if rp.exists() and rp not in self.roots:
                self.roots.append(rp)
        for r in extra_roots or []:
            if r not in self.roots:
                self.roots.insert(3, r)
        self._cache: tuple[float, list[dict[str, Any]]] | None = None

    def add_root(self, path: Path) -> None:
        path = path.expanduser().resolve()
        cfg = _read(self.config_path)
        roots = cfg.get("roots", [])
        if str(path) not in roots:
            roots.append(str(path))
        cfg["roots"] = roots
        with open(self.config_path, "w") as f:
            json.dump(cfg, f, indent=1)
        if path not in self.roots:
            self.roots.insert(3, path)
        self._cache = None

    def items(self, refresh: bool = False) -> list[dict[str, Any]]:
        if self._cache and not refresh and time.time() - self._cache[0] < 5:
            return self._cache[1]
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for root in self.roots:
            kind = classify(root) if (find_stage(root) == root or is_world_folder(root)) else None
            if kind and root not in (self.home / "runs", self.home / "tournaments", self.home / "experiments"):
                out.append(describe(root, kind) | dict(root=str(root)))
                continue
            try:
                entries = [e for e in os.scandir(root) if e.is_dir() and not e.name.startswith((".", "_"))]
            except OSError:
                continue
            if len(entries) > 2000:
                # huge log roots: names start with a timestamp, so sorting by name is enough
                entries.sort(key=lambda e: e.name, reverse=True)
            else:
                entries.sort(key=lambda e: e.stat().st_mtime, reverse=True)
            for e in entries[: self.max_per_root]:
                p = Path(e.path)
                if str(p) in seen:
                    continue
                k = classify(p)
                if not k:
                    continue
                seen.add(str(p))
                try:
                    out.append(describe(p, k) | dict(root=str(root)))
                except OSError:
                    continue
        out.sort(key=lambda d: d["mtime"], reverse=True)
        self._cache = (time.time(), out)
        return out
