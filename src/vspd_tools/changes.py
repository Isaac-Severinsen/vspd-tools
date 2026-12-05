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


# --------------------------------------------------------------------------- override-only changes
# vSPD overrides *replace* a value (vSPDoverrides.gms); zeros are written as EPS so they apply.
_TRANCHES = [f"t{i}" for i in range(1, 21)]  # vSPD blk = t1*t20


def _tranche(t: int | str) -> str:
    t = f"t{t}" if isinstance(t, int) else str(t)
    if t not in _TRANCHES:
        raise ValueError(f"tranche {t!r} must be 1..20 (or 't1'..'t20')")
    return t


class _OverrideOnly:
    def needs_gdx(self, inp: Inputs) -> bool:
        return False

    def edit_gdx(self, c, inp: Inputs) -> list[str]:
        return []


def _tranche_records(sym: str, period: str, name: str, blk: str, price, mw) -> dict[str, pd.DataFrame]:
    rows = [(period, name, cmp, blk, float(v)) for cmp, v in (("limitMW", mw), ("price", price)) if v is not None]
    return {sym: pd.DataFrame(rows, columns=["time", "name", "cmp", "blk", "value"])}


def _check_tranche(existing: pd.DataFrame, key: str, name: str, blk: str, inp: Inputs, period: str,
                   price, mw) -> list[str]:
    """Shared validation for offer and bid tranches. ``existing`` has columns ca, dt, <key>, blk, cmp."""
    if price is None and mw is None:
        raise ValueError(f"{name} {blk}: give price and/or mw")
    if mw is not None and mw < 0:
        raise ValueError(f"{name} {blk}: mw must be >= 0")
    cases = inp.cases_in(period)[["ca", "dt"]]
    e = existing[(existing[key] == name) & (existing.blk == blk)].merge(cases, on=["ca", "dt"])
    if len(e):
        return []
    if price is None or mw is None:
        raise ValueError(f"{name} has no tranche {blk} in period {period}: give both price and mw to add it")
    return [f"{name}: tranche {blk} does not exist in period {period}; it is added with {mw:g} MW at ${price:g}"]


@dataclass
class OfferChange(_OverrideOnly):
    """Set the price ($/MWh) and/or MW of one energy offer tranche, e.g. withdraw it with mw=0."""

    offer: str
    tranche: int | str
    price: float | None = None
    mw: float | None = None
    period: str = "All"

    def validate(self, inp: Inputs) -> list[str]:
        if self.offer not in inp.offers:
            raise ValueError(f"offer {self.offer!r} is not in {inp.path.name}")
        _check_period(inp, self.period)
        return _check_tranche(inp.energy_offers, "o", self.offer, _tranche(self.tranche), inp, self.period,
                              self.price, self.mw)

    def override_records(self, inp: Inputs) -> dict[str, pd.DataFrame]:
        return _tranche_records("energy_offer_overrides", self.period, self.offer, _tranche(self.tranche),
                                self.price, self.mw)


@dataclass
class BidChange(_OverrideOnly):
    """Set the price ($/MWh) and/or MW of one demand bid tranche."""

    bid: str
    tranche: int | str
    price: float | None = None
    mw: float | None = None
    period: str = "All"

    def validate(self, inp: Inputs) -> list[str]:
        if self.bid not in inp.bids:
            raise ValueError(f"bid {self.bid!r} is not in {inp.path.name}")
        _check_period(inp, self.period)
        return _check_tranche(inp.energy_bids, "bd", self.bid, _tranche(self.tranche), inp, self.period,
                              self.price, self.mw)

    def override_records(self, inp: Inputs) -> dict[str, pd.DataFrame]:
        return _tranche_records("energy_bid_overrides", self.period, self.bid, _tranche(self.tranche),
                                self.price, self.mw)


@dataclass
class OfferParameterChange(_OverrideOnly):
    """Set an offer parameter, e.g. 'potentialMW' (wind/solar forecast) or 'rampUpRate' (MW/h)."""

    offer: str
    parameter: str
    value: float
    period: str = "All"

    def validate(self, inp: Inputs) -> list[str]:
        if self.offer not in inp.offers:
            raise ValueError(f"offer {self.offer!r} is not in {inp.path.name}")
        if self.parameter not in inp.offer_parameter_names:
            raise ValueError(f"offer parameter {self.parameter!r} not in {sorted(inp.offer_parameter_names)}")
        _check_period(inp, self.period)
        return []

    def override_records(self, inp: Inputs) -> dict[str, pd.DataFrame]:
        return {"offer_parameter_overrides": pd.DataFrame(
            [(self.period, self.offer, self.parameter, float(self.value))], columns=["time", "o", "par", "value"])}


@dataclass
class BranchLimit(_OverrideOnly):
    """Set a branch's capacity (MW): ``mw`` for both directions, or ``forward`` / ``backward``.

    Forward is from the branch's first bus to its second (``i_dateTimeBranchDefn``).
    """

    branch: str
    mw: float | None = None
    forward: float | None = None
    backward: float | None = None
    period: str = "All"

    def _caps(self) -> dict[str, float]:
        fwd = self.forward if self.forward is not None else self.mw
        bwd = self.backward if self.backward is not None else self.mw
        return {k: v for k, v in (("forwardCap", fwd), ("backwardCap", bwd)) if v is not None}

    def validate(self, inp: Inputs) -> list[str]:
        if self.branch not in inp.branches:
            raise ValueError(f"branch {self.branch!r} is not in {inp.path.name}")
        _check_period(inp, self.period)
        caps = self._caps()
        if not caps or min(caps.values()) < 0:
            raise ValueError(f"{self.branch}: give mw, forward or backward (>= 0)")
        return []

    def override_records(self, inp: Inputs) -> dict[str, pd.DataFrame]:
        return {"branch_parameter_overrides": pd.DataFrame(
            [(self.period, self.branch, k, float(v)) for k, v in self._caps().items()],
            columns=["time", "br", "par", "value"])}


@dataclass
class BranchOutage(_OverrideOnly):
    """Take a branch out of service (branch parameter isOpen = 1)."""

    branch: str
    period: str = "All"

    def validate(self, inp: Inputs) -> list[str]:
        if self.branch not in inp.branches:
            raise ValueError(f"branch {self.branch!r} is not in {inp.path.name}")
        _check_period(inp, self.period)
        return []

    def override_records(self, inp: Inputs) -> dict[str, pd.DataFrame]:
        return {"branch_parameter_overrides": pd.DataFrame(
            [(self.period, self.branch, "isOpen", 1.0)], columns=["time", "br", "par", "value"])}


@dataclass
class ConstraintLimit(_OverrideOnly):
    """Set the limit (RHS, MW) of a branch group constraint, e.g. a stability limit."""

    constraint: str
    mw: float
    period: str = "All"

    def validate(self, inp: Inputs) -> list[str]:
        if self.constraint not in inp.branch_constraints:
            raise ValueError(f"branch constraint {self.constraint!r} is not in {inp.path.name}")
        _check_period(inp, self.period)
        return []

    def override_records(self, inp: Inputs) -> dict[str, pd.DataFrame]:
        return {"branch_constraint_overrides": pd.DataFrame(
            [(self.period, self.constraint, "cnstrLimit", float(self.mw))], columns=["time", "c", "par", "value"])}


# --------------------------------------------------------------------------- new DR plant (GDX route)
@dataclass
class DispatchableDemand:
    """A new flexible load (DR plant) that bids into the market at ``node``.

    It gets its own pnode ``name`` (default '<node> DR') on ``node``'s bus, like SolarZero's
    'STK0331 SZR0', and a dispatchable demand bid of the same name with ``tranches`` =
    [(mw, price $/MWh), ...] in every case of the day (RTD and PRSS).  vSPD clears each tranche
    when the price at the bus is below its price.  The host node's own load is unchanged: vSPD's
    rule that zeroes a node's load when it carries a bid (vSPDsolve.gms line 752) applies to
    the new pnode, which has none.  Its load appears in NodeResults under ``name``.
    """

    node: str
    tranches: list[tuple[float, float]]
    name: str | None = None
    trader: str = LOAD_BID_TRADER

    @property
    def pnode(self) -> str:
        return self.name or f"{self.node} DR"

    def validate(self, inp: Inputs) -> list[str]:
        if self.node not in inp.nodes:
            raise ValueError(f"node {self.node!r} is not in {inp.path.name}")
        if self.pnode in inp.nodes or self.pnode in inp.bids:
            raise ValueError(f"{self.pnode!r} already exists in {inp.path.name}; choose another name")
        if not 1 <= len(self.tranches) <= len(_TRANCHES):
            raise ValueError(f"{self.pnode}: give 1 to {len(_TRANCHES)} (mw, price) tranches")
        if any(mw <= 0 for mw, _ in self.tranches):
            raise ValueError(f"{self.pnode}: tranche MW must be > 0")
        return []

    def override_records(self, inp: Inputs) -> dict[str, pd.DataFrame]:
        return {}

    def needs_gdx(self, inp: Inputs) -> bool:
        return True

    def edit_gdx(self, c, inp: Inputs) -> list[str]:
        cases = gdx.add_pnode(c, self.pnode, self.node)
        recs = gdx.bid_records(c)
        for blk, (mw, price) in zip(_TRANCHES, self.tranches):
            recs = gdx.add_bid_mw(recs, cases, self.pnode, self.pnode, self.trader, mw, price, blk=blk)
        gdx.set_bid_records(c, recs)
        return []


# --------------------------------------------------------------------------- new generator (GDX route)
@dataclass
class NewGenerator:
    """A new generator offering ``tranches`` = [(mw, price $/MWh), ...] in every case of the day.

    Its offer and pnode are called ``name`` (default '<node> NEW').  If a pnode of that name
    already exists without an offer (e.g. 'TAB2201 TAB0', Tauhara, in GDX files from before it
    started), the offer is attached to it; otherwise a pnode is created on ``node``'s bus.  To add a
    unit next to an existing one on its own generator bus (e.g. Ngawha's 'KOE1101 NGB0'), give that
    pnode as ``node``.

    intermittent: wind/solar.  Sets isIG and isPriceResponse; vSPD caps output at
        min(potentialMW, resrvGenMax) (vSPDsolve.gms line 999).
    profile: MW available per TP (e.g. {'TP1': 12.3, ...}, from renewables ninja), intermittent
        only; TPs not given get the full capacity.  Becomes potentialMW in every case of the TP.
    initial_mw: output at the start of each interval (vSPD ramps from it); default: the MW
        available.  ramp_rate: MW/h, 9999 = unlimited (as for most wind farms in the GDX).
    risk_generator: may set the island's reserve requirement, as large units (Tauhara, Huntly) do.
    """

    node: str
    tranches: list[tuple[float, float]]
    name: str | None = None
    intermittent: bool = False
    profile: dict[str, float] | None = None
    initial_mw: float | None = None
    ramp_rate: float = 9999.0
    risk_generator: bool = False
    trader: str = LOAD_BID_TRADER

    @property
    def offer(self) -> str:
        return self.name or f"{self.node} NEW"

    @property
    def capacity(self) -> float:
        return float(sum(mw for mw, _ in self.tranches))

    def validate(self, inp: Inputs) -> list[str]:
        if self.node not in inp.nodes:
            raise ValueError(f"node {self.node!r} is not in {inp.path.name}")
        if self.offer in inp.offers:
            raise ValueError(f"offer {self.offer!r} already exists in {inp.path.name}; choose another name")
        if not 1 <= len(self.tranches) <= len(_TRANCHES) or any(mw <= 0 for mw, _ in self.tranches):
            raise ValueError(f"{self.offer}: give 1 to {len(_TRANCHES)} (mw > 0, price) tranches")
        if self.profile is not None:
            if not self.intermittent:
                raise ValueError(f"{self.offer}: a profile needs intermittent=True (it sets potentialMW)")
            bad = sorted(set(self.profile) - set(inp.periods))
            if bad:
                raise ValueError(f"{self.offer}: profile periods not in {inp.path.name}: {bad[:5]}")
            if min(self.profile.values()) < 0 or max(self.profile.values()) > self.capacity + 1e-9:
                raise ValueError(f"{self.offer}: profile MW must be within 0..{self.capacity:g}")
        if self.offer in inp.nodes:
            return [f"{self.offer}: pnode exists without an offer; the new offer is attached to it"]
        return []

    def override_records(self, inp: Inputs) -> dict[str, pd.DataFrame]:
        return {}

    def needs_gdx(self, inp: Inputs) -> bool:
        return True

    def edit_gdx(self, c, inp: Inputs) -> list[str]:
        if self.offer in inp.nodes:
            cases = inp.node_bus[inp.node_bus.n == self.offer][["ca", "dt"]].drop_duplicates()
        else:
            cases = gdx.add_pnode(c, self.offer, self.node)
        cases = cases.merge(inp.cases[["ca", "dt", "tp"]], on=["ca", "dt"])
        avail = cases.tp.map(lambda tp: (self.profile or {}).get(tp, self.capacity)).astype(float)
        init = avail if self.initial_mw is None else pd.Series(float(self.initial_mw), index=cases.index)
        par = {"dispatchable": 1.0, "initialMW": init, "solvedInitialMW": init, "rampUpRate": self.ramp_rate,
               "rampDnRate": self.ramp_rate, "resrvGenMax": self.capacity, "maxFactorFIR": 1.0, "maxFactorSIR": 1.0,
               "potentialMW": avail if self.intermittent else 9999.0}
        if self.intermittent:
            par |= {"isIG": 1.0, "isPriceResponse": 1.0}
        if self.risk_generator:
            par["riskGenerator"] = 1.0
        params = pd.concat([cases[["ca", "dt"]].assign(par=k, value=v) for k, v in par.items()], ignore_index=True)
        recs = gdx.add_offer_records(gdx.offer_records(c), self.offer, self.offer, self.trader, params, self.tranches)
        gdx.set_offer_records(c, recs)
        return []
