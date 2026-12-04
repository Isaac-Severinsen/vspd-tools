"""Scenario changes.  Each change validates itself against the inputs and contributes
override records (vSPD's own mechanism) and/or edits to a copy of the input GDX.

Interface of a change (duck-typed):
    validate(inp)          -> list of warnings; raises ValueError for errors (e.g. a typo'd node)
    override_records(inp)  -> {override symbol: records} (may be empty)
    edit_gdx(c, inp)       -> list of warnings; edits the loaded container in place (may do nothing)
    needs_gdx(inp)         -> True if edit_gdx changes anything
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from . import gdx
from .inputs import Inputs

# Price of the bid that carries extra load where a node's load is bid-carried.  Same as the
# highest NCL bid seen (TWI2201_NZAB): the bid always clears, so the extra MW behaves as fixed load.
LOAD_BID_PRICE = 999999.0
LOAD_BID_TRADER = "VSPDT"  # marks bids added by vspd-tools


def _check_period(inp: Inputs, period: str) -> None:
    if period != "All" and period not in inp.periods:
        raise ValueError(f"period {period!r} is not in {inp.path.name} (has {inp.periods[0]}..{inp.periods[-1]})")


def bid_carried_cases(inp: Inputs, node: str, period: str = "All") -> pd.DataFrame:
    """(ca, dt) in ``period`` where vSPD zeroes ``node``'s fixed demand (vSPDsolve.gms line 752).

    That is where the node has dispatchable, non-difference bids with total limitMW > 0:
    in practice the PRSS cases at non-conforming nodes, where retailers bid the load.
    """
    r = gdx.bid_records(inp.container)
    bn = r["i_dateTimeBidNode"]
    bn = bn[bn.n == node]
    p = r["i_dateTimeBidParameter"].pivot_table(index=["ca", "dt", "bd"], columns="par", values="value")
    p = p.reindex(columns=["dispatchable", "difference"]).fillna(0).reset_index()
    ok = p[(p.dispatchable == 1) & (p.difference == 0)][["ca", "dt", "bd"]]
    eb = r["i_dateTimeEnergyBid"]
    mw = eb[eb.cmp == "limitMW"].merge(bn, on=["ca", "dt", "bd"]).merge(ok, on=["ca", "dt", "bd"])
    tot = mw.groupby(["ca", "dt"], as_index=False)["value"].sum()
    out = tot[tot.value > 0][["ca", "dt"]]
    return out.merge(inp.cases_in(period)[["ca", "dt"]], on=["ca", "dt"])


@dataclass
class DemandChange:
    """Add ``mw`` (negative to remove) to the load at ``node`` in ``period`` ('All' or 'TP<n>').

    Override route: ``demand_overrides`` increment at the node.  Where the node's load is
    carried by bids instead (PRSS cases at non-conforming nodes), vSPD ignores node demand,
    so there the change is also made to the bids in a GDX copy: an extra bid of ``mw`` at
    $999,999 (bid '<node>_VSPDT') for an increase, a proportional cut of the node's bids for a
    decrease.  This is reported as a warning with the share of pricing time affected.
    """

    node: str
    mw: float
    period: str = "All"

    @property
    def bid_name(self) -> str:
        return f"{self.node}_{LOAD_BID_TRADER}"

    def validate(self, inp: Inputs) -> list[str]:
        if self.node not in inp.nodes:
            raise ValueError(f"node {self.node!r} is not in {inp.path.name}")
        _check_period(inp, self.period)
        cases = bid_carried_cases(inp, self.node, self.period)
        if len(cases):
            n = cases.merge(inp.cases, on=["ca", "dt"])
            return [f"{self.node}: load is carried by bids in {len(n)} case(s) "
                    f"({', '.join(sorted(set(n['mode'])))}; {inp.priced_share(n):.2%} of the day's pricing time), "
                    f"where vSPD ignores node demand; the {self.mw:+g} MW is applied there to the bids "
                    + (f"as bid {self.bid_name!r} at ${LOAD_BID_PRICE:,.0f}" if self.mw > 0
                       else "by scaling them down")]
        return []

    def override_records(self, inp: Inputs) -> dict[str, pd.DataFrame]:
        if self.mw == 0:
            return {}
        return {"demand_overrides": pd.DataFrame(
            [(self.period, self.node, "All", "increment", float(self.mw))],
            columns=["time", "location", "loadType", "how", "value"])}

    def needs_gdx(self, inp: Inputs) -> bool:
        return self.mw != 0 and len(bid_carried_cases(inp, self.node, self.period)) > 0

    def edit_gdx(self, c, inp: Inputs) -> list[str]:
        cases = bid_carried_cases(inp, self.node, self.period)
        if self.mw == 0 or not len(cases):
            return []
        recs = gdx.bid_records(c)
        if self.mw > 0:
            recs = gdx.add_bid_mw(recs, cases, self.bid_name, self.node, LOAD_BID_TRADER, self.mw, LOAD_BID_PRICE)
            short = 0.0
        else:
            recs, short = gdx.scale_node_bids(recs, cases, self.node, self.mw)
        gdx.set_bid_records(c, recs)
        return [f"{self.node}: bids total less than {-self.mw:g} MW in some case; "
                f"up to {short:.3f} MW could not be removed"] if short > 1e-9 else []
