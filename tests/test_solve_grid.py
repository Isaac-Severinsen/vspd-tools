"""vSPD solves of grid changes and output analysis on 21 Mar 2025 TP1."""
from datetime import date

import pytest

pytestmark = pytest.mark.solve

DAY = date(2025, 3, 21)
TOL = 0.01
LINE = "OHW_OTA1.1"  # about 190 MW of 671 MW that TP


@pytest.fixture(scope="module")
def grid_runs(cfg):
    from vspd_tools import BranchLimit, Scenario
    from vspd_tools.grid import BranchUpgrade, NewBranch

    out = {"base": Scenario(DAY, ["TP1"]).run(cfg, "test_grid_base")}
    out["cap"] = Scenario(DAY, ["TP1"]).add(BranchLimit(LINE, mw=100)).run(cfg, "test_grid_cap100")
    out[2.0] = Scenario(DAY, ["TP1"]).add(BranchUpgrade(LINE, 2.0)).run(cfg, "test_grid_x2")
    out["new"] = Scenario(DAY, ["TP1"]).add(NewBranch("OTA_HLY_NEW.1", "OTA2201", "HLY2201", 500, 0.01, 0.08)).run(
        cfg, "test_grid_new")
    return out


def _flow(res, branch):
    b = res.report("BranchResults_TP")
    return b[b.Branch == branch].set_index("CaseID")[["Flow (MW) (From->To)", "Capacity (MW)"]]


def test_lower_rating_binds_and_shows_in_binding(grid_runs):
    from vspd_tools import analysis

    f = _flow(grid_runs["cap"], LINE)
    assert ((f["Flow (MW) (From->To)"].abs() - 100).abs() <= TOL).all()
    b = analysis.binding(grid_runs["cap"])
    assert set(b[(b.kind == "branch") & (b.name == LINE)].CaseID) == set(f.index)


def test_upgrade_doubles_capacity(grid_runs):
    up, base = _flow(grid_runs[2.0], LINE), _flow(grid_runs["base"], LINE)
    assert ((up["Capacity (MW)"] - 2 * base["Capacity (MW)"]).abs() < TOL).all()


def test_upgrade_draws_more_flow(grid_runs):
    base, up = _flow(grid_runs["base"], LINE), _flow(grid_runs[2.0], LINE)
    assert (up["Flow (MW) (From->To)"].abs() > base["Flow (MW) (From->To)"].abs() + 1).all()


def test_new_branch_carries_flow(grid_runs):
    f = _flow(grid_runs["new"], "OTA_HLY_NEW.1")
    assert len(f) == 6 and (f["Flow (MW) (From->To)"].abs() > 1).all() and (f["Capacity (MW)"] == 500).all()


def test_marginal_and_block_dispatch_on_base(grid_runs):
    from vspd_tools import analysis

    base = grid_runs["base"]
    m = analysis.marginal(base)
    exact, res = m[m.sets_price == "offer"], m[m.sets_price == "offer + reserve"]
    assert len(exact) and ((exact.Price - exact["Tranche price"]).abs() <= TOL).all()
    assert ((res.Price - res["Tranche price"]).abs() <= res["FIR + SIR price"] + TOL).all()
    bd = analysis.block_dispatch(base.inputs, analysis.dispatch(base))
    w = bd[(bd.scheme == "Waikato") & (bd.Trader == "MRPL")]
    assert len(w) == 6 and w.block_dispatch.mean() > 0.5  # Mercury reallocates within the chain
    assert w.frequency_keeper.all()  # Mercury's Waikato chain is the NI frequency keeper


def test_block_dispatch_from_spd_matches_vspd(grid_runs, cfg):
    from vspd_tools import analysis, emi

    base = grid_runs["base"]
    a = analysis.block_dispatch(base.inputs, analysis.dispatch(base))
    b = analysis.block_dispatch(base.inputs, emi.cleared_offers(DAY, cfg.data_dir))
    x = a.merge(b, on=["scheme", "Trader", "Interval"], validate="1:1")
    assert len(x) == len(a) and (x.dispatched_x - x.dispatched_y).abs().max() < 0.1
