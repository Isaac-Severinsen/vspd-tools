"""vSPD solves adding plant: a DR plant (DispatchableDemand) and new generators.

``execute`` raises if any interval fails to solve, so every run here solved (SolveStatus 1).
"""
from datetime import date
from pathlib import Path

import pytest

pytestmark = pytest.mark.solve

DAY = date(2025, 3, 21)
PERIODS = ["TP1"]
TOL = 0.01  # $/MWh and MW; vSPD writes 4 d.p.
DATA = Path(__file__).parent / "data"


# --- new DR plant (DispatchableDemand), 21 Mar 2025 TP12 (5 RTD + 1 PRSS case) ---------------
DR_PRICES = (45.0, 295.0, 2000.0)  # below, inside and above that period's prices at EDN0331


@pytest.fixture(scope="module")
def dr_runs(cfg):
    from vspd_tools import DispatchableDemand, Scenario

    out = {"base": Scenario(DAY, ["TP12"]).run(cfg, "test_dr_base")}
    for p in DR_PRICES:
        out[p] = Scenario(DAY, ["TP12"]).add(DispatchableDemand("EDN0331", [(20, p)])).run(cfg, f"test_dr_{p:g}")
    return out


@pytest.mark.parametrize("price", DR_PRICES)
def test_dr_plant_clears_by_price_and_leaves_host_load(dr_runs, price):
    r = dr_runs[price]
    n = r.nodes()
    pn = n[n.Node == "EDN0331 DR"].set_index("CaseID")
    assert sorted(pn["mode"].value_counts().items()) == [("PRSS", 1), ("RTD", 5)]  # in every case
    host = r.compare(dr_runs["base"]).nodes().query("Node == 'EDN0331'").set_index("CaseID")
    assert host["dLoad (MW)"].abs().max() <= TOL                       # host load untouched
    assert (pn["Price ($/MWh)"] - host["Price ($/MWh)"]).abs().max() <= TOL  # same bus, same price
    b = r.report("BidResults_TP").query("Bid == 'EDN0331 DR'").set_index("CaseID")["Cleared Bid (MW)"]
    assert (pn["Load (MW)"] - b).abs().max() <= TOL
    p = pn["Price ($/MWh)"]
    assert (p[b > TOL] <= price + TOL).all() and (p[b < 20 - TOL] >= price - TOL).all()
    if price == 45.0:
        assert b.max() <= TOL and host["dPrice ($/MWh)"].abs().max() <= TOL  # never clears: base
    if price == 2000.0:
        assert b.min() >= 20 - TOL and host["dPrice ($/MWh)"].min() >= -TOL  # always clears


# --- new generators ----------------------------------------------------------------------------
@pytest.fixture(scope="module")
def gen_runs(cfg):
    from vspd_tools import NewGenerator, Scenario

    ngawha = NewGenerator("KOE1101 NGB0", [(32, 0.01)], name="KOE1101 NGB1")  # planned uplift, on NGB0's bus
    wind = NewGenerator("LTN2201", [(60, 0)], name="LTN2201 WND0", intermittent=True, profile={"TP1": 12.5})
    tauhara = NewGenerator("TAB2201 TAB0", [(170, 0)], name="TAB2201 TAB0", risk_generator=True)  # before it ran
    return {"base": Scenario(DAY, PERIODS).run(cfg, "test_gen_base"),
            "new": Scenario(DAY, PERIODS).add(ngawha, wind).run(cfg, "test_gen_new"),
            "base23": Scenario("2023-11-01", ["TP16"]).run(cfg, "test_gen_base23"),
            "tauhara": Scenario("2023-11-01", ["TP16"]).add(tauhara).run(cfg, "test_gen_tauhara")}


def _gen(r, offer):
    o = r.report("OfferResults_TP")
    return o.loc[o.Offer == offer, "Generation (MW)"]


def test_new_generators_run_and_wind_follows_profile(gen_runs):
    assert len(_gen(gen_runs["new"], "KOE1101 NGB1")) == 6 and (_gen(gen_runs["new"], "KOE1101 NGB1") - 32).abs().max() <= TOL
    w = _gen(gen_runs["new"], "LTN2201 WND0")
    assert len(w) == 6 and w.max() <= 12.5 + TOL and w.min() > 0
    assert len(_gen(gen_runs["tauhara"], "TAB2201 TAB0")) > 0 and _gen(gen_runs["tauhara"], "TAB2201 TAB0").min() > 100


@pytest.mark.parametrize("base, new", [("base", "new"), ("base23", "tauhara")])
def test_new_cheap_generation_never_raises_a_price(gen_runs, base, new):
    n = gen_runs[new].compare(gen_runs[base]).nodes()
    assert n["dPrice ($/MWh)"].max() <= TOL and n["dPrice ($/MWh)"].min() < -1
