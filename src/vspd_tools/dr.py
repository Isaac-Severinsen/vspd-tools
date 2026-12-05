"""Industrial demand response in the market (bidding) or outside it (reacting to last TP's price).

A site switches ``mw`` of extra electric load on when electricity is cheaper than its
``strike`` price (its alternative fuel, e.g. coal at $45/MWh), and may give up ``curtail_mw``
when electricity is dearer (Tiwai).  Relative to the base day its load is therefore
+mw when price < strike and -curtail_mw otherwise.

* **Bidding (in the market):** one solve.  Each site is a :class:`DispatchableDemand` bidding
  mw + curtail_mw at its strike on its own pnode, plus a fixed -curtail_mw at its node, so vSPD
  dispatches it against the price it sets itself.
* **Off-market (reacting):** solved TP by TP.  In each TP a site is on if the price at its node
  in the previous TP of this same simulation was below its strike (TP1 uses the base TP1
  price).  Many sites reacting to the same past price can raise the price they reacted to.

:func:`compare` prices the outcomes for the DR sites and for everyone else.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

from .changes import DemandChange, DispatchableDemand
from .config import Config
from .scenario import HOURS_PER_TP, Result, Scenario

log = logging.getLogger(__name__)


@dataclass
class DRSite:
    site: str
    node: str
    mw: float
    strike: float
    curtail_mw: float = 0.0
    fuel: str = ""


def read_sites(path: str | Path) -> list[DRSite]:
    """Sites from a CSV with columns site, node, mw, curtail_mw, strike[, fuel] ('#' = comment)."""
    df = pd.read_csv(path, comment="#")
    return [DRSite(r.site, r.node, float(r.mw), float(r.strike), float(r.curtail_mw), str(getattr(r, "fuel", "")))
            for r in df.itertuples(index=False)]


def pnode_names(sites: list[DRSite]) -> list[str]:
    """'<node> DR<k>', k counting sites at the same node."""
    seen: dict[str, int] = {}
    out = []
    for s in sites:
        seen[s.node] = seen.get(s.node, 0) + 1
        out.append(f"{s.node} DR{seen[s.node]}")
    return out


def bidding_scenario(day: str | date, sites: list[DRSite], periods: list[str] | None = None) -> Scenario:
    sc = Scenario(day, periods)
    for s, pn in zip(sites, pnode_names(sites)):
        if s.curtail_mw:
            sc.add(DemandChange(s.node, -s.curtail_mw))
        sc.add(DispatchableDemand(s.node, [(s.mw + s.curtail_mw, s.strike)], name=pn))
    return sc


def bidding_dispatch(res: Result, sites: list[DRSite]) -> pd.DataFrame:
    """Per TP and site: dr_mw relative to base (cleared bid minus curtail_mw)."""
    b = res.tp_bids().set_index("Bid")
    return pd.concat([b.loc[[pn], ["Period"]].assign(site=s.site, dr_mw=b.loc[[pn], "Cleared Bid (MW)"] - s.curtail_mw)
                      for s, pn in zip(sites, pnode_names(sites))], ignore_index=True)


def off_market(cfg: Config, day: str | date, sites: list[DRSite], name: str, periods: list[str],
               first_prices: pd.DataFrame, timeout: float | None = None) -> tuple[Result, pd.DataFrame]:
    """Solve TP by TP with sites reacting to the previous TP's simulated price at their node.

    first_prices: Period, Node, Price used for the first TP's decision (e.g. base prices).
    Returns (the TP runs as one Result, decisions: Period, site, last_price, dr_mw).
    """
    prev = first_prices[first_prices.Period == periods[0]].set_index("Node")["Price"]
    parts, decisions = [], []
    for tp in periods:
        sc = Scenario(day, [tp])
        for s in sites:
            last = float(prev[s.node])
            mw = s.mw if last < s.strike else -s.curtail_mw
            decisions.append({"Period": tp, "site": s.site, "last_price": last, "dr_mw": mw})
            if mw:
                sc.add(DemandChange(s.node, mw, period=tp))
        parts.append(sc.run(cfg, f"{name}_{tp}", timeout=timeout))
        prev = parts[-1].prices().set_index("Node")["Price"]
        log.info("off-market %s: %d sites on, mean price %.2f", tp,
                 sum(d["dr_mw"] > 0 for d in decisions[-len(sites):]), prev.mean())
    return Result.combine(parts), pd.DataFrame(decisions)


def compare(base: Result, scenarios: dict[str, tuple[Result, pd.DataFrame]],
            sites: list[DRSite]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Who gains?  ``scenarios`` maps a label to (result, dispatch with Period, site, dr_mw).

    * everyone else: the base day's load paid at the scenario's prices (``Comparison.load_cost``);
    * DR sites: saving vs their base position = dr_mw x (strike - price at node) x 0.5 h
      (+ when switching on below the strike or curtailing above it, - otherwise).

    Returns (per TP table, totals table); 'base' rows are the base day.
    """
    site = pd.DataFrame([{"site": s.site, "Node": s.node, "strike": s.strike} for s in sites])
    cols = {"cost": "others_cost", "avg_price": "avg_price"}
    lc = base.compare(base).load_cost()
    per_tp = [lc[["Period", *cols]].rename(columns=cols).assign(scenario="base")]
    for label, (res, disp) in scenarios.items():
        t = res.compare(base).load_cost()[["Period", *cols]].rename(columns=cols)
        d = disp.merge(site, on="site").merge(res.prices(), on=["Period", "Node"])
        d["saving"] = d.dr_mw * (d.strike - d.Price) * HOURS_PER_TP
        g = d.groupby("Period").agg(dr_mw=("dr_mw", "sum"), dr_saving=("saving", "sum")).reset_index()
        per_tp.append(t.merge(g, on="Period", how="left").assign(scenario=label))
    per_tp = pd.concat(per_tp, ignore_index=True).fillna({"dr_mw": 0.0, "dr_saving": 0.0})
    per_tp = per_tp.sort_values(["scenario", "Period"], key=_sort_key, ignore_index=True)
    tot = per_tp.groupby("scenario").agg(others_cost=("others_cost", "sum"), dr_saving=("dr_saving", "sum"),
                                         dr_mwh=("dr_mw", lambda x: (x * HOURS_PER_TP).sum()),
                                         max_price=("avg_price", "max"))
    tot["others_cost_vs_base"] = tot.others_cost - tot.loc["base", "others_cost"]
    return per_tp, tot


def _sort_key(col: pd.Series) -> pd.Series:
    return col.str[2:].astype(int) if col.name == "Period" else col
