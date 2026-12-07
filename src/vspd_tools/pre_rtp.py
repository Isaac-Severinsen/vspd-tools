"""Days before 1 Nov 2022: FP_*.gdx inputs, solved by vSPD 3.1.0.

The rest of the package speaks vSPD 5.x: its symbols (``i_dateTime*``, by case and dateTime),
labels (``limitMW``, ``potentialMW``) and override symbols.  This module translates at the edges,
so the changes, results and analysis are one code path for both formats:

* :class:`PreRTPInputs` reads an FP file as if it were a Pricing file.  The old format has one
  case per trading period (``i_tradePeriod*``, indexed by TP), so each TP becomes a case whose
  CaseID is the TP label, priced for all 1800 s of it.
* :class:`PreRTPContainer` does the same for a loaded GDX copy that the changes edit, and writes
  their edits back into the old symbols.  New names (offers, bids, pnodes, traders, branches)
  are added to 3.1.0's one-dimensional sets, which it loads as domains.
* :func:`override_records` turns 5.x override records into vSPD 3.1.0's override symbols.
  3.1.0 has no branch or constraint overrides, so :func:`apply_overrides` writes those into the
  GDX copy instead.

vSPD 3.1.0 applies offer and bid overrides only where the value is > 0 (or EPS), has no 'All'
time label, and switches market rules on the day's date (vSPDsolve.gms), so old days are solved
under their own rules.  FP files have studyMode 111, so 3.1.0 never recomputes load from
initialLoad (that is RTD's 101), and node demand edits stand.
"""
from __future__ import annotations

import re
from datetime import date
from functools import cached_property

import pandas as pd

from . import gdx
from .inputs import Inputs

# 5.x label -> 3.1.0 label, per kind of label
OFFER_COMPONENTS = {"limitMW": "i_GenerationMWOffer", "price": "i_GenerationMWOfferPrice"}
BID_COMPONENTS = {"limitMW": "i_BidMW", "price": "i_BidPrice"}
OFFER_PARAMETERS = {"initialMW": "i_InitialMW", "rampUpRate": "i_RampUpRate", "rampDnRate": "i_RampDnRate",
                    "resrvGenMax": "i_ReserveGenerationMaximum", "isIG": "i_WindOffer", "FKbandMW": "i_FKBandMW",
                    "isPriceResponse": "i_IsPriceResponse", "potentialMW": "i_PotentialMW"}
CONSTRAINT_RHS = {"cnstrLimit": "i_ConstraintLimit", "cnstrSense": "i_ConstraintSense"}
BRANCH_PARAMETERS = {"resistance": "i_branchResistance", "susceptance": "i_branchSusceptance",
                     "fixedLosses": "i_BranchFixedLosses", "numLossTranches": "i_numLossTranches"}
# 5.x offer parameters 3.1.0 does not have (all its offers are dispatchable; no FIR/SIR factors)
NOT_IN_3_1 = {"dispatchable", "solvedInitialMW", "maxFactorFIR", "maxFactorSIR"}

# 5.x symbol -> (3.1.0 symbol with the same index after (ca, dt) -> tp, its label map)
SYMBOLS = {
    "i_dateTimeNodeBus": ("i_tradePeriodNodeBus", {}),
    "i_dateTimeBusIsland": ("i_tradePeriodBusIsland", {}),
    "i_dateTimeNodeBusAllocationFactor": ("i_tradePeriodNodeBusAllocationFactor", {}),
    "i_dateTimeOfferNode": ("i_tradePeriodOfferNode", {}),
    "i_dateTimeOfferTrader": ("i_tradePeriodOfferTrader", {}),
    "i_dateTimeOfferParameter": ("i_tradePeriodOfferParameter", OFFER_PARAMETERS),
    "i_dateTimeEnergyOffer": ("i_tradePeriodEnergyOffer", OFFER_COMPONENTS),
    "i_dateTimeBidNode": ("i_tradePeriodBidNode", {}),
    "i_dateTimeBidTrader": ("i_tradePeriodBidTrader", {}),
    "i_dateTimeEnergyBid": ("i_tradePeriodEnergyBid", BID_COMPONENTS),
    "i_dateTimeBranchDefn": ("i_tradePeriodBranchDefn", {}),
    "i_dateTimeBranchConstraintFactors": ("i_tradePeriodBranchConstraintFactors", {}),
    "i_dateTimeBranchConstraintRHS": ("i_tradePeriodBranchConstraintRHS", CONSTRAINT_RHS),
    "i_dateTimeMNCnstrEnrgFactors": ("i_tradePeriodMNodeEnergyOfferConstraintFactors", {}),
}
# 5.x symbols that 3.1.0 holds in other shapes, all (ca, dt, name, par, value) -> PreRTPInputs method
DERIVED = {"i_dateTimeNodeParameter": "_node_demand", "i_dateTimeBidParameter": "_dispatchable_bids",
           "i_dateTimeBranchParameter": "_branch_parameters"}
# 1-dimensional sets 3.1.0 loads as domains <- (symbol, column of the name) that may add names
DOMAINS = {"i_node": [("i_tradePeriodNodeBus", 1)], "i_offer": [("i_tradePeriodOfferNode", 1)],
           "i_bid": [("i_tradePeriodBidNode", 1)], "i_branch": [("i_tradePeriodBranchDefn", 1)],
           "i_trader": [("i_tradePeriodOfferTrader", 2), ("i_tradePeriodBidTrader", 2)]}

# vSPDsolve.gms (3.1.0): dispatchable demand bids zero their node's demand from 28 Jun 2012
# (useDSBFDemandBidModel); until 20 May 2014 every bid is dispatchable, then those listed.
BID_MODEL, DISPATCHABLE_LIST = date(2012, 6, 28), date(2014, 5, 20)
SECONDS_PER_TP = 1800.0
_PAR = ["tp", "k", "par", "value"]


def _to_5x(s: pd.Series, labels: dict[str, str]) -> pd.Series:
    """3.1.0 labels -> 5.x ones.  GAMS labels ignore case, and FP files differ in it
    (i_BranchFixedLosses in 2020, i_branchFixedLosses in 2021)."""
    inv = {v.lower(): k for k, v in labels.items()}
    return s.map(lambda x: inv.get(x.lower(), x))


class PreRTPInputs(Inputs):
    """An FP_*.gdx file read through the 5.x accessors of :class:`Inputs`."""

    pre_rtp = True

    @cached_property
    def day(self) -> date:
        d = re.search(r"\d{8}", self.path.name).group(0)
        return date(int(d[:4]), int(d[4:6]), int(d[6:]))

    @cached_property
    def cases(self) -> pd.DataFrame:
        m = self._raw("i_dateTimeTradePeriodMap", ["dt", "tp"])
        return m.assign(ca=m.tp, mode="FP", secs=SECONDS_PER_TP)[["ca", "dt", "tp", "mode", "secs"]]

    def _raw(self, symbol: str, names: list[str], labels: dict[str, str] | None = None) -> pd.DataFrame:
        """A 3.1.0 symbol as stored (empty if absent), its labels turned into 5.x ones."""
        if symbol not in self.container.data:
            return pd.DataFrame(columns=names)
        r = Inputs.records(self, symbol, names)
        for c in names[1:] if labels else []:
            if c != "value":
                r[c] = _to_5x(r[c], labels)
        return r

    def _by_case(self, df: pd.DataFrame, names: list[str]) -> pd.DataFrame:
        """(tp, ...) records -> (ca, dt, ...) with the column names of the 5.x symbol."""
        return self.cases[["ca", "dt", "tp"]].merge(df, on="tp").drop(columns="tp").set_axis(names, axis=1)

    def records(self, symbol: str, names: list[str]) -> pd.DataFrame:
        if symbol in DERIVED:
            return self._by_case(getattr(self, DERIVED[symbol])(), names)
        if symbol not in SYMBOLS:
            raise KeyError(f"{symbol} has no vSPD 3.1.0 equivalent here ({self.path.name}, before 1 Nov 2022)")
        v3, labels = SYMBOLS[symbol]
        return self._by_case(self._raw(v3, ["tp", *names[2:]], labels), names)

    # derived symbols, as (tp, name, par, value)
    def _node_demand(self) -> pd.DataFrame:  # only demand: the old format has no NCL flags etc.
        return self._raw("i_tradePeriodNodeDemand", ["tp", "k", "value"]).assign(par="demand")[_PAR]

    def _dispatchable_bids(self) -> pd.DataFrame:
        b = self._raw("i_tradePeriodBidNode", ["tp", "k", "n"])[["tp", "k"]]
        if self.day >= DISPATCHABLE_LIST:
            b = b.merge(self._raw("i_tradePeriodDispatchableBid", ["tp", "k"]))
        elif self.day < BID_MODEL:
            b = b.iloc[:0]
        return b.assign(par="dispatchable", value=1.0)[_PAR]

    def _branch_parameters(self) -> pd.DataFrame:
        """Capacity is one value per branch before 11 Dec 2020, then forward and backward (where a
        TP has no reverse ratings applied, 3.1.0 uses the forward value both ways)."""
        if "i_tradePeriodBranchCapacityDirected" in self.container.data:
            cap = self._raw("i_tradePeriodBranchCapacityDirected", ["tp", "k", "par", "value"])
            cap["par"] = cap.par.str.lower() + "Cap"
        else:
            c = self._raw("i_tradePeriodBranchCapacity", ["tp", "k", "value"])
            cap = pd.concat([c.assign(par="forwardCap"), c.assign(par="backwardCap")])
        return pd.concat([self._raw("i_tradePeriodBranchParameter", _PAR, BRANCH_PARAMETERS), cap[_PAR],
                          self._raw("i_tradePeriodBranchOpenStatus", ["tp", "k", "value"]).assign(par="isOpen")[_PAR],
                          self._raw("i_tradePeriodHVDCBranch", ["tp", "k", "value"]).assign(par="HVDCbranch")[_PAR]],
                         ignore_index=True)


class PreRTPContainer:
    """A loaded FP_*.gdx container seen through 5.x symbol names, for the changes' ``edit_gdx``:
    ``c[sym].records`` and ``c[sym].setRecords(df)`` as on a Pricing GDX.  Other names (e.g.
    ``i_node``) reach the container itself.  ``gdx.write`` calls :meth:`write`."""

    def __init__(self, c, inp: PreRTPInputs):
        self.c = c
        self.view = PreRTPInputs(inp.path, inp.gams_dir)
        self.view.__dict__["container"] = c  # read the copy being edited, not the file

    def __contains__(self, sym: str) -> bool:
        return sym in SYMBOLS or sym in DERIVED or sym in self.c.data

    def __getitem__(self, sym: str):
        return _Symbol(self, sym) if sym in SYMBOLS or sym in DERIVED else self.c[sym]

    def _names(self, sym: str) -> list[str]:
        if sym in DERIVED:
            return ["ca", "dt", "k", "par", "value"]
        v3 = self.c[SYMBOLS[sym][0]]
        return ["ca", "dt", *(f"k{i}" for i in range(v3.dimension - 1)), *(["value"] if type(v3).__name__ == "Parameter" else [])]

    def _set(self, sym: str, df: pd.DataFrame) -> None:
        """Write (ca, dt, ...) records of a 5.x symbol into the 3.1.0 symbol(s); ca is the TP."""
        df = df.drop(columns=df.columns[1]).rename(columns={df.columns[0]: "tp"})
        if sym in DERIVED:  # the writer mirrors PreRTPInputs' reader of the same name
            getattr(self, DERIVED[sym])(df.set_axis(_PAR, axis=1))
        else:
            v3, labels = SYMBOLS[sym]
            self._put(v3, df.replace({c: self._labels(labels) for c in df.columns[1:] if c != "value"}))

    @staticmethod
    def _par(df: pd.DataFrame, *pars: str, value: bool = True) -> pd.DataFrame:
        """(tp, k[, value]) rows of parameter ``pars[0]``; raise if ``df`` holds others than ``pars``."""
        if bad := set(df.par) - set(pars):
            raise ValueError(f"vSPD 3.1.0 has no {sorted(bad)}")
        return df[df.par == pars[0]][["tp", "k", "value"] if value else ["tp", "k"]]

    def _node_demand(self, df: pd.DataFrame) -> None:
        self._put("i_tradePeriodNodeDemand", self._par(df, "demand"))

    def _dispatchable_bids(self, df: pd.DataFrame) -> None:
        if self.view.day >= DISPATCHABLE_LIST:  # before, every bid is dispatchable
            self._put("i_tradePeriodDispatchableBid", self._par(df[df.value > 0], "dispatchable", value=False))

    def _branch_parameters(self, df: pd.DataFrame) -> None:
        other = {"forwardCap", "backwardCap", "isOpen", "HVDCbranch"}
        self._par(df, *BRANCH_PARAMETERS, *other)  # checks the names
        self._put("i_tradePeriodBranchParameter",
                  df[~df.par.isin(other)].replace({"par": self._labels(BRANCH_PARAMETERS)}))
        self._put("i_tradePeriodBranchOpenStatus", df[df.par == "isOpen"][["tp", "k", "value"]])
        self._put("i_tradePeriodHVDCBranch", df[df.par == "HVDCbranch"][["tp", "k", "value"]])
        f, b = df[df.par == "forwardCap"], df[df.par == "backwardCap"]
        if "i_tradePeriodBranchCapacityDirected" in self.c.data:
            fwd, bwd = self._labels({0: "Forward", 1: "Backward"}).values()
            self._put("i_tradePeriodBranchCapacityDirected", pd.concat([f.assign(par=fwd), b.assign(par=bwd)]))
            return
        m = f.merge(b, on=["tp", "k"], how="outer")
        if (m.value_x - m.value_y).abs().max() > 1e-9:
            raise ValueError("before 11 Dec 2020 vSPD 3.1.0 has one capacity per branch, "
                             "not separate forward and backward ones")
        self._put("i_tradePeriodBranchCapacity", f[["tp", "k", "value"]])

    @cached_property
    def _uels(self) -> dict[str, str]:
        return {u.lower(): u for u in self.c.getUELs()}

    def _labels(self, labels: dict) -> dict:
        """A label map whose 3.1.0 labels are spelt as in this file."""
        return {k: self._uels.get(v.lower(), v) for k, v in labels.items()}

    def _offer_parameters(self, df: pd.DataFrame) -> pd.DataFrame:
        """Drop 5.x-only parameters; riskGenerator becomes 3.1.0's set of risk generators."""
        par = df.columns[3]
        risk = df[(df[par] == "riskGenerator") & (df.value > 0)]
        if len(risk):
            self._add("i_tradePeriodRiskGenerator", risk.iloc[:, [0, 2]])
        df = df[~df[par].isin(NOT_IN_3_1 | {"riskGenerator"})]
        if bad := set(df[par]) - set(OFFER_PARAMETERS):
            raise ValueError(f"vSPD 3.1.0 has no offer parameter(s) {sorted(bad)}")
        return df

    def _put(self, v3: str, df: pd.DataFrame) -> None:
        self.c[v3].setRecords(df.reset_index(drop=True))

    def _add(self, v3: str, df: pd.DataFrame) -> None:
        """Add rows (labels only) to a set, keeping its own."""
        old = self.c[v3].records
        old = pd.DataFrame(columns=df.columns) if old is None else old.iloc[:, :df.shape[1]].astype(str)
        self._put(v3, pd.concat([old.set_axis(df.columns, axis=1), df.astype(str)]).drop_duplicates())

    def write(self, path: str, **kw) -> None:
        """Add new names to the domain sets, and node(tp, n) for new pnodes; then write."""
        for dom, sources in DOMAINS.items():
            names = pd.concat([self._raw_col(s, k) for s, k in sources]).rename("uni")
            self._add(dom, names.to_frame())
        nb = self.c["i_tradePeriodNodeBus"].records.iloc[:, :2].astype(str)
        self._add("i_tradePeriodNode", nb.set_axis(["tp", "n"], axis=1))
        self.c.write(path, **kw)

    def _raw_col(self, sym: str, k: int) -> pd.Series:
        r = self.c[sym].records
        return pd.Series(dtype=str) if r is None else r.iloc[:, k].astype(str)


class _Symbol:
    def __init__(self, owner: PreRTPContainer, sym: str):
        self.owner, self.sym = owner, sym

    @property
    def records(self) -> pd.DataFrame:
        return self.owner.view.records(self.sym, self.owner._names(self.sym))

    def setRecords(self, df: pd.DataFrame) -> None:  # noqa: N802 (gams.transfer's name)
        if self.sym == "i_dateTimeOfferParameter":
            df = self.owner._offer_parameters(df)
        self.owner._set(self.sym, df)


# --------------------------------------------------------------------------- overrides
# vSPDoverrides.gms (3.1.0) $loads all of these, so the override GDX must hold every one.
OVERRIDE_SYMBOLS: dict[str, int] = {
    "demandOverrides": 3, "energyOfferOverrides": 4, "offerParameterOverrides": 3,
    "fastILROfferOverrides": 4, "sustainedILROfferOverrides": 4, "fastPLSROfferOverrides": 4,
    "sustainedPLSROfferOverrides": 4, "fastTWDROfferOverrides": 4, "sustainedTWDROfferOverrides": 4,
    "energyBidOverrides": 4, "dispatchableEnergyBidOverrides": 2,
}
# 5.x overrides that 3.1.0 has no override for: written into the GDX copy (target symbol, key)
IN_GDX = {"branch_parameter_overrides": "i_dateTimeBranchParameter",
          "branch_constraint_overrides": "i_dateTimeBranchConstraintRHS"}


def _every_tp(df: pd.DataFrame, periods: list[str]) -> pd.DataFrame:
    """Time 'All' (first column) -> one row per TP in ``periods``."""
    t, cols = df.columns[0], list(df.columns)
    every = df[t] == "All"
    return pd.concat([df[~every], df[every].drop(columns=t).merge(pd.DataFrame({t: periods}), how="cross")[cols]],
                     ignore_index=True)


def override_records(records: dict[str, pd.DataFrame], periods: list[str]) -> dict[str, pd.DataFrame]:
    """5.x override records (as the changes write them) -> vSPD 3.1.0 override symbols.

    Time 'All' becomes every TP in ``periods`` (3.1.0 has no wildcard); a TP label or dateTime
    stays as it is.  Energy offers and bids put the block before the component in 3.1.0.
    Branch and constraint overrides are left out: see :func:`apply_overrides`.
    """
    out = {}
    for sym, df in records.items():
        if sym in IN_GDX:
            continue
        t, *k, v = df.columns
        if sym == "demand_overrides":  # (time, location, loadType, how)
            if (df[k[1]] != "All").any():
                raise ValueError("vSPD 3.1.0 (days before 1 Nov 2022) has no load types: use loadType 'All'")
            name, cols, labels = "demandOverrides", [t, k[0], k[2], v], {}
        elif sym in ("energy_offer_overrides", "energy_bid_overrides"):  # (time, name, component, block)
            name = "energyOfferOverrides" if sym == "energy_offer_overrides" else "energyBidOverrides"
            cols, labels = [t, k[0], k[2], k[1], v], OFFER_COMPONENTS if "offer" in sym else BID_COMPONENTS
        elif sym == "offer_parameter_overrides":  # (time, offer, parameter)
            name, cols, labels = "offerParameterOverrides", [t, *k, v], OFFER_PARAMETERS
        else:
            raise ValueError(f"{sym}: vSPD 3.1.0 (days before 1 Nov 2022) has no such override")
        if sym != "demand_overrides" and (df[v] < 0).any():
            raise ValueError(f"{sym}: vSPD 3.1.0 ignores negative override values")
        out[name] = _every_tp(df[cols].replace({c: labels for c in cols[1:-1]}), periods)
    return out


def apply_overrides(c, records: dict[str, pd.DataFrame], inp: PreRTPInputs) -> None:
    """Write the branch and constraint overrides in ``records`` into the GDX copy ``c`` (a
    :class:`PreRTPContainer`): each value replaces (or adds) the record, as a 5.x override would."""
    tp = dict(zip(inp.cases.dt, inp.cases.ca)) | {p: p for p in inp.periods}  # a dateTime is its TP's case
    cols = ["ca", "dt", "name", "par", "value"]
    for sym, target in IN_GDX.items():
        if sym in records:
            o = _every_tp(records[sym], inp.periods).set_axis(["ca", "name", "par", "new"], axis=1)
            m = gdx.records(c, target, cols).merge(o.assign(ca=o.ca.map(tp)), on=["ca", "name", "par"], how="outer")
            m["dt"] = m.ca.map(dict(zip(inp.cases.ca, inp.cases.dt)))
            m["value"] = m.new.combine_first(m.value)
            gdx.set_records(c, target, m[cols])
