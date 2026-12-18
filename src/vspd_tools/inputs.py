"""Read-only view of a vSPD 5 input (Pricing_YYYYMMDD.gdx), used to validate changes.

Facts it relies on (verified on Pricing_20250321, 20250715, 20240814 with vSPD 5.0.6):

* vSPD's node set is every node with a bus in ``i_dateTimeNodeBus`` (vSPDsolve.gms line 402);
  most nodes have no ``i_dateTimeNodeParameter`` records at all.
* The file holds only the cases used in final pricing.  ``i_priceCaseFilesPublishedSecs``
  gives the seconds each case priced in each trading period (1800 per TP in total).
  Cases are mostly RTD (studyMode 101, 5 min) plus some PRSS (130, 30 min intervals, one case
  may cover several TPs).
* Non-conforming load (NCL) nodes have ``loadIsNCL = 1``.  In PRSS cases their load is carried
  by retailers' bids at the plain node and vSPD zeroes the node's fixed demand (line 752).
"""
from __future__ import annotations

from functools import cached_property
from pathlib import Path

import pandas as pd

STUDY_MODES = {101: "RTD", 201: "RTDP", 130: "PRSS", 131: "PRSL", 132: "NRSS", 133: "NRSL", 120: "WDS"}


class Inputs:
    """Typed accessors for one input GDX.  The GDX is read once, on first use."""

    pre_rtp = False  # True for FP_*.gdx (before 1 Nov 2022), see :mod:`vspd_tools.pre_rtp`

    def __init__(self, path: str | Path, gams_dir: str | Path | None = None):
        self.path, self.gams_dir = Path(path), gams_dir

    @staticmethod
    def open(path: str | Path, gams_dir: str | Path | None = None) -> Inputs:
        """Inputs of either format: Pricing_*.gdx (vSPD 5.x) or FP_*.gdx (vSPD 3.1.0)."""
        from .pre_rtp import PreRTPInputs
        from .run import is_pre_rtp
        return (PreRTPInputs if is_pre_rtp(path) else Inputs)(path, gams_dir)

    @cached_property
    def container(self):
        from . import gdx
        return gdx.load(self.path, self.gams_dir)

    def records(self, symbol: str, names: list[str]) -> pd.DataFrame:
        """Records of ``symbol`` with the given column names; index columns as str."""
        sym = self.container[symbol]
        if sym.records is None:
            return pd.DataFrame(columns=names)
        r = sym.records.iloc[:, :len(names)].copy()
        r.columns = names
        for k in names[:sym.dimension]:  # index columns as str; the value column stays numeric
            r[k] = r[k].astype(str)
        return r

    @cached_property
    def cases(self) -> pd.DataFrame:
        """One row per solved (case, dateTime): ca, dt, tp, mode, secs (seconds it priced its TP)."""
        tpmap = self.records("i_dateTimeTradePeriodMap", ["ca", "dt", "tp"])
        rm = self.records("i_runMode", ["ca", "par", "value"])
        mode = rm[rm.par == "studyMode"].set_index("ca")["value"].astype(int).map(STUDY_MODES)
        secs = self.records("i_priceCaseFilesPublishedSecs", ["ca", "tp", "secs"])
        out = tpmap.merge(secs, on=["ca", "tp"], how="left").assign(mode=lambda d: d.ca.map(mode))
        return out[["ca", "dt", "tp", "mode", "secs"]]

    @cached_property
    def periods(self) -> list[str]:
        return sorted(self.cases.tp.unique(), key=lambda s: int(s[2:]))

    @cached_property
    def node_bus(self) -> pd.DataFrame:
        """(ca, dt, n) of every node vSPD knows in every case."""
        return self.records("i_dateTimeNodeBus", ["ca", "dt", "n", "b"])[["ca", "dt", "n"]].drop_duplicates()

    @cached_property
    def nodes(self) -> set[str]:
        return set(self.node_bus.n)

    @cached_property
    def node_parameters(self) -> pd.DataFrame:
        return self.records("i_dateTimeNodeParameter", ["ca", "dt", "n", "par", "value"])

    @cached_property
    def ncl_nodes(self) -> set[str]:
        p = self.node_parameters
        return set(p[(p.par == "loadIsNCL") & (p.value > 0)].n)

    @cached_property
    def bid_nodes(self) -> pd.DataFrame:
        return self.records("i_dateTimeBidNode", ["ca", "dt", "bd", "n"])

    @cached_property
    def offers(self) -> set[str]:
        return set(self.records("i_dateTimeOfferNode", ["ca", "dt", "o", "n"]).o)

    @cached_property
    def bids(self) -> set[str]:
        return set(self.bid_nodes.bd)

    @cached_property
    def energy_offers(self) -> pd.DataFrame:
        """Offer tranches: ca, dt, o, blk, cmp ('limitMW' | 'price'), value."""
        return self.records("i_dateTimeEnergyOffer", ["ca", "dt", "o", "blk", "cmp", "value"])

    @cached_property
    def energy_bids(self) -> pd.DataFrame:
        """Bid tranches: ca, dt, bd, blk, cmp ('limitMW' | 'price'), value."""
        return self.records("i_dateTimeEnergyBid", ["ca", "dt", "bd", "blk", "cmp", "value"])

    @cached_property
    def offer_parameters(self) -> pd.DataFrame:
        """Offer parameters: ca, dt, o, par (e.g. 'resrvGenMax', 'rampUpRate'), value."""
        return self.records("i_dateTimeOfferParameter", ["ca", "dt", "o", "par", "value"])

    @cached_property
    def offer_parameter_names(self) -> set[str]:
        return set(self.offer_parameters.par)

    @cached_property
    def branch_defn(self) -> pd.DataFrame:
        """Branches (lines, transformers, HVDC): ca, dt, br, b1 (from bus), b2 (to bus)."""
        return self.records("i_dateTimeBranchDefn", ["ca", "dt", "br", "b1", "b2"])

    @cached_property
    def branches(self) -> set[str]:
        return set(self.branch_defn.br)

    @cached_property
    def branch_parameters(self) -> pd.DataFrame:
        """ca, dt, br, par (forwardCap, backwardCap, resistance, susceptance, ...), value."""
        return self.records("i_dateTimeBranchParameter", ["ca", "dt", "br", "par", "value"])

    @cached_property
    def branch_constraint_factors(self) -> pd.DataFrame:
        """ca, dt, c (branch group constraint), br, value (factor on the branch flow)."""
        return self.records("i_dateTimeBranchConstraintFactors", ["ca", "dt", "c", "br", "value"])

    @cached_property
    def node_bus_factors(self) -> pd.DataFrame:
        """ca, dt, n, b, value (share of the node's load or generation at the bus)."""
        return self.records("i_dateTimeNodeBusAllocationFactor", ["ca", "dt", "n", "b", "value"])

    @cached_property
    def branch_constraints(self) -> set[str]:
        return set(self.records("i_dateTimeBranchConstraintRHS", ["ca", "dt", "c", "par", "value"]).c)

    def cases_in(self, period: str = "All", mode: str | None = None) -> pd.DataFrame:
        """Cases whose dateTime falls in ``period`` ('All' or a TP label), optionally of one mode."""
        c = self.cases if period == "All" else self.cases[self.cases.tp == period]
        return c if mode is None else c[c["mode"] == mode]

    def priced_share(self, cases: pd.DataFrame) -> float:
        """Share of the day's final-pricing time that ``cases`` (rows of :attr:`cases`) priced."""
        return float(cases.secs.sum() / self.cases.secs.sum())
