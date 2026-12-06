from pathlib import Path

import pandas as pd
import pytest

from vspd_tools import thermal
from vspd_tools.thermal import FuelCostOffers


def test_srmc_is_heat_rate_times_fuel_plus_vom():
    p = thermal.PLANTS["Huntly 5"]
    assert p.srmc(50) == pytest.approx(7.4 * 50 + 5.2)
    assert p.srmc(50, carbon_price=100) == pytest.approx(7.4 * (50 + 100 * thermal.GAS_EF) + 5.2)


def test_lrmc_adds_fixed_costs_over_capacity_factor():
    p = thermal.Plant(("X",), 10, 0, fom=20, capex=0, capacity_factor=0.5)
    assert p.lrmc(1) - p.srmc(1) == pytest.approx(20 * 1000 / (8760 * 0.5))


def test_costs_rank_combined_cycle_below_peakers():
    c = thermal.costs(50)
    assert c.loc["Huntly 5", "srmc"] < c.loc["Huntly 6", "srmc"] < c.loc["Stratford peakers", "srmc"]
    assert (c.lrmc > c.srmc).all()


class FakeInputs:
    path = Path("Pricing_X.gdx")
    cases = pd.DataFrame({"ca": ["c"], "dt": ["d"], "tp": ["TP1"]})
    energy_offers = pd.DataFrame(
        [("c", "d", o, b, cmp, v) for o, mw in (("HLY2201 HLY5", 300), ("MKE1101 MKE1", 0))
         for b in ("t1", "t2") for cmp, v in (("limitMW", mw / 2), ("price", 0.01))],
        columns=["ca", "dt", "o", "blk", "cmp", "value"])
    offer_parameters = pd.DataFrame([("c", "d", "HLY2201 HLY5", "resrvGenMax", 393.0),
                                     ("c", "d", "MKE1101 MKE1", "resrvGenMax", 100.0)],
                                    columns=["ca", "dt", "o", "par", "value"])

    def cases_in(self, period="All"):
        return self.cases


def test_fuel_cost_offers_full_capacity_in_one_tranche():
    c = FuelCostOffers(50, plants=("Huntly 5", "McKee"))
    w = c.validate(FakeInputs())
    assert len(w) == 1 and "MKE1101 MKE1" in w[0]  # 0 MW offered all day = outage
    r = c.override_records(FakeInputs())
    e = r["energy_offer_overrides"].set_index(["i1", "i2", "i3"])["value"]
    assert e[("HLY2201 HLY5", "limitMW", "t1")] == 393 and e[("HLY2201 HLY5", "limitMW", "t2")] == 0
    assert e[("HLY2201 HLY5", "price", "t1")] == pytest.approx(7.4 * 50 + 5.2)
    assert set(r["offer_parameter_overrides"].i2) == {"rampUpRate", "rampDnRate"}


def test_fuel_cost_offers_lrmc_uses_given_capacity_factor():
    a = FuelCostOffers(50, plants=("McKee",), basis="lrmc").prices()["MKE1101 MKE1"]
    b = FuelCostOffers(50, plants=("McKee",), basis="lrmc", capacity_factors={"McKee": 0.5}).prices()["MKE1101 MKE1"]
    assert a > b > thermal.PLANTS["McKee"].srmc(50)


def test_fuel_cost_offers_rejects_unknown_plant_and_basis():
    with pytest.raises(ValueError, match="unknown"):
        FuelCostOffers(50, plants=("Huntley",)).validate(FakeInputs())
    with pytest.raises(ValueError, match="basis"):
        FuelCostOffers(50, basis="lcoe").validate(FakeInputs())
