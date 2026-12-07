"""vSPD 3.1.0 solves of a day before 1 Nov 2022 (6 Jan 2020, TP1-2) through the Scenario API.

Needs ``vspd3_dir`` in vspd.toml.  On 2 dp published final prices this base agrees to $0.005
(checked by hand on 7 Dec 2026, 490 node-periods).
"""
from datetime import date

import pytest

from vspd_tools import BranchOutage, DemandChange, DispatchableDemand, OfferChange, Scenario, analysis

pytestmark = pytest.mark.solve

DAY, PERIODS = date(2020, 1, 6), ["TP1", "TP2"]
TOL = 0.01


@pytest.fixture(scope="module")
def runs(cfg):
    if cfg.vspd3_dir is None:
        pytest.skip("no vspd3_dir (vSPD 3.1.0) in vspd.toml")
    return {"base": Scenario(DAY, PERIODS).run(cfg, "test_v3_base"),
            "same": Scenario(DAY, PERIODS).run(cfg, "test_v3_same"),
            "ota": Scenario(DAY, PERIODS).add(DemandChange("OTA2201", 50)).run(cfg, "test_v3_ota50"),
            "wkm": Scenario(DAY, PERIODS).add(OfferChange("WKM2201 WKM0", 1, price=0.0, mw=150)).run(cfg, "test_v3_wkm")}


def test_base_is_one_case_per_tp(runs):
    b = runs["base"]
    assert b.inputs.legacy
    n = b.nodes()
    assert sorted(set(n.CaseID)) == PERIODS and set(n["mode"]) == {"FP"} and set(n.secs) == {1800.0}
    assert b.periods == PERIODS


def test_unchanged_scenario_reproduces_base(runs):
    assert runs["same"].compare(runs["base"]).prices().dPrice.abs().max() == 0


def test_demand_change_adds_load_at_node(runs):
    n = runs["ota"].compare(runs["base"]).nodes()
    n = n[n.Node == "OTA2201"]
    assert len(n) == 2 and (n["dLoad (MW)"] - 50).abs().max() <= TOL
    assert (n["dPrice ($/MWh)"] > 0).all()


def test_zero_price_tranche_raises_generation(runs):
    t = runs["wkm"].compare(runs["base"]).tp_offers()
    assert (t[t.Offer == "WKM2201 WKM0"]["dGeneration (MW)"] > 50).all()


def test_marginal_finds_a_price_setter_each_tp(runs):
    m = analysis.marginal(runs["base"])
    assert set(m[m.sets_price == "offer"].Period) == set(PERIODS)
    assert m.Trader.notna().all()


def test_not_yet_available_changes_raise(cfg, runs):
    with pytest.raises(ValueError, match="no such override"):
        Scenario(DAY, PERIODS).add(BranchOutage("ARI_HAM1.1")).run(cfg, "test_v3_no")
    with pytest.raises(NotImplementedError, match="1 Nov 2022"):
        Scenario(DAY, PERIODS).add(DispatchableDemand("TWI2201", [(10, 100)])).run(cfg, "test_v3_no")
