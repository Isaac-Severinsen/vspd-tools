"""Hydro storage: deferred or induced hydro generation in a scenario is water kept in, or taken
from, the lakes.

Accounting, not optimisation: vSPD solves each interval on its own, so the lakes do not affect
the solve unless a rebidder (:mod:`vspd_tools.rebid`) makes offers depend on them.

Each station is tagged with the lake (or headpond) it draws from and that lake with its scheme.
A station's change in generation is counted, in GWh at that station, as the change in its lake:
generation deferred at Benmore is water kept in Lake Benmore.  That water is worth more GWh than
this, because it also passes Aviemore and Waitaki later; and headponds hold little, so in
practice operators keep the water in the head lakes (Tekapo, Pukaki, ...).  Summed over a scheme
(``by='scheme'``) the change is exact when the whole cascade generates more or less together.
Head lakes in the EA storage data (:func:`read_storage`) carry the same scheme tags.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .scenario import HOURS_PER_TP, Comparison

# Lake (or headpond, canal, race) -> scheme.  Names of the head lakes follow the storage file.
LAKES: dict[str, str] = {
    **dict.fromkeys(["Hawea", "Wakatipu", "Wanaka", "Dunstan", "Roxburgh"], "Clutha"),
    **dict.fromkeys(["Manapouri", "TeAnau"], "Manapouri"),
    **dict.fromkeys(["Tekapo", "Pukaki", "Ohau", "Ruataniwha", "Benmore", "Aviemore", "Waitaki"], "Waitaki"),
    **dict.fromkeys(["Waikaremoana", "Kaitawa", "Whakamarino"], "Waikaremoana"),
    **dict.fromkeys(["Moawhango", "Rotoaira", "Taupo Main", "Taupo-Other", "Waikato", "Ohakuri", "Atiamuri",
                     "Whakamaru", "Maraetai", "Waipapa", "Arapuni", "Karapiro"], "Waikato"),
    **dict.fromkeys(["Matahina", "Aniwhenua", "Wheao"], "Rangitaiki"),
    "Cobb": "Cobb", "Coleridge": "Coleridge", "Highbank (RDR)": "Highbank", "Mahinerangi": "Waipori",
    "Rotorangi": "Patea", "Mangahao": "Mangahao", "McLaren": "Kaimai", "Argyle": "Branch",
    "Loganburn": "Paerau", "Kumara": "Kumara",
}

# Station code (first three letters of the unit in the offer name, e.g. 'BEN2202 BEN0' -> BEN)
# -> lake it draws from.  Not hydro: Mokai (MOK, geothermal), Hautapu (HTR, intermittent).
STATIONS: dict[str, str] = {
    "CYD": "Dunstan", "ROX": "Roxburgh",
    "MAN": "Manapouri",
    "TKA": "Tekapo", "TKB": "Tekapo",       # Tekapo B takes the Tekapo canal into Pukaki
    "OHA": "Pukaki",                        # fed by Pukaki and Ohau canals
    "OHB": "Ruataniwha", "OHC": "Ruataniwha", "BEN": "Benmore", "AVI": "Aviemore", "WTK": "Waitaki",
    "KTW": "Waikaremoana", "TUI": "Kaitawa", "PRI": "Whakamarino",
    "RPO": "Moawhango", "TKU": "Rotoaira",  # Tongariro scheme, discharges into Taupo
    "ARA": "Taupo Main", "OHK": "Ohakuri", "ATI": "Atiamuri", "WKM": "Whakamaru", "MTI": "Maraetai",
    "WPA": "Waipapa", "ARI": "Arapuni", "KPO": "Karapiro",
    "MAT": "Matahina", "ANI": "Aniwhenua", "WHE": "Wheao",
    "COB": "Cobb", "COL": "Coleridge", "HBK": "Highbank (RDR)", "WPI": "Mahinerangi", "PTA": "Rotorangi",
    "MHO": "Mangahao", "KMI": "McLaren", "BRR": "Argyle", "PAE": "Loganburn", "KUM": "Kumara",
}


def station(offer: str) -> str:
    """'BEN2202 BEN0' -> 'BEN'."""
    return offer.split()[-1][:3]


def lake_of(offers: pd.Series) -> pd.Series:
    """Lake each offer draws from, NaN if it is not hydro (not in :data:`STATIONS`)."""
    return offers.map(lambda o: STATIONS.get(station(o)) if " " in o else None)


def generation_change(cmp: Comparison) -> pd.DataFrame:
    """Per TP and hydro offer: Generation (MW) base, scenario, difference, lake and scheme."""
    t = cmp.tp_offers()
    t["lake"] = lake_of(t.Offer)
    t = t.dropna(subset=["lake"]).reset_index(drop=True)
    return t.assign(scheme=t.lake.map(LAKES))


def storage_change(cmp: Comparison, by: str = "lake") -> pd.DataFrame:
    """Per TP and lake (with its scheme), or per TP and scheme (``by='scheme'``): dGWh, the
    change in storage in the TP (+ = water kept), and dStorage (GWh), the cumulative change
    since the first TP solved."""
    g = generation_change(cmp)
    keys = ["lake", "scheme"] if by == "lake" else ["scheme"]
    d = (-g["dGeneration (MW)"] * HOURS_PER_TP / 1000).groupby([g.Period, *(g[k] for k in keys)]).sum()
    d = d.rename("dGWh").reset_index()
    d = d.sort_values("Period", key=lambda p: p.str[2:].astype(int), kind="stable", ignore_index=True)
    d["dStorage (GWh)"] = d.groupby(by)["dGWh"].cumsum()
    return d


def by_scheme(lakes: dict[str, float] | pd.Series) -> pd.Series:
    """Sum values by lake (e.g. ``State.dstorage``) to values by scheme."""
    s = pd.Series(lakes, dtype=float)
    return s.groupby(s.index.map(lambda k: LAKES.get(k, k))).sum()


def read_storage(path: str | Path) -> pd.DataFrame:
    """Daily storage (GWh) by lake from the lake data file (columns 'Date' (day first) and
    '<lake> Stored (GWh)'), indexed by date.  ``by_scheme`` of a row gives schemes."""
    df = pd.read_csv(path)
    df.index = pd.to_datetime(df.pop("Date"), dayfirst=True)
    cols = [c for c in df if c.endswith(" Stored (GWh)")]
    return df[cols].rename(columns=lambda c: c.removesuffix(" Stored (GWh)"))
