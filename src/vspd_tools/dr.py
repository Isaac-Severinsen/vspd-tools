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

* **New plants** (``added_mw``): a plant that did not exist on the historical day.  Its
  reference case (:func:`reference_scenario`) adds ``added_mw`` of flat load: the plant
  electrified but inflexible.  Compare flexible cases against that reference, not the base day.
  A plant with ``min_off`` > 1 only curtails for at least that many TPs at a time (restarting
  costs more than a short curtailment saves).  Out of market, :func:`forecast_dr` plans that
  from its forecast; in market it bids only in the TPs its forecast plans to curtail
  (``bidding_scenario(..., plan=...)``), and runs flat elsewhere.

* **Already out of market in the base (status quo):** the historical load includes the sites,
  run from their own forecast (:mod:`vspd_tools.forecast`).  :func:`forecast_schedule` simulates
  that, :func:`cap_to_load` and :func:`removal_changes` take it out of node demand; adding the
  bids to that gives the same sites in the market.

:func:`compare` prices the outcomes for the DR sites and for everyone else.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pandas as pd

from . import rebid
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
    added_mw: float = 0.0  # flat load the plant adds to the historical day (0: already in it)
    min_off: int = 1  # shortest curtailment, TPs


def read_sites(path: str | Path) -> list[DRSite]:
    """Sites from a CSV with columns site, node, mw, curtail_mw, strike[, fuel, added_mw, min_off]
    ('#' = comment)."""
    df = pd.read_csv(path, comment="#")
    return [DRSite(r.site, r.node, float(r.mw), float(r.strike), float(r.curtail_mw), str(getattr(r, "fuel", "")),
                   float(getattr(r, "added_mw", 0.0)), int(getattr(r, "min_off", 1)))
            for r in df.itertuples(index=False)]


def pnode_names(sites: list[DRSite]) -> list[str]:
    """'<node> DR<k>', k counting sites at the same node."""
    seen: dict[str, int] = {}
    out = []
    for s in sites:
        seen[s.node] = seen.get(s.node, 0) + 1
        out.append(f"{s.node} DR{seen[s.node]}")
    return out


def reference_scenario(day: str | date, sites: list[DRSite], periods: list[str] | None = None) -> Scenario:
    """The sites' new plants running flat (``added_mw``) and never flexing: the case to compare
    flexible ones with.  Equals the base day if no site has ``added_mw``."""
    return Scenario(day, periods).add(*(DemandChange(s.node, s.added_mw) for s in sites if s.added_mw))


def bidding_scenario(day: str | date, sites: list[DRSite], periods: list[str] | None = None,
                     plan: pd.DataFrame | None = None) -> Scenario:
    """Each site bids mw + curtail_mw at its strike on its own pnode, with a fixed
    added_mw - curtail_mw at its node.  A site with ``min_off`` > 1 bids only in the TPs where
    ``plan`` (:func:`forecast_dr`: Period, site, dr_mw) curtails it, and runs at added_mw elsewhere."""
    sc = Scenario(day, periods)
    for s, pn in zip(sites, pnode_names(sites)):
        if s.min_off > 1:
            if plan is None:
                raise ValueError(f"{s.site} has min_off {s.min_off}: give the plan from forecast_dr")
            p = plan[plan.site == s.site]
            bid = list(p.Period[p.dr_mw < 0])
            sc.add(*(DemandChange(s.node, s.added_mw - s.curtail_mw * (tp in bid), period=tp) for tp in p.Period
                     if s.added_mw - s.curtail_mw * (tp in bid)))
            if bid:
                sc.add(DispatchableDemand(s.node, [(s.mw + s.curtail_mw, s.strike)], name=pn, periods=bid))
            continue
        if s.added_mw != s.curtail_mw:
            sc.add(DemandChange(s.node, s.added_mw - s.curtail_mw))
        sc.add(DispatchableDemand(s.node, [(s.mw + s.curtail_mw, s.strike)], name=pn))
    return sc


def bidding_dispatch(res: Result, sites: list[DRSite], plan: pd.DataFrame | None = None) -> pd.DataFrame:
    """Per TP and site: dr_mw relative to the reference (cleared bid minus curtail_mw; 0 in TPs
    where a site with ``min_off`` > 1 did not bid, per ``plan``)."""
    b = res.tp_bids()
    out = []
    for s, pn in zip(sites, pnode_names(sites)):
        d = pd.DataFrame({"Period": res.periods}).merge(b[b.Bid == pn], on="Period", how="left")
        cleared = d["Cleared Bid (MW)"]
        if s.min_off > 1:
            p = plan[plan.site == s.site]
            bid = d.Period.isin(p.Period[p.dr_mw < 0])
            cleared = cleared.where(bid, s.curtail_mw)
        out.append(pd.DataFrame({"Period": d.Period, "site": s.site, "dr_mw": cleared.fillna(0.0) - s.curtail_mw}))
    return pd.concat(out, ignore_index=True)


def forecast_schedule(sites: list[DRSite], forecast: pd.DataFrame) -> pd.DataFrame:
    """Out-of-market schedule: each site runs at ``mw`` in TPs where its node's Forecast is below
    its strike, else 0 (no ramps).  forecast: Period, Node, Forecast (``forecast.blend``).
    Returns Period, site, Node, mw.  Raises if a site's node has no forecast for some TP."""
    f = forecast[["Period", "Node", "Forecast"]]
    s = pd.DataFrame([{"site": x.site, "Node": x.node, "strike": x.strike, "full": x.mw} for x in sites])
    d = s.merge(f, on="Node", how="left")
    if d.Forecast.isna().any():
        miss = d[d.Forecast.isna()]
        raise ValueError(f"no forecast for {miss.Node.nunique()} node(s) in TPs {sorted(set(miss.Period.dropna()))}"
                         f" ({sorted(set(miss.Node))})")
    d["mw"] = d.full.where(d.Forecast < d.strike, 0.0)
    return d[["Period", "site", "Node", "mw"]].reset_index(drop=True)


def short_runs_off(down: pd.Series, n: int) -> pd.Series:
    """``down`` (bool, in TP order) with runs of True shorter than ``n`` set False.  A run cut
    by the start or end of the day counts only its TPs within the day."""
    run = (down != down.shift()).cumsum()
    return down & (down.groupby(run).transform("size") >= n)


def forecast_dr(sites: list[DRSite], forecast: pd.DataFrame) -> pd.DataFrame:
    """Out-of-market plan, per TP and site: dr_mw = +mw where the forecast at the site's node
    is below its strike, -curtail_mw otherwise, and 0 within curtailments shorter than
    ``min_off`` TPs (not worth it).  forecast: Period, Node, Forecast (``forecast.blend``).
    Returns Period, site, Node, dr_mw (relative to the reference: the plant at added_mw)."""
    f = forecast[["Period", "Node", "Forecast"]]
    out = []
    for s in sites:
        d = f[f.Node == s.node].assign(n=lambda x: x.Period.str[2:].astype(int)).sort_values("n")
        if d.empty or d.Forecast.isna().any():
            raise ValueError(f"{s.site}: no forecast at {s.node} for some TP")
        cheap = d.Forecast < s.strike
        down = short_runs_off(~cheap, s.min_off) & (s.curtail_mw > 0)
        dr_mw = cheap * s.mw - down * s.curtail_mw
        out.append(pd.DataFrame({"Period": d.Period, "site": s.site, "Node": s.node, "dr_mw": dr_mw.astype(float)}))
    return pd.concat(out, ignore_index=True)


def plan_changes(sites: list[DRSite], plan: pd.DataFrame) -> list[DemandChange]:
    """A plan (Period, site, dr_mw) as fixed load: added_mw + dr_mw per site and TP, summed by node."""
    s = pd.DataFrame([{"site": x.site, "Node": x.node, "added": x.added_mw} for x in sites])
    d = plan[["Period", "site", "dr_mw"]].merge(s, on="site")
    g = (d.added + d.dr_mw).groupby([d.Node, d.Period], sort=False).sum()
    return [DemandChange(n, mw, period=tp) for (n, tp), mw in g.items() if mw]


def node_min_load(inp) -> pd.DataFrame:
    """Per Period and Node: the smallest fixed demand of the TP's RTD intervals (Inputs ``inp``)."""
    p = inp.node_parameters
    c = inp.cases[inp.cases["mode"] == "RTD"][["ca", "dt", "tp"]]
    d = p[p.par == "demand"].merge(c, on=["ca", "dt"])
    return d.groupby(["tp", "n"], as_index=False).value.min().rename(columns={"tp": "Period", "n": "Node", "value": "min_mw"})


def cap_to_load(schedule: pd.DataFrame, min_load: pd.DataFrame) -> pd.DataFrame:
    """Scale each node's scheduled MW down where it exceeds the node's load (``node_min_load``),
    so removing it never leaves negative load; each cut is logged.  Adds column ``capped`` (MW cut)."""
    s = schedule.merge(min_load, on=["Period", "Node"], how="left")
    s["min_mw"] = s.min_mw.astype(float).fillna(0.0)
    total = s.groupby(["Period", "Node"]).mw.transform("sum")
    factor = (s.min_mw.clip(lower=0) / total).where(total > s.min_mw, 1.0).fillna(1.0)
    s["capped"] = s.mw * (1 - factor)
    s["mw"] = s.mw - s.capped
    for r in s[s.capped > 0].itertuples():
        log.warning("%s %s: %.1f MW scheduled but the node's load is %.1f MW; removing %.1f MW",
                    r.Period, r.site, r.mw + r.capped, r.min_mw, r.mw)
    return s.drop(columns="min_mw")


def removal_changes(schedule: pd.DataFrame) -> list[DemandChange]:
    """Take a schedule's load out of node demand, per node and TP: the base day without the sites."""
    g = schedule.groupby(["Node", "Period"], sort=False).mw.sum()
    return [DemandChange(n, -mw, period=tp) for (n, tp), mw in g.items() if mw > 0]


@dataclass
class ReactToLastPrice:
    """Rebidder (see :mod:`vspd_tools.rebid`): each site is on (+mw) if the last price at its node
    was below its strike, otherwise curtailed (-curtail_mw).  ``decisions`` logs every choice."""

    sites: list[DRSite]
    decisions: list[dict] = field(default_factory=list)

    def changes(self, state) -> list[DemandChange]:
        out = []
        for s in self.sites:
            last = float(state.prices[s.node])
            mw = s.mw if last < s.strike else -s.curtail_mw
            self.decisions.append({"Period": state.period, "site": s.site, "last_price": last, "dr_mw": mw})
            if mw:
                out.append(DemandChange(s.node, mw, period=state.period))
        return out


def off_market(cfg: Config, day: str | date, sites: list[DRSite], name: str, base: Result,
               periods: list[str] | None = None, timeout: float | None = None) -> tuple[Result, pd.DataFrame]:
    """Solve TP by TP with sites reacting to the previous TP's simulated price at their node
    (the first TP reacts to the base price).  Returns (result, decisions: Period, site, last_price, dr_mw)."""
    r = ReactToLastPrice(sites)
    res = rebid.sequential(cfg, Scenario(day, periods), [r], name, base, timeout=timeout)
    return res, pd.DataFrame(r.decisions)


def compare(base: Result, scenarios: dict[str, tuple[Result, pd.DataFrame]],
            sites: list[DRSite]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Who gains?  ``scenarios`` maps a label to (result, dispatch with Period, site, dr_mw).
    ``base`` is the base day, or :func:`reference_scenario` for sites with ``added_mw``.

    * everyone else: the base's load paid at the scenario's prices (``Comparison.load_cost``),
      less the sites' added_mw (theirs, not everyone else's);
    * DR sites: saving vs their base position = dr_mw x (strike - price at node) x 0.5 h
      (+ when switching on below the strike or curtailing above it, - otherwise);
    * sites_cost: what the sites pay, (added_mw + dr_mw) x price - dr_mw x strike, x 0.5 h (the
      strike is the cost of the fuel, or the value of the production, that dr_mw replaces).

    Returns (per TP table, totals table); 'base' rows are the base.
    """
    site = pd.DataFrame([{"site": s.site, "Node": s.node, "strike": s.strike, "added": s.added_mw} for s in sites])

    def table(res: Result, disp: pd.DataFrame | None) -> pd.DataFrame:
        cols = {"cost": "others_cost", "avg_price": "avg_price"}
        t = res.compare(base).load_cost()[["Period", *cols]].rename(columns=cols)
        if disp is None:
            disp = pd.DataFrame({"Period": t.Period}).merge(site[["site"]], how="cross").assign(dr_mw=0.0)
        d = disp[["Period", "site", "dr_mw"]].merge(site, on="site").merge(res.prices(), on=["Period", "Node"])
        d["saving"] = d.dr_mw * (d.strike - d.Price) * HOURS_PER_TP
        d["added_cost"] = d.added * d.Price * HOURS_PER_TP
        d["sites_cost"] = d.added_cost + d.dr_mw * (d.Price - d.strike) * HOURS_PER_TP
        g = d.groupby("Period").agg(dr_mw=("dr_mw", "sum"), dr_saving=("saving", "sum"),
                                    added_cost=("added_cost", "sum"), sites_cost=("sites_cost", "sum"))
        t = t.merge(g.reset_index(), on="Period", how="left").fillna(0.0)
        return t.assign(others_cost=t.others_cost - t.added_cost).drop(columns="added_cost")

    per_tp = [table(base, None).assign(scenario="base")]
    per_tp += [table(res, disp).assign(scenario=label) for label, (res, disp) in scenarios.items()]
    per_tp = pd.concat(per_tp, ignore_index=True)
    per_tp = per_tp.sort_values(["scenario", "Period"], key=_sort_key, ignore_index=True)
    tot = per_tp.groupby("scenario").agg(others_cost=("others_cost", "sum"), dr_saving=("dr_saving", "sum"),
                                         sites_cost=("sites_cost", "sum"),
                                         dr_mwh=("dr_mw", lambda x: (x * HOURS_PER_TP).sum()),
                                         max_price=("avg_price", "max"))
    for c in ("others_cost", "sites_cost"):
        tot[f"{c}_vs_base"] = tot[c] - tot.loc["base", c]
    return per_tp, tot


def _sort_key(col: pd.Series) -> pd.Series:
    return col.str[2:].astype(int) if col.name == "Period" else col
