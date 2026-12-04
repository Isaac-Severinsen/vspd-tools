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
from .scenario import Result, Scenario

log = logging.getLogger(__name__)
HOURS_PER_TP = 0.5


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
    """Per TP and site: dr_mw relative to base (cleared bid, seconds-weighted, minus curtail_mw)."""
    b = res.report("BidResults_TP").merge(
        res.inputs.cases.rename(columns={"ca": "CaseID", "dt": "DateTime", "tp": "Period"}),
        on=["CaseID", "DateTime", "Period"])
    rows = []
    for s, pn in zip(sites, pnode_names(sites)):
        x = b[b.Bid == pn]
        mw = (x["Cleared Bid (MW)"] * x.secs).groupby(x.Period).sum() / x.secs.groupby(x.Period).sum()
        rows.append(pd.DataFrame({"Period": mw.index, "site": s.site, "dr_mw": mw.values - s.curtail_mw}))
    return pd.concat(rows, ignore_index=True)


def off_market(cfg: Config, day: str | date, sites: list[DRSite], name: str, periods: list[str],
               first_prices: pd.DataFrame, timeout: float | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Solve TP by TP with sites reacting to the previous TP's simulated price at their node.

    first_prices: Period, Node, Price used for the first TP's decision (e.g. base prices).
    Returns (tp_nodes of every TP, decisions: Period, site, last_price, dr_mw).
    """
    prev = first_prices[first_prices.Period == periods[0]].set_index("Node")["Price"]
    frames, decisions = [], []
    for tp in periods:
        sc = Scenario(day, [tp])
        for s in sites:
            last = float(prev[s.node])
            mw = s.mw if last < s.strike else -s.curtail_mw
            decisions.append({"Period": tp, "site": s.site, "last_price": last, "dr_mw": mw})
            if mw:
                sc.add(DemandChange(s.node, mw, period=tp))
        r = sc.run(cfg, f"{name}_{tp}", timeout=timeout)
        tpn = r.tp_nodes()
        frames.append(tpn)
        prev = tpn.set_index("Node")["Price"]
        log.info("off-market %s: %d sites on, mean price %.2f", tp,
                 sum(d["dr_mw"] > 0 for d in decisions[-len(sites):]), tpn.Price.mean())
    return pd.concat(frames, ignore_index=True), pd.DataFrame(decisions)


def compare(base_tp: pd.DataFrame, scenarios: dict[str, tuple[pd.DataFrame, pd.DataFrame]],
            sites: list[DRSite]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Who gains?  ``scenarios`` maps a label to (tp_nodes, dispatch with Period, site, dr_mw).

    * everyone else: the base day's load at every node, paid at the scenario's TP prices
      (same consumption, different price), in $;
    * DR sites: saving vs their base position = dr_mw x (strike - price at node) x 0.5 h
      (+ when switching on below the strike or curtailing above it, - otherwise).

    Returns (per TP table, totals table).
    """
    site = pd.DataFrame([{"site": s.site, "Node": s.node, "strike": s.strike} for s in sites])
    base_load = base_tp[["Period", "Node", "Load (MW)"]].rename(columns={"Load (MW)": "base_load"})
    per_tp = []
    for label, (tpn, disp) in {"base": (base_tp, None), **scenarios}.items():
        p = tpn[["Period", "Node", "Price"]]
        others = base_load.merge(p, on=["Period", "Node"])
        o = (others.base_load * others.Price * HOURS_PER_TP).groupby(others.Period).sum().rename("others_cost")
        e = (others.base_load * HOURS_PER_TP).groupby(others.Period).sum()
        t = pd.DataFrame({"others_cost": o, "avg_price": o / e}).reset_index()
        if disp is not None:
            d = disp.merge(site, on="site").merge(p, on=["Period", "Node"])
            d["saving"] = d.dr_mw * (d.strike - d.Price) * HOURS_PER_TP
            g = d.groupby("Period").agg(dr_mw=("dr_mw", "sum"), dr_saving=("saving", "sum")).reset_index()
            t = t.merge(g, on="Period", how="left")
        per_tp.append(t.assign(scenario=label))
    per_tp = pd.concat(per_tp, ignore_index=True).fillna({"dr_mw": 0.0, "dr_saving": 0.0})
    per_tp["tp"] = per_tp.Period.str[2:].astype(int)
    per_tp = per_tp.sort_values(["scenario", "tp"]).drop(columns="tp")
    tot = per_tp.groupby("scenario").agg(others_cost=("others_cost", "sum"), dr_saving=("dr_saving", "sum"),
                                         dr_mwh=("dr_mw", lambda x: (x * HOURS_PER_TP).sum()),
                                         max_price=("avg_price", "max"))
    tot["others_cost_vs_base"] = tot.others_cost - tot.loc["base", "others_cost"]
    return per_tp, tot
