"""Utility functions of SCML agents, recorded per step, and negotiations drawn in utility space.

SCML rebuilds every factory's `OneShotUFun` each day (std worlds use the same class), and
saved negotiations do not carry it. So while a world runs we record each factory's ufun
constructor arguments per step as plain JSON (never pickles: opening a folder must not run
code), and rebuild the ufun when a negotiation is to be plotted with negmas.

The utility of one offer is the agent's profit if that offer were its only contract of
the day (all its other negotiations failing), exogenous contracts included. That is
`from_offers((offer,), (is_selling,))`, which, unlike `ufun(offer)`, also works for agents
in the middle of the chain.
"""

from __future__ import annotations

import gzip
import inspect
import json
import math
import re
from pathlib import Path
from typing import Any

__all__ = ["capture", "record_step", "recorded", "save_ufuns", "load_ufuns", "rebuild", "offer_utility", "reserved_utility", "trace_utilities", "utility_figure", "UFUNS_FILE"]

UFUNS_FILE = "ufuns.json.gz"
_ATTR = "_studio_ufuns"  # where the record lives on the world object (so checkpoints keep it)


def _params() -> list[str]:
    from scml.oneshot.ufun import OneShotUFun

    return [n for n, p in inspect.signature(OneShotUFun.__init__).parameters.items() if n != "self" and p.kind not in (p.VAR_KEYWORD, p.VAR_POSITIONAL)]


def _plain(v: Any) -> Any:
    if isinstance(v, (set, frozenset)):
        return sorted(_plain(x) for x in v)
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if hasattr(v, "item") and not isinstance(v, (str, bytes)):
        try:
            return v.item()
        except Exception:
            pass
    if isinstance(v, float) and math.isinf(v):
        return "inf" if v > 0 else "-inf"
    return v


def capture(world) -> dict[str, dict[str, Any]]:
    """Constructor arguments of every factory's current ufun."""
    from scml.oneshot.ufun import OneShotUFun

    names = _params()
    out: dict[str, dict[str, Any]] = {}
    for aid, a in world.agents.items():
        u = getattr(a, "ufun", None)
        if not isinstance(u, OneShotUFun):
            continue
        out[aid] = {n: _plain(getattr(u, n)) for n in names if hasattr(u, n)}
    return out


def recorded(world) -> dict[int, dict[str, dict[str, Any]]]:
    d = getattr(world, _ATTR, None)
    if d is None:
        d = {}
        setattr(world, _ATTR, d)
    return d


def record_step(world) -> None:
    """Call right after `world.step()`: the ufuns then belong to the step just simulated."""
    from .loglevel import level_of

    step = int(world.current_step) - 1
    if step < 0 or level_of(world) != "full":  # ufuns are recorded only at the full log level
        return
    try:
        got = capture(world)
        if got:  # worlds without OneShotUFuns (the SCML2020-style std world) have none to record
            recorded(world)[step] = got
    except Exception:
        pass


def save_ufuns(world, folder: Path) -> None:
    d = getattr(world, _ATTR, None)
    if not d:
        return
    with gzip.open(Path(folder) / UFUNS_FILE, "wt") as f:
        json.dump({str(k): v for k, v in d.items()}, f)


def load_ufuns(folder: Path) -> dict[int, dict[str, dict[str, Any]]]:
    p = Path(folder) / UFUNS_FILE
    if not p.exists():
        return {}
    try:
        with gzip.open(p, "rt") as f:
            return {int(k): v for k, v in json.load(f).items()}
    except Exception:
        return {}


def rebuild(params: dict[str, Any]):
    from scml.oneshot.ufun import OneShotUFun

    kw = {}
    for k, v in params.items():
        if v in ("inf", "-inf"):
            v = float(v)
        elif k in ("suppliers", "consumers") and isinstance(v, list):
            v = set(v)
        elif isinstance(v, list):
            v = tuple(v)
        kw[k] = v
    return OneShotUFun(**kw)


# ---- utilities of offers -------------------------------------------------------
def offer_utility(base, offer: Any, is_seller: bool) -> float:
    """Profit of the agent with ufun `base` if `offer` were its only contract of the day."""
    return float(base.from_offers((tuple(int(x) for x in offer),), (is_seller,), ignore_signed_contracts=True))


def reserved_utility(base) -> float:
    """Profit with no contract at all that day (nan when it cannot be computed)."""
    try:
        return float(base.from_offers((), (), ignore_signed_contracts=True))
    except Exception:
        return float("nan")


def _finite(x: float) -> float | None:
    return x if math.isfinite(x) else None


def trace_utilities(neg: dict[str, Any], ufuns_at_step: dict[str, dict[str, Any]], trace: list[dict[str, Any]]) -> dict[str, Any]:
    """Annotate `trace` entries in place with `u_seller`/`u_buyer`; return reserved values and the agreement's utilities.

    Rebuilds each partner's ufun once. Raises LookupError when a partner's ufun was not recorded.
    """
    seller, buyer = str(neg["seller"]), str(neg["buyer"])
    missing = [a for a in (seller, buyer) if a not in ufuns_at_step]
    if missing:
        raise LookupError(f"No utility function recorded for {', '.join(missing)} at this step")
    us, ub = rebuild(ufuns_at_step[seller]), rebuild(ufuns_at_step[buyer])

    def both(offer):
        try:
            return _finite(offer_utility(us, offer, True)), _finite(offer_utility(ub, offer, False))
        except Exception:
            return None, None

    for t in trace:
        if t.get("offer") and all(v is not None for v in t["offer"]):
            t["u_seller"], t["u_buyer"] = both(t["offer"])
    agreement = neg.get("agreement_tuple")
    a_s, a_b = both(agreement) if agreement else (None, None)
    return dict(
        seller=dict(id=seller, reserved=_finite(reserved_utility(us)), agreement=a_s),
        buyer=dict(id=buyer, reserved=_finite(reserved_utility(ub)), agreement=a_b),
    )


# ---- plotting ----------------------------------------------------------------
def _issues(spec: Any):
    """negmas issues from the saved strings, e.g. 'quantity: (1, 10)'."""
    from negmas import make_issue

    out = []
    for s in spec or []:
        m = re.match(r"\s*([^:]+):\s*\(\s*(-?\d+)\s*,\s*(-?\d+)\s*\)", str(s))
        if not m:
            return None
        out.append(make_issue((int(m.group(2)), int(m.group(3))), m.group(1).strip()))
    return out or None


def _offer_ufun(base, is_seller: bool, outcome_space):
    from negmas import UtilityFunction

    class OfferUtility(UtilityFunction):
        def eval(self, offer):
            if offer is None:
                return self.reserved_value
            return offer_utility(base, offer, is_seller)

    rv = reserved_utility(base)
    return OfferUtility(outcome_space=outcome_space, reserved_value=rv if math.isfinite(rv) else 0.0)


def utility_figure(neg: dict[str, Any], ufuns_at_step: dict[str, dict[str, Any]], trace: list[dict[str, Any]]) -> dict[str, Any]:
    """A negmas (plotly) figure of one negotiation in the two partners' utility space, as JSON."""
    from negmas import make_os
    from negmas.common import TraceElement
    from negmas.plots.util import plot_offline_run

    seller, buyer = str(neg["seller"]), str(neg["buyer"])
    missing = [a for a in (seller, buyer) if a not in ufuns_at_step]
    if missing:
        raise LookupError(f"No utility function recorded for {', '.join(missing)} at this step")
    issues = _issues(neg.get("issues"))
    if issues is None:
        raise LookupError("Cannot read the issues of this negotiation")
    os_ = make_os(issues)
    ids = [seller, buyer]
    ufs = [_offer_ufun(rebuild(ufuns_at_step[seller]), True, os_), _offer_ufun(rebuild(ufuns_at_step[buyer]), False, os_)]
    n_rounds = max([int(t["round"] or 0) for t in trace] or [0]) + 1
    elems = []
    for t in trace:
        if not t.get("offer") or t["by"] not in ids:
            continue
        r = int(t["round"] or 0)
        elems.append(TraceElement(time=float(r), relative_time=(r + 1) / n_rounds, step=r, negotiator=t["by"], offer=tuple(int(x) for x in t["offer"]), responses={}, state="continuing", text=None, data=None))
    agreement = neg.get("agreement_tuple")
    fig = plot_offline_run(
        trace=elems,
        ids=ids,
        names=[f"{seller} (seller)", f"{buyer} (buyer)"],
        ufuns=ufs,
        agreement=agreement,
        broken=bool(neg.get("broken")),
        timedout=bool(neg.get("timedout")),
        outcome_space=os_,
        show=False,
        save_fig=False,
        xdim="step",
        show_total_time=False,
        show_relative_time=False,
    )
    return json.loads(fig.to_json())
