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


def test_forecast_pass_shows_prices_before_rebidders_move_and_is_reused_when_nobody_moves(cfg):
    """forecast=True: state.forecast is the TP solved with the rebidders holding; a rebidder that
    moves gets a second solve, one that holds reuses the forecast solve."""
    from vspd_tools import DemandChange, Scenario, base_run, rebid

    class SwitchOn:  # holds nothing, then adds 50 MW: forecast = base, outcome = +50 MW
        seen = []

        def changes(self, state):
            self.seen.append(state.forecast)
            return [DemandChange("OTA2201", 50, period=state.period)]

    class StayOn:  # holds and returns the same 50 MW: the forecast solve is the outcome
        def hold(self, state):
            return [DemandChange("OTA2201", 50, period=state.period)]

        changes = hold

    base = base_run(cfg, DAY, PERIODS)
    moved = rebid.sequential(cfg, Scenario(DAY, PERIODS), [SwitchOn()], "test_rb_fc_move", base, forecast=True)
    held = rebid.sequential(cfg, Scenario(DAY, PERIODS), [StayOn()], "test_rb_fc_hold", base, forecast=True)
    f = SwitchOn.seen[0].rename("Price").reset_index()
    x = f.merge(base.prices(), on="Node", suffixes=("", "_base"))
    assert (x.Price - x.Price_base).abs().max() <= TOL  # the forecast is the base TP
    assert not (Path(cfg.runs_dir) / "test_rb_fc_move_TP1_fc").exists()  # replaced, deleted
    assert held.runs[0].root.name == "test_rb_fc_hold_TP1_fc"  # reused
    d = held.compare(moved).prices()
    assert d.dPrice.abs().max() <= TOL  # both end with +50 MW at OTA2201
    n = moved.compare(base).nodes()
    assert abs(n[n.Node == "OTA2201"]["dLoad (MW)"].max() - 50) <= TOL
