"""vSPD solves of a new flexible plant (dr.DRSite with added_mw and min_off): reference, out of
market (a plan as fixed load) and in market (bids only in the planned curtailment).

A 30 MW plant at GLN2201, a bus with no load of its own, 21 Mar 2025 TP1-4; the plan curtails
TP3-4 (min_off 2): TP1 is above the strike too, but alone.
"""
from datetime import date

import pandas as pd
import pytest

pytestmark = pytest.mark.solve

DAY = date(2025, 3, 21)
PERIODS = ["TP1", "TP2", "TP3", "TP4"]
TOL = 0.01


@pytest.fixture(scope="module")
def flex(cfg):
    from vspd_tools import Scenario, dr

    site = dr.DRSite("Plant", "GLN2201", mw=0, strike=250, curtail_mw=30, added_mw=30, min_off=2)
    fc = pd.DataFrame({"Period": PERIODS, "Node": "GLN2201", "Forecast": [400, 100, 300, 300.0]})
    plan = dr.forecast_dr([site], fc)
    flat = plan.assign(dr_mw=0.0)
    return {"site": site, "plan": plan,
            "base": Scenario(DAY, PERIODS).run(cfg, "test_flex_base"),
            "ref": dr.reference_scenario(DAY, [site], PERIODS).run(cfg, "test_flex_ref"),
            "oom": Scenario(DAY, PERIODS).add(*dr.plan_changes([site], plan)).run(cfg, "test_flex_oom"),
            "im": dr.bidding_scenario(DAY, [site], PERIODS, plan).run(cfg, "test_flex_im"),
            "im_flat": dr.bidding_scenario(DAY, [site], PERIODS, flat).run(cfg, "test_flex_im_flat")}


def _dload(r, base, node="GLN2201"):
    t = r.compare(base).tp_nodes()
    return t[t.Node == node].set_index("Period")["dLoad (MW)"]


def test_plan_curtails_only_runs_of_min_off(flex):
    assert list(flex["plan"].dr_mw) == [0, 0, -30, -30]  # TP1 alone is too short


def test_reference_adds_the_plant_at_a_bus_without_load(flex):
    assert (_dload(flex["ref"], flex["base"]) - 30).abs().max() <= TOL


def test_out_of_market_follows_the_plan(flex):
    d = _dload(flex["oom"], flex["base"])
    assert list(d.round(2)) == [30, 30, 0, 0]


def test_in_market_bids_only_in_the_planned_curtailment(flex):
    from vspd_tools import dr

    im = flex["im"]
    b = im.report("BidResults_TP").query("Bid == 'GLN2201 DR1'")
    assert sorted(b.Period.unique()) == ["TP3", "TP4"]
    disp = dr.bidding_dispatch(im, [flex["site"]], flex["plan"]).set_index("Period").dr_mw
    assert list(disp[["TP1", "TP2"]]) == [0, 0]
    host = _dload(im, flex["base"])
    assert list(host.round(2)) == [30, 30, 0, 0]  # the plant's fixed load; in TP3-4 it is the bid
    n = im.nodes().query("Node == 'GLN2201'").set_index("CaseID")
    cleared = b.set_index("CaseID")["Cleared Bid (MW)"]
    p = n.loc[cleared.index, "Price ($/MWh)"]
    assert (p[cleared > TOL] <= 250 + TOL).all() and (p[cleared < 30 - TOL] >= 250 - TOL).all()


def test_in_market_without_curtailment_is_the_reference(flex):
    d = flex["im_flat"].compare(flex["ref"]).prices()
    assert d.dPrice.abs().max() <= TOL


def test_system_cost_rises_with_the_added_load(flex):
    from vspd_tools import analysis

    b, r = analysis.system_cost(flex["base"]), analysis.system_cost(flex["ref"])
    assert list(b.Period) == PERIODS and (r.SystemCost > b.SystemCost).all()
    assert (b.net - (b.SystemCost - b.SystemBenefit)).abs().max() < 1e-9
