"""vSPD solves with thermal plants offering at cost for a fuel price (LNG), 21 Mar 2025 TP1."""
from datetime import date

import pytest

pytestmark = pytest.mark.solve

DAY = date(2025, 3, 21)
TOL = 0.01


@pytest.fixture(scope="module")
def lng_runs(cfg):
    from vspd_tools import FuelCostOffers, Scenario

    out = {"base": Scenario(DAY, ["TP1"]).run(cfg, "test_lng_base")}
    for gj in (1.0, 50.0):
        out[gj] = Scenario(DAY, ["TP1"]).add(FuelCostOffers(gj)).run(cfg, f"test_lng_{gj:g}")
    return out


def _lng(cmp):
    from vspd_tools.thermal import FuelCostOffers

    t = cmp.tp_offers()
    return t[t.Offer.isin(FuelCostOffers(1).prices())]


def test_cheap_fuel_runs_the_units_up_to_capacity_at_most(lng_runs):
    t = _lng(lng_runs[1.0].compare(lng_runs["base"]))
    assert t["dGeneration (MW)"].sum() > 100  # cheap LNG displaces dearer generation
    hly5 = t[t.Offer == "HLY2201 HLY5"]["Generation (MW)"].item()
    assert hly5 <= 393 + TOL  # resrvGenMax that day


def test_lng_at_50_reports_units_left_out(lng_runs):
    w = lng_runs[50.0].warnings
    assert any("left out" in x and "HLY2201 HLY1" in x for x in w)
