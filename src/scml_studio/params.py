"""Every parameter scml accepts for a world or a tournament, found by looking at scml itself.

Nothing here lists scml's parameters by hand: they come from the signatures of the year's
`World.generate`, its `__init__` (and their base classes) and the `anac<year>_<track>`
runner, so a new scml brings its new parameters along. The defaults are the year's own
(e.g. the SCML 2027 rules), found by letting the year's class fill them in.

A world parameter goes to one of two places:

- `generate`: drawn when the world is generated (costs, sizes, exogenous contracts, ...)
- `world`: given to the world's constructor (negotiation, information, logging, ...)

JSON has no tuples, and scml treats `(a, b)` (a range to draw from) and `[a, b]` (one value
per level or factory) differently, so values travel as:

- `0.2`, `true`, `"trading"`, `null`: one value
- `[1, 2, 3]`: explicit values
- `{"range": [0.2, 0.5]}`: a range

Only the parameters you change are sent and saved; everything else is left to scml.
"""

from __future__ import annotations

import ast
import enum
import inspect
import math
import re
import textwrap
from functools import lru_cache
from typing import Any

import numpy as np

__all__ = ["official_name_types", "world_params", "tournament_params", "describe", "split", "split_tournament", "apply_world", "decode", "encode", "parse_text", "clean"]

# Values scml accepts but does not declare as a Literal/Enum/bool.
_LEVELS = [(10, "DEBUG"), (20, "INFO"), (30, "WARNING"), (40, "ERROR"), (50, "CRITICAL")]
CHOICES: dict[str, list[tuple[Any, str]]] = {
    "penalties_scale": [(x, x) for x in ("trading", "catalog", "unit", "none")],
    "price_range_anchor": [(x, x) for x in ("trading", "catalog")],
    "negotiation_initiator": [(x, x) for x in ("buyer", "seller", "random")],
    "exogenous_generation_method": [(x, x) for x in ("profitable", "guaranteed_profit")],
    "profit_basis": [(x, x) for x in ("max", "mean", "median", "min")],
    "storage_format": [(x, x) for x in ("parquet", "csv", "gzip")],
    "log_file_level": _LEVELS,
    "log_screen_level": _LEVELS,
    "saved_details_level": [(0, "0 (nothing)"), (1, "1 (agents and steps)"), (2, "2 (+ negotiations)"), (3, "3 (+ offers)"), (4, "4 (everything)")],
    "parallelism": [("parallel", "parallel"), ("parallel:0.5", "parallel, half of the CPUs"), ("serial", "one at a time"), ("dask", "dask (distributed)")],
}
_PROFIT_BASIS = {"max": np.max, "mean": np.mean, "median": np.median, "min": np.min}

# Values scml declares but cannot run (the same error without the studio; checked with scml 0.10.0 and negmas 0.19.0,
# and by tests/test_params.py, which fails when one starts to work). They are still passed on if chosen.
NOT_WORKING: dict[str, tuple[Any, str]] = {
    "penalties_scale": ("unit", "scml's penalty calculation needs a unit price it does not get"),
    "exogenous_dynamic": (True, "scml has not implemented it"),
    "start_negotiations_immediately": (True, "negmas cannot start them this way in SCML worlds"),
    "save_signed_contracts": (False, "scml executes contracts from the saved ones"),
}

# Parameters whose annotation and default say nothing about their type.
_KINDS = {
    "event_types": "json", "extra_checkpoint_info": "json", "mechanisms": "json", "info": "json", "annotation": "json",
    "competitor_params": "json", "non_competitor_params": "json", "dynamic_non_competitor_params": "json", "agent_params": "json",
    "profiles": "json", "exogenous_contracts": "json", "agent_processes": "number", "catalog_prices": "number",
    "process_inputs": "number", "process_outputs": "number",
    "non_competitors": "agents", "dynamic_non_competitors": "agents",
    "log_folder": "text", "checkpoint_folder": "text", "checkpoint_filename": "text", "event_file_name": "text",
    "log_file_name": "text", "name": "text", "id": "text", "scheduler_ip": "text", "scheduler_port": "text",
}
_LIST_ONLY = {"agent_processes", "catalog_prices"}  # a plain number makes no sense
_HELP = {
    "agent_types": "", "agent_processes": "The level of each agent, in the order the agents are listed (one agent per factory).",
    "agent_params": "JSON: one object of constructor parameters per chosen agent, or one object for all of them.",
    "profiles": "JSON: fields to change in the generated factory profiles; one object for every factory, or a list with one object per factory ({} keeps it).",
    "exogenous_contracts": "JSON: a list of contracts replacing the generated ones, each with product, quantity, unit_price, time, revelation_time, seller and buyer (a factory's index; -1 for the market).",
    "catalog_prices": "One price per product, replacing the generated catalog prices.",
    "n_agents_per_process": "Factories per level: one number, a range to draw from, or one number per level.",
    "name": "The world's name (also its folder).", "id": "The world's ID.",
    "fast": "If on, scml forces compact on, and logging and debug off.",
    "compact": "Keep less in memory and in logs (needs fast off to be turned off).",
    "no_logs": "Write no scml log files (needs fast off to be turned off). The studio's own records do not depend on it.",
    "debug": "More checks inside scml, and exceptions are not ignored (needs fast off).",
    "n_competitors_per_world": "Competitors in each world. Default: random, from 2 to at most 4.",
    "round_robin": "Run every combination of competitors of the chosen size.",
    "time_limit": "Real time (seconds) after which a world stops. The studio sets no limit for worlds you play yourself, as pauses would count.",
    "agent_name_reveals_type": "Show each agent's type in its name (agents can read names). The studio follows the year's official tournament.",
}

_GROUPS = [
    ("Size and length", r"^(n_steps|n_processes|n_lines|n_agents_per_process|process_(in|out)puts|agent_processes|random_agent_types|agent_params|min_factories|max_factories|select_n_levels)"),
    ("Rules", r"^(perishable|conserve_inventory|private_scoring_ufun|single_price|price_band|horizon|one_time_per_negotiation|idle_line_cost_fraction|negotiation_initiator|negotiation_breakdown_probability|price_range_\w+|wide_price_range|quantity_multiplier|allow_zero_quantity)$"),
    ("What agents can see", r"publish|reveal"),
    ("Errors", r"^ignore_|isolate_|safe_stats|run_extra_checks"),
    ("Logging and saving", r"(^|_)logs?(_|$)|^save|checkpoint|^compact$|^fast$|^verbose$|^debug$|storage_format|event_|construct_graphs|exist_ok|^disable_agent_printing"),
    ("Exogenous contracts", r"exogenous|max_supply|max_productivity"),
    ("Costs and penalties", r"cost|penalt|disposal|shortfall|storage"),
    ("Prices and profits", r"price|profit|catalog|discount|multiplier|spot_|interest|inventory_valuation"),
    ("Running", r"parallelism|scheduler|timeout|^time_limit|worlds_per|n_configs|runs_per"),
    ("Agents and competitors", r"competitor|round_robin"),
    ("Negotiation", r"neg|offer|sync_calls|mechanism|genius"),
    ("Money, signing and bankruptcy", r"balance|cash|bankrupt|signing|breach|liquidation|borrow|compensat|financial|production_|buy_missing|allow_"),
]


# ---------------------------------------------------------------------------
# looking at scml
# ---------------------------------------------------------------------------


class _Captured(Exception):
    def __init__(self, kwargs: dict[str, Any]):
        self.kwargs = kwargs


class _Catcher:
    """Stands between a year's classes and scml's base world, and reports what reaches the base."""

    def __init__(self, *_, **kwargs):
        raise _Captured(kwargs)

    @classmethod
    def generate(cls, *_, **kwargs):
        raise _Captured(kwargs)


def _base(W: type) -> type:
    """The class that does the work: the last one in the MRO (before negmas') with its own `generate`."""
    return [c for c in W.__mro__ if "generate" in c.__dict__ and "__init__" in c.__dict__][-1]


def _arriving(W: type, method: str, owner: type, **kwargs) -> dict[str, Any]:
    """The keyword arguments that arrive at `owner`'s method when W's is called with `kwargs`:
    what the year's classes, which come before it in the MRO, add or replace."""
    if owner is W:
        return dict(kwargs)

    class Meta(type(W)):
        def mro(cls):
            out = list(type.mro(cls))
            out.insert(out.index(owner), _Catcher)
            return out

    import warnings

    P: Any = Meta(W.__name__, (W,), {"__module__": W.__module__})
    with warnings.catch_warnings():  # a year warns when a rule is replaced: here that is only a probe
        warnings.simplefilter("ignore")
        try:
            P.__init__(object.__new__(P), **kwargs) if method == "__init__" else P.generate(**kwargs)
        except _Captured as e:
            return e.kwargs
    raise RuntimeError(f"{W.__name__}.{method} did not call {owner.__name__}.{method}")


def _signature(W: type, method: str) -> tuple[dict[str, inspect.Parameter], dict[str, type]]:
    """All named parameters along the MRO, and the class declaring each (the most derived one wins)."""
    out: dict[str, inspect.Parameter] = {}
    owner: dict[str, type] = {}
    negmas_world = False
    for c in W.__mro__:
        f = c.__dict__.get(method)
        if f is None or negmas_world:
            continue
        for n, p in inspect.signature(getattr(f, "__func__", f)).parameters.items():
            if n in ("self", "cls") or p.kind in (p.VAR_KEYWORD, p.VAR_POSITIONAL):
                continue
            if n not in out:
                out[n], owner[n] = p, c
            elif out[n].annotation is p.empty and p.annotation is not p.empty:
                out[n] = out[n].replace(annotation=p.annotation)
        negmas_world = c.__module__.startswith("negmas.") and c.__name__ == "World"
    return out, owner


def _defaults(W: type, method: str, sig: dict[str, inspect.Parameter], owner: dict[str, type], **kwargs) -> dict[str, Any]:
    """The year's own defaults: what its classes pass to the class declaring each parameter, else the declared default."""
    base = _base(W)
    order = list(W.__mro__)
    out = {}
    for c in set(owner.values()):
        at = c if order.index(c) <= order.index(base) else base  # negmas' World gets its arguments from scml's base
        got = _arriving(W, method, at, **kwargs)
        out |= {n: got.get(n, sig[n].default) for n, o in owner.items() if o is c}
    return out


@lru_cache
def _fixed_by_base(base: type) -> frozenset[str]:
    """Parameters of negmas' World that scml's base world sets itself: passing one is an error, or has no effect."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(base.__init__)))
    own = set(inspect.signature(base.__init__).parameters)
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "__init__":
            out |= {k.arg for k in node.keywords if k.arg}
    for node in ast.parse(textwrap.dedent(inspect.getsource(base.__init__))).body[0].body:  # type: ignore[attr-defined]
        # kwargs["x"] = ... at the top level (not inside `if compact:`)
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Subscript):
            t = node.targets[0]
            if isinstance(t.value, ast.Name) and t.value.id == "kwargs" and isinstance(t.slice, ast.Constant):
                out.add(str(t.slice.value))
    out.add("save_negotiations")  # both branches of `if compact:` set it
    return frozenset(out - own)


def _docs(*owners: Any) -> dict[str, str]:
    """Parameter descriptions from Google-style docstrings ("name: text" with indented continuations)."""
    out: dict[str, str] = {}
    for o in owners:
        doc = inspect.getdoc(o) or ""
        cur, indent = None, 0
        for line in doc.splitlines():
            m = re.match(r"^(\s*)(\w+)\s*(?:\([^)]*\))?:\s+(\S.*)$", line)
            if m and (cur is None or len(m.group(1)) <= indent):
                cur, indent = m.group(2), len(m.group(1))
                if cur in out:
                    cur = "\0" + cur  # an earlier owner described it: read past this one
                out[cur] = m.group(3).strip()
            elif cur and line.strip() and len(line) - len(line.lstrip()) > indent:
                out[cur] += " " + line.strip()
            else:
                cur = None
    skip = re.compile(r"^[\w ]{1,40}\.$")  # negmas' generated stubs ("Time limit.")
    return {k: re.sub(r"`{1,2}", "", v) for k, v in out.items() if not k.startswith("\0") and not skip.match(v)}


def _group(name: str) -> str:
    return next((g for g, rx in _GROUPS if re.search(rx, name)), "Other")


def _choices(name: str, ann: str, default: Any) -> list[tuple[Any, str]] | None:
    m = re.search(r"Literal\[([^\]]*)\]", ann)
    if m:
        vals = ast.literal_eval(f"[{m.group(1)}]")
        return [(v, str(v)) for v in vals]
    if name in CHOICES:
        return CHOICES[name]
    if isinstance(default, enum.Enum):
        return [(e.name, e.name.lower().replace("_", " ")) for e in type(default)]
    if isinstance(default, bool) or re.search(r"\bbool\b", ann):
        return [(True, "yes"), (False, "no")]
    return None


def encode(v: Any) -> Any:
    """A Python default as the JSON value the form shows and sends."""
    if v is None or isinstance(v, (bool, str, int)):
        return v
    if isinstance(v, enum.Enum):
        return v.name
    if isinstance(v, (np.integer, np.floating)):
        return encode(v.item())
    if isinstance(v, float):
        return v if math.isfinite(v) else "inf"
    if isinstance(v, np.ndarray):
        return encode(v.tolist())
    if isinstance(v, tuple) and len(v) == 2 and all(isinstance(x, (int, float)) for x in v):
        return {"range": [encode(x) for x in v]}
    if isinstance(v, (list, tuple, set, frozenset)):
        return [encode(x) for x in v]
    if isinstance(v, dict):
        return {str(k): encode(x) for k, x in v.items()}
    if v is max or v is min:
        return v.__name__
    for k, f in _PROFIT_BASIS.items():
        if v is f or v == f:
            return k
    return getattr(v, "__name__", str(v))


def _entry(name: str, p: inspect.Parameter, target: str, default: Any, docs: dict[str, str], fixed: bool = False) -> dict[str, Any]:
    ann = "" if p.annotation is p.empty else str(p.annotation)
    if default is p.empty:
        default = None
    choices = _choices(name, ann, default)
    if choices is not None:
        kind = "choice"
    elif name in _KINDS:
        kind = _KINDS[name]
    elif isinstance(default, str) or re.fullmatch(r"(str|Path)( \| (str|Path|None))*", ann):
        kind = "text"
    elif "dict[" in ann or "list[str" in ann:
        kind = "json"
    else:
        kind = "number"
    d = encode(default)
    nullable = default is None or "None" in ann
    out: dict[str, Any] = dict(name=name, target=target, kind=kind, default=d, nullable=nullable, group=_group(name), help=_HELP.get(name) or docs.get(name, ""), fixed=fixed)
    if choices is not None:
        bad, why = NOT_WORKING.get(name, (None, ""))
        fails = [type(v) is type(bad) and v == bad for v, _ in choices]
        out["choices"] = [dict(value=v, label=label + (" (fails in scml)" if f else "")) for (v, label), f in zip(choices, fails)]
        if any(fails):
            out["help"] = f"{out['help']} {encode(bad)} fails in scml: {why}.".strip()
    if kind == "number":
        rng = "tuple[" in ann
        out["range"] = rng
        out["list"] = "ndarray" in ann or "list[" in ann or name in _LIST_ONLY
        ints = re.search(r"\bint\b", ann) and not re.search(r"\bfloat\b", ann)
        out["integer"] = bool(ints)
    return out


def official_name_types(kind: str, year: int | None) -> bool | None:
    """Whether this year's official tournament shows agent types in names (None: the world's own default)."""
    import scml.utils as su

    from .agents import track_info

    p = inspect.signature(getattr(su, track_info(kind, year)["runner"])).parameters.get("agent_names_reveal_type")
    return None if p is None or p.default is p.empty else p.default


# chosen elsewhere in the forms, or made by the studio itself
_WORLD_MANAGED = {"agent_types"}


@lru_cache
def _world_params(kind: str, year: int) -> tuple[dict[str, Any], ...]:
    from .agents import track_info, world_class

    year = track_info(kind, year)["year"]
    W = world_class(kind, year)
    base = _base(W)
    gen_sig, gen_owner = _signature(W, "generate")
    init_sig, init_owner = _signature(W, "__init__")
    gen_def = _defaults(W, "generate", gen_sig, gen_owner, agent_types=[])
    init_def = _defaults(W, "__init__", init_sig, init_owner)
    # a year may set a value whatever is passed (e.g. price_multiplier in OneShot from 2023): pass a marker and see
    forced = set()
    order = list(W.__mro__)
    for n, c in init_owner.items():
        marker = object()
        at = c if order.index(c) <= order.index(base) else base
        if _arriving(W, "__init__", at, **{n: marker}).get(n) is not marker and at is not W:
            forced.add(n)
    docs = _docs(*(c.generate for c in W.__mro__ if "generate" in c.__dict__), *(x for c in W.__mro__ for x in (c.__dict__.get("__init__"), c) if x is not None))
    # values scml derives from what is generated: the constructor's default is never used
    derived = {"catalog_prices", "profiles", "exogenous_contracts", "initial_balance"}
    fixed = _fixed_by_base(base)
    out = []
    for n, p in gen_sig.items():
        if n not in _WORLD_MANAGED:
            f = n in forced
            out.append(_entry(n, p, "generate", init_def[n] if f else gen_def[n], docs, fixed=f))
    seen = set(gen_sig)
    for n, p in init_sig.items():
        if n in seen or n in _WORLD_MANAGED or n in fixed:
            continue
        default = None if n in derived else init_def[n]
        if n == "agent_name_reveals_type" and official_name_types(kind, year) is not None:
            default = official_name_types(kind, year)
        out.append(_entry(n, p, "world", default, docs, fixed=n in forced))
    return tuple(out)


def world_params(kind: str, year: int | None = None) -> list[dict[str, Any]]:
    """Every parameter of a track's world in a year, with the year's defaults."""
    from .agents import track_info

    return [dict(p) for p in _world_params(kind, track_info(kind, year)["year"])]


# The studio runs the tournament itself (in a process of its own, over a folder it can stop and resume), so these are
# not parameters a form can set: what it manages, Python callbacks, and a context object.
_RUNNER_MANAGED = {"competitors", "tournament_path", "configs_only", "name", "tournament_progress_callback", "world_progress_callback", "context"}
# In a tournament scml assigns agents to factories, names the worlds and decides where they are saved.
# `n_agents_per_process` is min/max_factories_per_level there.
_NOT_IN_TOURNAMENTS = {"agent_params", "agent_processes", "random_agent_types", "n_agents_per_process", "name", "id", "log_folder", "log_file_name"}


@lru_cache
def _tournament_params(kind: str, year: int) -> tuple[dict[str, Any], ...]:
    import scml.utils as su

    from .agents import track_info, world_class

    fn = getattr(su, track_info(kind, year)["runner"])
    docs = _docs(fn)
    ps = dict(inspect.signature(fn).parameters)
    gen = inspect.signature(su.anac_config_generator).parameters
    for extra in ("max_factories_per_level", "select_n_levels_first"):  # runners of earlier years take it as a keyword
        if extra not in ps and extra in gen:
            ps[extra] = gen[extra]
    ps["round_robin"] = inspect.Parameter("round_robin", inspect.Parameter.KEYWORD_ONLY, default=bool(getattr(su, "ROUND_ROBIN", True)), annotation="bool")
    try:
        from scml.oneshot.context import year_world_size

        size = year_world_size(world_class(kind, year)) or {}
    except Exception:
        size = {}
    out = []
    for n, p in ps.items():
        if n in _RUNNER_MANAGED or p.kind in (p.VAR_KEYWORD, p.VAR_POSITIONAL):
            continue
        e = _entry(n, p, "tournament", p.default, docs)
        if n in ("min_factories_per_level", "max_factories_per_level") and p.default is None and "n_agents_per_process" in size:
            e["default"] = size["n_agents_per_process"][0 if n.startswith("min") else 1]
        if n == "agent_names_reveal_type":
            e["choices"] = [dict(value=True, label="yes"), dict(value=False, label="no")]
        if n == "compact":
            e["default"] = True  # as the studio runs them: the log level decides what is kept
        out.append(e)
    return tuple(out)


def tournament_params(kind: str, year: int | None = None) -> list[dict[str, Any]]:
    """Every parameter of the year's tournament runner that a form can set."""
    from .agents import track_info

    return [dict(p) for p in _tournament_params(kind, track_info(kind, year)["year"])]


def describe(kind: str, year: int | None = None) -> dict[str, Any]:
    """Everything the forms need: parameters of worlds, of tournaments, and of the worlds in a tournament."""
    from .agents import track_info

    world = world_params(kind, year)
    tour = tournament_params(kind, year)
    # a tournament says this one its own way
    in_tour = [dict(p) for p in world if p["name"] not in _NOT_IN_TOURNAMENTS | {t["name"] for t in tour} | {"agent_name_reveals_type"}]
    for p in world:
        if p["name"] == "time_limit":
            p["default"] = None  # see live.build_world
    return dict(track=kind, year=track_info(kind, year)["year"], world=world, tournament=tour, tournament_world=in_tour)


# ---------------------------------------------------------------------------
# values from JSON
# ---------------------------------------------------------------------------


def parse_text(text: str) -> Any:
    """What someone types for a parameter: `0.5`, `0.2..0.5` (a range), `1, 2, 3`, `none`, or JSON."""
    import json

    s = text.strip()
    low = s.lower()
    if low in ("none", "null"):
        return None
    if low in ("true", "yes", "on", "false", "no", "off"):
        return low in ("true", "yes", "on")
    if low in ("inf", "infinity"):
        return "inf"
    num = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
    m = re.fullmatch(rf"\(?\s*({num})\s*(?:\.\.|…|\bto\b)\s*({num})\s*\)?", s)
    if m:
        return {"range": [json.loads(_num(x)) for x in m.groups()]}
    if re.fullmatch(rf"{num}(\s*,\s*{num})+\s*,?", s):
        return [json.loads(_num(x)) for x in re.findall(num, s)]
    if re.fullmatch(num, s):
        return json.loads(_num(s))
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        return s


def _num(x: str) -> str:
    f = float(x)
    return str(int(f)) if re.fullmatch(r"[-+]?\d+", x) else repr(f)


def clean(specs: list[dict[str, Any]], values: dict[str, Any] | None) -> dict[str, Any]:
    """Values from a form or the command line, where typed text comes as `{"text": "0.2..0.5"}`, as plain JSON values."""
    kinds = {p["name"]: p["kind"] for p in specs}
    out = {}
    for k, v in (values or {}).items():
        if isinstance(v, dict) and set(v) == {"text"}:
            s = str(v["text"]).strip()
            if not s:
                continue
            if kinds.get(k) == "agents":
                v = [x.strip() for x in s.split(",") if x.strip()]
            elif kinds.get(k) == "text":
                v = None if s.lower() in ("none", "null") else s
            else:
                v = parse_text(s)
        out[k] = v
    return out


def _number(p: dict[str, Any], x: Any) -> Any:
    if x == "inf":
        return float("inf")
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise ValueError(f"{p['name']}: {x!r} is not a number")
    if p.get("integer") and x != int(x):
        raise ValueError(f"{p['name']} takes whole numbers (got {x})")
    return int(x) if p.get("integer") else x


def decode(p: dict[str, Any], v: Any) -> Any:
    """The Python value for a parameter, checked against what scml accepts for it."""
    name = p["name"]
    if v is None:
        if not p["nullable"]:
            raise ValueError(f"{name} cannot be none")
        return None
    if p["kind"] == "choice":
        for c in p["choices"]:
            if type(c["value"]) is type(v) and c["value"] == v:
                return _PROFIT_BASIS[v] if name == "profit_basis" else v
        raise ValueError(f"{name} must be one of {', '.join(str(c['value']) for c in p['choices'])} (got {v!r})")
    if p["kind"] == "number":
        if isinstance(v, dict) and set(v) == {"range"}:
            r = v["range"]
            if not p.get("range"):
                raise ValueError(f"{name} takes one value, not a range")
            if not isinstance(r, (list, tuple)) or len(r) != 2 or _number(p, r[0]) > _number(p, r[1]):
                raise ValueError(f"{name}: a range is two numbers, the smaller one first (got {r})")
            return (_number(p, r[0]), _number(p, r[1]))
        if isinstance(v, (list, tuple)):
            if not p.get("list"):
                raise ValueError(f"{name} takes one value" + (" or a range" if p.get("range") else "") + f" (got a list: {list(v)})")
            return [_number(p, x) for x in v]
        if name in _LIST_ONLY:
            raise ValueError(f"{name} takes a list of numbers")
        return _number(p, v)
    if p["kind"] == "text":
        if not isinstance(v, (str, int)) or isinstance(v, bool):
            raise ValueError(f"{name} must be text (got {v!r})")
        return str(v)
    if p["kind"] == "agents":
        vals = [x.strip() for x in v.split(",") if x.strip()] if isinstance(v, str) else v
        if not isinstance(vals, (list, tuple)) or not all(isinstance(x, str) for x in vals):
            raise ValueError(f"{name} must be a list of agents")
        return list(vals)
    if not isinstance(v, (dict, list)):
        raise ValueError(f"{name} must be a JSON object or list (got {v!r})")
    return v


def _decode_all(known: list[dict[str, Any]], values: dict[str, Any] | None, what: str) -> dict[str, tuple[dict[str, Any], Any]]:
    by_name = {p["name"]: p for p in known}
    out = {}
    for k, v in (values or {}).items():
        p = by_name.get(k)
        if p is None:
            import difflib

            near = difflib.get_close_matches(k, by_name, 1)
            raise ValueError(f"{what} has no parameter {k!r}" + (f"; did you mean {near[0]!r}?" if near else ""))
        x = decode(p, v)
        if p["fixed"]:
            if encode(x) != p["default"]:
                raise ValueError(f"{what} always uses {k}={p['default']}; scml ignores any other value")
            continue
        out[k] = (p, x)
    return out


def split(kind: str, year: int | None, values: dict[str, Any] | None, tournament: bool = False) -> tuple[dict[str, Any], dict[str, Any]]:
    """Checked world parameters as (arguments of `generate`, arguments of the constructor)."""
    from .agents import track_info

    d = describe(kind, year)
    label = track_info(kind, year)["label"] + (" (in a tournament)" if tournament else "")
    got = _decode_all(d["tournament_world"] if tournament else d["world"], values, label)
    gen = {k: v for k, (p, v) in got.items() if p["target"] == "generate"}
    init = {k: v for k, (p, v) in got.items() if p["target"] == "world"}
    return gen, init


def split_tournament(kind: str, year: int | None, values: dict[str, Any] | None) -> dict[str, Any]:
    """Checked arguments of the year's tournament runner, with agent names turned into classes."""
    from .agents import resolve, track_info

    got = _decode_all(tournament_params(kind, year), values, track_info(kind, year)["label"] + " tournaments")
    out: dict[str, Any] = {}
    for k, (p, v) in got.items():
        out[k] = [resolve(a, kind, year) for a in v] if p["kind"] == "agents" and v is not None else v
    for agents, params in (("non_competitors", "non_competitor_params"), ("dynamic_non_competitors", "dynamic_non_competitor_params")):
        if out.get(params) is not None and len(out[params]) != len(out.get(agents) or []):
            raise ValueError(f"{params} needs one object for each of {agents} (got {len(out[params])} for {len(out.get(agents) or [])})")
    lo, hi = out.get("min_factories_per_level"), out.get("max_factories_per_level")
    if lo is not None and hi is not None and lo > hi:
        raise ValueError(f"min_factories_per_level ({lo}) is larger than max_factories_per_level ({hi})")
    return out


# ---------------------------------------------------------------------------
# constructor values that change what was generated
# ---------------------------------------------------------------------------


def _change(obj: Any, changes: dict[str, Any]) -> Any:
    from .experiments import _evolve

    import dataclasses

    names = {f.name for f in dataclasses.fields(obj)} if dataclasses.is_dataclass(obj) else {a.name for a in getattr(type(obj), "__attrs_attrs__", ())}
    bad = [k for k in changes if k not in names]
    if bad:
        raise ValueError(f"profiles: {type(obj).__name__} has no field {bad[0]!r}")
    old = {k: getattr(obj, k) for k in changes}
    return _evolve(obj, **{k: np.asarray(v) if isinstance(old[k], np.ndarray) else v for k, v in changes.items()})


def apply_world(config: dict[str, Any], init: dict[str, Any]) -> dict[str, Any]:
    """A generated config with constructor parameters put in (they win over generated values)."""
    out = dict(config)
    for k, v in init.items():
        if v is None and k in ("catalog_prices", "profiles", "exogenous_contracts"):
            continue  # keep what was generated
        if k == "catalog_prices":
            if len(v) != len(config["catalog_prices"]):
                raise ValueError(f"catalog_prices needs one price per product: {len(config['catalog_prices'])} (got {len(v)})")
            v = np.asarray(v, dtype=int)
        elif k == "profiles":
            ps = config["profiles"]
            each: list[dict[str, Any]] = [v] * len(ps) if isinstance(v, dict) else list(v)
            if len(each) != len(ps):
                raise ValueError(f"profiles needs one object per factory: {len(ps)} (got {len(each)})")
            v = [_change(p, c) for p, c in zip(ps, each)]
        elif k == "exogenous_contracts":
            # scml has one contract class per kind of world
            if config["exogenous_contracts"]:
                C = type(next(iter(config["exogenous_contracts"])))
            else:
                from scml.oneshot.common import OneShotExogenousContract as C
            try:
                v = [C(**c) for c in ([v] if isinstance(v, dict) else v)]
            except TypeError as e:
                raise ValueError(f"exogenous_contracts: {e}") from e
        out[k] = v
    return out
