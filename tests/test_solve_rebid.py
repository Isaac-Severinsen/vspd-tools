"""vSPD solves TP by TP with rebidders (rebid.sequential).

``execute`` raises if any interval fails to solve, so every run here solved (SolveStatus 1).
"""
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

pytestmark = pytest.mark.solve

DAY = date(2025, 3, 21)
PERIODS = ["TP1"]
TOL = 0.01  # $/MWh and MW; vSPD writes 4 d.p.
DATA = Path(__file__).parent / "data"


# --- rebidding: off-market DR solved TP by TP ----------------------------------------------------
def test_off_market_dr_reproduces_pre_refactor_runs_and_tracks_storage(cfg):
    """dr.off_market through rebid.sequential gives the same prices as the original hand-rolled loop."""
    from vspd_tools import Scenario, dr, hydro

    sites = dr.read_sites(Path(__file__).parents[1] / "examples" / "dr_sites.csv")
    base = Scenario("2023-11-01", ["TP1", "TP2"]).run(cfg, "test_rb_base")
    res, dec = dr.off_market(cfg, "2023-11-01", sites, "test_rb_off", base)
    ref = pd.read_csv(DATA / "offmarket_20231101_TP1-2_prices.csv")
    x = ref.merge(res.prices(), on=["Period", "Node"], suffixes=("_ref", ""), validate="1:1")
    assert len(x) == len(ref) and (x.Price - x.Price_ref).abs().max() <= TOL
    assert len(dec) == 2 * len(sites)
    s = hydro.storage_change(res.compare(base))
    assert set(s.Period) == {"TP1", "TP2"} and s["dGWh"].sum() < 0  # extra load drew the lakes down
