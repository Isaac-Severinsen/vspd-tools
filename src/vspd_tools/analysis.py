"""Reading vSPD's output: which offers set the price, which branches and constraints bind, and
where hydro chains are block dispatched.

vSPD reports binding branches and constraints with their shadow prices, but not which offer set
each price.  :func:`marginal` reconstructs it as the user did by hand: an offer dispatched part way
into one of its tranches, whose node price equals that tranche's price.  Wind and solar limited by
their forecast are partly dispatched too, but not at their offer price, so the price test leaves
them out unless they really set it.  An offer also providing reserve can be marginal with an
energy price above its offer (the reserve's opportunity cost); these are not flagged.

Offers are read from the run's input GDX, so changes made by overrides (OfferChange,
FuelCostOffers, ...) are not seen: use these on base runs, or runs with GDX-route changes only.
"""
from __future__ import annotations

import pandas as pd

from . import hydro
from .scenario import Result

TOL = 0.01


def _tranches(inp) -> pd.DataFrame:
    """ca, dt, o, blk, mw, price, bottom and top (cumulative MW) of every offer tranche with MW."""
    e = inp.energy_offers.pivot_table(index=["ca", "dt", "o", "blk"], columns="cmp", values="value").reset_index()
    e = e[e.limitMW > 0].assign(k=lambda d: d.blk.str[1:].astype(int)).sort_values(["ca", "dt", "o", "k"])
    e["top"] = e.groupby(["ca", "dt", "o"])["limitMW"].cumsum()
    return e.assign(bottom=e.top - e.limitMW).rename(columns={"limitMW": "mw"}).drop(columns="k")


def _offers(res: Result) -> pd.DataFrame:
    o = res._with_cases(res.report("OfferResults_TP"))
    return o.rename(columns={"CaseID": "ca", "DateTime": "dt", "Offer": "o"})


def marginal(res: Result, tol_mw: float = TOL, tol_price: float = TOL) -> pd.DataFrame:
    """Per case, every offer dispatched strictly inside one of its tranches: Generation (MW), the
    tranche and its price, the node price, whether the offer is intermittent (isIG), and
    ``sets_price``: node price within ``tol_price`` of the tranche price.  Weight by ``secs``
    to summarise over a TP or day."""
    inp = res.inputs
    o = _offers(res)
    t = _tranches(inp).merge(o[["ca", "dt", "o", "Generation (MW)"]], on=["ca", "dt", "o"])
    g = t["Generation (MW)"]
    t = t[(g > t.bottom + tol_mw) & (g < t.top - tol_mw)]
    node = inp.records("i_dateTimeOfferNode", ["ca", "dt", "o", "n"])
    price = res.nodes().rename(columns={"CaseID": "ca", "DateTime": "dt", "Node": "n", "Price ($/MWh)": "Price"})
    t = t.merge(node, on=["ca", "dt", "o"]).merge(price[["ca", "dt", "n", "Price"]], on=["ca", "dt", "n"])
    p = inp.offer_parameters
    ig = set(p[(p.par == "isIG") & (p.value > 0)].o)
    t = t.merge(o[["ca", "dt", "o", "Period", "Trader", "mode", "secs"]], on=["ca", "dt", "o"])
    t = t.assign(intermittent=t.o.isin(ig), sets_price=(t.Price - t.price).abs() <= tol_price)
    t = t.rename(columns={"ca": "CaseID", "dt": "DateTime", "o": "Offer", "blk": "tranche", "price": "Offer price"})
    return t[["CaseID", "DateTime", "Period", "mode", "secs", "Offer", "Trader", "Generation (MW)", "tranche",
              "Offer price", "Price", "intermittent", "sets_price"]].reset_index(drop=True)


def binding(res: Result, tol: float = 1e-6) -> pd.DataFrame:
    """Per case, branches and constraints with a non-zero shadow price: kind ('branch', 'branch
    constraint', 'market node constraint'), name, MW (flow or LHS), limit (MW), and Price
    ($/MWh: what one more MW of limit is worth for an hour)."""
    keys = ["CaseID", "DateTime", "Period"]
    b = res.report("BranchResults_TP")
    b = b.assign(kind="branch", name=b.Branch, MW=b["Flow (MW) (From->To)"], limit=b["Capacity (MW)"],
                 price=b["BranchPrice ($/MWh)"])
    parts = [b]
    for kind, rep, col in (("branch constraint", "BrConstraintResults_TP", "BranchConstraint"),
                           ("market node constraint", "MNodeConstraintResults_TP", "MNodeConstraint")):
        c = res.report(rep)
        parts.append(c.assign(kind=kind, name=c[col], MW=c["LHS (MW)"], limit=c["RHS (MW)"], price=c["Price ($/MWh)"]))
    d = pd.concat([x[[*keys, "kind", "name", "MW", "limit", "price"]] for x in parts], ignore_index=True)
    d = d[d.price.abs() > tol].rename(columns={"limit": "limit (MW)", "price": "Price ($/MWh)"})
    return res._with_cases(d).reset_index(drop=True)


def block_dispatch(res: Result, min_mw: float = 10.0) -> pd.DataFrame:
    """Per hydro block (scheme and trader, e.g. Waikato MRPL) and RTD interval: what vSPD
    dispatched against what the stations then generated (initialMW of the next interval, the
    telemetered output).  Under block dispatch the owner may meet the block's total from any of
    its stations, so stations miss their own dispatch while the block meets its total:

    gross: sum over stations of |actual - dispatched|;  net: actual - dispatched for the block;
    reallocated: (gross - |net|) / 2, MW moved between stations;  partial: stations dispatched
    part way (0 < MW < offered);  block_dispatch: reallocated >= ``min_mw``.

    Use on a base run (vSPD on the unedited GDX reproduces SPD's dispatch).  Intervals solved
    twice keep the case that priced the interval.
    """
    inp = res.inputs
    c = inp.cases[inp.cases["mode"] == "RTD"].sort_values("secs").drop_duplicates("dt", keep="last")
    c = c.assign(t=pd.to_datetime(c.dt, format="%d-%b-%Y %H:%M"))
    o = _offers(res).merge(c[["ca", "t"]], on="ca")
    p = inp.offer_parameters
    init = p[p.par == "initialMW"].merge(c[["ca", "dt", "t"]], on=["ca", "dt"])
    init = init.assign(t=init.t - pd.Timedelta(minutes=5)).rename(columns={"value": "actual"})[["t", "o", "actual"]]
    offered = _tranches(inp).groupby(["ca", "o"])["mw"].sum().rename("offered").reset_index()
    d = o.merge(init, on=["t", "o"]).merge(offered, on=["ca", "o"], how="left")
    d["lake"] = hydro.lake_of(d.o)
    d = d.dropna(subset=["lake"]).rename(columns={"Generation (MW)": "dispatched"})
    gen = d.dispatched
    d = d.assign(scheme=d.lake.map(hydro.LAKES), dev=d.actual - gen,
                 partial=(gen > TOL) & (gen < d.offered.fillna(0) - TOL))
    g = d.groupby(["scheme", "Trader", "t", "Period"]).agg(
        stations=("o", "size"), partial=("partial", "sum"), dispatched=("dispatched", "sum"),
        actual=("actual", "sum"), gross=("dev", lambda s: s.abs().sum()), net=("dev", "sum")).reset_index()
    g["reallocated"] = (g.gross - g.net.abs()) / 2
    g["block_dispatch"] = (g.stations > 1) & (g.reallocated >= min_mw)
    return g.rename(columns={"t": "Interval"})
