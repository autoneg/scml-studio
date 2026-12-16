"""One in-memory model of a world, whatever produced it.

`WorldData` is filled either by reading a log folder written by scml/negmas (a world
on its own or inside a tournament) or by recording a live world step by step. The
server only ever talks to `WorldData`, so a live run and an opened folder look the
same in the browser.
"""

from __future__ import annotations

import ast
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from .loglevel import read_level
from .ufuns import load_ufuns

__all__ = [
    "WorldData",
    "SYSTEM_AGENTS",
    "is_system_agent",
    "short_type",
    "level_of",
    "read_table",
    "load_world_folder",
    "is_world_folder",
]

SYSTEM_AGENTS = {"SELLER", "BUYER", "NoAgent"}
AGENT_FIELDS = (
    "score",
    "balance",
    "shortfall_quantity",
    "shortfall_penalty",
    "disposal_cost",
    "storage_cost",
    "inventory_input",
    "inventory_output",
    "productivity",
    "bankrupt",
)
GLOBAL_PREFIXES = (
    "trading_price_",
    "exogenous_quantity_",
    "exogenous_unit_price_",
    "sold_quantity_",
)
GLOBAL_FIELDS = (
    "n_contracts_signed",
    "n_contracts_executed",
    "n_contracts_nullified",
    "n_breaches",
    "breach_level",
    "n_negotiations",
    "n_negotiation_successful",
    "n_negotiation_failed",
    "activity_level",
    "step_time",
)


def is_system_agent(aid: str) -> bool:
    return aid in SYSTEM_AGENTS or aid.startswith(("SELLER", "BUYER"))


def short_type(full: str | None) -> str:
    """`scml...DefaultOneShotAdapter:scml.oneshot.agents.greedy.GreedyOneShotAgent` -> `GreedyOneShotAgent`."""
    if not full:
        return "?"
    s = str(full).split(":")[-1]
    return s.split(".")[-1]


def level_of(aid: str) -> int | None:
    m = re.search(r"@(\d+)$", aid)
    return int(m.group(1)) if m else None


def _num(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) or math.isinf(v) else v


def read_table(folder: Path, stem: str) -> pd.DataFrame | None:
    """Read `stem` from parquet, csv or json, skipping empty files. None when absent."""
    for ext in ("parquet", "csv", "csv.gz", "json"):
        p = folder / f"{stem}.{ext}"
        if not p.exists() or p.stat().st_size == 0:
            continue
        try:
            if ext == "parquet":
                return pd.read_parquet(p)
            if ext.startswith("csv"):
                return pd.read_csv(p, index_col=None)
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            return pd.DataFrame(d)
        except Exception:
            continue
    return None


def _read_json(p: Path) -> Any:
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


@dataclass
class WorldData:
    """Everything the browser needs about one world."""

    name: str
    world_type: str = "?"
    n_steps: int = 0
    agents: list[dict[str, Any]] = field(default_factory=list)
    stats: pd.DataFrame = field(default_factory=pd.DataFrame)
    contracts: pd.DataFrame = field(default_factory=pd.DataFrame)
    negotiations: pd.DataFrame = field(default_factory=pd.DataFrame)
    info: dict[str, Any] = field(default_factory=dict)
    scores: dict[str, float] = field(default_factory=dict)
    path: str | None = None
    focus: list[str] = field(default_factory=list)  # agents to select first (e.g. the tested agent)
    ufuns: dict[int, dict[str, dict[str, Any]]] = field(default_factory=dict)  # step -> agent -> ufun params
    log_level: str | None = None  # summary | negotiations | full, when known (see loglevel.py)
    switches: list[dict[str, Any]] = field(default_factory=list)  # strategy switches: step, agent, from, to

    # ---- derived views -------------------------------------------------
    @property
    def steps_done(self) -> int:
        return int(len(self.stats))

    def factory_ids(self) -> list[str]:
        return [a["id"] for a in self.agents if not a.get("system")]

    def summary(self) -> dict[str, Any]:
        """The payload of the World view: compact series, not raw tables."""
        T = self.steps_done
        st = self.stats.reset_index(drop=True)
        ids = self.factory_ids()

        def col(name: str) -> list[float | None]:
            if name not in st.columns:
                return []
            return [_num(v) for v in st[name].tolist()]

        per: dict[str, dict[str, list]] = {}
        for aid in ids:
            per[aid] = {f: col(f"{f}_{aid}") for f in AGENT_FIELDS if f"{f}_{aid}" in st.columns}
        glob: dict[str, list] = {}
        for c in st.columns:
            if c in GLOBAL_FIELDS or c.startswith(GLOBAL_PREFIXES):
                glob[c] = col(c)

        # trade flows per step: seller|buyer -> quantity signed at that step
        edges: dict[str, list[int]] = {}
        exo_in: dict[str, list[int]] = {aid: [0] * T for aid in ids}
        exo_out: dict[str, list[int]] = {aid: [0] * T for aid in ids}
        # value (quantity x unit price) of the exogenous contracts, same keys and steps
        exo_in_value: dict[str, list[float]] = {aid: [0.0] * T for aid in ids}
        exo_out_value: dict[str, list[float]] = {aid: [0.0] * T for aid in ids}
        prices: dict[str, list[float | None]] = {}
        # per seller|buyer and step: total value and number of contracts signed
        edge_value: dict[str, list[float]] = {}
        edge_count: dict[str, list[int]] = {}
        c = self.contracts
        if len(c) and T:
            for row in c.itertuples(index=False):
                s, b = str(getattr(row, "seller", "")), str(getattr(row, "buyer", ""))
                t = getattr(row, "signed_at", None)
                t = _num(t)
                if t is None or t < 0:
                    # exogenous contracts in some versions are never "signed": use delivery time
                    t = _num(getattr(row, "delivery_time", None))
                if t is None or t < 0 or t >= T:
                    continue
                t = int(t)
                q = int(_num(getattr(row, "quantity", 0)) or 0)
                p = _num(getattr(row, "unit_price", None))
                v = q * p if p is not None else 0.0
                if is_system_agent(s) and b in exo_in:
                    exo_in[b][t] += q
                    exo_in_value[b][t] += v
                elif is_system_agent(b) and s in exo_out:
                    exo_out[s][t] += q
                    exo_out_value[s][t] += v
                elif not is_system_agent(s) and not is_system_agent(b):
                    k = f"{s}|{b}"
                    edges.setdefault(k, [0] * T)[t] += q
                    edge_value.setdefault(k, [0.0] * T)[t] += v
                    edge_count.setdefault(k, [0] * T)[t] += 1
                    if p is not None:
                        prices.setdefault(k, [None] * T)[t] = p
        neg_edges, neg_failed = self._negotiation_edges(T)
        return dict(
            name=self.name,
            world_type=self.world_type,
            n_steps=self.n_steps or T,
            steps_done=T,
            agents=self.agents,
            n_levels=1 + max([a["level"] for a in self.agents if a.get("level") is not None] or [0]),
            per=per,
            glob=glob,
            edges=edges,
            prices=prices,
            edge_value={k: [round(x, 2) for x in v] for k, v in edge_value.items()},
            edge_count=edge_count,
            neg_edges=neg_edges,
            neg_failed=neg_failed,
            exo_in=exo_in,
            exo_out=exo_out,
            exo_in_value={k: [round(x, 2) for x in v] for k, v in exo_in_value.items()},
            exo_out_value={k: [round(x, 2) for x in v] for k, v in exo_out_value.items()},
            n_negotiations=int(len(self.negotiations)),
            log_level=self.log_level,
            has_ufuns=bool(self.ufuns),
            focus=self.focus,
            switches=[{k: v for k, v in x.items() if k != "time"} for x in self.switches],
            scores={k: _num(v) for k, v in self.scores.items()},
            info=_jsonable_info(self.info),
        )

    def _negotiation_edges(self, T: int) -> tuple[dict[str, list[int]], dict[str, list[int]]]:
        """Negotiations between two factories per seller|buyer and step: all of them, and the failed ones."""
        n = self.negotiations
        if not len(n) or not T or "seller" not in n.columns or "buyer" not in n.columns:
            return {}, {}
        col = "sim_step" if "sim_step" in n.columns else "requested_at"
        if col not in n.columns:
            return {}, {}
        df = pd.DataFrame(dict(s=n["seller"].astype(str), b=n["buyer"].astype(str), t=pd.to_numeric(n[col], errors="coerce")))
        df["f"] = n["failed"].fillna(False).astype(bool) if "failed" in n.columns else False
        df = df[df.t.notna() & (df.t >= 0) & (df.t < T) & ~df.s.map(is_system_agent) & ~df.b.map(is_system_agent)]
        allc: dict[str, list[int]] = {}
        failed: dict[str, list[int]] = {}
        for (s, b, t), g in df.groupby(["s", "b", "t"]):
            k = f"{s}|{b}"
            allc.setdefault(k, [0] * T)[int(t)] = int(len(g))
            nf = int(g.f.sum())
            if nf:
                failed.setdefault(k, [0] * T)[int(t)] = nf
        return allc, failed

    def negotiations_at(self, step: int | None = None, agent: str | None = None) -> list[dict[str, Any]]:
        """Negotiation outcomes, filtered by simulation step and/or agent (sent on demand)."""
        n = self.negotiations
        if not len(n):
            return []
        if step is not None:
            col = "sim_step" if "sim_step" in n.columns else "requested_at"
            n = n[pd.to_numeric(n[col], errors="coerce") == step]
        if agent is not None and "buyer" in n.columns:
            n = n[(n["buyer"].astype(str) == agent) | (n["seller"].astype(str) == agent)]
        out = []
        for row in n.itertuples(index=False):
            out.append(
                dict(
                    id=str(getattr(row, "id", "")),
                    step=int(_num(getattr(row, "sim_step", getattr(row, "requested_at", 0))) or 0),
                    buyer=str(getattr(row, "buyer", "")),
                    seller=str(getattr(row, "seller", "")),
                    failed=bool(getattr(row, "failed", False)),
                    agreement=_fmt(getattr(row, "agreement", None)),
                    rounds=int(_num(getattr(row, "step", 0)) or 0),
                )
            )
        return out

    def no_ufuns_reason(self) -> str:
        """Why this world has no utility functions to plot."""
        if re.fullmatch(r"SCML20\d\dWorld", str(self.world_type)):
            return "SCML2020-style worlds (Standard 2020-2023) have no OneShot utility functions to plot."
        if self.log_level in ("summary", "negotiations"):
            return f"Utility functions are not recorded at the '{self.log_level}' log level; run at 'full' to get them."
        if self.ufuns:
            return "Utility functions were not recorded for this step."
        return "Utility functions were not recorded for this world: run it from scml-studio at the 'full' log level to get them."

    def negotiation(self, nid: str, utilities: bool = True) -> dict[str, Any] | None:
        """One negotiation with its offer trace.

        With `utilities`, and when both partners' ufuns were recorded for its step, every
        trace entry also carries `u_seller`/`u_buyer` and the payload a `utility` dict
        (reserved values and the agreement's utilities); otherwise `utility_note` says why not.
        """
        n = self.negotiations
        if not len(n) or "id" not in n.columns:
            return None
        rows = n[n["id"].astype(str) == nid]
        if not len(rows):
            return None
        r = rows.iloc[0].to_dict()
        trace = []
        hist = _literal(r.get("history"))
        if isinstance(hist, list):
            for state in hist:
                if not isinstance(state, dict):
                    continue
                new = state.get("new_offers") or []
                # SCML names each negotiator after its *partner*: the offering agents are in
                # `new_offerer_agents`, in the same order as `new_offers`.
                agents = state.get("new_offerer_agents") or []
                for i, (who, offer) in enumerate(new):
                    by = agents[i] if len(agents) == len(new) else who
                    trace.append(dict(round=state.get("step"), by=str(by), offer=_offer(offer)))
        if not trace:
            offers = _literal(r.get("offers"))
            if isinstance(offers, dict):
                for who, lst in offers.items():
                    for i, o in enumerate(lst or []):
                        trace.append(dict(round=i, by=str(who), offer=_offer(o)))
                trace.sort(key=lambda x: (x["round"], x["by"]))
        issues = _literal(r.get("issues"))
        out = dict(
            id=nid,
            step=_num(r.get("sim_step")),
            buyer=str(r.get("buyer", "")),
            seller=str(r.get("seller", "")),
            caller=str(r.get("caller", "")),
            failed=bool(r.get("failed", False)),
            agreement=_fmt(r.get("agreement")),
            issues=[str(i) for i in issues] if isinstance(issues, (list, tuple)) else str(issues or ""),
            trace=trace,
            broken=bool(r.get("broken", False)),
            timedout=bool(r.get("timedout", False)),
            agreement_tuple=_tuple(r.get("agreement")),
            has_utility=_num(r.get("sim_step")) is not None and int(_num(r.get("sim_step")) or 0) in self.ufuns,
        )
        if utilities:
            self._add_utilities(out)
        return out

    def _add_utilities(self, n: dict[str, Any]) -> None:
        from .ufuns import trace_utilities

        at = self.ufuns.get(int(n["step"])) if n["step"] is not None else None
        if not at:
            n["utility_note"] = self.no_ufuns_reason()
            return
        try:
            n["utility"] = trace_utilities(n, at, n["trace"])
        except Exception as e:  # missing partner, odd offers: the trace stays usable without utilities
            for t in n["trace"]:
                t.pop("u_seller", None)
                t.pop("u_buyer", None)
            n["utility_note"] = str(e) if isinstance(e, LookupError) else f"Could not compute utilities: {e}"

    def utility_figure(self, nid: str) -> dict[str, Any]:
        """The negotiation in its partners' utility space (a plotly figure, as JSON)."""
        from .ufuns import utility_figure

        n = self.negotiation(nid, utilities=False)
        if n is None:
            raise KeyError(nid)
        step = n["step"]
        at = self.ufuns.get(int(step)) if step is not None else None
        if not at:
            raise LookupError(self.no_ufuns_reason())
        return utility_figure(n, at, n["trace"])


def _literal(x: Any) -> Any:
    if x is None or isinstance(x, (list, dict, tuple)):
        return x
    if isinstance(x, float) and math.isnan(x):
        return None
    try:
        return ast.literal_eval(str(x))
    except Exception:
        # sets show up as `set()`; make them parseable and try once more
        try:
            return ast.literal_eval(str(x).replace("set()", "[]"))
        except Exception:
            return None


def _tuple(x: Any) -> tuple | None:
    v = _literal(x)
    if isinstance(v, (list, tuple)) and v:
        try:
            return tuple(int(_num(e)) for e in v)  # type: ignore[arg-type]
        except Exception:
            return None
    return None


def _offer(o: Any) -> list | None:
    if o is None:
        return None
    if isinstance(o, (list, tuple)):
        return [(_num(v) if _num(v) is not None else str(v)) for v in o]
    if isinstance(o, dict):
        return [(_num(v) if _num(v) is not None else str(v)) for v in o.values()]
    return [str(o)]


def _fmt(x: Any) -> str | None:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    if isinstance(x, (list, tuple)):
        return "(" + ", ".join(str(v) for v in x) + ")"
    s = str(x)
    return None if s in ("None", "nan", "") else s


INFO_KEYS = (
    "n_steps",
    "n_processes",
    "n_lines",
    "n_agents_per_process",
    "perishable",
    "shortfall_penalty",
    "disposal_cost",
    "storage_cost",
    "exogenous_supply_predictability",
    "exogenous_sales_predictability",
    "price_multiplier",
    "cash_availability",
    "profit_means",
    "max_productivity",
    "catalog_prices",
)


def _jsonable_info(info: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for k in INFO_KEYS:
        if k in info:
            v = info[k]
            try:
                json.dumps(v)
                out[k] = v
            except TypeError:
                out[k] = str(v)
    return out


# ---------------------------------------------------------------------------
# reading log folders
# ---------------------------------------------------------------------------


def is_world_folder(folder: Path) -> bool:
    has_stats = any((folder / f"stats.{e}").exists() for e in ("parquet", "csv", "json"))
    has_more = any((folder / f).exists() for f in ("agents.json", "info.json", "contracts.parquet", "contracts.csv", "studio.json"))
    return has_stats and has_more


def _normalize_contracts(df: pd.DataFrame | None) -> pd.DataFrame:
    if df is None or not len(df):
        return pd.DataFrame(columns=["seller", "buyer", "quantity", "unit_price", "signed_at", "delivery_time"])
    df = df.copy()
    if "seller" not in df.columns and "seller_name" in df.columns:
        df["seller"] = df["seller_name"]
    if "buyer" not in df.columns and "buyer_name" in df.columns:
        df["buyer"] = df["buyer_name"]
    for a, b in (("seller_name", "seller"), ("buyer_name", "buyer")):
        if a in df.columns:
            df[b] = df[a]
    return df


def _agents_from(folder: Path, stats: pd.DataFrame, contracts: pd.DataFrame) -> list[dict[str, Any]]:
    meta = _read_json(folder / "studio.json") or {}
    if meta.get("agents"):
        return meta["agents"]
    types: dict[str, str] = {}
    aj = _read_json(folder / "agents.json")
    if isinstance(aj, dict):
        for k, v in aj.items():
            if isinstance(v, dict):
                types[k] = v.get("type") or v.get("short_type") or "?"
    if not types and len(contracts):
        for side in ("seller", "buyer"):
            tcol = f"{side}_type"
            if tcol in contracts.columns:
                for a, t in zip(contracts[side], contracts[tcol]):
                    types.setdefault(str(a), str(t))
    if not types:
        for c in stats.columns:
            if c.startswith("score_"):
                types[c[len("score_") :]] = "?"
    agents = []
    for aid, t in types.items():
        sysa = is_system_agent(aid)
        if aid == "NoAgent":
            continue
        agents.append(dict(id=aid, type=short_type(t) if not sysa else "System", full_type=str(t), level=level_of(aid), system=sysa))
    agents.sort(key=lambda a: (a["system"], a["level"] if a["level"] is not None else 99, a["id"]))
    return agents


def load_world_folder(folder: Path | str) -> WorldData:
    folder = Path(folder)
    stats = read_table(folder, "stats")
    if stats is None:
        raise FileNotFoundError(f"No stats file in {folder}")
    if "step" in stats.columns:
        stats = stats.sort_values("step").drop(columns=["step"])
    stats = stats.reset_index(drop=True)
    raw_contracts = read_table(folder, "contracts")
    if raw_contracts is None:
        raw_contracts = read_table(folder, "contracts_full_info")
    contracts = _normalize_contracts(raw_contracts)
    negotiations = read_table(folder, "negotiations")
    info = _read_json(folder / "info.json") or {}
    params = _read_json(folder / "params.json") or {}
    meta = _read_json(folder / "studio.json") or {}
    n_steps = int(meta.get("n_steps") or info.get("n_steps") or params.get("n_steps") or len(stats))
    scores: dict[str, float] = {}
    cs = _read_json(folder / "_current_scores.json")
    if isinstance(cs, dict) and "names" in cs:
        names = _literal(cs.get("names")) or []
        vals = re.findall(r"[-+]?\d*\.\d+(?:[eE][-+]?\d+)?|[-+]?\d+", str(cs.get("scores", "")))
        if len(vals) == len(names):
            scores = {n: float(v) for n, v in zip(names, vals)}
    agents = _agents_from(folder, stats, contracts)
    if not scores:
        for a in agents:
            c = f"score_{a['id']}"
            if c in stats.columns and len(stats):
                scores[a["id"]] = float(stats[c].iloc[-1])
    return WorldData(
        name=meta.get("name") or folder.name,
        world_type=meta.get("world_type") or str(params.get("__class__", params.get("type", "")) or "?").split(".")[-1] or "?",
        n_steps=n_steps,
        agents=agents,
        stats=stats,
        contracts=contracts,
        negotiations=negotiations if negotiations is not None else pd.DataFrame(),
        info=info if isinstance(info, dict) else {},
        scores=scores,
        path=str(folder),
        focus=list(meta.get("focus") or []),
        ufuns=load_ufuns(folder),
        log_level=meta.get("log_level") or (meta.get("spec") or {}).get("log_level") or read_level(folder),
        switches=list(meta.get("switches") or []),
    )
