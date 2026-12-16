"""Rebidding: solve a day TP by TP, letting rebidders change offers, bids or demand from what
has happened so far in the simulation (prices, lake storage, their own memory).

A rebidder is any object with ``changes(state) -> list[Change]``.  It is called before each TP
is solved, and what it returns is added to the scenario's own changes for that TP only.  It may
keep its own records (e.g. a log of decisions) on itself.  Example, a hydro station offering
dearer as its lake falls (a simple water-value curve)::

    class WaterValue:
        def changes(self, state):
            drawn = -hydro.by_scheme(state.dstorage).get("Waitaki", 0)  # GWh drawn down vs base
            price = 150 + 2 * drawn  # $/MWh
            return [OfferChange("BEN2202 BEN0", 3, price=price, period=state.period)]

    res = rebid.sequential(cfg, Scenario(day, periods).add(...), [WaterValue()], "wv", base)

Methods by other people only need to provide ``changes``.  Each TP is a separate vSPD run, and
runs take about 15 s each, so a whole day takes about 12 minutes.

With ``forecast=True`` each TP is first solved with every rebidder holding its current position
(its optional ``hold(state)`` changes; none if it has no ``hold``), like a PRSS schedule that
assumes nobody changes course.  Rebidders see those prices as ``state.forecast``.  If what they
then return equals what they held, that solve is the TP's result; otherwise the TP is solved
again (``<name>_<TP>``); a forecast solve that is not the result is deleted.
"""
from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass, field
from typing import Protocol

import pandas as pd

from . import hydro
from .changes import Change
from .config import Config
from .scenario import Result, Scenario

log = logging.getLogger(__name__)


@dataclass
class State:
    """What a rebidder sees before ``period`` is solved.

    prices:   last solved TP's price by node ($/MWh); before the first TP, the base's prices
              for that TP (what a participant would have seen in reality).
    dstorage: change in lake storage vs base so far, GWh by lake (+ = water kept);
              ``hydro.by_scheme(dstorage)`` sums it by scheme.
    storage:  start-of-day storage plus dstorage, by lake, if ``storage_start`` was given.
    results:  the TPs solved so far, as one Result (None before the first).
    forecast: with ``sequential(..., forecast=True)``, this TP's price by node if every rebidder
              holds its position; else None.
    """

    period: str
    prices: pd.Series
    dstorage: dict[str, float] = field(default_factory=dict)
    storage: dict[str, float] | None = None
    results: Result | None = None
    forecast: pd.Series | None = None


class Rebidder(Protocol):
    def changes(self, state: State) -> list[Change]: ...


def sequential(cfg: Config, scenario: Scenario, rebidders: list[Rebidder], name: str, base: Result,
               storage_start: dict[str, float] | None = None, timeout: float | None = None,
               forecast: bool = False) -> Result:
    """Solve ``scenario`` TP by TP (runs ``<name>_<TP>``) with ``rebidders`` reacting.

    base: the base run of the same day, for the first TP's prices and for storage.  Without
          ``scenario.periods``, the periods the base solved are solved.
    storage_start: GWh by lake at the start of the day (e.g. ``hydro.read_storage(...).loc[day]``).
    forecast: solve each TP first with the rebidders holding (``<name>_<TP>_fc``); see the module doc.
    """
    periods = scenario.periods or base.periods
    bp = base.prices()
    state = State(periods[0], bp[bp.Period == periods[0]].set_index("Node")["Price"])
    parts: list[Result] = []
    for tp in periods:
        state.period = tp
        held = None
        if forecast:
            held = [c for r in rebidders for c in (r.hold(state) if hasattr(r, "hold") else [])]
            fc = Scenario(scenario.day, [tp], scenario.settings).add(*scenario.changes, *held)
            fr = fc.run(cfg, f"{name}_{tp}_fc", timeout=timeout)
            state.forecast = fr.prices().set_index("Node")["Price"]
        extra = [c for r in rebidders for c in r.changes(state)]
        if held is not None and extra == held:
            parts.append(fr)  # nobody changed course: the forecast solve is the result
        else:
            if held is not None:
                shutil.rmtree(fr.runs[0].root)
            sc = Scenario(scenario.day, [tp], scenario.settings).add(*scenario.changes, *extra)
            parts.append(sc.run(cfg, f"{name}_{tp}", timeout=timeout))
        state.results = Result.combine(parts)
        state.prices = parts[-1].prices().set_index("Node")["Price"]
        for k, v in hydro.storage_change(parts[-1].compare(base)).groupby("lake")["dGWh"].sum().items():
            state.dstorage[k] = state.dstorage.get(k, 0.0) + v
        if storage_start is not None:
            state.storage = {k: v + state.dstorage.get(k, 0.0) for k, v in storage_start.items()}
        log.info("%s %s: mean price %.2f, storage change %s GWh", name, tp, state.prices.mean(),
                 {k: round(v, 3) for k, v in state.dstorage.items()})
    return state.results
