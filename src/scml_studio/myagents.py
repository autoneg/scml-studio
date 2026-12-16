"""Your own agents on disk: registered once, then usable in every world, tournament and experiment.

Register a `.py` file, a package folder (with `__init__.py`) or a plain folder of modules.
scml-studio looks for agent classes in it (in a separate process, so a half-written file
cannot break the server), you pick the ones to keep, and the list is saved in
`<studio home>/my_agents.json`. The folder holding each module is added to `sys.path` and to
`PYTHONPATH` for tournament and experiment workers, so agents import by their usual name
(`my_agent.MyAgent`). Before a live world starts, their modules are dropped from
`sys.modules`, so the next import reads your latest edits.

"Save a copy" keeps a snapshot of a work in progress in `<studio home>/agents/`, under a
module name with a timestamp, so it never shadows the file you keep editing.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

__all__ = ["registry_path", "load", "roots", "scan", "register", "remove", "snapshot", "rescan", "refresh", "agents_for", "module_names"]

FILE = "my_agents.json"
# files in a folder of modules that are never imported to look for agents
SKIP = {"setup.py", "conftest.py", "noxfile.py", "tasks.py"}


def _home() -> Path:
    # the same rule as library.home(), without its imports (agents.py imports this module)
    return Path(os.environ.get("SCML_STUDIO_HOME", Path.home() / ".scml-studio")).expanduser()


def registry_path() -> Path:
    return _home() / FILE


def load() -> list[dict[str, Any]]:
    try:
        with open(registry_path(), encoding="utf-8") as f:
            return list(json.load(f).get("agents", []))
    except Exception:
        return []


def _save(entries: list[dict[str, Any]]) -> None:
    p = registry_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    from .process import write_json

    write_json(p, dict(agents=entries), indent=1)


def roots() -> list[str]:
    """Folders to put on the import path (those that still exist)."""
    return list(dict.fromkeys(e["root"] for e in load() if Path(e.get("root", "")).is_dir()))


def module_names() -> list[str]:
    return list(dict.fromkeys(m for e in load() for m in e.get("modules", [])))


def _layout(path: Path) -> tuple[Path, list[str], bool]:
    """(folder to put on sys.path, top-level module names, is a package)."""
    path = path.expanduser().resolve()
    if path.is_file():
        if path.suffix != ".py":
            raise ValueError(f"{path} is not a Python file")
        return path.parent, [path.stem], False
    if path.is_dir():
        if (path / "__init__.py").exists():
            return path.parent, [path.name], True
        mods = sorted(p.stem for p in path.glob("*.py") if not p.name.startswith(("_", "test_")) and p.name not in SKIP)
        if not mods:
            raise ValueError(f"{path} has no Python files")
        return path, mods, False
    raise ValueError(f"{path} does not exist")


# ---------------------------------------------------------------------------
# scanning (in a subprocess)
# ---------------------------------------------------------------------------


def _scan_here(path: str) -> dict[str, Any]:
    """Runs in the scanning subprocess: import the modules, list the agent classes."""
    import importlib
    import importlib.util
    import inspect
    import pkgutil
    import traceback
    import warnings

    warnings.filterwarnings("ignore")
    root, tops, is_pkg = _layout(Path(path))
    clashes = []
    for m in tops:  # a module of that name importable from elsewhere would win (or lose) on sys.path
        try:
            spec = importlib.util.find_spec(m)
        except Exception:
            spec = None
        origin = getattr(spec, "origin", None) or (list(spec.submodule_search_locations or [""])[0] if spec else None)
        if spec is not None and origin and not str(Path(origin).resolve()).startswith(str(root)):
            clashes.append(dict(module=m, other=str(origin)))
    sys.path.insert(0, str(root))
    from scml.oneshot.agent import OneShotAgent
    from scml.scml2020.agent import SCML2020Agent
    from scml.std.agent import StdAgent

    # in a plain folder, a module whose name is taken elsewhere is left out (and reported);
    # a single file or a package with such a name cannot be used at all
    names = [m for m in tops if is_pkg or len(tops) == 1 or m not in {c["module"] for c in clashes}]
    errors: list[dict[str, str]] = []
    if is_pkg:
        try:
            pkg = importlib.import_module(tops[0])
            names += [m.name for m in pkgutil.walk_packages(pkg.__path__, prefix=tops[0] + ".")]
        except BaseException:  # noqa: BLE001 - user code may raise anything
            errors.append(dict(module=tops[0], error=traceback.format_exc(limit=-3)[-1500:]))
    classes = []
    seen = set()
    for name in dict.fromkeys(names):
        try:
            mod = importlib.import_module(name)
        except BaseException:  # noqa: BLE001
            errors.append(dict(module=name, error=traceback.format_exc(limit=-3)[-1500:]))
            continue
        for attr, obj in vars(mod).items():
            if not inspect.isclass(obj) or obj.__module__ != name or attr.startswith("_"):
                continue
            if issubclass(obj, OneShotAgent):
                family = "oneshot"
            elif issubclass(obj, SCML2020Agent):
                family = "scml2020"
            else:
                continue
            if inspect.isabstract(obj) or obj in (OneShotAgent, StdAgent, SCML2020Agent):
                continue
            full = f"{name}.{obj.__qualname__}"
            if full in seen:
                continue
            seen.add(full)
            doc = (inspect.getdoc(obj) or "").strip().splitlines()
            classes.append(dict(path=full, name=obj.__qualname__, module=name, family=family, std_agent=issubclass(obj, StdAgent), doc=doc[0][:200] if doc else ""))
    return dict(path=str(Path(path).expanduser().resolve()), root=str(root), modules=[m for m in tops if m in names], package=is_pkg, classes=classes, errors=errors, clashes=clashes)


def scan(path: str, timeout: float = 120) -> dict[str, Any]:
    """The agent classes in a file or folder (imported in a separate process)."""
    p = Path(path).expanduser()
    _layout(p)  # clear errors for missing paths and non-Python files, before starting a process
    env = dict(os.environ)
    try:
        # -I: neither the working folder nor PYTHONPATH on sys.path, so name clashes are judged
        # against installed packages only (registered folders are checked separately)
        r = subprocess.run([sys.executable, "-I", "-X", "utf8", "-m", "scml_studio.myagents", "scan", str(p.resolve())], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env)
    except subprocess.TimeoutExpired as e:
        raise ValueError(f"Importing {p} took more than {timeout:.0f}s") from e
    lines = [x for x in r.stdout.splitlines() if x.startswith("SCAN ")]
    if not lines:
        raise ValueError(f"Could not inspect {p}: {(r.stderr or r.stdout)[-1500:]}")
    return json.loads(lines[-1][5:])


# ---------------------------------------------------------------------------
# the registry
# ---------------------------------------------------------------------------


def _id(path: str) -> str:
    return Path(path).stem.replace(" ", "_")[:40] + "-" + hashlib.sha1(path.encode()).hexdigest()[:6]


def register(path: str, classes: list[str] | None = None, label: str | None = None, snapshot_of: str | None = None) -> dict[str, Any]:
    """Scan a file or folder and keep the chosen agent classes (all of them by default)."""
    found = scan(path)
    if found["clashes"] and (found["package"] or len(found["modules"]) == 1):
        c = found["clashes"][0]
        raise ValueError(f"The module name {c['module']!r} is already importable from {c['other']}, so your agent could not be imported by that name. Rename the file, or use 'Save a copy', which gives it a unique name.")
    if not found["classes"]:
        detail = "; ".join(f"{e['module']}: {e['error'].strip().splitlines()[-1]}" for e in found["errors"]) if found["errors"] else "no class derived from an scml agent base class"
        raise ValueError(f"No agent found in {found['path']} ({detail})")
    avail = {c["path"]: c for c in found["classes"]}
    chosen = [c for c in (classes or list(avail)) if c in avail]
    if not chosen:
        raise ValueError("None of the chosen classes is in that file any more")
    others = {m: e for e in load() for m in e.get("modules", []) if e["path"] != found["path"]}
    for m in found["modules"]:
        if m in others and others[m].get("root") != found["root"]:
            raise ValueError(f"You already registered a module named {m!r} from {others[m]['path']}; two modules cannot share a name. Rename one, or use 'Save a copy'.")
    entry = dict(id=_id(found["path"]), path=found["path"], root=found["root"], modules=found["modules"], package=found["package"],
                 classes=[avail[c] for c in chosen], errors=found["errors"], label=label or Path(found["path"]).name, added=time.time(), snapshot_of=snapshot_of)
    entries = [e for e in load() if e["id"] != entry["id"]] + [entry]
    _save(entries)
    return entry


def remove(entry_id: str) -> None:
    _save([e for e in load() if e["id"] != entry_id])


def _get(entry_id: str) -> dict[str, Any]:
    for e in load():
        if e["id"] == entry_id:
            return e
    raise KeyError(f"No registered agent {entry_id}")


def rescan(entry_id: str) -> dict[str, Any]:
    """Look at the file again: keep the classes still there, and report what changed."""
    e = _get(entry_id)
    found = scan(e["path"])
    have = {c["path"] for c in found["classes"]}
    kept = [c["path"] for c in e["classes"] if c["path"] in have]
    e2 = register(e["path"], kept or None, label=e.get("label"), snapshot_of=e.get("snapshot_of"))
    e2["missing"] = [c["path"] for c in e["classes"] if c["path"] not in have]
    e2["new"] = sorted(have - {c["path"] for c in e["classes"]})
    return e2


def snapshot(entry_id: str) -> dict[str, Any]:
    """Copy a registered file or package into the studio home under a new, unique module name."""
    e = _get(entry_id)
    src = Path(e["path"])
    stamp = time.strftime("%Y%m%d_%H%M%S")
    dest_root = _home() / "agents"
    dest_root.mkdir(parents=True, exist_ok=True)
    if src.is_file():
        new_mod = f"{src.stem}_{stamp}"
        dest = dest_root / f"{new_mod}.py"
        shutil.copy2(src, dest)
    elif e.get("package"):
        new_mod = f"{src.name}_{stamp}"
        dest = dest_root / new_mod
        shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    else:
        raise ValueError("'Save a copy' works for a single .py file or a package folder")
    old_mod = e["modules"][0]
    classes = [new_mod + c["path"][len(old_mod):] for c in e["classes"] if c["path"].startswith(old_mod)]
    return register(str(dest), classes or None, label=f"{e.get('label') or src.name} · copy {time.strftime('%Y-%m-%d %H:%M')}", snapshot_of=e["path"])


def refresh() -> list[str]:
    """Forget the imported modules of registered agents, so the next import reads the files again.

    Worlds already running keep the classes they were built with.
    """
    names = module_names()
    dropped = [m for m in list(sys.modules) if any(m == n or m.startswith(n + ".") for n in names)]
    for m in dropped:
        sys.modules.pop(m, None)
    import importlib

    importlib.invalidate_caches()
    return dropped


def agents_for(style: str) -> list[dict[str, Any]]:
    """Registered agent classes that can play in a world of this style (oneshot | std | scml2020)."""
    family = "scml2020" if style == "scml2020" else "oneshot"
    out = []
    for e in load():
        exists = Path(e["path"]).exists()
        for c in e.get("classes", []):
            if c.get("family") == family:
                out.append(dict(c, entry=e["id"], label=e.get("label"), source=e["path"], exists=exists, snapshot=bool(e.get("snapshot_of"))))
    return out


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "scan":
        print("SCAN " + json.dumps(_scan_here(sys.argv[2])), flush=True)
