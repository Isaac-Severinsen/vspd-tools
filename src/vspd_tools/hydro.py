"""Hydro storage: deferred or induced hydro generation in a scenario is water kept in, or taken
from, the lakes.

Accounting, not optimisation: vSPD solves each interval on its own, so the lakes do not affect
the solve unless a rebidder (:mod:`vspd_tools.rebid`) makes offers depend on them.

Storage is counted in GWh, as in the EA's lake storage data, by scheme.  The change in a
scheme's storage is minus the change in its stations' generation.  This is exact when the
whole cascade generates more or less together.  When one station changes and another does not
(e.g. Benmore defers but Waitaki does not), the water sits in an intermediate lake (Benmore,
Aviemore, ...).  Those lakes are not in the storage data, and their GWh value differs from that
of the head lakes.  The station table follows the user's earlier work (AI bidding/add_hydro.py).
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .scenario import HOURS_PER_TP, Comparison

# Station code (first three letters of the unit in the offer name, e.g. 'BEN2202 BEN0' -> BEN)
# -> scheme.  Mokai (WKM2201 MOK0) is geothermal and Hautapu (WAI0331 HTR0) is not Waitaki.
STATIONS: dict[str, str] = {
    **dict.fromkeys(["ROX", "CYD"], "Clutha"),
    "MAN": "Manapouri",
    **dict.fromkeys(["TKA", "TKB", "OHA", "OHB", "OHC", "BEN", "AVI", "WTK"], "Waitaki"),
    **dict.fromkeys(["KTW", "TUI", "PRI"], "Waikaremoana"),
    **dict.fromkeys(["RPO", "TKU", "ARA", "OHK", "ATI", "WKM", "MTI", "WPA", "ARI", "KPO"], "Waikato"),
}

# Lakes in each scheme, as columns '<lake> Stored (GWh)' of the storage file.
LAKES: dict[str, list[str]] = {
    "Clutha": ["Hawea", "Wakatipu", "Wanaka"],
    "Manapouri": ["Manapouri", "TeAnau"],
    "Waitaki": ["Tekapo", "Pukaki", "Ohau"],
    "Waikaremoana": ["Waikaremoana"],
    "Waikato": ["Taupo Main", "Taupo-Other", "Waikato"],
}


def station(offer: str) -> str:
    """'BEN2202 BEN0' -> 'BEN'."""
    return offer.split()[-1][:3]


def scheme_of(offers: pd.Series) -> pd.Series:
    """Scheme of each offer, NaN if it is not one of :data:`STATIONS`."""
    return offers.map(lambda o: STATIONS.get(station(o)) if " " in o else None)


def generation_change(cmp: Comparison) -> pd.DataFrame:
    """Per TP and hydro offer: Generation (MW) base, scenario, difference, and scheme."""
    t = cmp.tp_offers()
    t["scheme"] = scheme_of(t.Offer)
    return t.dropna(subset=["scheme"]).reset_index(drop=True)


def storage_change(cmp: Comparison) -> pd.DataFrame:
    """Per TP and scheme: dGWh, the change in storage in the TP (+ = water kept), and
    dStorage (GWh), the cumulative change since the first TP solved."""
    g = generation_change(cmp)
    d = (-g["dGeneration (MW)"] * HOURS_PER_TP / 1000).groupby([g.Period, g.scheme]).sum().rename("dGWh")
    d = d.reset_index()
    d = d.sort_values("Period", key=lambda p: p.str[2:].astype(int), kind="stable", ignore_index=True)
    d["dStorage (GWh)"] = d.groupby("scheme")["dGWh"].cumsum()
    return d


def read_storage(path: str | Path) -> pd.DataFrame:
    """Daily storage (GWh) by scheme from the lake data file (columns 'Date' (day first) and
    '<lake> Stored (GWh)'), indexed by date."""
    df = pd.read_csv(path)
    df.index = pd.to_datetime(df.pop("Date"), dayfirst=True)
    return pd.DataFrame({s: df[[f"{lake} Stored (GWh)" for lake in lakes]].sum(axis=1)
                         for s, lakes in LAKES.items()})
