"""Days before 1 Nov 2022: FP_*.gdx inputs, solved by vSPD 3.1.0.

The rest of the package speaks vSPD 5.x: its symbols (``i_dateTime*``, by case and dateTime),
labels (``limitMW``, ``potentialMW``) and override symbols.  This module translates at the two
edges, so the changes, results and analysis work on either format:

* :class:`LegacyInputs` reads an FP file as if it were a Pricing file.  The old format has one
  case per trading period (``i_tradePeriod*``, indexed by TP), so each TP becomes a case whose
  CaseID is the TP label, priced for all 1800 s of it.
* :func:`override_records` turns 5.x override records into vSPD 3.1.0's override symbols.

vSPD 3.1.0 has no branch or constraint overrides, applies offer and bid overrides only where
the value is > 0 (or EPS), has no 'All' time label, and switches market rules on the day's date
(vSPDsolve.gms), so old days are solved under their own rules.  Changes that edit the GDX are
not yet available for these days.
"""
from __future__ import annotations

import re
from datetime import date
from functools import cached_property

import pandas as pd

from .inputs import Inputs

# 5.x symbol -> 3.1.0 symbol with the same index after (ca, dt) -> tp
SYMBOLS = {
    "i_dateTimeNodeBus": "i_tradePeriodNodeBus",
    "i_dateTimeBusIsland": "i_tradePeriodBusIsland",
    "i_dateTimeNodeBusAllocationFactor": "i_tradePeriodNodeBusAllocationFactor",
    "i_dateTimeOfferNode": "i_tradePeriodOfferNode",
    "i_dateTimeOfferTrader": "i_tradePeriodOfferTrader",
    "i_dateTimeOfferParameter": "i_tradePeriodOfferParameter",
    "i_dateTimeEnergyOffer": "i_tradePeriodEnergyOffer",
    "i_dateTimeBidNode": "i_tradePeriodBidNode",
    "i_dateTimeBidTrader": "i_tradePeriodBidTrader",
    "i_dateTimeEnergyBid": "i_tradePeriodEnergyBid",
    "i_dateTimeBranchDefn": "i_tradePeriodBranchDefn",
    "i_dateTimeBranchConstraintFactors": "i_tradePeriodBranchConstraintFactors",
    "i_dateTimeBranchConstraintRHS": "i_tradePeriodBranchConstraintRHS",
    "i_dateTimeMNCnstrEnrgFactors": "i_tradePeriodMNodeEnergyOfferConstraintFactors",
}
# 5.x label -> 3.1.0 label, per kind of label
OFFER_COMPONENTS = {"limitMW": "i_GenerationMWOffer", "price": "i_GenerationMWOfferPrice"}
BID_COMPONENTS = {"limitMW": "i_BidMW", "price": "i_BidPrice"}
OFFER_PARAMETERS = {"initialMW": "i_InitialMW", "rampUpRate": "i_RampUpRate", "rampDnRate": "i_RampDnRate",
                    "resrvGenMax": "i_ReserveGenerationMaximum", "isIG": "i_WindOffer", "FKbandMW": "i_FKBandMW",
                    "isPriceResponse": "i_IsPriceResponse", "potentialMW": "i_PotentialMW"}
CONSTRAINT_RHS = {"cnstrLimit": "i_ConstraintLimit", "cnstrSense": "i_ConstraintSense"}
LABELS = {v3: v5 for m in (OFFER_COMPONENTS, BID_COMPONENTS, OFFER_PARAMETERS, CONSTRAINT_RHS) for v5, v3 in m.items()}

# vSPDsolve.gms (3.1.0): dispatchable demand bids zero their node's demand from 28 Jun 2012
# (useDSBFDemandBidModel); until 20 May 2014 every bid is dispatchable, then those listed.
BID_MODEL, DISPATCHABLE_LIST = date(2012, 6, 28), date(2014, 5, 20)
SECONDS_PER_TP = 1800.0


class LegacyInputs(Inputs):
    """An FP_*.gdx file read through the 5.x accessors of :class:`Inputs`."""

    legacy = True

    @cached_property
    def day(self) -> date:
        d = re.search(r"\d{8}", self.path.name).group(0)
        return date(int(d[:4]), int(d[4:6]), int(d[6:]))

    @cached_property
    def cases(self) -> pd.DataFrame:
        m = Inputs.records(self, "i_dateTimeTradePeriodMap", ["dt", "tp"])
        return m.assign(ca=m.tp, mode="FP", secs=SECONDS_PER_TP)[["ca", "dt", "tp", "mode", "secs"]]

    def _by_case(self, df: pd.DataFrame, names: list[str]) -> pd.DataFrame:
        """(tp, ...) records -> (ca, dt, ...) with the column names of the 5.x symbol."""
        return self.cases[["ca", "dt", "tp"]].merge(df, on="tp").drop(columns="tp").set_axis(names, axis=1)

    def records(self, symbol: str, names: list[str]) -> pd.DataFrame:
        if symbol == "i_dateTimeNodeParameter":  # only demand: the old format has no NCL flags etc.
            d = Inputs.records(self, "i_tradePeriodNodeDemand", ["tp", "n", "value"])
            return self._by_case(d.assign(par="demand")[["tp", "n", "par", "value"]], names)
        if symbol == "i_dateTimeBidParameter":
            return self._dispatchable_bids(names)
        if symbol not in SYMBOLS:
            raise KeyError(f"{symbol} has no vSPD 3.1.0 equivalent here ({self.path.name}, before 1 Nov 2022)")
        r = Inputs.records(self, SYMBOLS[symbol], ["tp", *names[2:]])
        r = r.replace({c: LABELS for c in names[2:] if c != "value"})
        return self._by_case(r, names)

    def _dispatchable_bids(self, names: list[str]) -> pd.DataFrame:
        b = self.records("i_dateTimeBidNode", ["ca", "dt", "bd", "n"])[["ca", "dt", "bd"]]
        if self.day >= DISPATCHABLE_LIST:
            d = self._by_case(Inputs.records(self, "i_tradePeriodDispatchableBid", ["tp", "bd"]), ["ca", "dt", "bd"])
            b = b.merge(d)
        elif self.day < BID_MODEL:
            b = b.iloc[:0]
        return b.assign(par="dispatchable", value=1.0).set_axis(names, axis=1)


# --------------------------------------------------------------------------- overrides
# vSPDoverrides.gms (3.1.0) $loads all of these, so the override GDX must hold every one.
OVERRIDE_SYMBOLS: dict[str, int] = {
    "demandOverrides": 3, "energyOfferOverrides": 4, "offerParameterOverrides": 3,
    "fastILROfferOverrides": 4, "sustainedILROfferOverrides": 4, "fastPLSROfferOverrides": 4,
    "sustainedPLSROfferOverrides": 4, "fastTWDROfferOverrides": 4, "sustainedTWDROfferOverrides": 4,
    "energyBidOverrides": 4, "dispatchableEnergyBidOverrides": 2,
}


def override_records(records: dict[str, pd.DataFrame], periods: list[str]) -> dict[str, pd.DataFrame]:
    """5.x override records (as the changes write them) -> vSPD 3.1.0 override symbols.

    Time 'All' becomes every TP in ``periods`` (3.1.0 has no wildcard); a TP label or dateTime
    stays as it is.  Energy offers and bids put the block before the component in 3.1.0.
    """
    out = {}
    for sym, df in records.items():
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
        df = df[cols].replace({c: labels for c in cols[1:-1]})
        every = df[t] == "All"
        df = pd.concat([df[~every], df[every].drop(columns=t).merge(pd.DataFrame({t: periods}), how="cross")[cols]])
        out[name] = df.reset_index(drop=True)
    return out
