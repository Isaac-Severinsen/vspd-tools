"""Build vSPD override GDX files (read by ``Programs/vSPDoverrides.gms``).

The override GDX must contain every symbol that ``vSPDoverrides.gms`` ``$load``s, so all
eleven symbols are always written (empty unless records are supplied).  Names and
dimensions are those of ``vSPD_Overrides/howtoread.inc`` in vSPD 5.0.2.  This replaces
the legacy ``override_template.gdx``, which is not part of the vSPD install.

Record layout (all labels are strings; 'All' is a wildcard label understood by vSPD):

* ``demand_overrides``        (time, location, loadType, how)  how in {scale, increment, value};
  time = 'All' | TP label | caseID | dateTime, location = 'All' | island | node,
  loadType = 'All' | 'Conforming' | 'Nonconform'
* ``energy_bid_overrides``    (time, bid, component, block)   component in {limitMW, price}
* ``energy_offer_overrides``  (time, offer, component, block)
* ... see howtoread.inc for the rest.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from . import gdx

OVERRIDE_SYMBOLS: dict[str, int] = {
    "demand_overrides": 4,
    "offer_parameter_overrides": 3,
    "energy_offer_overrides": 4,
    "reserve_offer_overrides": 6,
    "bid_parameter_overrides": 3,
    "energy_bid_overrides": 4,
    "branch_parameter_overrides": 3,
    "branch_constraint_overrides": 3,
    "branch_cnstr_factor_overrides": 3,
    "marketnode_constraint_overrides": 3,
    "marketnode_cnstr_factor_overrides": 5,
}


def demand_increment(add_mw: pd.DataFrame) -> pd.DataFrame:
    """Records for ``demand_overrides`` adding MW at nodes.  Columns in: dt, n, addMW.

    Reproduces legacy ``create_override``: rows with addMW == 0 are dropped, load type
    is 'All' and the method is 'increment'.  ``dt`` may be 'All' or a dateTime label.
    """
    df = add_mw[add_mw["addMW"] != 0]
    return pd.DataFrame({"time": df["dt"].astype(str), "location": df["n"].astype(str),
                         "loadType": "All", "how": "increment", "value": df["addMW"].astype(float)})


def energy_bid(bids: pd.DataFrame, time: str = "All") -> pd.DataFrame:
    """Records for ``energy_bid_overrides``.  Columns in: n (bid name), tranche, limitMW, price.

    Reproduces legacy ``create_bid_override`` (two records per tranche, time = 'All').
    """
    rows = []
    for r in bids.itertuples(index=False):
        rows.append((time, r.n, "limitMW", r.tranche, float(r.limitMW)))
        rows.append((time, r.n, "price", r.tranche, float(r.price)))
    return pd.DataFrame(rows, columns=["time", "bid", "component", "block", "value"])


def write_override(path: str | Path, gams_dir: str | Path | None = None, symbols: dict[str, int] = OVERRIDE_SYMBOLS,
                   **records: pd.DataFrame) -> Path:
    """Write an override GDX.  Keyword names must be keys of ``symbols``: :data:`OVERRIDE_SYMBOLS`,
    or ``pre_rtp.OVERRIDE_SYMBOLS`` for vSPD 3.1.0."""
    import gams.transfer as gt

    unknown = set(records) - set(symbols)
    if unknown:
        raise KeyError(f"unknown override symbol(s): {sorted(unknown)}")
    c = gdx.container(gams_dir)
    for name, dim in symbols.items():
        df = records.get(name)
        if df is not None and df.shape[1] != dim + 1:
            raise ValueError(f"{name} needs {dim} index columns + value, got {df.shape[1]} columns")
        if df is not None:
            # vSPD applies an override only where it is non-zero and turns EPS into 0
            # (vSPDoverrides.gms), so an intended 0 (e.g. a $0 tranche) must be written as EPS.
            df = df.copy()
            df.iloc[:, -1] = df.iloc[:, -1].astype(float).where(df.iloc[:, -1] != 0, gt.SpecialValues.EPS)
        gt.Parameter(c, name, domain=["*"] * dim, records=df)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)  # gams.transfer gives an obscure error otherwise
    c.write(str(path), eps_to_zero=False)  # keep EPS (an explicit 0 to vSPD); the default drops it
    return path
