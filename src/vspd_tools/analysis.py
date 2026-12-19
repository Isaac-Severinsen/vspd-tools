"""Reading vSPD's output: which offers set the price, which branches and constraints bind, and
where hydro chains are block dispatched.

vSPD reports binding branches and constraints with their shadow prices, but not which offer set
each price.  :func:`marginal` reconstructs it the way one would by hand: an offer dispatched part way
into one of its tranches, whose node price equals that tranche's price.  Wind and solar limited by
their forecast are partly dispatched too, but not at their offer price, so the price test leaves
them out unless they really set it.  An offer tied to reserve prices off its offer by up to the
island's FIR + SIR price: a risk setter needs one more MW of each reserve per MW it generates, so
its node price is offer + FIR price + SIR price; a unit carrying reserve shares its capacity (or,
for partly loaded spinning reserve, its output) with the reserve.  These count as price setters.

Offers are read from the run's input GDX, so changes made by overrides (OfferChange,
FuelCostOffers, ...) are not seen: use these on base runs, or runs with GDX-route changes only.
"""
from __future__ import annotations

import pandas as pd

from . import hydro
from .scenario import Result, tp_average

TOL = 0.01


def _tranches(inp, bids: bool = False) -> pd.DataFrame:
    """ca, dt, o, blk, mw, price, bottom and top (cumulative MW) of every offer (or bid) tranche
    with MW; a bid's name is in column ``o`` too."""
    e = inp.energy_bids.rename(columns={"bd": "o"}) if bids else inp.energy_offers
    e = e.pivot_table(index=["ca", "dt", "o", "blk"], columns="cmp", values="value").reset_index()
    e = e[e.limitMW > 0].assign(k=lambda d: d.blk.str[1:].astype(int)).sort_values(["ca", "dt", "o", "k"])
    e["top"] = e.groupby(["ca", "dt", "o"])["limitMW"].cumsum()
    return e.assign(bottom=e.top - e.limitMW).rename(columns={"limitMW": "mw"}).drop(columns="k")


def _inside(t: pd.DataFrame, mw: pd.Series, tol: float) -> pd.DataFrame:
    """Rows of tranche table ``t`` that the cleared ``mw`` falls strictly inside."""
    return t[(mw > t.bottom + tol) & (mw < t.top - tol)]


def _offers(res: Result) -> pd.DataFrame:
    o = res._with_cases(res.report("OfferResults_TP"))
    return o.rename(columns={"CaseID": "ca", "DateTime": "dt", "Offer": "o"})


def _island(inp, node: pd.DataFrame) -> pd.DataFrame:
    """ca, o, isl: the island of every offer or bid (``node``: ca, dt, o, n) in every case."""
    on = node
    nb = inp.records("i_dateTimeNodeBus", ["ca", "dt", "n", "b"])
    bi = inp.records("i_dateTimeBusIsland", ["ca", "dt", "b", "isl"])
    return on.merge(nb, on=["ca", "dt", "n"]).merge(bi, on=["ca", "dt", "b"]).drop_duplicates(["ca", "o"])[["ca", "o", "isl"]]


def marginal(res: Result, tol_mw: float = TOL, tol_price: float = TOL) -> pd.DataFrame:
    """Per case, every offer or demand bid (``kind``) cleared strictly inside one of its tranches:
    MW, the tranche and its price, the node price, whether an offer is intermittent (isIG),
    whether it sets the island's reserve risk or carries reserve, and the island's FIR + SIR price.

    sets_price: 'offer' (or 'bid') where the node price is within ``tol_price`` of the tranche
    price; 'offer + reserve' for the island's risk setter at offer + FIR + SIR price, or, where the
    island has no exact setter in the case, a unit carrying reserve within FIR + SIR price of it;
    else None.  Cases with no setter are priced by constraints (see :func:`binding`), e.g. on spill
    days with prices near $0.  Weight by ``secs`` to summarise over a TP or day."""
    inp = res.inputs
    o = _offers(res)
    t = _tranches(inp).merge(o[["ca", "dt", "o", "Generation (MW)", "FIR (MW)", "SIR (MW)"]], on=["ca", "dt", "o"])
    t = _inside(t, t["Generation (MW)"], tol_mw).rename(columns={"Generation (MW)": "MW"})
    b = res.report("BidResults_TP").rename(columns={"CaseID": "ca", "DateTime": "dt", "Bid": "o", "Cleared Bid (MW)": "MW"})
    bt = _tranches(inp, bids=True).merge(b[["ca", "dt", "o", "MW", "Period", "Trader"]], on=["ca", "dt", "o"])
    bt = _inside(bt, bt.MW, tol_mw).merge(inp.cases.rename(columns={"tp": "Period"})[["ca", "dt", "mode", "secs"]], on=["ca", "dt"])
    node = pd.concat([inp.records("i_dateTimeOfferNode", ["ca", "dt", "o", "n"]),
                      inp.bid_nodes.rename(columns={"bd": "o"})[["ca", "dt", "o", "n"]]])
    price = res.nodes().rename(columns={"CaseID": "ca", "DateTime": "dt", "Node": "n", "Price ($/MWh)": "Price"})
    t = t.merge(o[["ca", "dt", "o", "Period", "Trader", "mode", "secs"]], on=["ca", "dt", "o"])
    t = pd.concat([t.assign(kind="offer"), bt.assign(kind="bid", **{"FIR (MW)": 0.0, "SIR (MW)": 0.0})], ignore_index=True)
    t = t.merge(node, on=["ca", "dt", "o"]).merge(price[["ca", "dt", "n", "Price"]], on=["ca", "dt", "n"])
    rp = res.report("ReserveResults_TP").rename(columns={"CaseID": "ca", "Island": "isl"})
    rp = rp.assign(reserve_price=rp["FIR Price ($/MW)"] + rp["SIR Price ($/MW)"])[["ca", "isl", "reserve_price"]]
    t = t.merge(_island(inp, node), on=["ca", "o"], how="left").merge(rp, on=["ca", "isl"], how="left")
    # vSPD 3.1.0 writes no RiskResults_TP: there, only units carrying reserve are found
    risk = pd.DataFrame(columns=["CaseID", "RiskSetter"]) if inp.pre_rtp else res.report("RiskResults_TP")
    setters = set(zip(risk.CaseID, risk.RiskSetter))
    p = inp.offer_parameters
    ig = set(p[(p.par == "isIG") & (p.value > 0)].o)
    t["intermittent"] = t.o.isin(ig)
    t["risk_setter"] = [k in setters for k in zip(t.ca, t.o)]
    t["reserve_mw"] = t["FIR (MW)"] + t["SIR (MW)"]
    gap, rp = t.Price - t.price, t.reserve_price.fillna(0)
    exact = gap.abs() <= tol_price
    # risk setter: price = offer + FIR price + SIR price; a unit carrying reserve: within that,
    # counted only where its island has no exact setter in the case (else, near $0 energy, the
    # reserve price band would admit nearly every unit)
    risk = t.risk_setter & ((gap - rp).abs() <= tol_price)
    carry = (t.reserve_mw > tol_mw) & (gap.abs() <= rp + tol_price)
    has_exact = exact.groupby([t.ca, t.isl]).transform("any")
    t["sets_price"] = None
    t.loc[risk | (carry & ~has_exact), "sets_price"] = "offer + reserve"
    t.loc[exact, "sets_price"] = t.kind[exact]
    t = t.rename(columns={"ca": "CaseID", "dt": "DateTime", "o": "Name", "blk": "tranche", "price": "Tranche price",
                          "isl": "Island", "reserve_price": "FIR + SIR price"})
    return t[["CaseID", "DateTime", "Period", "mode", "secs", "Island", "kind", "Name", "Trader", "MW", "tranche",
              "Tranche price", "Price", "intermittent", "risk_setter", "reserve_mw", "FIR + SIR price",
              "sets_price"]].reset_index(drop=True)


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


def dispatch(res: Result) -> pd.DataFrame:
    """vSPD's dispatch per case and offer (CaseID, Offer, Trader, Generation (MW)), for
    :func:`block_dispatch`.  ``emi.cleared_offers`` gives SPD's own, without a vSPD run."""
    return res.report("OfferResults_TP")[["CaseID", "Offer", "Trader", "Generation (MW)"]]


def block_dispatch(inp, dispatched: pd.DataFrame, min_mw: float = 10.0) -> pd.DataFrame:
    """Per hydro block (scheme and trader, e.g. Waikato MRPL) and interval: what was dispatched
    (``dispatched``: :func:`dispatch` of a base run, or ``emi.cleared_offers``) against what the
    stations then generated (initialMW of the next interval: telemetered output).  Intervals are
    5-minute RTD cases from 1 Nov 2022, and trading periods before (one final pricing case per TP:
    its dispatch is the target for the TP's end, the next TP's initialMW what was reached).
    Under block dispatch the owner may meet the block's total from any of its stations, so
    stations miss their own dispatch while the block meets its total:

    gross: sum over stations of |actual - dispatched|;  net: actual - dispatched for the block;
    reallocated: (gross - |net|) / 2, MW moved between stations;  partial: stations dispatched
    part way (0 < MW < offered);  frequency_keeper: the block is in a frequency keeping
    constraint (FK_*) that interval, so its net also carries the frequency keeping response;
    block_dispatch: reallocated >= ``min_mw``.

    Intervals solved twice keep the case that priced the interval.
    """
    mode, step = ("FP", 30) if inp.pre_rtp else ("RTD", 5)
    c = inp.cases[inp.cases["mode"] == mode].sort_values("secs").drop_duplicates("dt", keep="last")
    c = c.assign(t=pd.to_datetime(c.dt, format="%d-%b-%Y %H:%M"))
    # every offer of the case (SPD's published dispatch leaves out units cleared at 0 MW)
    o = inp.records("i_dateTimeOfferTrader", ["ca", "dt", "o", "Trader"]).merge(c[["ca", "t", "tp"]], on="ca")
    disp = dispatched.rename(columns={"CaseID": "ca", "Offer": "o", "Generation (MW)": "dispatched"}).astype({"ca": str})
    o = o[o.ca.isin(set(disp.ca))]  # cases the dispatch covers (a run may solve only some TPs)
    o = o.merge(disp[["ca", "o", "dispatched"]], on=["ca", "o"], how="left").fillna({"dispatched": 0.0})
    # EMI's dispatch names traders by code (MRPL); FP files before 2022 by number (38486)
    code = o.o.map(disp.drop_duplicates("o").set_index("o").Trader).dropna()
    o["Trader"] = o.Trader.map(dict(zip(o.Trader[code.index], code))).fillna(o.Trader)
    p = inp.offer_parameters
    init = p[p.par == "initialMW"].merge(c[["ca", "dt", "t"]], on=["ca", "dt"])
    init = init.assign(t=init.t - pd.Timedelta(minutes=step)).rename(columns={"value": "actual"})[["t", "o", "actual"]]
    offered = _tranches(inp).groupby(["ca", "o"])["mw"].sum().rename("offered").reset_index()
    f = inp.records("i_dateTimeMNCnstrEnrgFactors", ["ca", "dt", "c", "o", "value"])
    fk = set(zip(*f[f.c.str.startswith("FK_")][["ca", "o"]].values.T))
    d = o.merge(init, on=["t", "o"]).merge(offered, on=["ca", "o"], how="left")
    d["lake"] = hydro.lake_of(d.o)
    d = d.dropna(subset=["lake"])
    gen = d.dispatched
    d = d.assign(scheme=d.lake.map(hydro.LAKES), dev=d.actual - gen, fk=[k in fk for k in zip(d.ca, d.o)],
                 partial=(gen > TOL) & (gen < d.offered.fillna(0) - TOL))
    g = d.groupby(["scheme", "Trader", "t", "tp"]).agg(
        stations=("o", "size"), partial=("partial", "sum"), dispatched=("dispatched", "sum"),
        actual=("actual", "sum"), gross=("dev", lambda s: s.abs().sum()), net=("dev", "sum"),
        frequency_keeper=("fk", "any")).reset_index()
    g["reallocated"] = (g.gross - g.net.abs()) / 2
    g["block_dispatch"] = (g.stations > 1) & (g.reallocated >= min_mw)
    return g.rename(columns={"t": "Interval", "tp": "Period"})


def system_cost(res: Result) -> pd.DataFrame:
    """Per TP, $/h: vSPD's objective terms (SummaryResults_TP) over the RTD cases, weighted by
    the seconds each priced: SystemCost (generation and reserve at offer prices), SystemBenefit
    (cleared demand bids at bid prices), ViolationCost (constraint penalties) and
    net = SystemCost - SystemBenefit.  PRSS cases (a few minutes a day) are left out: at
    non-conforming nodes their load is bids, which DemandChange tops up with $999,999 bids.

    Offer prices are not fuel costs (hydro offers carry water values), so compare cases with the
    same offers.  A plant's own substitute fuel (DR curtailed at its strike) is not in here.
    """
    s = res._with_cases(res.report("SummaryResults_TP"))
    s = s[s["mode"] == "RTD"].assign(net=lambda d: d.SystemCost - d.SystemBenefit)
    return tp_average(s, [], ["SystemCost", "SystemBenefit", "ViolationCost", "net"])
